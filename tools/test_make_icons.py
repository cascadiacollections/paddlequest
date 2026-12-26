"""The launcher icons match icon.svg, and no launcher mask clips the art."""

import math
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import make_icons
import release_channel

PRESETS = make_icons.ROOT / "export_presets.cfg"


class MakeIconsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.icons = make_icons.render_all()

    def test_every_preset_key_points_at_a_current_icon(self) -> None:
        text = PRESETS.read_text()
        for key in release_channel.ICON_KEYS:
            with self.subTest(key=key):
                value = re.search(rf'^{re.escape(key)}="res://(.+)"$', text, re.M)
                self.assertIsNotNone(value)
                path = make_icons.ROOT / value.group(1)
                size, rgba = self.icons[key.partition("/")[2]]
                self.assertTrue(key.endswith(f"_{size}x{size}"))
                self.assertTrue(
                    make_icons.matches(path, size, rgba),
                    f"{path.name} is out of date; run `just icons`",
                )

    def test_adaptive_art_stays_inside_the_safe_zone(self) -> None:
        for name in ("adaptive_foreground_432x432", "adaptive_monochrome_432x432"):
            size, rgba = self.icons[name]
            reach = max(
                math.hypot(i % size + 0.5 - size / 2, i // size + 0.5 - size / 2)
                for i, alpha in enumerate(rgba[3::4])
                if alpha
            )
            with self.subTest(name=name):
                self.assertLessEqual(reach, make_icons.SAFE_RADIUS)

    def test_adaptive_background_has_no_transparency(self) -> None:
        _, rgba = self.icons["adaptive_background_432x432"]
        self.assertEqual(set(rgba[3::4]), {255})

    def test_an_unsupported_shape_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "icon.svg"
            path.write_text('<svg><path d="M0 0" fill="#ffffff"/></svg>')
            with self.assertRaises(ValueError):
                make_icons.read_shapes(path)


if __name__ == "__main__":
    unittest.main()
