"""Check the APK icon verifier against a local ZIP fixture."""

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import check_apk_icons
import make_icons


class CheckApkIconsTest(unittest.TestCase):
    def test_missing_reference_icon_fails_verification(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            apk = root / "test.apk"
            references = root / "launcher_icons"
            references.mkdir()
            icons = sorted(make_icons.OUTPUT.glob("*.png"))
            with zipfile.ZipFile(apk, "w") as archive:
                for icon in icons:
                    archive.write(icon, f"res/{icon.name}")
                    (references / icon.name).write_bytes(icon.read_bytes())

            with (
                patch.object(sys, "argv", ["check_apk_icons.py", str(apk)]),
                patch.object(make_icons, "OUTPUT", references),
            ):
                self.assertEqual(check_apk_icons.main(), 0)
                (references / "adaptive_monochrome_432x432.png").unlink()
                self.assertEqual(check_apk_icons.main(), 1)


if __name__ == "__main__":
    unittest.main()
