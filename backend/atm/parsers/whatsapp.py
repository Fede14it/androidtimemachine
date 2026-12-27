"""Reader for the chat text file that WhatsApp's own "Export chat" produces."""

import re
from typing import Any

# Android: "27/12/26, 18:05 - Name: text"   iOS: "[27/12/26, 18:05:33] Name: text"
_START = re.compile(
    r"^[\u200e\u202a]?\[?(\d{1,4}[/.\-]\d{1,2}[/.\-]\d{2,4}),? "
    r"(\d{1,2}[:.]\d{2}(?:[:.]\d{2})?(?:[\s\u202f][AaPp]\.?[Mm]\.?)?)\]?(?: -)? (.*)$"
)


def parse_chat(text: str) -> list[dict[str, Any]]:
    """Dates stay as written: their order (day or month first) depends on the phone's language."""
    messages: list[dict[str, Any]] = []
    for line in text.replace("\r\n", "\n").split("\n"):
        match = _START.match(line)
        if match:
            date, time, rest = match.groups()
            sender, separator, body = rest.partition(": ")
            if not separator:
                sender, body = "", rest  # System notices have no sender.
            messages.append({"date": date, "time": time, "sender": sender, "body": body})
        elif messages and line:
            messages[-1]["body"] += "\n" + line
    return messages
