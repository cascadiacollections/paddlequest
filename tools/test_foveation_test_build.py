"""The foveation test build differs from the game only where it means to."""

import re
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import foveation_test_build as build
import frame_budget

ROOT = Path(__file__).resolve().parent.parent
PROJECT = (ROOT / "project.godot").read_text()
PRESETS = (ROOT / "export_presets.cfg").read_text()


def _project_binary(settings: dict[str, bytes]) -> bytes:
    data = b"ECFG" + struct.pack("<I", len(settings))
    for key, value in settings.items():
        data += struct.pack("<I", len(key)) + key.encode()
        data += struct.pack("<I", len(value)) + value
    return data


class FoveationTestBuildTest(unittest.TestCase):
    def test_the_committed_project_ships_with_foveation_off(self) -> None:
        self.assertIn("\nopenxr/foveation_level=0\n", PROJECT)
        self.assertIsNone(re.search(r"^\s*vrs/mode\s*=", PROJECT, re.M))
        self.assertNotIn(build.PACKAGE, PRESETS)

    def test_apply_changes_only_foveation_and_vrs(self) -> None:
        patched = build.patch_project(PROJECT)
        self.assertIn("\n[rendering]\n\nvrs/mode=2\n", patched)
        self.assertEqual(
            patched.replace("\n\nvrs/mode=2", "", 1).replace(
                "openxr/foveation_level=2", "openxr/foveation_level=0"
            ),
            PROJECT,
        )

    def test_apply_gives_the_apk_its_own_identity(self) -> None:
        patched = build.patch_presets(PRESETS)
        self.assertNotEqual(build.PACKAGE, frame_budget.PACKAGE)
        self.assertEqual(
            patched.replace(build.PACKAGE, frame_budget.PACKAGE).replace(
                build.LABEL, "Paddle Quest"
            ),
            PRESETS,
        )

    def test_applying_twice_is_refused(self) -> None:
        with self.assertRaises(SystemExit):
            build.patch_project(build.patch_project(PROJECT))
        with self.assertRaises(SystemExit):
            build.patch_presets(build.patch_presets(PRESETS))

    def test_reads_integer_settings_and_skips_the_rest(self) -> None:
        data = _project_binary(
            {
                "application/config/name": struct.pack("<II", 4, 1) + b"x\0\0\0",
                build.LEVEL_KEY: struct.pack("<Ii", 2, 2),
                build.VRS_KEY: struct.pack("<Iq", 2 | build.VARIANT_64_BIT, 2),
            }
        )
        self.assertEqual(
            build.read_int_settings(data), {build.LEVEL_KEY: 2, build.VRS_KEY: 2}
        )

    def test_packed_settings_ignores_assets_with_similar_filenames(self) -> None:
        data = _project_binary({build.LEVEL_KEY: struct.pack("<Ii", 2, 2)})
        with tempfile.TemporaryDirectory() as tmp:
            apk = Path(tmp) / "sample.apk"
            with zipfile.ZipFile(apk, "w") as archive:
                archive.writestr("assets/project.binary", data)
                archive.writestr("assets/sample_project.binary", b"sample asset")
            self.assertEqual(build.packed_settings(apk), {build.LEVEL_KEY: 2})

    def test_each_build_is_refused_as_the_other(self) -> None:
        test = {build.LEVEL_KEY: 2, build.VRS_KEY: 2}
        self.assertEqual(build.problems(test, "test"), [])
        self.assertEqual(len(build.problems(test, "shipping")), 2)
        self.assertEqual(build.problems({}, "shipping"), [])
        self.assertEqual(len(build.problems({}, "test")), 2)

    def test_level_2_without_vrs_is_not_a_test_build(self) -> None:
        self.assertEqual(len(build.problems({build.LEVEL_KEY: 2}, "test")), 1)

    def test_patch_and_cli_apply_preserve_crlf_line_endings(self) -> None:
        project_crlf = PROJECT.replace("\n", "\r\n")
        presets_crlf = PRESETS.replace("\n", "\r\n")
        patched_project = build.patch_project(project_crlf)
        self.assertIn("\r\n[rendering]\r\n\r\nvrs/mode=2\r\n", patched_project)
        self.assertEqual(
            patched_project.replace("\r\n\r\nvrs/mode=2", "", 1).replace(
                "openxr/foveation_level=2", "openxr/foveation_level=0"
            ),
            project_crlf,
        )
        patched_presets = build.patch_presets(presets_crlf)
        self.assertEqual(
            patched_presets.replace(build.PACKAGE, frame_budget.PACKAGE).replace(
                build.LABEL, "Paddle Quest"
            ),
            presets_crlf,
        )

        with tempfile.TemporaryDirectory() as tmp:
            project_path = Path(tmp) / "project.godot"
            presets_path = Path(tmp) / "export_presets.cfg"
            project_path.write_bytes(project_crlf.encode("utf-8"))
            presets_path.write_bytes(presets_crlf.encode("utf-8"))
            with (
                mock.patch.object(build, "PROJECT", project_path),
                mock.patch.object(build, "PRESETS", presets_path),
                mock.patch.object(sys, "argv", ["foveation_test_build.py", "apply"]),
            ):
                build.main()
            self.assertEqual(project_path.read_bytes().decode("utf-8"), patched_project)
            self.assertEqual(presets_path.read_bytes().decode("utf-8"), patched_presets)


if __name__ == "__main__":
    unittest.main()
