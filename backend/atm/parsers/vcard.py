"""vCard 2.1/3.0/4.0 reader, covering what Android's contacts provider exports."""

import base64
import binascii
import quopri
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Contact:
    name: str = ""
    organization: str = ""
    title: str = ""
    note: str = ""
    birthday: str = ""
    phones: list[dict[str, str]] = field(default_factory=list)
    emails: list[dict[str, str]] = field(default_factory=list)
    addresses: list[dict[str, str]] = field(default_factory=list)
    urls: list[str] = field(default_factory=list)
    photo: str | None = None
    raw: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {key: value for key, value in self.__dict__.items() if key != "raw"}


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line[:1] in (" ", "\t") and lines:
            lines[-1] += line[1:]
        elif lines and lines[-1].endswith("=") and "QUOTED-PRINTABLE" in lines[-1].split(":", 1)[0].upper():
            lines[-1] = lines[-1][:-1] + line
        else:
            lines.append(line)
    return lines


def _unescape(value: str) -> str:
    out, index = [], 0
    while index < len(value):
        if value[index] == "\\" and index + 1 < len(value):
            following = value[index + 1]
            out.append("\n" if following in "nN" else following)
            index += 2
        else:
            out.append(value[index])
            index += 1
    return "".join(out)


def _split_structured(value: str) -> list[str]:
    parts, current, index = [], "", 0
    while index < len(value):
        if value[index] == "\\" and index + 1 < len(value):
            current += value[index : index + 2]
            index += 2
            continue
        if value[index] == ";":
            parts.append(_unescape(current))
            current = ""
        else:
            current += value[index]
        index += 1
    return [*parts, _unescape(current)]


def _photo(value: str, params: dict[str, list[str]]) -> str | None:
    if value.startswith("data:image/"):
        return value
    compact = "".join(value.split())
    try:
        base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        return None
    kind = "png" if "PNG" in params.get("TYPE", []) else "jpeg"
    return f"data:image/{kind};base64,{compact}"


def parse_vcards(text: str) -> list[Contact]:
    contacts: list[Contact] = []
    contact: Contact | None = None
    raw: list[str] = []
    for line in _unfold(text):
        if line.strip().upper() == "BEGIN:VCARD":
            contact, raw = Contact(), [line]
            continue
        if contact is None or ":" not in line:
            continue
        raw.append(line)
        head, value = line.split(":", 1)
        name, *attributes = head.split(";")
        name = name.rsplit(".", 1)[-1].upper()
        params: dict[str, list[str]] = {}
        for attribute in attributes:
            key, _, setting = attribute.partition("=")
            if not setting:
                key, setting = "TYPE", key  # vCard 2.1 writes "TEL;CELL" for "TEL;TYPE=CELL".
            params.setdefault(key.upper(), []).extend(setting.strip('"').upper().split(","))
        if "QUOTED-PRINTABLE" in params.get("ENCODING", []) + params.get("TYPE", []):
            value = quopri.decodestring(value.encode()).decode("utf-8", "replace")
        kinds = [k for k in params.get("TYPE", []) if k not in ("PREF", "VOICE", "INTERNET")]
        kind = kinds[0].removeprefix("X-").lower() if kinds else "other"

        if name == "END":
            contact.raw = "\r\n".join(raw) + "\r\n"
            contacts.append(contact)
            contact = None
        elif name == "FN":
            contact.name = _unescape(value).strip()
        elif name == "N" and not contact.name:
            family, given, *rest = [*_split_structured(value), "", ""]
            contact.name = " ".join(part for part in (given, *rest[:1], family) if part).strip()
        elif name == "TEL":
            contact.phones.append({"type": kind, "value": _unescape(value).removeprefix("tel:")})
        elif name == "EMAIL":
            contact.emails.append({"type": kind, "value": _unescape(value)})
        elif name == "ADR":
            address = ", ".join(part for part in _split_structured(value) if part)
            contact.addresses.append({"type": kind, "value": address})
        elif name == "ORG":
            contact.organization = ", ".join(part for part in _split_structured(value) if part)
        elif name == "TITLE":
            contact.title = _unescape(value)
        elif name == "NOTE":
            contact.note = _unescape(value)
        elif name == "BDAY":
            contact.birthday = value
        elif name == "URL":
            contact.urls.append(_unescape(value))
        elif name == "PHOTO":
            contact.photo = _photo(value, params)
    return contacts
