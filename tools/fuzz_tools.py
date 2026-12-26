"""Fuzz the tools that read files nobody here wrote.

    python3 tools/fuzz_tools.py
    FUZZ_SCALE=20 python3 tools/fuzz_tools.py
    FUZZ_SEEDS=4242 FUZZ_ONLY=713 python3 tools/fuzz_tools.py StampFuzz

frame_budget.py parses what a headset printed, stamp_version.py edits a
file Godot wrote and release_channel.py sits between a secret store and a
log. Their tests pin the inputs somebody thought of. These throw seeded
random and deliberately broken input at the same functions and check what
has to hold whatever went in: nothing raises, a number that comes out is
one that went in, a secret that goes in does not come out.

It is the same scheme as test/fuzz_helpers.gd and takes the same three
environment variables. A case draws from a generator seeded by the target,
the seed and the case number and nothing else, so a failure names the pair
that replays it alone. Stdlib only, like everything else in this directory.

    FUZZ_SEEDS  comma-separated integers, in place of DEFAULT_SEEDS
    FUZZ_SCALE  multiplies every target's case count
    FUZZ_ONLY   run just this case number of each seed
"""

import json
import math
import os
import random
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import frame_budget
import release_channel
import stamp_version

# Fixed, so CI runs the same cases on every commit.
DEFAULT_SEEDS = (4242, 90210, 31337)
# One failure is a bug report; a case loop stops once it has this many.
MAX_FAILURES = 5

# What a line of a dump, a CSV cell or a config value might hold when the
# file was truncated, pulled twice, or was never that kind of file at all.
TOKENS = (
    "0",
    "1",
    "7",
    "90",
    "11111111",
    "8333333",
    "16666666",
    "1000000000",
    str(frame_budget.INT64_MAX),
    str(frame_budget.INT64_MAX + 1),
    "99999999999999999999999999",
    "-1",
    "+7",
    "1.5",
    "1e9",
    "1e308",
    "-1e308",
    "1e-320",
    "nan",
    "NaN",
    "inf",
    "-inf",
    "Infinity",
    "NA",
    "n/a",
    "null",
    "-",
    "0x10",
    "1_000",
    "²",
    "③",
    "١٢٣",
    "１２",
    "abc",
    "timestamp",
    "average_frame_rate",
    "stale_frame_count",
    "foveation_level",
    "Time (ms)",
    "App GPU Time (μs)",
    "#",
    "",
    " ",
    "\t",
    ",",
    ",",
    '"',
    "'",
    "\\",
    "\x00",
    "\x0b",
    "\x1c",
    " ",
    "﻿",
    "=",
    "[",
    "]",
    frame_budget.PACKAGE,
    "SurfaceView",
    "device",
    "List of devices attached",
    "openxr/foveation_level=",
    'renderer/rendering_method="',
)
SEPARATORS = (" ", " ", "\t", "\t", ",", "", "\n", "\n", "\n", "\r\n")


def _seeds() -> tuple:
    raw = os.environ.get("FUZZ_SEEDS", "").strip()
    if not raw:
        return DEFAULT_SEEDS
    return tuple(int(token) for token in raw.split(",") if token.strip())


def _cases(default_count: int) -> range:
    only = os.environ.get("FUZZ_ONLY", "").strip()
    if only:
        return range(int(only), int(only) + 1)
    scale = float(os.environ.get("FUZZ_SCALE", "").strip() or 1)
    return range(max(1, math.ceil(default_count * scale)))


def _soup(rng: random.Random, most: int = 40) -> str:
    """Tokens in any order. Mostly not a file of any kind."""
    parts = []
    for _ in range(rng.randint(0, most)):
        parts.append(rng.choice(TOKENS))
        parts.append(rng.choice(SEPARATORS))
    return "".join(parts)


def _damaged(rng: random.Random, text: str) -> str:
    """A real file after a bad pull: cut short, doubled, or with a hole in it."""
    for _ in range(rng.randint(1, 3)):
        at = rng.randint(0, len(text))
        kind = rng.randrange(4)
        if kind == 0:
            text = text[:at]
        elif kind == 1:
            text = text[:at] + rng.choice(TOKENS) + text[at:]
        elif kind == 2:
            text = text[:at] + text[at + rng.randint(1, 8) :]
        else:
            text = text + text[at:]
    return text


