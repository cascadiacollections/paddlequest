"""Regression tests for tools/godot_49_trial.sh."""

import hashlib
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "godot_49_trial.sh"


def _extract_function(name: str) -> str:
    lines = SCRIPT.read_text(encoding="utf-8").splitlines(keepends=True)
    start = next(
        idx for idx, line in enumerate(lines) if line.startswith(f"{name}() {{")
    )
    end = next(idx for idx in range(start + 1, len(lines)) if lines[idx] == "}\n")
    return "".join(lines[start : end + 1])


def _extract_run_project() -> str:
    return _extract_function("run_project")


def _run_fetch_release(sums_text: str) -> subprocess.CompletedProcess[str]:
    function_src = _extract_function("fetch_release")
    tag = "4.9-dev1"
    with tempfile.TemporaryDirectory() as tmp:
        downloads = Path(tmp) / "downloads"
        downloads.mkdir()
        editor_name = f"Godot_v{tag}_linux.x86_64.zip"
        templates_name = f"Godot_v{tag}_export_templates.tpz"
        decoy_name = "Godot_v4x9-dev1_linux_x86_64.zip"
        (downloads / editor_name).write_bytes(b"editor-bytes")
        (downloads / decoy_name).write_bytes(b"editor-bytes")
        (downloads / templates_name).write_bytes(b"templates-bytes")
        editor_sha = hashlib.sha512(b"editor-bytes").hexdigest()
        templates_sha = hashlib.sha512(b"templates-bytes").hexdigest()
        rendered = sums_text.format(
            editor_sha=editor_sha,
            editor_name=editor_name,
            templates_sha=templates_sha,
            templates_name=templates_name,
        )
        (downloads / f"SHA512-SUMS-{tag}.txt").write_bytes(rendered.encode("utf-8"))
        harness = f"""\
set -euo pipefail
DOWNLOADS="{downloads}"
say() {{ :; }}
{function_src}
fetch_release godotengine/godot-builds "{tag}"
"""
        return subprocess.run(
            ["bash", "-c", harness],
            check=False,
            capture_output=True,
            text=True,
        )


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

    def test_fetch_release_accepts_crlf_and_binary_mode_checksums(self) -> None:
        sums = "{editor_sha} *{editor_name}\r\n{templates_sha}  {templates_name}\r\n"
        result = _run_fetch_release(sums)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_fetch_release_matches_exact_filename_without_regex_wildcards(self) -> None:
        # Replace dots with 'x' so an unescaped regex would match the decoy line.
        sums = (
            "{editor_sha}  Godot_v4x9-dev1_linux_x86_64.zip\n"
            "{templates_sha}  {templates_name}\n"
        )
        result = _run_fetch_release(sums)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_fetch_release_rejects_mismatched_digest(self) -> None:
        sums = f"{'0' * 128}  {{editor_name}}\n{{templates_sha}}  {{templates_name}}\n"
        result = _run_fetch_release(sums)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_fetch_release_rejects_trailing_tokens_on_checksum_line(self) -> None:
        sums = "{editor_sha}  {editor_name} extra\n{templates_sha}  {templates_name}\n"
        result = _run_fetch_release(sums)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_ignores_inherited_unzip_env_defaults(self) -> None:
        tag = "4.9-dev1"
        editor_name = f"Godot_v{tag}_linux.x86_64"
        editor_zip_name = f"{editor_name}.zip"
        templates_zip_name = f"Godot_v{tag}_export_templates.tpz"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            src = root / "src"
            fake_bin = root / "bin"
            (repo / "tools").mkdir(parents=True)
            (repo / ".github" / "workflows").mkdir(parents=True)
            (repo / ".devcontainer").mkdir(parents=True)
            src.mkdir()
            fake_bin.mkdir()

            (repo / "tools" / "godot_49_trial.sh").write_text(
                SCRIPT.read_text(encoding="utf-8"), encoding="utf-8"
            )
            (repo / ".github" / "workflows" / "build.yml").write_text(
                "env:\n  GODOT_VERSION: 4.8\n", encoding="utf-8"
            )
            (repo / ".devcontainer" / "Dockerfile").write_text(
                "ARG GODOT_VERSION=4.8\n", encoding="utf-8"
            )

            editor_zip = src / editor_zip_name
            with zipfile.ZipFile(editor_zip, "w") as zf:
                zf.writestr(editor_name, "#!/bin/sh\necho fake\n")
            templates_zip = src / templates_zip_name
            with zipfile.ZipFile(templates_zip, "w") as zf:
                zf.writestr("templates/version.txt", "4.9.dev1\n")

            sums = (
                f"{hashlib.sha512(editor_zip.read_bytes()).hexdigest()}  {editor_zip_name}\n"
                f"{hashlib.sha512(templates_zip.read_bytes()).hexdigest()}  {templates_zip_name}\n"
            )
            (src / "SHA512-SUMS.txt").write_text(sums, encoding="utf-8")

            fake_curl = fake_bin / "curl"
            fake_curl.write_text(
                f"""#!/usr/bin/env bash
set -euo pipefail
out=""
url=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    *) url="$1"; shift ;;
  esac
done
case "$url" in
  */SHA512-SUMS.txt) cp "{src}/SHA512-SUMS.txt" "$out" ;;
  */{editor_zip_name}) cp "{editor_zip}" "$out" ;;
  */{templates_zip_name}) cp "{templates_zip}" "$out" ;;
  *) exit 22 ;;
esac
""",
                encoding="utf-8",
            )
            fake_curl.chmod(0o755)

            for var, val in (("UNZIP", "-Z"), ("UNZIPOPT", "-l")):
                with self.subTest(env_var=var):
                    cache = root / f"cache-{var}"
                    env = os.environ.copy()
                    env[var] = val
                    env["JAVA_HOME"] = str(root / "java")
                    env["GODOT_TRIAL_CACHE"] = str(cache)
                    env["GODOT_TRIAL_SKIP_STABLE"] = "1"
                    env["GODOT_TRIAL_SKIP_ANDROID"] = "1"
                    env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"

                    subprocess.run(
                        ["bash", "tools/godot_49_trial.sh"],
                        cwd=repo,
                        env=env,
                        check=False,
                        capture_output=True,
                        text=True,
                    )
                    self.assertTrue(
                        (cache / "editors" / tag / "godot").is_file(),
                        f"editor was not extracted with {var}={val}",
                    )
                    self.assertTrue(
                        (
                            cache / "export_templates" / "4.9.dev1" / "version.txt"
                        ).is_file(),
                        f"templates were not extracted with {var}={val}",
                    )

    def test_anchors_relative_cache_paths(self) -> None:
        lines = SCRIPT.read_text(encoding="utf-8").splitlines(keepends=True)
        cache_start = next(
            idx for idx, line in enumerate(lines) if line.startswith("CACHE=")
        )
        cache_end = next(
            idx
            for idx in range(cache_start + 1, len(lines))
            if lines[idx].startswith("SEED=")
        )
        cache_setup = "".join(lines[cache_start : cache_end + 1])
        link_fn = _extract_function("link_templates")

        for env_var, rel_value, suffix in (
            ("GODOT_TRIAL_CACHE", "rel-cache", ()),
            ("XDG_CACHE_HOME", "rel-xdg", ("paddlequest", "godot-trial")),
        ):
            with (
                self.subTest(env_var=env_var),
                tempfile.TemporaryDirectory() as tmp,
            ):
                root = Path(tmp)
                repo = root / "repo"
                fake_bin = root / "bin"
                (repo / "tools").mkdir(parents=True)
                (repo / ".github" / "workflows").mkdir(parents=True)
                (repo / ".devcontainer").mkdir(parents=True)
                fake_bin.mkdir()
                (repo / "tools" / "godot_49_trial.sh").write_text(
                    SCRIPT.read_text(encoding="utf-8"), encoding="utf-8"
                )
                (repo / ".github" / "workflows" / "build.yml").write_text(
                    "env:\n  GODOT_VERSION: 4.8\n", encoding="utf-8"
                )
                (repo / ".devcontainer" / "Dockerfile").write_text(
                    "ARG GODOT_VERSION=4.8\n", encoding="utf-8"
                )
                fake_curl = fake_bin / "curl"
                fake_curl.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
                fake_curl.chmod(0o755)

                expected_cache = repo.resolve().joinpath(rel_value, *suffix)
                env = os.environ.copy()
                env.pop("GODOT_TRIAL_CACHE", None)
                env.pop("XDG_CACHE_HOME", None)
                env[env_var] = rel_value
                env["JAVA_HOME"] = str(root / "java")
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
                self.assertIn(f"== cache: {expected_cache}", combined)

                # Verify link_templates does not produce a dangling relative symlink.
                tpl_dir = expected_cache / "export_templates" / "4.9.dev1"
                tpl_dir.mkdir(parents=True, exist_ok=True)
                marker = tpl_dir / "version.txt"
                marker.write_text("4.9.dev1\n", encoding="utf-8")
                home = expected_cache / "home" / "trial"
                harness = f"""\
set -euo pipefail
{cache_setup}
{link_fn}
link_templates "$PWD/{rel_value}/{"/".join((*suffix, "home", "trial"))}"
"""
                linked = subprocess.run(
                    ["bash", "-c", harness],
                    cwd=repo,
                    env=env,
                    check=False,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(linked.returncode, 0, linked.stdout + linked.stderr)
                link_path = home / ".local" / "share" / "godot" / "export_templates"
                self.assertTrue(
                    (link_path / "4.9.dev1" / "version.txt").is_file(),
                    f"export_templates symlink {link_path} -> {os.readlink(link_path)} is broken",
                )

    def test_prepare_seed_excludes_cache_inside_repo(self) -> None:
        fn = _extract_function("prepare_seed")
        for rel_cache in ("rel-cache", ".cache/paddlequest/godot-trial"):
            with self.subTest(rel_cache=rel_cache):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp) / "repo"
                    root.mkdir()
                    (root / "justfile").write_text(
                        'openxr_vendors := "1.0"\ngut_version := "1.0"\n',
                        encoding="utf-8",
                    )
                    (root / "project.godot").write_text("", encoding="utf-8")
                    # Sibling file under the same parent directory must still be copied.
                    (root / ".cache").mkdir()
                    (root / ".cache" / "keep.txt").write_text("keep", encoding="utf-8")

                    cache = root / rel_cache
                    seed = cache / "seed"
                    (cache / "addons" / "godotopenxrvendors").mkdir(parents=True)
                    (cache / "addons" / "gut").mkdir(parents=True)
                    (cache / "downloads").mkdir(parents=True)
                    (cache / "downloads" / "payload.bin").write_bytes(b"payload")

                    harness = f"""\
set -euo pipefail
ROOT="{root}"
CACHE="{cache}"
SEED="{seed}"
REPORT="{cache}/report.txt"
ANDROID_HOME=""
just_value() {{ sed -n "s/^$1 := \\"\\(.*\\)\\"/\\1/p" "$ROOT/justfile" | head -1; }}
say() {{ :; }}
{fn}
prepare_seed
"""
                    result = subprocess.run(
                        ["bash", "-c", harness],
                        check=False,
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                    self.assertTrue((seed / "project.godot").is_file())
                    self.assertTrue((seed / ".cache" / "keep.txt").is_file())
                    self.assertFalse(
                        (seed / rel_cache).exists(),
                        f"prepare_seed copied cache {rel_cache} into {seed}",
                    )

    def test_rejects_cache_equal_to_repo_root(self) -> None:
        fn = _extract_function("prepare_seed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            (root / "tools").mkdir(parents=True)
            (root / ".github" / "workflows").mkdir(parents=True)
            (root / ".devcontainer").mkdir(parents=True)
            (root / "justfile").write_text(
                'openxr_vendors := "1.0"\ngut_version := "1.0"\n',
                encoding="utf-8",
            )
            (root / "project.godot").write_text("", encoding="utf-8")
            (root / "tools" / "godot_49_trial.sh").write_text(
                SCRIPT.read_text(encoding="utf-8"), encoding="utf-8"
            )
            (root / ".github" / "workflows" / "build.yml").write_text(
                "env:\n  GODOT_VERSION: 4.8\n", encoding="utf-8"
            )
            (root / ".devcontainer" / "Dockerfile").write_text(
                "ARG GODOT_VERSION=4.8\n", encoding="utf-8"
            )

            # 1. Top-level script rejects GODOT_TRIAL_CACHE=. before touching repo root.
            fake_bin = Path(tmp) / "bin"
            fake_bin.mkdir()
            fake_curl = fake_bin / "curl"
            fake_curl.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
            fake_curl.chmod(0o755)
            env = os.environ.copy()
            env["GODOT_TRIAL_CACHE"] = "."
            env["JAVA_HOME"] = str(Path(tmp) / "java")
            env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
            cli = subprocess.run(
                ["bash", "tools/godot_49_trial.sh"],
                cwd=root,
                env=env,
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(cli.returncode, 0, cli.stdout + cli.stderr)
            self.assertIn("must not be the repository root", cli.stderr)
            self.assertFalse((root / "report.txt").exists())
            self.assertFalse((root / "seed").exists())

            # 2. prepare_seed() itself also refuses CACHE == ROOT without copying seed into seed.
            seed = root / "seed"
            (root / "addons" / "godotopenxrvendors").mkdir(parents=True)
            (root / "addons" / "gut").mkdir(parents=True)
            harness = f"""\
set -euo pipefail
ROOT="{root}"
CACHE="{root}"
SEED="{seed}"
REPORT="{root}/report.txt"
ANDROID_HOME=""
just_value() {{ sed -n "s/^$1 := \\"\\(.*\\)\\"/\\1/p" "$ROOT/justfile" | head -1; }}
say() {{ :; }}
{fn}
prepare_seed
"""
            res = subprocess.run(
                ["bash", "-c", harness],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("must not be the repository root", res.stderr)
            self.assertFalse(seed.exists())


if __name__ == "__main__":
    unittest.main()
