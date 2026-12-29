"""The version stamp rewrites two fields and leaves the rest of the preset alone."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import stamp_version

ROOT = Path(__file__).resolve().parent.parent
PRESETS = """\
[preset.0]

name="Quest"

[preset.0.options]

version/code=1
version/name="1.0"
package/name="Paddle Quest"

[preset.1]

name="Steam Frame"

[preset.1.options]

version/code=41
version/name="untouched"
"""


def _name_line(text: str) -> str:
    return text.split("\n")[7]


class StampTest(unittest.TestCase):
    def test_only_the_android_preset_is_stamped(self) -> None:
        stamped = stamp_version.stamp(PRESETS, 37, "v0.4.0-2-gabc1234")
        self.assertIn('version/code=37\nversion/name="v0.4.0-2-gabc1234"\n', stamped)
        self.assertIn('version/code=41\nversion/name="untouched"\n', stamped)
        self.assertEqual(
            stamped.replace("=37", "=1").replace("v0.4.0-2-gabc1234", "1.0"), PRESETS
        )

    def test_preserves_whitespace_around_version_assignments(self) -> None:
        text = PRESETS.replace("version/code=1\n", "  version/code = 1\n").replace(
            'version/name="1.0"', '\tversion/name\t=\t"1.0"'
        )
        expected = text.replace(" = 1\n", " = 37\n").replace('"1.0"', '"v2"')
        self.assertEqual(stamp_version.stamp(text, 37, "v2"), expected)

    def test_preserves_inline_comments_on_version_assignments(self) -> None:
        text = '[preset.0.options]\nversion/code=1 ; build\nversion/name="a;b" ; tag\n'
        expected = text.replace("=1", "=37").replace("a;b", "v2")
        self.assertEqual(stamp_version.stamp(text, 37, "v2"), expected)

        unquoted = "[preset.0.options]\nversion/code=1\nversion/name=1.0   ; tag\n"
        self.assertEqual(
            stamp_version.stamp(unquoted, 37, "v2"),
            '[preset.0.options]\nversion/code=37\nversion/name="v2"   ; tag\n',
        )

    def test_preserves_crlf_line_endings(self) -> None:
        crlf = PRESETS.replace("\n", "\r\n")
        expected = crlf.replace("version/code=1\r\n", "version/code=37\r\n").replace(
            'version/name="1.0"\r\n', 'version/name="v2"\r\n'
        )
        self.assertEqual(stamp_version.stamp(crlf, 37, "v2"), expected)

        unquoted_crlf = "[preset.0.options]\r\nversion/code=1\r\nversion/name=1.0\r\n"
        self.assertEqual(
            stamp_version.stamp(unquoted_crlf, 37, "v2"),
            '[preset.0.options]\r\nversion/code=37\r\nversion/name="v2"\r\n',
        )

    def test_section_name_in_comment_does_not_select_another_preset(self) -> None:
        android, steam = PRESETS.split("[preset.1]\n")
        steam = steam.replace(
            "version/code=41",
            "; Unlike [preset.0.options], this is not Android.\nversion/code=41",
        )
        text = "[preset.1]\n" + steam + "\n" + android
        expected = text.replace(
            'version/code=1\nversion/name="1.0"', 'version/code=37\nversion/name="v2"'
        )
        self.assertEqual(stamp_version.stamp(text, 37, "v2"), expected)

    def test_the_repo_presets_take_a_stamp(self) -> None:
        text = (ROOT / "export_presets.cfg").read_text()
        stamped = stamp_version.stamp(text, 2, "v2")
        self.assertIn('version/code=2\nversion/name="v2"\n', stamped)
        self.assertEqual(len(stamped.split("\n")), len(text.split("\n")))

    def test_a_backslash_in_the_name_is_a_backslash(self) -> None:
        # Found by tools/fuzz_tools.py, stamp seed 4242 cases 2, 3 and 6. The
        # name went into re.subn() as a replacement template, where "\1" is
        # a group that does not exist (re.error), "\n" is a line break (the
        # file gained a line) and "\g<0>" is the line being replaced.
        for name in ("release\\1", "a\\nb", "\\g<0>", "trailing\\"):
            stamped = stamp_version.stamp(PRESETS, 5, name)
            self.assertEqual(len(stamped.split("\n")), len(PRESETS.split("\n")), name)
            self.assertEqual(
                _name_line(stamped),
                'version/name="' + name.replace("\\", "\\\\") + '"',
            )
            self.assertEqual(stamp_version.stamp(stamped, 5, name), stamped, name)

    def test_a_quote_or_a_line_break_in_the_name_stays_inside_the_string(self) -> None:
        # The same cases, one step on: written out raw, a double quote ends
        # the config string early and a line break ends the line.
        stamped = stamp_version.stamp(PRESETS, 5, 'say "hi"\nthere')
        self.assertEqual(_name_line(stamped), 'version/name="say \\"hi\\"\\nthere"')
        self.assertEqual(len(stamped.split("\n")), len(PRESETS.split("\n")))
        self.assertIn('package/name="Paddle Quest"', stamped)

    def test_cli_preserves_crlf_line_endings(self) -> None:
        original = PRESETS.replace("\n", "\r\n").encode("utf-8")
        expected = original.replace(b"version/code=1\r\n", b"version/code=37\r\n")
        expected = expected.replace(b'version/name="1.0"', b'version/name="v2"')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            presets = root / "export_presets.cfg"
            presets.write_bytes(original)
            script = root / "tools" / "stamp_version.py"
            script.parent.mkdir()
            shutil.copyfile(ROOT / "tools" / script.name, script)
            subprocess.run(
                [sys.executable, str(script), "--code", "37", "--name", "v2"],
                check=True,
                capture_output=True,
            )
            self.assertEqual(presets.read_bytes(), expected)

    def test_cli_uses_project_git_version_from_another_directory(self) -> None:
        env = os.environ.copy()
        env.pop("GITHUB_RUN_NUMBER", None)
        command = [sys.executable, str(ROOT / "tools" / "stamp_version.py"), "--check"]
        expected = subprocess.check_output(command, cwd=ROOT, env=env, text=True)
        with tempfile.TemporaryDirectory() as other_dir:
            actual = subprocess.check_output(command, cwd=other_dir, env=env, text=True)
        self.assertEqual(actual, expected)

    def test_default_code_ignores_non_ascii_digits(self) -> None:
        orig_env = os.environ.copy()
        orig_git = stamp_version._git
        try:
            for bad in ("²", "③", "١٢"):
                with self.subTest(github_run_number=bad):
                    os.environ["GITHUB_RUN_NUMBER"] = bad
                    stamp_version._git = lambda *args: "7"
                    self.assertEqual(stamp_version.default_code(), 7)
                with self.subTest(git_count=bad):
                    os.environ.pop("GITHUB_RUN_NUMBER", None)
                    stamp_version._git = lambda *args, value=bad: value
                    self.assertEqual(stamp_version.default_code(), 1)
        finally:
            os.environ.clear()
            os.environ.update(orig_env)
            stamp_version._git = orig_git

    def test_lint_and_ci_run_this_file(self) -> None:
        for path in (ROOT / "justfile", ROOT / ".github" / "workflows" / "build.yml"):
            self.assertIn("python3 tools/test_stamp_version.py", path.read_text())


if __name__ == "__main__":
    unittest.main()