class FuzzCase(unittest.TestCase):
    def fuzz(self, target: str, default_count: int, case) -> None:
        """Run case(rng) over every seed and case number, then report.

        Anything a case raises is a failure of that case, whether it is a
        failed assertion or the tool falling over, and is listed with the
        seed and case number that reproduce it.
        """
        failures = []
        ran = 0
        for seed in _seeds():
            for number in _cases(default_count):
                if len(failures) >= MAX_FAILURES:
                    break
                ran += 1
                rng = random.Random(f"{target}/{seed}/{number}")
                try:
                    case(rng)
                except (Exception, SystemExit) as error:
                    failures.append(
                        f"[{target}] {type(error).__name__}: {error}\n"
                        f"      replay: FUZZ_SEEDS={seed} FUZZ_ONLY={number} "
                        f"python3 tools/fuzz_tools.py {self.id().split('.', 1)[1]}"
                    )
        print(f"{target}: {ran} cases, seeds {list(_seeds())}")
        self.assertGreater(ran, 0, f"{target} ran no cases at all")
        if failures:
            self.fail(f"{target} broke:\n    " + "\n    ".join(failures))

    def check_summary(self, summary: str) -> None:
        """Every line is a comment or key=value, and no key is given twice."""
        keys = []
        for line in summary.rstrip("\n").split("\n"):
            if line.startswith("#"):
                continue
            key, equals, value = line.partition("=")
            # ovr.headers is the one value that is quoted from the file, and
            # a file can have a header row of nothing but commas.
            filled = value or key == "ovr.headers"
            self.assertTrue(equals and key and filled, f"not key=value: {line!r}")
            if key != "warning":
                keys.append(key)
        self.assertEqual(len(keys), len(set(keys)), "a key is listed twice")


