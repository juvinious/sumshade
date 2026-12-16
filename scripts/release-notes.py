#!/usr/bin/env python3
"""Print the Markdown body of a stable tag's exact changelog section."""

import argparse
import re
import sys
from pathlib import Path


TAG_REF = re.compile(r"refs/tags/(v[0-9]+\.[0-9]+\.[0-9]+)")
LEVEL_TWO = re.compile(r"^ {0,3}##(?:[ \t]|$)")


def extract_notes(lines, heading):
    """Find an exact ATX heading and stop at the next level-two ATX heading."""
    start = end = None
    for index, line in enumerate(lines):
        line = line.rstrip("\n")
        if not LEVEL_TWO.match(line):
            continue
        if start is not None and end is None:
            end = index
        if line == heading:
            if start is not None:
                raise ValueError(f"duplicate heading {heading!r}; expected exactly one")
            start = index + 1

    if start is None:
        raise ValueError(f"missing exact heading {heading!r}")
    notes = "".join(lines[start:end])
    if not notes.strip():
        raise ValueError(f"section {heading!r} is empty")
    return notes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ref", help="full Git tag ref (refs/tags/vX.Y.Z)")
    parser.add_argument("changelog", type=Path, help="path to CHANGELOG.md")
    args = parser.parse_args()

    match = TAG_REF.fullmatch(args.ref)
    if not match:
        parser.error(
            f"invalid ref {args.ref!r}; expected refs/tags/vX.Y.Z with ASCII digits"
        )

    try:
        with args.changelog.open(encoding="utf-8") as changelog:
            notes = extract_notes(changelog.readlines(), f"## {match[1]}")
    except (OSError, ValueError) as error:
        parser.exit(1, f"release-notes: {args.changelog}: {error}\n")
    sys.stdout.buffer.write(notes.encode("utf-8"))


if __name__ == "__main__":
    main()
