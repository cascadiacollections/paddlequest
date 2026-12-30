"""Regression tests for tools/godot_49_trial.sh."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "godot_49_trial.sh"


def _extract_run_project() -> str:
    lines = SCRIPT.read_text(encoding="utf-8").splitlines(keepends=True)
    start = next(
        idx for idx, line in enumerate(lines) if line.startswith("run_project() {")
    )
    end = next(idx for idx in range(start + 1, len(lines)) if lines[idx] == "}\n")
    return "".join(lines[start : end + 1])


def _run_import_check(file_count: int | None) -> subprocess.CompletedProcess[str]:
    function_src = _extract_run_project()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        seed = root / "seed"
        (seed / "test").mkdir(parents=True)
        (seed / "project.godot").write_text("", encoding="utf-8")
        (seed / "export_presets.cfg").write_text("", encoding="utf-8")
        if file_count is None:
            populate = ":"
        else:
            populate = f"""\
    local imported="$CACHE/work/trial/.godot/imported"
    mkdir -p "$imported"
    python3 - "$imported" {file_count} <<'PY'
import sys
from pathlib import Path

imported = Path(sys.argv[1])
count = int(sys.argv[2])
for index in range(count):
    (imported / f"imported_resource_padding_filename_{{index:04d}}.ctex").touch()
PY"""
        harness = f"""\
set -euo pipefail
CACHE="{root / "cache"}"
SEED="{seed}"
REPORT="{root / "report.txt"}"
ANDROID_HOME=""
GODOT_TRIAL_SKIP_ANDROID=1
: >"$REPORT"
fail=0
last_ec=0
note_fail() {{
  fail=1
  printf 'FAIL: %s\\n' "$*" >>"$REPORT"
}}
say() {{
  printf '== %s\\n' "$*" >>"$REPORT"
}}
link_templates() {{ :; }}
engine_env() {{ shift; "$@"; }}
scan_script_errors() {{ return 0; }}
run_logged() {{
  local log="$1"
  shift
  : >"$log"
  if [[ "$log" == */import.log ]]; then
{populate}
  fi
  last_ec=0
}}
{function_src}
run_project trial /bin/true 4.9-dev1
cat "$REPORT"
exit "$fail"
"""
        return subprocess.run(
            ["bash", "-c", harness],
            check=False,
            capture_output=True,
            text=True,
        )


class Godot49TrialTest(unittest.TestCase):
    def test_large_imported_directory_does_not_fail_from_sigpipe(self) -> None:
        # More than 64 KiB of paths so grep -q closing the pipe triggers SIGPIPE.
        result = _run_import_check(2000)
        self.assertNotIn("import produced no resources", result.stdout)
        self.assertIn("trial imported 2000 resources", result.stdout)

    def test_empty_imported_directory_still_fails(self) -> None:
        result = _run_import_check(0)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("trial import produced no resources", result.stdout)

    def test_missing_imported_directory_reports_failure(self) -> None:
        result = _run_import_check(None)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("trial import produced no resources", result.stdout)

    def test_ignores_inherited_cdpath(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            trap = root / "trap"
            fake_bin = root / "bin"
            (repo / "tools").mkdir(parents=True)
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".devcontainer").mkdir(parents=True)
            (trap / "tools").mkdir(parents=True)
            fake_bin.mkdir(parents=True)
            script = repo / "tools" / "godot_49_trial.sh"
            script.write_text(SCRIPT.read_text(encoding="utf-8"), encoding="utf-8")
            (repo / ".github" / "workflows" / "build.yml").write_text(
                "env:\n  GODOT_VERSION: 4.8\n", encoding="utf-8"
            )
            (repo / ".devcontainer" / "Dockerfile").write_text(
                "ARG GODOT_VERSION=4.8\n", encoding="utf-8"
            )
            fake_curl = fake_bin / "curl"
            fake_curl.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
            fake_curl.chmod(0o755)

            env = os.environ.copy()
            env["CDPATH"] = str(trap)
            env["JAVA_HOME"] = str(root / "java")
            env["GODOT_TRIAL_CACHE"] = str(root / "cache")
            env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"

            result = subprocess.run(
                ["bash", "tools/godot_49_trial.sh"],
                cwd=repo,
                env=env,
                check=False,
                capture_output=True,
                text=True,
            )
            combined = result.stdout + result.stderr
            self.assertNotIn(str(trap), combined)
            self.assertIn("== stable pin: 4.8", combined)


if __name__ == "__main__":
    unittest.main()
