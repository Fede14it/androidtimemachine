"""What changed in an address book between two exports.

An exported vCard has no stable identifier, so the same person is recognized in three steps: an identical
card, then the same name, then a phone number or an e-mail address in common.
"""

import json
from collections.abc import Callable, Hashable, Iterable
from typing import Any

from atm.parsers.vcard import Contact

TEXTS = ("name", "organization", "title", "birthday", "note")
LISTS = ("phones", "emails", "addresses", "urls")
_SEPARATORS = str.maketrans("", "", " \t\u00a0-.()/")
# Enough to tell numbers apart, and the same with or without the international prefix.
_SIGNIFICANT_DIGITS = 9


def _entries(contact: Contact, field: str) -> dict[tuple[str, str], dict[str, str]]:
    """Values of a list, by a key that ignores how a number or an address is written."""
    entries = {}
    for item in getattr(contact, field):
        entry = item if isinstance(item, dict) else {"type": "", "value": item}
        value = entry["value"].translate(_SEPARATORS) if field == "phones" else entry["value"].strip()
        entries[entry["type"], value.casefold() if field == "emails" else value] = entry
    return entries


def _fingerprint(contact: Contact) -> str:
    texts = [getattr(contact, field) for field in TEXTS]
    return json.dumps([texts, [sorted(_entries(contact, field)) for field in LISTS], contact.photo])


def _addresses(contact: Contact) -> set[str]:
    phones = {value[-_SIGNIFICANT_DIGITS:] for _, value in _entries(contact, "phones")}
    return {value for value in phones | {value for _, value in _entries(contact, "emails")} if value}


def _changes(before: Contact, after: Contact) -> list[dict[str, Any]]:
    changes = []
    for field in TEXTS:
        old, new = getattr(before, field), getattr(after, field)
        if old != new:
            texts = [[{"type": "", "value": value}] if value else [] for value in (old, new)]
            changes.append({"field": field, "before": texts[0], "after": texts[1]})
    for field in LISTS:
        was, now = _entries(before, field), _entries(after, field)
        removed = [entry for key, entry in was.items() if key not in now]
        added = [entry for key, entry in now.items() if key not in was]
        if removed or added:
            changes.append({"field": field, "before": removed, "after": added})
    if before.photo != after.photo:
        # The pictures themselves are in the two address books.
        photos = [[{"type": "", "value": "photo"}] if contact.photo else [] for contact in (before, after)]
        changes.append({"field": "photo", "before": photos[0], "after": photos[1]})
    return changes


def compare_contacts(before: list[Contact], after: list[Contact]) -> dict[str, Any]:
    """Indexes in the result are positions in the two lists."""
    old, new = dict(enumerate(before)), dict(enumerate(after))
    pairs: list[tuple[int, int]] = []

    def match(keys: Callable[[Contact], Iterable[Hashable]]) -> int:
        """Pair the contacts still alone that share a key, those with most details in common first."""
        candidates: dict[Hashable, list[int]] = {}
        for index, contact in old.items():
            for key in keys(contact):
                candidates.setdefault(key, []).append(index)
        found = 0
        for index, contact in list(new.items()):
            same = {i for key in keys(contact) for i in candidates.get(key, []) if i in old}
            if same:
                mine = _addresses(contact)
                best = max(sorted(same), key=lambda i: len(mine & _addresses(old[i])))
                pairs.append((best, index))
                del old[best], new[index]
                found += 1
        return found

    unchanged = match(lambda contact: [_fingerprint(contact)])
    pairs.clear()
    match(lambda contact: [contact.name.casefold()] if contact.name else [])
    match(_addresses)

    items: list[dict[str, Any]] = [
        {"change": "added", "name": contact.name, "index": index, "previous_index": None, "fields": []}
        for index, contact in new.items()
    ]
    items += [
        {"change": "removed", "name": contact.name, "index": None, "previous_index": index, "fields": []}
        for index, contact in old.items()
    ]
    for was, now in pairs:
        items.append(
            {
                "change": "modified",
                "name": after[now].name or before[was].name,
                "index": now,
                "previous_index": was,
                "fields": _changes(before[was], after[now]),
            }
        )
    items.sort(key=lambda item: item["name"].casefold())
    return {
        "added": len(new), "removed": len(old), "modified": len(pairs), "unchanged": unchanged,
        "items": items,
    }  # fmt: skip
