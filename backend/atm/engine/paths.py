"""Virtual layout of a snapshot and validation of the paths sent by phones.

storage/...   shared storage of the phone, same tree as /storage/emulated/0
external/...  custom folders picked with the Storage Access Framework
data/...      structured exports (contacts, messages, calls, calendars, application inventory)
apks/...      application packages
.atm/...      manifest written by the server
"""

CLIENT_ROOTS = frozenset({"storage", "external", "data", "apks"})
CONTACTS = "data/contacts/contacts.vcf"
CALENDARS = "data/calendar/calendar.ics"
MESSAGES = "data/messages/messages.json"
CALLS = "data/calls/calls.json"
INVENTORY = "data/apps/inventory.json"
MANIFEST = ".atm/manifest.json"
FILE_LIST = ".atm/files.jsonl"

# Where WhatsApp leaves the encrypted copies of its chats, next to photos and other media.
WHATSAPP = {
    "com.whatsapp": "storage/Android/media/com.whatsapp/WhatsApp",
    "com.whatsapp.w4b": "storage/Android/media/com.whatsapp.w4b/WhatsApp Business",
}

MAX_NAME_BYTES = 255
MAX_PATH_BYTES = 4000


def validate_client_path(path: str) -> str:
    """Reject anything that is not a plain relative path below one of the client roots."""
    parts = path.split("/")
    if len(parts) < 2 or parts[0] not in CLIENT_ROOTS:
        raise ValueError("path must start with storage/, external/, data/ or apks/")
    if len(path.encode("utf-8", "surrogatepass")) > MAX_PATH_BYTES:
        raise ValueError("path is too long")
    for part in parts:
        if part in ("", ".", ".."):
            raise ValueError("path contains an empty or relative segment")
        if any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in part):
            raise ValueError("path contains control or invalid characters")
        if len(part.encode()) > MAX_NAME_BYTES:
            raise ValueError("file name is too long")
    return path


def split_path(path: str) -> tuple[str, str]:
    parent, _, name = path.rpartition("/")
    return parent, name
