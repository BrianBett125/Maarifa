#!/usr/bin/env python3
"""Fail when a Swahili catalog entry marked as release-required is missing."""

from __future__ import annotations

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PO_FILE = ROOT / "locale/sw/LC_MESSAGES/django.po"
REQUIRED_FILE = PO_FILE.with_name("required.json")


def parse_entry(block: str) -> tuple[str, str, bool] | None:
    msgid_parts: list[str] = []
    msgstr_parts: list[str] = []
    section: list[str] | None = None
    fuzzy = False
    for line in block.splitlines():
        if line.startswith("#, ") and "fuzzy" in line.split(","):
            fuzzy = True
        if line.startswith("msgid "):
            section = msgid_parts
            line = line[6:]
        elif line.startswith("msgstr "):
            section = msgstr_parts
            line = line[7:]
        elif line.startswith('"') and section is not None:
            pass
        else:
            continue
        try:
            section.append(ast.literal_eval(line))
        except (SyntaxError, ValueError) as exc:
            raise ValueError(f"Invalid PO string: {line}") from exc
    if not msgid_parts:
        return None
    return "".join(msgid_parts), "".join(msgstr_parts), fuzzy


def main() -> int:
    required: dict[str, str] = json.loads(REQUIRED_FILE.read_text(encoding="utf-8"))
    found: dict[str, tuple[str, bool]] = {}
    for block in PO_FILE.read_text(encoding="utf-8").split("\n\n"):
        if "#. sw-required" not in block:
            continue
        parsed = parse_entry(block)
        if parsed is not None:
            msgid, msgstr, fuzzy = parsed
            found[msgid] = (msgstr, fuzzy)

    errors: list[str] = []
    for msgid, expected in required.items():
        translated = found.get(msgid)
        if translated is None:
            errors.append(f"missing required catalog entry: {msgid}")
        elif translated[1]:
            errors.append(f"fuzzy required catalog entry: {msgid}")
        elif not translated[0].strip():
            errors.append(f"empty required catalog entry: {msgid}")
        elif translated[0] != expected:
            errors.append(f"required catalog text differs from reviewed baseline: {msgid}")
    for msgid in found.keys() - required.keys():
        errors.append(f"marked entry missing from required baseline: {msgid}")
    if errors:
        print("Swahili catalog check failed:")
        print("\n".join(f"- {error}" for error in errors))
        return 1
    print(f"Swahili catalog: {len(required)} required entries are present and translated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
