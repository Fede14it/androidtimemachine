import io
import json
import os
from pathlib import Path

from helpers import Web, backup, write
from PIL import Image

from atm.engine import paths
from atm.parsers.vcard import parse_vcards
from atm.parsers.whatsapp import parse_chat

VCF = (
    "BEGIN:VCARD\r\nVERSION:2.1\r\nN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:Rossi;Nicol=C3=B2;;;\r\n"
    "FN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:Nicol=C3=B2 Rossi\r\nTEL;CELL;PREF:+39 333 1234567\r\n"
    "EMAIL;HOME:n@example.org\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\r\nVERSION:3.0\r\nN:Bianchi;Anna;;;\r\nTEL;TYPE=WORK,VOICE:0100\r\n"
    "NOTE:riga uno\\nriga\r\n  due\\, fine\r\nEND:VCARD\r\n"
)


def test_vcard_dialects() -> None:
    nicolo, anna = parse_vcards(VCF)
    assert nicolo.name == "Nicolò Rossi"
    assert nicolo.phones == [{"type": "cell", "value": "+39 333 1234567"}]
    assert anna.name == "Anna Bianchi"
    assert anna.phones[0]["type"] == "work"
    assert anna.note == "riga uno\nriga due, fine"


def test_whatsapp_export() -> None:
    chat = parse_chat(
        "27/12/26, 18:05 - I messaggi sono crittografati\n27/12/26, 18:06 - Anna: ciao\nseconda riga\n"
        "[27/12/26, 18:07:01] Luca: ok: va bene"
    )
    assert [(m["sender"], m["body"]) for m in chat] == [
        ("", "I messaggi sono crittografati"), ("Anna", "ciao\nseconda riga"), ("Luca", "ok: va bene"),
    ]  # fmt: skip


def test_structured_views(tmp_path: Path) -> None:
    picture = io.BytesIO()
    exif = Image.Exif()
    exif[0x0110] = "SM-S948B"
    Image.new("RGB", (2000, 1000), "blue").save(picture, "JPEG", exif=exif)
    app = {
        "package": "org.example.a",
        "label": "A",
        "version_name": "1",
        "version_code": 1,
        "native_abis": ["arm64-v8a"],
    }
    messages = [
        {"thread_id": 1, "address": "+39333", "date_ms": 2000, "type": "inbox", "body": "Seconda"},
        {"thread_id": 1, "address": "+39333", "date_ms": 1000, "type": "sent", "body": "Prima"},
        {"thread_id": 2, "address": "BANCA", "date_ms": 1500, "type": "inbox", "body": "Codice"},
    ]
    write(tmp_path, {
        "data/contacts/contacts.vcf": VCF.encode(),
        "data/messages/messages.json": json.dumps({"messages": messages}).encode(),
        "data/apps/inventory.json": json.dumps({"apps": [app]}).encode(),
        "storage/DCIM/Camera/a.jpg": picture.getvalue(), "storage/DCIM/rotta.jpg": b"non una foto",
        "storage/Download/Chat WhatsApp con Anna.txt": b"27/12/26, 18:06 - Anna: ciao",
    })  # fmt: skip
    web = Web()
    phone = web.pair()
    base = f"/backups/{backup(web, phone, tmp_path)['id']}"

    assert [c["name"] for c in web.ok("GET", f"{base}/contacts")["items"]] == ["Anna Bianchi", "Nicolò Rossi"]
    assert len(web.ok("GET", f"{base}/contacts", params={"q": "nicolò"})["items"]) == 1
    threads = web.ok("GET", f"{base}/messages/threads")["items"]
    assert [(t["id"], t["count"], t["snippet"]) for t in threads] == [("1", 2, "Seconda"), ("2", 1, "Codice")]
    assert [m["body"] for m in web.ok("GET", f"{base}/messages/threads/1")["items"]] == ["Prima", "Seconda"]
    calls = web.ok("GET", f"{base}/calls")
    assert calls["included"] is False and calls["file_id"] is None
    installed = web.ok("GET", f"{base}/apps")["items"][0]
    assert (installed["runs_on_x86_64"], installed["apk_available"]) == (False, False)

    gallery = web.ok("GET", f"{base}/gallery")
    assert gallery["total"] == 2
    ids = {item["name"]: item["id"] for item in gallery["items"]}
    thumbnail = web.http.get(f"/api/v1/files/{ids['a.jpg']}/thumbnail")
    assert Image.open(io.BytesIO(thumbnail.content)).size == (320, 160)
    large = web.http.get(f"/api/v1/files/{ids['a.jpg']}/thumbnail", params={"size": 1280})
    assert Image.open(io.BytesIO(large.content)).size == (1280, 640)
    assert web.status("GET", f"/files/{ids['rotta.jpg']}/thumbnail") == 415
    assert web.ok("GET", f"/files/{ids['a.jpg']}/exif")["Model"] == "SM-S948B"
    assert web.ok("GET", f"{base}/whatsapp")["copies"] == []
    chat = web.ok("GET", f"{base}/chats")[0]
    assert web.ok("GET", f"/files/{chat['id']}/chat")["messages"][0]["sender"] == "Anna"

    app2 = {**app, "package": "org.example.b"}
    write(tmp_path, {"data/apps/inventory.json": json.dumps({"apps": [app2]}).encode()})
    second = backup(web, phone, tmp_path)
    assert (second["apps_added"], second["apps_removed"]) == (["org.example.b"], ["org.example.a"])
    overview = web.ok("GET", "/overview")
    assert overview["versions"] == 2 and overview["storage"]["deduplicated_bytes"] > 0


