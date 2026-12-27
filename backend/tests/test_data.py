import io
import json
from pathlib import Path

from helpers import Web, backup, write
from PIL import Image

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
    chat = web.ok("GET", f"{base}/chats")[0]
    assert web.ok("GET", f"/files/{chat['id']}/chat")["messages"][0]["sender"] == "Anna"

    app2 = {**app, "package": "org.example.b"}
    write(tmp_path, {"data/apps/inventory.json": json.dumps({"apps": [app2]}).encode()})
    second = backup(web, phone, tmp_path)
    assert (second["apps_added"], second["apps_removed"]) == (["org.example.b"], ["org.example.a"])
    overview = web.ok("GET", "/overview")
    assert overview["versions"] == 2 and overview["storage"]["deduplicated_bytes"] > 0