class SurfaceFlingerFuzz(FuzzCase):
    def _poll(self, rng: random.Random, period: int, presents: list) -> str:
        """One `--latency` dump of these frames, with what a real one has
        around them: frames not presented yet, blank lines, and noise."""
        lines = [str(period)]
        for present in presents:
            desired = present - rng.randint(0, period)
            lines.append(f"{desired}\t{present}\t{present - rng.randint(0, period)}")
            if rng.random() < 0.05:
                pending = rng.choice((0, frame_budget.INT64_MAX))
                lines.append(f"{desired}\t{pending}\t{pending}")
            if rng.random() < 0.05:
                lines.append(
                    rng.choice(("", "   ", "# note", "a b c", "1 2", "1 2 3 4"))
                )
        return "\n".join(lines) + rng.choice(("\n", "\r\n", ""))

    def test_a_capture_adds_up_to_the_frames_it_was_built_from(self) -> None:
        def case(rng: random.Random) -> None:
            period = rng.choice((6_944_444, 8_333_333, 11_111_111, 13_888_888))
            presents = [rng.randint(1, 10**12)]
            missed = 0
            for _ in range(rng.randint(0, 300)):
                # A frame lands within 0.4 of a period of a refresh, some
                # whole number of refreshes after the last one.
                skipped = rng.choice((0, 0, 0, 0, 0, 0, 1, 1, 2, 4))
                missed += skipped
                jitter = rng.randint(-period * 2 // 5, period * 2 // 5)
                presents.append(presents[-1] + (skipped + 1) * period + jitter)

            # Polled the way capture() polls: windows of at most 127 frames
            # that overlap, so every frame is in at least one of them.
            polls = []
            start = 0
            while True:
                size = rng.randint(1, 127)
                polls.append(self._poll(rng, period, presents[start : start + size]))
                if start + size >= len(presents):
                    break
                start += rng.randint(1, size)
            if rng.random() < 0.3:
                rng.shuffle(polls)

            report = frame_budget.parse_surfaceflinger("\n".join(polls))
            self.assertEqual(report.frames, len(presents))
            self.assertEqual(report.samples, len(polls))
            self.assertIsNone(report.note)
            self.assertAlmostEqual(report.refresh_hz, 1e9 / period, places=6)
            if len(presents) < 2:
                self.assertIsNone(report.dropped_frames)
                self.assertIsNone(report.worst_frame_time_ms)
                return
            gaps = [b - a for a, b in zip(presents, presents[1:])]
            self.assertEqual(report.dropped_frames, missed)
            self.assertAlmostEqual(report.worst_frame_time_ms, max(gaps) / 1e6)
            self.assertAlmostEqual(
                report.average_frame_time_ms, sum(gaps) / len(gaps) / 1e6
            )

        self.fuzz("latency_model", 400, case)

    def test_no_dump_breaks_the_parser_or_the_summary(self) -> None:
        def case(rng: random.Random) -> None:
            text = _soup(rng)
            if rng.random() < 0.5:
                presents = [rng.randint(1, 10**10) for _ in range(rng.randint(0, 20))]
                text = _damaged(rng, self._poll(rng, 11_111_111, presents) + text)

            report = frame_budget.parse_surfaceflinger(text)
            self.assertEqual(report.samples, len(report.periods_ns))
            self.assertGreaterEqual(report.frames, 0)
            if report.frames < 2:
                self.assertIsNone(report.average_frame_time_ms)
                self.assertIsNone(report.dropped_frames)
            else:
                self.assertGreater(report.average_frame_time_ms, 0)
                # Each is rounded to a float on its own, so with timestamps
                # past 2**53 the mean of one interval can be a hair over it.
                self.assertLessEqual(
                    report.average_frame_time_ms,
                    report.worst_frame_time_ms * (1 + 1e-12),
                )
            if report.dropped_frames is not None:
                self.assertGreaterEqual(report.dropped_frames, 0)
            if report.refresh_hz is not None:
                self.assertTrue(0 < report.refresh_hz < math.inf)
            self.check_summary(frame_budget.format_summary(report, None, "layer"))
            # The same poll read twice is the same frames, not twice as many.
            again = frame_budget.parse_surfaceflinger(text + "\n" + text)
            self.assertEqual(again.frames, report.frames)
            self.assertEqual(again.worst_frame_time_ms, report.worst_frame_time_ms)

        self.fuzz("latency_soup", 3000, case)


class OvrCsvFuzz(FuzzCase):
    # Every spelling of a header the parser is meant to take for a column.
    HEADERS = {
        "timestamp": ("timestamp", "Time (ms)", "timestamp_ms", "TimeStamp"),
        "display_refresh_rate": ("display_refresh_rate", "Display Refresh Rate"),
        "average_frame_rate": ("average_frame_rate", "Average FPS", "fps"),
        "stale_frame_count": ("stale_frame_count", "Stale Frames"),
        "stale_frames_consecutive": (
            "stale_frames_consecutive",
            "Max Consecutive Stale Frames",
        ),
        "early_frame_count": ("early_frame_count", "Early Frame Count"),
        "app_gpu_time_microseconds": (
            "app_gpu_time_microseconds",
            "App GPU Time (μs)",
            "app_gpu_time_us",
        ),
        "cpu_utilization_percentage": ("cpu_utilization_percentage", "CPU Utilization"),
        "gpu_utilization_percentage": ("gpu_utilization_percentage", "GPU Utilization"),
        "foveation_level": ("foveation_level", "Foveation Level"),
    }
    BLANKS = ("", " ", "NA", "n/a", "null", "-", "N/A")

    def test_a_csv_adds_up_to_the_rows_it_was_built_from(self) -> None:
        def case(rng: random.Random) -> None:
            columns = [key for key in self.HEADERS if rng.random() < 0.8]
            extras = [f"extra_{index}" for index in range(rng.randint(0, 3))]
            order = columns + extras
            rng.shuffle(order)
            kept = {key: [] for key in columns}
            newline = rng.choice(("\n", "\r\n"))
            lines = [
                ",".join(
                    rng.choice(self.HEADERS[key]) if key in kept else key
                    for key in order
                )
            ]
            for _ in range(rng.randint(0, 60)):
                cells = []
                for key in order:
                    if rng.random() < 0.1:
                        cells.append(rng.choice(self.BLANKS))
                        continue
                    value = rng.choice(
                        (rng.randint(0, 20000), round(rng.uniform(0, 20000), 3))
                    )
                    cells.append(str(value))
                    if key in kept:
                        kept[key].append(float(value))
                lines.append(",".join(cells))
            text = rng.choice(("", "﻿")) + newline.join(lines) + newline

            report = frame_budget.parse_ovr_csv(text)
            self.assertEqual(report.rows, len(lines) - 1)
            for name, column, reduce, scale in (
                ("average_fps", "average_frame_rate", "mean", 1),
                ("stale_frame_count_sum", "stale_frame_count", "sum", 1),
                ("stale_frame_count_max", "stale_frame_count", "max", 1),
                ("consecutive_stale_max", "stale_frames_consecutive", "max", 1),
                ("early_frame_count_sum", "early_frame_count", "sum", 1),
                ("app_gpu_time_ms_avg", "app_gpu_time_microseconds", "mean", 1000),
                ("app_gpu_time_ms_worst", "app_gpu_time_microseconds", "max", 1000),
                ("cpu_utilization_pct_avg", "cpu_utilization_percentage", "mean", 1),
                ("gpu_utilization_pct_avg", "gpu_utilization_percentage", "mean", 1),
            ):
                values = kept.get(column, [])
                got = getattr(report, name)
                if not values:
                    self.assertIsNone(got, name)
                    continue
                want = {"sum": math.fsum, "max": max}.get(
                    reduce, lambda v: math.fsum(v) / len(v)
                )(values)
                self.assertAlmostEqual(got, want / scale, places=6, msg=name)
            self.assertEqual(
                report.display_refresh_hz,
                tuple(
                    sorted({round(v, 2) for v in kept.get("display_refresh_rate", [])})
                ),
            )
            self.check_summary(frame_budget.format_summary(None, report, "layer"))

        self.fuzz("csv_model", 500, case)

    def test_no_csv_breaks_the_parser_or_the_summary(self) -> None:
        def case(rng: random.Random) -> None:
            header = ",".join(
                rng.choice(spellings)
                for spellings in self.HEADERS.values()
                if rng.random() < 0.7
            )
            text = header + "\n" + _soup(rng, most=80)
            if rng.random() < 0.3:
                text = _damaged(rng, text)

            report = frame_budget.parse_ovr_csv(text)
            self.assertGreaterEqual(report.rows, 0)
            for name in (
                "average_fps",
                "stale_frame_count_sum",
                "stale_frame_count_max",
                "consecutive_stale_max",
                "early_frame_count_sum",
                "app_gpu_time_ms_avg",
                "app_gpu_time_ms_worst",
                "cpu_utilization_pct_avg",
                "gpu_utilization_pct_avg",
                "timestamp_span_s",
            ):
                value = getattr(report, name)
                if value is not None:
                    self.assertFalse(math.isnan(value), f"{name} is not a number")
            summary = frame_budget.format_summary(None, report, "layer")
            for line in summary.split("\n"):
                if not line.startswith("ovr.headers="):
                    self.assertNotRegex(line, r"=-?(nan|inf)$")
            # A quoted header can hold a line break, and ovr.headers repeats
            # the headers as they came.
            if "\n" not in "".join(report.headers):
                self.check_summary(summary)

        self.fuzz("csv_soup", 3000, case)


class CaptureFilesFuzz(FuzzCase):
    def test_no_adb_output_breaks_device_or_layer_selection(self) -> None:
        def case(rng: random.Random) -> None:
            # `adb devices -l` as adb prints it, then anything at all. Only
            # the second column is the state, whatever the rest says.
            listed = []
            for index in range(rng.randint(0, 4)):
                state = rng.choice(("device", "device", "unauthorized", "offline"))
                listed.append(
                    (rng.choice(("1WMHH", "device", "emu-")) + str(index), state)
                )
            listing = "List of devices attached\n" + "".join(
                serial
                + rng.choice((" ", "\t", " " * 8))
                + state
                + rng.choice(("", " usb:1-1 product:hollywood", " device"))
                + "\n"
                for serial, state in listed
            )
            self.assertEqual(
                frame_budget.parse_devices(listing),
                [serial for serial, state in listed if state == "device"],
            )

            text = _soup(rng)
            serials = frame_budget.parse_devices(text)
            for serial in serials:
                self.assertEqual(serial, "".join(serial.split()), "a serial has a gap")
                self.assertIn(serial, text)
            target = rng.choice(("", "", "abc", *serials))
            error = frame_budget.device_error(serials, target)
            # Exactly one way to be ready: a named device that is there, or
            # no name and nothing to choose between.
            ready = target in serials if target else len(serials) == 1
            self.assertEqual(error is None, ready, error)

            layer = frame_budget.select_layer(text)
            package_pattern = re.compile(
                rf"(?<![A-Za-z0-9_.]){re.escape(frame_budget.PACKAGE)}(?![A-Za-z0-9_.])"
            )
            if not package_pattern.search(text):
                self.assertIsNone(layer)
            else:
                self.assertIsNotNone(layer)
                self.assertRegex(layer, package_pattern)
                self.assertIn(layer, text)
                self.assertEqual(layer, layer.strip())
                # What goes to the device shell is one quoted argument.
                remote = frame_budget.latency_command(layer).remote
                self.assertEqual(
                    frame_budget.shlex.split(remote),
                    ["dumpsys", "SurfaceFlinger", "--latency", layer],
                )
            frame_budget.shipping_warnings(text)

        self.fuzz("adb_text", 3000, case)

    def test_no_capture_directory_breaks_summarize(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)

            def case(rng: random.Random) -> None:
                for name in (
                    "surfaceflinger-latency.txt",
                    "ovr-metrics.csv",
                    "surfaceflinger-layer.txt",
                ):
                    path = directory / name
                    path.unlink(missing_ok=True)
                    kind = rng.randrange(5)
                    if kind == 0:
                        continue
                    if kind == 1:
                        path.write_bytes(rng.randbytes(rng.randint(0, 200)))
                    elif kind == 2:
                        path.write_bytes(_soup(rng).encode("utf-16"))
                    else:
                        path.write_text(_soup(rng), encoding="utf-8")
                summary = frame_budget.summarize_dir(directory, _soup(rng, most=10))
                self.assertTrue(summary.endswith("ovr.app_cpu_time_ms=unavailable\n"))

            self.fuzz("capture_dir", 1500, case)


class StampFuzz(FuzzCase):
    NAME_PARTS = (
        "v",
        "1",
        ".",
        "0",
        "-",
        "rc",
        "g1a2b3c",
        " ",
        "\\",
        "\\1",
        "\\g<0>",
        "\\n",
        "$1",
        '"',
        "'",
        "=",
        "[",
        "]",
        "#",
        ";",
        "é",
        "\U0001f3d3",
        "version/name=",
    )

    def _lines(self, rng: random.Random, name: str, code: object) -> list:
        """The lines of an options section, with the two version fields."""
        lines = [""]
        for index in range(rng.randint(0, 6)):
            lines.append(f'key/{index}="{rng.choice(("", "x", "version/code=3"))}"')
        lines.insert(rng.randint(1, len(lines)), f"version/code={code}")
        lines.insert(rng.randint(1, len(lines)), f'version/name="{name}"')
        return lines

    @staticmethod
    def _read_back(line: str) -> str:
        """The string Godot reads from a quoted config value."""
        match = re.fullmatch(r'version/name="((?:[^"\\]|\\.)*)"', line)
        assert match, f"not a quoted value: {line!r}"
        escapes = {"n": "\n", "t": "\t", "r": "\r"}
        return re.sub(
            r"\\(.)", lambda m: escapes.get(m.group(1), m.group(1)), match.group(1)
        )

    def test_a_stamp_changes_two_lines_and_nothing_else(self) -> None:
        def case(rng: random.Random) -> None:
            name = "".join(
                rng.choice(self.NAME_PARTS) for _ in range(rng.randint(0, 6))
            )
            code = rng.choice((1, 2, 999, 2**31 - 1, rng.randint(1, 10**12)))
            before = ["[preset.0]", 'name="Quest"', "", stamp_version.SECTION]
            section = self._lines(rng, rng.choice(("1.0", "", "v0.9-3-gabc")), 1)
            # Whatever follows belongs to somebody else, version fields and all.
            after = rng.choice(
                (
                    [],
                    ["", "[preset.0.options.xr_features]", "", "x=1"],
                    ["", "[preset.1]", "", "[preset.1.options]"]
                    + self._lines(rng, "untouched", 41),
                )
            )
            text = "\n".join(before + section + after) + rng.choice(("\n", ""))

            stamped = stamp_version.stamp(text, code, name)
            lines = stamped.split("\n")
            original = text.split("\n")
            self.assertEqual(len(lines), len(original), "a line was added or lost")
            changed = [i for i, line in enumerate(lines) if line != original[i]]
            for index in changed:
                self.assertIn(original[index], section, "changed outside the section")
                self.assertTrue(original[index].startswith("version/"))
            code_at = len(before) + section.index("version/code=1")
            name_at = (
                code_at
                - section.index("version/code=1")
                + [
                    i
                    for i, line in enumerate(section)
                    if line.startswith("version/name=")
                ][0]
            )
            self.assertEqual(lines[code_at], f"version/code={code}")
            self.assertEqual(self._read_back(lines[name_at]), name)
            # Stamping what is already stamped is a no-op, so a re-run in CI
            # cannot compound.
            self.assertEqual(stamp_version.stamp(stamped, code, name), stamped)

        self.fuzz("stamp", 3000, case)


class ReleasePlanFuzz(FuzzCase):
    SECRET_PARTS = (
        "hunter2",
        "s3cr3t",
        "AKIA",
        "=",
        "/",
        "+",
        " ",
        '"',
        "\\",
        "\n",
        "é",
        "密",
        "$",
        "{",
        "0",
        "x",
    )

    def _secret(self, rng: random.Random) -> str:
        return "".join(rng.choice(self.SECRET_PARTS) for _ in range(rng.randint(1, 8)))

    def _env(self, rng: random.Random) -> dict:
        env = {}
        for name in release_channel.SECRET_ENV:
            kind = rng.randrange(4)
            if kind == 0:
                continue
            env[name] = rng.choice(("", " ", "\t")) if kind == 1 else self._secret(rng)
        env[release_channel.HORIZON_AGE_GROUP] = rng.choice(
            (*release_channel.HORIZON_AGE_GROUPS, "", "EVERYONE", self._secret(rng))
        )
        return env

    def test_a_plan_depends_on_which_secrets_are_set_not_on_what_they_are(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def case(rng: random.Random) -> None:
                env = self._env(rng)
                name = rng.choice(("v1.2.3", "0.0.0-abc1234", self._secret(rng)))
                plan = release_channel.build_plan(env, root, rng.randint(1, 999), name)

                # Swap every secret for another one. If anything in the plan
                # moves, a value got into it.
                other = {
                    key: (self._secret(rng) + "!" if value.strip() else value)
                    for key, value in env.items()
                    if key in release_channel.SECRET_ENV
                }
                other[release_channel.HORIZON_AGE_GROUP] = env[
                    release_channel.HORIZON_AGE_GROUP
                ]
                again = release_channel.build_plan(
                    other, root, plan["version"]["code"], name
                )
                self.assertEqual(plan, again)

                self.assertTrue(plan["dry_run"])
                self.assertEqual(plan["executed"], [])
                held = sum(
                    1
                    for key in release_channel.KEYSTORE_SECRETS
                    if env.get(key, "").strip()
                )
                self.assertEqual(
                    plan["signing"]["mode"],
                    {
                        0: "unsigned",
                        len(release_channel.KEYSTORE_SECRETS): "release",
                    }.get(held, "incomplete"),
                )
                self.assertEqual(json.loads(json.dumps(plan)), plan)

            self.fuzz("plan", 1500, case)

    def test_a_secret_anywhere_in_a_plan_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def case(rng: random.Random) -> None:
                env = self._env(rng)
                plan = release_channel.build_plan(env, root, 1, "v1")
                release_channel._assert_no_secret_values(plan, {key: "" for key in env})

                leaked = rng.choice(release_channel.SECRET_ENV)
                env[leaked] = self._secret(rng) + rng.choice(("hunter2", "密码密码"))
                value = env[leaked].strip()
                place = rng.randrange(3)
                if place == 0:
                    plan["channels"]["steam"]["app_build_vdf"] += value
                elif place == 1:
                    plan["channels"]["horizon"]["command"].append("--x=" + value)
                else:
                    plan["version"]["name"] = value + "-dirty"
                with self.assertRaises(SystemExit, msg=f"{leaked}={value!r} got out"):
                    release_channel._assert_no_secret_values(plan, env)

            self.fuzz("plan_guard", 1500, case)


if __name__ == "__main__":
    unittest.main()
