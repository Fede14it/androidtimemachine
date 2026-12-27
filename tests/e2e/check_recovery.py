#!/usr/bin/env python3
"""Fail unless the virtual phone received everything that tests/e2e/companion.py put in the backup."""

import json
import sys
from pathlib import Path

report = json.loads(Path(sys.argv[1]).read_text())
for part in ("files", "contacts", "calls", "messages", "apps"):
    result = report[part]
    assert result["expected"] > 0, f"{part}: nothing in the backup"
    assert result["recovered"] == result["expected"], f"{part}: {result}"
print("Everything in the backup is on the virtual phone.")
