"""Turn a checkout into the foveation test build, and check which one an APK is.

    python3 tools/foveation_test_build.py apply
    python3 tools/foveation_test_build.py verify --expect test APK
    python3 tools/foveation_test_build.py verify --expect shipping APK

Issue #5. `apply` rewrites project.godot and export_presets.cfg in place:
foveation level 2, the main viewport's VRS mode set to XR, and a package name
and label of its own so the APK installs beside the game instead of over it.
The result is not meant to be committed. `just build-foveation-test` puts both
files back afterwards; the CI workflow works on a throwaway checkout.

The VRS mode matters. From Godot 4.8 the engine ignores foveation_level unless
the viewport's VRS mode is XR, and says so only in a log warning. Level 2 on
its own would render a normal picture with foveation off, which looks exactly
like the bug being fixed.

`verify` reads the settings the exporter packed into the APK, so it answers
for the file that gets installed rather than for the tree it came from.
"""

from __future__ import annotations

import argparse
import re
import struct
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECT = ROOT / "project.godot"
PRESETS = ROOT / "export_presets.cfg"

PACKAGE = "com.cascadiacollections.paddlequest.foveationtest"
LABEL = "Paddle Quest Foveation Test"

LEVEL_KEY = "xr/openxr/foveation_level"
VRS_KEY = "rendering/vrs/mode"
TEST_LEVEL = 2
VRS_XR = 2

VARIANT_INT = 2
VARIANT_64_BIT = 1 << 16


def _replace_line(text: str, old: str, new: str) -> str:
    """Swap one whole line, and refuse if it is missing or repeated."""
    pattern = rf"^{re.escape(old)}(?=\r?$)"
    count = len(re.findall(pattern, text, re.M))
    if count != 1:
        sys.exit(f"expected exactly one line {old!r}, found {count}")
    return re.sub(pattern, lambda _: new, text, flags=re.M)


def patch_project(text: str) -> str:
    if re.search(r"^[ \t]*vrs/mode[ \t]*=", text, re.M):
        sys.exit("project.godot already sets vrs/mode; this script expects the default")
    text = _replace_line(
        text, "openxr/foveation_level=0", f"openxr/foveation_level={TEST_LEVEL}"
    )
    newline = "\r\n" if re.search(r"^\[rendering\]\r\n", text, re.M) else "\n"
    return _replace_line(
        text, "[rendering]", f"[rendering]{newline}{newline}vrs/mode={VRS_XR}"
    )


def patch_presets(text: str) -> str:
    text = _replace_line(
        text,
        'package/unique_name="com.cascadiacollections.paddlequest"',
        f'package/unique_name="{PACKAGE}"',
    )
    return _replace_line(text, 'package/name="Paddle Quest"', f'package/name="{LABEL}"')


def read_int_settings(data: bytes) -> dict[str, int]:
    """The integer settings in a project.binary. Other types are skipped."""
    if data[:4] != b"ECFG":
        raise ValueError("not a project.binary")
    settings = {}
    (count,) = struct.unpack_from("<I", data, 4)
    at = 8
    for _ in range(count):
        (length,) = struct.unpack_from("<I", data, at)
        key = data[at + 4 : at + 4 + length].decode()
        at += 4 + length
        (length,) = struct.unpack_from("<I", data, at)
        value = data[at + 4 : at + 4 + length]
        at += 4 + length
        (header,) = struct.unpack_from("<I", value)
        if header & 0xFFFF == VARIANT_INT:
            wide = header & VARIANT_64_BIT
            (settings[key],) = struct.unpack_from("<q" if wide else "<i", value, 4)
    return settings


def packed_settings(apk: Path) -> dict[str, int]:
    with zipfile.ZipFile(apk) as archive:
        names = [
            name
            for name in archive.namelist()
            if name.rsplit("/", 1)[-1] == "project.binary"
        ]
        if len(names) != 1:
            sys.exit(f"expected one project.binary in {apk}, found {len(names)}")
        return read_int_settings(archive.read(names[0]))


def problems(settings: dict[str, int], expect: str) -> list[str]:
    # A setting left at the engine default is not packed; both default to 0.
    wanted = (
        {LEVEL_KEY: TEST_LEVEL, VRS_KEY: VRS_XR}
        if expect == "test"
        else {LEVEL_KEY: 0, VRS_KEY: 0}
    )
    return [
        f"{key} is {settings.get(key, 0)}, expected {value} in a {expect} build"
        for key, value in wanted.items()
        if settings.get(key, 0) != value
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("apply", help="rewrite this checkout into the test build")
    verify = commands.add_parser("verify", help="check the settings inside an APK")
    verify.add_argument("--expect", choices=("test", "shipping"), required=True)
    verify.add_argument("apk", type=Path)
    args = parser.parse_args()

    if args.command == "apply":
        # Both patched before either is written, so a refusal changes nothing.
        with PROJECT.open(encoding="utf-8", newline="") as project_file:
            project = patch_project(project_file.read())
        with PRESETS.open(encoding="utf-8", newline="") as presets_file:
            presets = patch_presets(presets_file.read())
        with PROJECT.open("w", encoding="utf-8", newline="") as project_file:
            project_file.write(project)
        with PRESETS.open("w", encoding="utf-8", newline="") as presets_file:
            presets_file.write(presets)
        print(f"foveation test build: level {TEST_LEVEL}, {PACKAGE}")
        return

    found = problems(packed_settings(args.apk), args.expect)
    if found:
        sys.exit("\n".join(found))
    print(f"{args.apk} carries the {args.expect} foveation settings")


if __name__ == "__main__":
    main()