def card(name: str, *phones: str, extra: str = "") -> str:
    numbers = "".join(f"TEL;CELL:{phone}\r\n" for phone in phones)
    return f"BEGIN:VCARD\r\nVERSION:2.1\r\nFN:{name}\r\n{numbers}{extra}END:VCARD\r\n"


def test_contact_comparison(tmp_path: Path) -> None:
    book = "data/contacts/contacts.vcf"
    old = [
        card("Anna Bianchi", "+39 333 1111111"), card("Luca", "0101"), card("Mario", "0202"),
        card("Mario", "0303"), card("Vecchio nome", "+39 333 4444444"), card("Eliminato", "0505"),
    ]  # fmt: skip
    new = [
        card("Nuovo", "0606"), card("Mario", "0303", "0304"), card("Mario", "0202"),
        # Written in another way, but the same number.
        card("Anna Bianchi", "+393331111111"), card("Luca", "0101", extra="ORG:Officina\r\n"),
        card("Nome nuovo", "333-4444444"),
    ]  # fmt: skip
    write(tmp_path, {book: "".join(old).encode()})
    web = Web()
    phone = web.pair()
    first = backup(web, phone, tmp_path)["id"]
    write(tmp_path, {book: "".join(new).encode()})
    second = backup(web, phone, tmp_path)["id"]

    result = web.ok("GET", f"/backups/{second}/contacts/diff/{first}")["comparison"]
    assert [result[key] for key in ("added", "removed", "modified", "unchanged")] == [1, 1, 3, 2]
    changes = {(item["change"], item["name"]): item for item in result["items"]}
    assert changes["modified", "Mario"]["previous_index"] == 3
    assert changes["modified", "Mario"]["fields"] == [
        {"field": "phones", "before": [], "after": [{"type": "cell", "value": "0304"}]}
    ]
    assert changes["modified", "Luca"]["fields"][0]["after"][0]["value"] == "Officina"
    renamed = changes["modified", "Nome nuovo"]["fields"][0]
    assert (renamed["field"], renamed["before"][0]["value"]) == ("name", "Vecchio nome")
    # A deleted contact can still be exported from the backup that has it.
    lost = changes["removed", "Eliminato"]["previous_index"]
    assert "FN:Eliminato" in web.http.get(f"/api/v1/backups/{first}/contacts/{lost}/vcf").text

    # Without the category nothing can be said, least of all that every contact was deleted.
    third = backup(
        web, phone, tmp_path, categories=[{"category": "contacts", "included": False, "reason": "no"}]
    )
    answer = web.ok("GET", f"/backups/{third['id']}/contacts/diff/{second}")
    assert answer["comparison"] is None and answer["current"]["included"] is False
    stranger = Web()
    assert stranger.status("GET", f"/backups/{second}/contacts/diff/{first}") == 404
    elsewhere = web.pair("Altro telefono")
    other = backup(web, elsewhere, tmp_path)["id"]
    assert web.status("GET", f"/backups/{second}/contacts/diff/{other}") == 404


def test_encrypted_copies_of_whatsapp(tmp_path: Path) -> None:
    personal, business = paths.WHATSAPP.values()
    write(tmp_path, {
        f"{personal}/Databases/msgstore.db.crypt15": b"1" * 10,
        f"{personal}/Databases/msgstore-increment-1-2026-12-27.1.db.crypt15": b"2" * 5,
        f"{personal}/Backups/wa.db.crypt15": b"3" * 3,
        f"{personal}/Media/WhatsApp Images/a.jpg": b"4",
        f"{business}/Databases/.nomedia": b"",
        f"{business}/Media/b.jpg": b"5",
    })  # fmt: skip
    os.utime(tmp_path / f"{personal}/Databases/msgstore.db.crypt15", (2000, 2000))
    os.utime(tmp_path / f"{personal}/Databases/msgstore-increment-1-2026-12-27.1.db.crypt15", (1000, 1000))
    web = Web()
    phone = web.pair()
    done = backup(web, phone, tmp_path)
    copies = web.ok("GET", f"/backups/{done['id']}/whatsapp")["copies"]
    assert copies == [{
        "package": "com.whatsapp", "label": "WhatsApp", "file_count": 3, "size": 18, "latest_ms": 2_000_000,
        "paths": [f"{personal}/Databases", f"{personal}/Backups"],
    }]  # fmt: skip
    # What the page offers is what the phone receives: every file of the copy and nothing else.
    restore = web.ok("POST", "/restores", json={
        "backup_id": done["id"], "target_device_id": phone.state["device_id"], "paths": copies[0]["paths"],
    })  # fmt: skip
    plan = phone.ok("GET", f"/restores/{restore['id']}")["files"]
    assert [f["name"] for f in plan] == [
        "wa.db.crypt15", "msgstore-increment-1-2026-12-27.1.db.crypt15", "msgstore.db.crypt15",
    ]  # fmt: skip
    assert Web().status("GET", f"/backups/{done['id']}/whatsapp") == 404
