"""Stamp a build version into the Android export preset.

    python3 tools/stamp_version.py [--code N] [--name STR] [--check]

export_presets.cfg ships version/code=1 and version/name="1.0", and nothing
ever changed them, so every build this project has produced identifies as
version 1. Two of them cannot coexist anywhere that keys on version code -
a device refuses the sideload, a store refuses the upload.

This rewrites those two fields in place. CI runs it before exporting; the
modified file is not meant to be committed, which is what --check is for.

Defaults, when the flags are not given:
  code  $GITHUB_RUN_NUMBER, else the commit count on HEAD
  name  git describe --tags --always, else 0.0.0-<short sha>

Only the Android preset carries a version. The Linux/Steam Frame preset has
no such fields, so it is left alone.
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRESETS = ROOT / "export_presets.cfg"
SECTION = "[preset.0.options]"


def _git(*args: str) -> str:
    try:
        return subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return ""


def _positive_int(text: str) -> int | None:
    # isdigit() alone also accepts "²" and "③", which int() refuses.
    if text.isascii() and text.isdigit():
        value = int(text)
        if value > 0:
            return value
    return None


def default_code() -> int:
    run = _positive_int(os.environ.get("GITHUB_RUN_NUMBER", "").strip())
    if run is not None:
        return run
    count = _positive_int(_git("rev-list", "--count", "HEAD"))
    return count if count is not None else 1


def default_name() -> str:
    described = _git("describe", "--tags", "--always")
    if described:
        return described
    sha = _git("rev-parse", "--short", "HEAD")
    return f"0.0.0-{sha}" if sha else "0.0.0"


def quoted(value: str) -> str:
    """A string the way Godot writes one into a config file."""
    for raw, escaped in (
        ("\\", "\\\\"),
        ('"', '\\"'),
        ("\n", "\\n"),
        ("\r", "\\r"),
        ("\t", "\\t"),
    ):
        value = value.replace(raw, escaped)
    return f'"{value}"'


def stamp(text: str, code: int, name: str) -> str:
    """Rewrite version/code and version/name inside the Android preset only."""
    header = re.search(
        rf"^[ \t]*{re.escape(SECTION)}[ \t]*(?:;[^\n]*)?\r?$", text, re.M
    )
    if header is None:
        sys.exit(f"{SECTION} section not found")
    # Up to the next section header, so a later preset is never touched.
    start = header.end()
    nxt = re.search(r"\n[ \t]*\[", text[start:])
    end = len(text) if nxt is None else start + nxt.start()
    body = text[start:end]

    # The replacements are functions so that re does not read them as
    # templates: in one, a backslash in the name is a group reference.
    body, n_code = re.subn(
        r"^([ \t]*version/code[ \t]*=[ \t]*)[^;\s]*",
        lambda match: match[1] + str(code),
        body,
        flags=re.M,
    )
    body, n_name = re.subn(
        r"^([ \t]*version/name[ \t]*=[ \t]*)"
        r'(?:"(?:\\.|[^"\\\n])*"|[^;\r\n]*?)(?=[ \t]*(?:;|\r?$))',
        lambda match: match[1] + quoted(name),
        body,
        flags=re.M,
    )
    if n_code != 1 or n_name != 1:
        sys.exit(
            f"expected exactly one version/code and version/name in {SECTION}, "
            f"found {n_code} and {n_name}"
        )
    return text[:start] + body + text[end:]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", type=int, default=None)
    ap.add_argument("--name", default=None)
    ap.add_argument(
        "--check",
        action="store_true",
        help="report the version that would be stamped and write nothing",
    )
    args = ap.parse_args()

    code = args.code if args.code is not None else default_code()
    name = args.name if args.name is not None else default_name()
    if code < 1:
        sys.exit(f"version code must be a positive integer, got {code}")

    # Keep the file's original line endings rather than translating them.
    with PRESETS.open(encoding="utf-8", newline="") as preset_file:
        updated = stamp(preset_file.read(), code, name)
    if args.check:
        print(f"would stamp version code {code}, name {name}")
        return

    with PRESETS.open("w", encoding="utf-8", newline="") as preset_file:
        preset_file.write(updated)
    print(f"stamped version code {code}, name {name}")


if __name__ == "__main__":
    main()
