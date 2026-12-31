"""Frame-budget parsing, without a headset and without device numbers.

The fixtures below are synthetic dumps. They check the arithmetic. They are
not a Quest or Steam Frame measurement, and nothing here writes the README.
"""

import contextlib
import io
import math
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import frame_budget

ROOT = Path(__file__).resolve().parent.parent
PERIOD_90 = 11_111_111
PLACEHOLDER_ROWS = (
    "| Quest | — | — | — | — | — | — | — |",
    "| Steam Frame | — | — | — | — | — | — | — |",
)


def _dump(period: int, presents: list[int]) -> str:
    lines = [str(period)]
    for present in presents:
        lines.append(f"{present}\t{present}\t{present}")
    return "\n".join(lines) + "\n"


def _presents(period: int, count: int, origin: int = 1_000_000_000) -> list[int]:
    return [origin + index * period for index in range(count)]


class SurfaceFlingerTest(unittest.TestCase):
    def test_a_frame_under_half_a_period_late_is_not_a_drop(self) -> None:
        period = 10_000_000
        origin = 100_000_000
        early = frame_budget.parse_surfaceflinger(
            _dump(
                period, [origin, origin + int(period * 1.4), origin + int(period * 2.4)]
            )
        )
        self.assertEqual(early.dropped_frames, 0)
        late = frame_budget.parse_surfaceflinger(
            _dump(period, [origin, origin + int(period * 1.6)])
        )
        self.assertEqual(late.dropped_frames, 1)

    def test_steady_90hz_has_no_drops(self) -> None:
        report = frame_budget.parse_surfaceflinger(
            _dump(PERIOD_90, _presents(PERIOD_90, 10))
        )
        self.assertEqual(report.frames, 10)
        self.assertEqual(report.samples, 1)
        self.assertAlmostEqual(report.refresh_hz, 90.0, places=2)
        self.assertAlmostEqual(
            report.average_frame_time_ms, PERIOD_90 / 1_000_000, places=3
        )
        self.assertAlmostEqual(
            report.worst_frame_time_ms, PERIOD_90 / 1_000_000, places=3
        )
        self.assertEqual(report.dropped_frames, 0)
        self.assertIsNone(report.note)

    def test_a_gap_counts_missed_refreshes_and_the_worst_interval(self) -> None:
        period = 10_000_000
        origin = 100_000_000
        presents = [origin, origin + period, origin + 2 * period, origin + 5 * period]
        report = frame_budget.parse_surfaceflinger(_dump(period, presents))
        self.assertEqual(report.dropped_frames, 2)
        self.assertAlmostEqual(report.worst_frame_time_ms, 30.0, places=3)
        self.assertAlmostEqual(report.average_frame_time_ms, 50.0 / 3, places=3)
        self.assertAlmostEqual(report.refresh_hz, 100.0, places=2)

    def test_overlapping_polls_are_counted_once(self) -> None:
        once = _dump(PERIOD_90, _presents(PERIOD_90, 8))
        report = frame_budget.parse_surfaceflinger(once + "\n" + once)
        self.assertEqual(report.samples, 2)
        self.assertEqual(report.frames, 8)
        self.assertEqual(report.dropped_frames, 0)

    def test_pending_fences_are_not_frame_times(self) -> None:
        origin = 5_000_000_000
        text = "\n".join(
            [
                str(PERIOD_90),
                f"{origin}\t{origin}\t{origin}",
                f"{origin}\t{frame_budget.INT64_MAX}\t{origin}",
                "0\t0\t0",
                f"{origin + PERIOD_90}\t{origin + PERIOD_90}\t{origin + PERIOD_90}",
            ]
        )
        report = frame_budget.parse_surfaceflinger(text)
        self.assertEqual(report.frames, 2)
        self.assertAlmostEqual(
            report.worst_frame_time_ms, PERIOD_90 / 1_000_000, places=3
        )
        self.assertLess(report.worst_frame_time_ms, 1000)

    def test_a_digit_that_is_not_a_number_is_skipped(self) -> None:
        # Found by tools/fuzz_tools.py, latency_soup seed 4242 case 0: a line
        # holding "③" raised ValueError out of int() and took the summary of
        # an otherwise good capture with it.
        text = _dump(PERIOD_90, _presents(PERIOD_90, 3)) + "③\n²\t²\t²\n١٢٣ ³\n"
        report = frame_budget.parse_surfaceflinger(text)
        self.assertEqual(report.frames, 3)
        self.assertEqual(report.samples, 1)
        self.assertEqual(report.dropped_frames, 0)

    def test_period_only_does_not_invent_frame_times(self) -> None:
        report = frame_budget.parse_surfaceflinger("11111111\n")
        self.assertEqual(report.frames, 0)
        self.assertIsNone(report.average_frame_time_ms)
        self.assertIsNone(report.worst_frame_time_ms)
        self.assertIsNone(report.dropped_frames)
        summary = frame_budget.format_summary(report, None, "unspecified")
        self.assertIn("surfaceflinger.refresh_hz=90", summary)
        self.assertIn("surfaceflinger.average_frame_time_ms=unavailable", summary)
        self.assertIn("surfaceflinger.worst_frame_time_ms=unavailable", summary)
        self.assertIn("surfaceflinger.dropped_frames=unavailable", summary)
        self.assertIn("surfaceflinger.gpu_time_ms=unavailable", summary)
        self.assertIn("surfaceflinger.cpu_time_ms=unavailable", summary)
        self.assertNotIn("surfaceflinger.average_frame_time_ms=0.000", summary)

    def test_a_changing_refresh_period_is_not_averaged(self) -> None:
        first = _dump(PERIOD_90, _presents(PERIOD_90, 4))
        second = _dump(8_333_333, _presents(8_333_333, 4, origin=2_000_000_000))
        report = frame_budget.parse_surfaceflinger(first + second)
        self.assertIsNone(report.refresh_hz)
        self.assertIsNone(report.dropped_frames)
        self.assertIn("refresh period changed", report.note or "")
        self.assertIsNotNone(report.average_frame_time_ms)

    def test_refresh_period_change_does_not_depend_on_poll_order(self) -> None:
        period = 10_000_000
        presents = _presents(period, 4)
        short = _dump(9_960_000, presents)
        middle = _dump(period, presents)
        long = _dump(10_040_000, presents)
        for capture in (middle + short + long, short + middle + long):
            with self.subTest(first_period=capture.splitlines()[0]):
                report = frame_budget.parse_surfaceflinger(capture)
                self.assertIsNone(report.refresh_hz)
                self.assertIsNone(report.dropped_frames)
                self.assertIn("refresh period changed", report.note or "")

    def test_out_of_range_refresh_period_lines_are_skipped_without_overflow(
        self,
    ) -> None:
        huge = "9" * 400
        text = (
            _dump(PERIOD_90, _presents(PERIOD_90, 3))
            + f"{frame_budget.INT64_MAX}\n"
            + f"{huge}\n"
        )
        report = frame_budget.parse_surfaceflinger(text)
        self.assertEqual(report.samples, 1)
        self.assertEqual(report.frames, 3)
        self.assertAlmostEqual(report.refresh_hz, 90.0, places=2)
        self.assertEqual(report.dropped_frames, 0)

        only_huge = frame_budget.parse_surfaceflinger(f"{huge}\n")
        self.assertEqual(only_huge.samples, 0)
        self.assertIsNone(only_huge.refresh_hz)
        self.assertEqual(only_huge.note, "no refresh period in the dump")

    def test_oversized_latency_numbers_do_not_hide_valid_samples(self) -> None:
        huge = "9" * 5_000
        text = f"{huge}\n1\t{huge}\t1\n" + _dump(PERIOD_90, _presents(PERIOD_90, 3))
        report = frame_budget.parse_surfaceflinger(text)
        self.assertEqual(report.periods_ns, (PERIOD_90,))
        self.assertEqual(report.frames, 3)
        self.assertEqual(report.dropped_frames, 0)

    def test_newest_csv_timeout_preserves_surfaceflinger_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "surfaceflinger-latency.txt").write_text(
                _dump(PERIOD_90, _presents(PERIOD_90, 4))
            )
            (out / "surfaceflinger-layer.txt").write_text("synthetic-layer\n")
            with (
                mock.patch.object(
                    frame_budget,
                    "_run_shell",
                    side_effect=subprocess.TimeoutExpired(["adb", "shell", "find"], 20),
                ),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                rc = frame_budget._pull_and_summarize(out)
            self.assertEqual(rc, 0)
            summary = (out / "summary.txt").read_text()
            self.assertIn("surfaceflinger.frames=4", summary)
            self.assertIn("ovr.note=no csv", summary)
            self.assertIn("timed out", (out / "ovr-pull.txt").read_text())

    def test_pull_timeout_removes_partial_ovr_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "surfaceflinger-latency.txt").write_text("")
            (out / "surfaceflinger-layer.txt").write_text("synthetic-layer\n")
            csv_path = out / "ovr-metrics.csv"

            def fake_pull(args: list[str], timeout: float):
                csv_path.write_text("average_frame_rate\n90\n")
                raise subprocess.TimeoutExpired(["adb", *args], timeout)

            with (
                mock.patch.object(
                    frame_budget,
                    "_newest_csv",
                    return_value=("/sdcard/a.csv", "found"),
                ),
                mock.patch.object(frame_budget, "_run", side_effect=fake_pull),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                rc = frame_budget._pull_and_summarize(out)
            self.assertEqual(rc, 1)
            self.assertFalse(csv_path.exists())
            summary = (out / "summary.txt").read_text()
            self.assertIn("ovr.note=no csv", summary)
            self.assertIn("adb pull timed out", (out / "ovr-pull.txt").read_text())

    def test_newest_csv_ignores_nonzero_stat_output(self) -> None:
        listing = subprocess.CompletedProcess(
            ["adb"], 0, "/sdcard/older.csv\n/sdcard/broken.csv\n", ""
        )

        def fake_shell(command: frame_budget.AdbCommand, timeout: float = 20):
            if command.remote.startswith("find "):
                return listing
            if "older.csv" in command.remote:
                return subprocess.CompletedProcess(["adb"], 0, "100\n", "")
            return subprocess.CompletedProcess(["adb"], 1, "999999 error\n", "")

        with mock.patch.object(frame_budget, "_run_shell", side_effect=fake_shell):
            newest, _note = frame_budget._newest_csv()
        self.assertEqual(newest, "/sdcard/older.csv")

    def test_layer_names_are_quoted_for_the_device_shell(self) -> None:
        remote = frame_budget.latency_command("SurfaceView[pkg]#0").remote
        self.assertEqual(
            remote, "dumpsys SurfaceFlinger --latency 'SurfaceView[pkg]#0'"
        )

    def test_layer_prefers_the_app_surface_view(self) -> None:
        listing = textwrap.dedent(
            """
            Background for com.cascadiacollections.paddlequest
            SurfaceView[com.cascadiacollections.paddlequest/com.godot.game.GodotApp]#0
            com.oculus.vrshell
            """
        )
        self.assertEqual(
            frame_budget.select_layer(listing),
            "SurfaceView[com.cascadiacollections.paddlequest/com.godot.game.GodotApp]#0",
        )
        self.assertIsNone(frame_budget.select_layer("com.oculus.vrshell\n"))

    def test_layer_does_not_match_sibling_package_prefix(self) -> None:
        test_build = (
            "SurfaceView[com.cascadiacollections.paddlequest.foveationtest/"
            "com.godot.game.GodotApp]#0"
        )
        shipping = (
            "SurfaceView[com.cascadiacollections.paddlequest/com.godot.game.GodotApp]#0"
        )
        listing = f"{test_build}\n{shipping}\n"
        self.assertEqual(frame_budget.select_layer(listing), shipping)
        self.assertIsNone(frame_budget.select_layer(f"{test_build}\n"))
        self.assertIsNone(
            frame_budget.select_layer(
                "other.com.cascadiacollections.paddlequest/com.godot.game.GodotApp#0\n"
            )
        )


class OvrCsvTest(unittest.TestCase):
    def test_explicit_milliseconds_with_short_intervals(self) -> None:
        for header in (
            "timestamp_ms",
            "timestampms",
            "time_ms",
            "timestamp_milliseconds",
            "time_milliseconds",
            "Timestamp (ms)",
            "Time (ms)",
            "Timestamp (milliseconds)",
            "Time (milliseconds)",
        ):
            with self.subTest(header=header):
                report = frame_budget.parse_ovr_csv(f"{header}\n0\n10\n20\n")
                self.assertAlmostEqual(report.timestamp_span_s, 0.02)

    def test_duplicate_headers_use_the_first_column(self) -> None:
        for duplicate in ("timestamp_ms", "Time (ms)"):
            with self.subTest(duplicate=duplicate):
                report = frame_budget.parse_ovr_csv(
                    f"timestamp_ms,{duplicate},average_frame_rate\n"
                    "0,0,90\n"
                    "\n"
                    "10,500\n"
                    "20\n"
                )
                self.assertAlmostEqual(report.timestamp_span_s, 0.02)
                self.assertEqual(report.average_fps, 90.0)
                self.assertEqual(report.rows, 3)

    def test_explicit_seconds_with_long_intervals(self) -> None:
        for header in (
            "timestamp_s",
            "time_s",
            "timestamp_seconds",
            "time_seconds",
            "Timestamp (s)",
            "Time (s)",
            "Timestamp (seconds)",
            "Time (seconds)",
        ):
            with self.subTest(header=header):
                report = frame_budget.parse_ovr_csv(f"{header}\n0\n60\n120\n")
                self.assertEqual(report.timestamp_span_s, 120.0)

    CSV = textwrap.dedent(
        """\
        timestamp,display_refresh_rate,average_frame_rate,stale_frame_count,stale_frames_consecutive,early_frame_count,app_gpu_time_microseconds,cpu_utilization_percentage,gpu_utilization_percentage,foveation_level
        1000,90,90,0,0,1,6000,40,30,0
        2000,90,88,2,2,0,8000,50,35,0
        3000,90,90,0,0,0,7000,45,32,0
        """
    )

    def test_csv_reports_gpu_time_and_leaves_cpu_time_absent(self) -> None:
        report = frame_budget.parse_ovr_csv(self.CSV)
        self.assertEqual(report.rows, 3)
        self.assertEqual(report.display_refresh_hz, (90,))
        self.assertAlmostEqual(report.average_fps, (90 + 88 + 90) / 3, places=3)
        self.assertEqual(report.stale_frame_count_sum, 2)
        self.assertEqual(report.stale_frame_count_max, 2)
        self.assertEqual(report.consecutive_stale_max, 2)
        self.assertEqual(report.early_frame_count_sum, 1)
        self.assertAlmostEqual(report.app_gpu_time_ms_avg, 7.0, places=3)
        self.assertAlmostEqual(report.app_gpu_time_ms_worst, 8.0, places=3)
        self.assertAlmostEqual(report.cpu_utilization_pct_avg, 45.0, places=3)
        self.assertAlmostEqual(report.timestamp_span_s, 2.0, places=3)
        self.assertEqual(report.foveation_levels, (0,))
        summary = frame_budget.format_summary(None, report, "not-found")
        self.assertIn("ovr.app_gpu_time_ms_avg=7.000", summary)
        self.assertIn("ovr.app_gpu_time_ms_worst=8.000", summary)
        self.assertIn("ovr.app_cpu_time_ms=unavailable", summary)
        self.assertIn("ovr.cpu_utilization_pct_avg=45", summary)
        self.assertIn("ovr.foveation_level=0", summary)
        self.assertNotIn("ovr.app_cpu_time_ms=0", summary)
        self.assertNotIn("warning=", summary)

    def test_blank_records_before_the_header_do_not_hide_metrics(self) -> None:
        expected = frame_budget.parse_ovr_csv(self.CSV)
        for prefix in ("\n\n", "\ufeff\r\n\r\n", " \t\r\n"):
            with self.subTest(prefix=prefix):
                report = frame_budget.parse_ovr_csv(prefix + self.CSV)
                self.assertEqual(report, expected)

    def test_whitespace_only_data_rows_are_skipped(self) -> None:
        expected = frame_budget.parse_ovr_csv(self.CSV)
        header, *rows = self.CSV.splitlines(keepends=True)
        with_blanks = (
            header + " \t\r\n" + rows[0] + "   \n" + "".join(rows[1:]) + "\t\n"
        )
        self.assertEqual(frame_budget.parse_ovr_csv(with_blanks), expected)

        header_only = frame_budget.parse_ovr_csv(header + " \t\r\n   \n")
        self.assertEqual(header_only.rows, 0)
        self.assertEqual(header_only.note, "csv had no data rows")

    def test_csv_records_with_only_empty_fields_are_skipped(self) -> None:
        blank = ',"", \t\r\n'
        # A row with just one populated field is still a real sample.
        text = "timestamp_s,average_frame_rate,stale_frame_count\n0,,\n1,72,0\n"
        expected = frame_budget.parse_ovr_csv(text)
        self.assertEqual(expected.rows, 2)
        self.assertEqual(expected.average_fps, 72.0)
        self.assertEqual(frame_budget.parse_ovr_csv(blank + text), expected)
        self.assertEqual(frame_budget.parse_ovr_csv(text + blank), expected)

    def test_gpu_time_in_milliseconds(self) -> None:
        for header in (
            "App GPU Time (ms)",
            "app_gpu_time_ms",
            "app-gpu-time (ms)",
            "app.gpu.time (ms)",
            "App GPU Time (milliseconds)",
            "app_gpu_time_milliseconds",
        ):
            with self.subTest(header=header):
                report = frame_budget.parse_ovr_csv(f"{header}\n4\n6\n")
                self.assertEqual(report.app_gpu_time_ms_avg, 5.0)
                self.assertEqual(report.app_gpu_time_ms_worst, 6.0)
                self.assertNotIn("app_gpu_time_microseconds", report.missing)

    def test_summary_keeps_multiline_csv_headers_on_one_line(self) -> None:
        report = frame_budget.parse_ovr_csv(
            '"Time\r\n(ms)","note\\n",average_frame_rate\n0,,72\n'
        )
        self.assertEqual(report.headers[0], "Time\r\n(ms)")
        summary = frame_budget.format_summary(None, report, "unspecified")
        self.assertIn(
            r"ovr.headers=Time\r\n(ms),note\\n,average_frame_rate",
            summary.splitlines(),
        )

    def test_unknown_units_on_gpu_time_and_timestamp_are_not_misread(self) -> None:
        for header in (
            "App GPU Time (s)",
            "App GPU Time (seconds)",
            "App GPU Time (ns)",
            "App GPU Time (nanoseconds)",
            "Timestamp (us)",
            "Timestamp (ns)",
            "Time (us)",
            "Time (ns)",
        ):
            with self.subTest(header=header):
                report = frame_budget.parse_ovr_csv(f"{header}\n0\n5000\n")
                self.assertIsNone(report.app_gpu_time_ms_avg)
                self.assertIsNone(report.app_gpu_time_ms_worst)
                self.assertIsNone(report.timestamp_span_s)
                self.assertIn("app_gpu_time_microseconds", report.missing)

        for header in (
            "App GPU Time (us)",
            "App GPU Time (μs)",
            "App GPU Time (µs)",
            "App GPU Time (microseconds)",
            "app-gpu-time (us)",
            "app_gpu_time_μs",
            "app_gpu_time_µs",
            "app-gpu-time-μs",
            "App GPU Time μs",
            "App GPU Time µs",
        ):
            with self.subTest(header=header):
                report = frame_budget.parse_ovr_csv(f"{header}\n4000\n6000\n")
                self.assertEqual(report.app_gpu_time_ms_avg, 5.0)
                self.assertEqual(report.app_gpu_time_ms_worst, 6.0)
                self.assertNotIn("app_gpu_time_microseconds", report.missing)

    def test_conflicting_parenthetical_units_on_suffixed_headers_are_not_misread(
        self,
    ) -> None:
        for header in (
            "app_gpu_time_us (ms)",
            "app_gpu_time_μs (ms)",
            "app_gpu_time_µs (ms)",
            "app_gpu_time_ms (us)",
            "app_gpu_time_microseconds (ms)",
            "app_gpu_time_milliseconds (us)",
            "app-gpu-time (ns)",
            "app-gpu-time-us (ms)",
            "app-gpu-time-ms (us)",
            "app.gpu.time (ns)",
            "time_ms (ns)",
            "time-ms (ns)",
            "time-s (ms)",
            "timestampms (ns)",
            "timestamp_ms (s)",
            "timestamp-ms (s)",
            "timestamp_s (ms)",
            "timestamp-s (ms)",
            "timestamp.ms (s)",
            "time_s (ns)",
            "time_seconds (ms)",
            "timestamp_milliseconds (s)",
            "time_milliseconds (us)",
        ):
            with self.subTest(header=header):
                report = frame_budget.parse_ovr_csv(f"{header}\n0\n5000\n")
                self.assertIsNone(report.app_gpu_time_ms_avg)
                self.assertIsNone(report.app_gpu_time_ms_worst)
                self.assertIsNone(report.timestamp_span_s)
                self.assertIn("app_gpu_time_microseconds", report.missing)

    def test_parenthetical_placeholders_do_not_shadow_known_columns(self) -> None:
        report = frame_budget.parse_ovr_csv(
            "Timestamp (ms?),app_gpu_time_ms (?),Timestamp (ms),App GPU Time (us)\n"
            "0,40,0,4000\n5000,60,20,6000\n"
        )
        self.assertAlmostEqual(report.timestamp_span_s, 0.02)
        self.assertEqual(report.app_gpu_time_ms_avg, 5.0)

    def test_unmatched_closing_parentheses_do_not_shadow_timing_columns(self) -> None:
        report = frame_budget.parse_ovr_csv(
            "Timestamp ms?),App GPU Time ms?),Timestamp (ms),App GPU Time (us)\n"
            "0,40,0,4000\n5000,60,20,6000\n"
        )
        self.assertAlmostEqual(report.timestamp_span_s, 0.02)
        self.assertEqual(report.app_gpu_time_ms_avg, 5.0)

    def test_unclosed_parenthetical_timing_headers_do_not_shadow_known_columns(
        self,
    ) -> None:
        report = frame_budget.parse_ovr_csv(
            "Timestamp (ms?,App GPU Time (ms?,App GPU Time (us?,"
            "Timestamp (ms),App GPU Time (us)\n"
            "0,40,40000,0,4000\n5000,60,60000,20,6000\n"
        )
        self.assertAlmostEqual(report.timestamp_span_s, 0.02)
        self.assertEqual(report.app_gpu_time_ms_avg, 5.0)

    def test_multiline_parenthetical_timing_headers_do_not_shadow_known_columns(
        self,
    ) -> None:
        for header in (
            "Timestamp (ms\n?)",
            "Timestamp (ms\n?",
            "Timestamp (\ns\n?)",
            "Timestamp (\n)",
            "App GPU Time (ms\n?)",
            "App GPU Time (ms\n?",
            "App GPU Time (us\n?)",
            "App GPU Time (us\n?",
            "App GPU Time (\n)",
            "app_gpu_time_ms (us\n?)",
            "app_gpu_time_us (ms\n?)",
        ):
            with self.subTest(header=header):
                self.assertIsNone(frame_budget._normalize_header(header))

        report = frame_budget.parse_ovr_csv(
            '"Timestamp (ms\n?)","App GPU Time (ms\n?)","App GPU Time (us\n?",'
            "Timestamp (ms),App GPU Time (us)\n"
            "0,40,40000,0,4000\n5000,60,60000,20,6000\n"
        )
        self.assertAlmostEqual(report.timestamp_span_s, 0.02)
        self.assertEqual(report.app_gpu_time_ms_avg, 5.0)

    def test_display_names_map_and_missing_columns_stay_blank(self) -> None:
        text = textwrap.dedent(
            """\
            Time (ms),Average FPS,App GPU Time (μs)
            0,72,5000
            1000,72,9000
            """
        )
        report = frame_budget.parse_ovr_csv(text)
        self.assertAlmostEqual(report.average_fps, 72.0, places=3)
        self.assertAlmostEqual(report.app_gpu_time_ms_worst, 9.0, places=3)
        self.assertIsNone(report.stale_frame_count_sum)
        self.assertIsNone(report.display_refresh_hz or None)
        self.assertIn("stale_frame_count", report.missing)
        summary = frame_budget.format_summary(None, report, "unspecified")
        self.assertIn("ovr.stale_frame_count_sum=unavailable", summary)
        self.assertIn("ovr.display_refresh_hz=unavailable", summary)
        self.assertNotIn("ovr.stale_frame_count_sum=0", summary)

    def test_a_cell_that_is_not_a_finite_number_is_a_missing_cell(self) -> None:
        # Found by tools/fuzz_tools.py, csv_soup seed 4242 cases 10 and 19:
        # float() accepts "nan" and "inf". One "nan" turned a column's
        # average into nan, and an "inf" in a counted column raised
        # OverflowError out of format_summary().
        text = textwrap.dedent(
            """\
            average_frame_rate,stale_frame_count,app_gpu_time_microseconds
            90,0,6000
            nan,inf,-inf
            NaN,Infinity,8000
            88,2,7000
            """
        )
        report = frame_budget.parse_ovr_csv(text)
        self.assertEqual(report.rows, 4)
        self.assertAlmostEqual(report.average_fps, 89.0, places=3)
        self.assertEqual(report.stale_frame_count_sum, 2)
        self.assertAlmostEqual(report.app_gpu_time_ms_worst, 8.0, places=3)
        summary = frame_budget.format_summary(None, report, "unspecified")
        self.assertIn("ovr.average_frame_rate=89.000", summary)
        self.assertIn("ovr.stale_frame_count_sum=2", summary)

    def test_a_total_too_large_for_a_float_is_unavailable(self) -> None:
        # The same OverflowError by another road: cells that are finite one
        # at a time and are not once added up.
        text = "stale_frame_count,average_frame_rate\n1e308,1e308\n1e308,1e308\n"
        report = frame_budget.parse_ovr_csv(text)
        summary = frame_budget.format_summary(None, report, "unspecified")
        self.assertIn("ovr.stale_frame_count_sum=unavailable", summary)
        self.assertIn("ovr.average_frame_rate=unavailable", summary)

    def test_a_bare_carriage_return_ends_a_row(self) -> None:
        # Found by tools/fuzz_tools.py, csv_soup seed 4242 case 394: text
        # with a carriage return that no line feed follows raised csv.Error.
        # summarize reads the file in text mode, which hides this; a caller
        # holding the raw text of a pulled CSV does not get that for free.
        text = "average_frame_rate,stale_frame_count\r90,0\r88,2\r\n"
        report = frame_budget.parse_ovr_csv(text)
        self.assertEqual(report.rows, 2)
        self.assertAlmostEqual(report.average_fps, 89.0, places=3)
        self.assertEqual(report.stale_frame_count_sum, 2)

    def test_a_non_zero_foveation_column_is_called_out(self) -> None:
        text = "foveation_level,average_frame_rate\n2,90\n"
        report = frame_budget.parse_ovr_csv(text)
        summary = frame_budget.format_summary(None, report, "unspecified")
        self.assertIn("ovr.foveation_level=2", summary)
        self.assertIn(
            "warning=OVR Metrics recorded foveation_level other than 0", summary
        )


class CaptureContractTest(unittest.TestCase):
    def test_setup_does_not_change_foveation_or_foreground_the_tool(self) -> None:
        remotes = [command.remote for command in frame_budget.CAPTURE_SETUP]
        joined = "\n".join(remotes)
        self.assertNotIn("am start", joined)
        self.assertNotIn("DISABLE_CSV", joined)
        self.assertNotIn("setprop", joined)
        self.assertNotIn("foveation_level=", joined)
        self.assertTrue(
            any(remote.endswith("--es stat foveation_level") for remote in remotes)
        )
        self.assertTrue(any("ENABLE_CSV" in remote for remote in remotes))
        self.assertTrue(any("DISABLE_OVERLAY" in remote for remote in remotes))

    def test_docs_quote_every_command(self) -> None:
        doc = (ROOT / "docs" / "frame-budget.md").read_text()
        for command in frame_budget.documented_shell_commands():
            self.assertIn(command, doc, command)

    def test_readme_table_is_a_placeholder(self) -> None:
        for path in (ROOT / "README.md", ROOT / "docs" / "frame-budget.md"):
            text = path.read_text()
            for row in PLACEHOLDER_ROWS:
                self.assertIn(row, text, path.name)
                self.assertIsNone(__import__("re").search(r"\d", row))
            self.assertIn("Refresh rate", text)
            self.assertIn("Avg frame time", text)
            self.assertIn("Worst frame time", text)
            self.assertIn("Dropped / stale frames", text)
            self.assertIn("GPU time", text)
            self.assertIn("CPU time", text)

    def test_shipping_renderer_stays_at_the_pin(self) -> None:
        project = (ROOT / "project.godot").read_text()
        self.assertIn('renderer/rendering_method="mobile"', project)
        self.assertIn("openxr/foveation_level=0", project)
        self.assertIn("openxr/foveation_dynamic=false", project)
        self.assertNotIn("openxr/foveation_level=2", project)
        self.assertEqual(frame_budget.shipping_warnings(project), ())
        workflow = (ROOT / ".github" / "workflows" / "build.yml").read_text()
        self.assertIn("GODOT_VERSION: 4.8", workflow)

    def test_level_2_would_be_flagged(self) -> None:
        text = 'renderer/rendering_method="mobile"\nopenxr/foveation_level=2\n'
        warnings = frame_budget.shipping_warnings(text)
        self.assertTrue(any("foveation_level=2" in warning for warning in warnings))

    def test_shipping_warnings_flag_nondefault_vrs_mode(self) -> None:
        project = (
            "[xr]\r\n"
            "openxr/foveation_level=0\r\n"
            "[rendering]\r\n"
            'renderer/rendering_method="mobile"\r\n'
        )
        test_mode = "vrs/mode = 2 ; XR test\r\n"
        disabled_mode = "vrs/mode=0\r\n"
        warnings = frame_budget.shipping_warnings(project + disabled_mode + test_mode)
        self.assertEqual(len(warnings), 1, warnings)
        self.assertIn("vrs/mode=2", warnings[0])
        self.assertEqual(
            frame_budget.shipping_warnings(project + test_mode + disabled_mode), ()
        )
        self.assertEqual(
            frame_budget.shipping_warnings(project + "[unrelated]\r\n" + test_mode), ()
        )

    def test_shipping_warnings_ignore_trailing_comments(self) -> None:
        project = (
            'renderer/rendering_method.mobile="gl_compatibility" ; local test\n'
            "openxr/foveation_level=0; baseline\n"
            "openxr/foveation_dynamic=true ; local test\n"
        )
        warnings = frame_budget.shipping_warnings(project)
        self.assertEqual(len(warnings), 2, warnings)
        self.assertTrue(any("foveation_dynamic=true" in w for w in warnings))
        self.assertTrue(any("gl_compatibility" in w for w in warnings))

    def test_shipping_warnings_use_last_duplicate_assignment(self) -> None:
        overridden = (
            "[rendering]\n"
            'renderer/rendering_method="mobile"\n'
            'renderer/rendering_method="forward_plus"\n'
            'renderer/rendering_method.mobile="mobile"\n'
            'renderer/rendering_method.mobile="gl_compatibility"\n'
            "[xr]\n"
            "openxr/foveation_level=0\n"
            "openxr/foveation_level=2\n"
            "openxr/foveation_dynamic=false\n"
            "openxr/foveation_dynamic=true\n"
        )
        warnings = frame_budget.shipping_warnings(overridden)
        self.assertEqual(len(warnings), 4, warnings)
        self.assertTrue(any("foveation_level=2" in w for w in warnings))
        self.assertTrue(any("foveation_dynamic=true" in w for w in warnings))
        self.assertTrue(
            any('renderer/rendering_method is "forward_plus"' in w for w in warnings)
        )
        self.assertTrue(
            any(
                'renderer/rendering_method.mobile is "gl_compatibility"' in w
                for w in warnings
            )
        )

        restored = (
            "[rendering]\n"
            'renderer/rendering_method="forward_plus"\n'
            'renderer/rendering_method="mobile"\n'
            'renderer/rendering_method.mobile="gl_compatibility"\n'
            'renderer/rendering_method.mobile="mobile"\n'
            "[xr]\n"
            "openxr/foveation_level=2\n"
            "openxr/foveation_level=0\n"
            "openxr/foveation_dynamic=true\n"
            "openxr/foveation_dynamic=false\n"
        )
        self.assertEqual(frame_budget.shipping_warnings(restored), ())

    def test_shipping_warnings_scope_settings_to_their_sections(self) -> None:
        # Unrelated sections must neither mask non-shipping values nor trigger
        # false warnings for [xr] / [rendering] settings.
        masked = (
            "[rendering]\n"
            'renderer/rendering_method="forward_plus"\n'
            'renderer/rendering_method.mobile="gl_compatibility"\n'
            "[xr]\n"
            "openxr/foveation_level=2\n"
            "openxr/foveation_dynamic=true\n"
            "[other]\n"
            'renderer/rendering_method="mobile"\n'
            'renderer/rendering_method.mobile="mobile"\n'
            "openxr/foveation_level=0\n"
            "openxr/foveation_dynamic=false\n"
        )
        masked_warnings = frame_budget.shipping_warnings(masked)
        self.assertEqual(len(masked_warnings), 4, masked_warnings)
        self.assertTrue(any("foveation_level=2" in w for w in masked_warnings))
        self.assertTrue(any("foveation_dynamic=true" in w for w in masked_warnings))
        self.assertTrue(
            any(
                'renderer/rendering_method is "forward_plus"' in w
                for w in masked_warnings
            )
        )
        self.assertTrue(
            any(
                'renderer/rendering_method.mobile is "gl_compatibility"' in w
                for w in masked_warnings
            )
        )

        unrelated = (
            "[rendering]\n"
            'renderer/rendering_method="mobile"\n'
            'renderer/rendering_method.mobile="mobile"\n'
            "[xr]\n"
            "openxr/foveation_level=0\n"
            "openxr/foveation_dynamic=false\n"
            "[other]\n"
            'renderer/rendering_method="forward_plus"\n'
            "openxr/foveation_level=2\n"
            "openxr/foveation_dynamic=true\n"
        )
        self.assertEqual(frame_budget.shipping_warnings(unrelated), ())

    def test_mobile_renderer_override_and_spaced_assignments_are_flagged(self) -> None:
        mobile_override = (
            'renderer/rendering_method="mobile"\n'
            'renderer/rendering_method.mobile="gl_compatibility"\n'
            "openxr/foveation_level=0\n"
            "openxr/foveation_dynamic=false\n"
        )
        warnings = frame_budget.shipping_warnings(mobile_override)
        self.assertTrue(
            any(
                'renderer/rendering_method.mobile is "gl_compatibility"' in warning
                for warning in warnings
            ),
            warnings,
        )

        spaced_shipping = (
            'renderer/rendering_method = "mobile"\n'
            'renderer/rendering_method.mobile = "mobile"\n'
            "openxr/foveation_level = 0\n"
            "openxr/foveation_dynamic = false\n"
        )
        self.assertEqual(frame_budget.shipping_warnings(spaced_shipping), ())

        spaced_non_shipping = (
            'renderer/rendering_method = "forward_plus"\n'
            'renderer/rendering_method.mobile = "gl_compatibility"\n'
            "openxr/foveation_level = 2\n"
            "openxr/foveation_dynamic = true\n"
        )
        spaced_warnings = frame_budget.shipping_warnings(spaced_non_shipping)
        self.assertTrue(any("foveation_level=2" in w for w in spaced_warnings))
        self.assertTrue(any("foveation_dynamic=true" in w for w in spaced_warnings))
        self.assertTrue(
            any(
                'renderer/rendering_method is "forward_plus"' in w
                for w in spaced_warnings
            )
        )
        self.assertTrue(
            any(
                'renderer/rendering_method.mobile is "gl_compatibility"' in w
                for w in spaced_warnings
            )
        )

    def test_device_selection(self) -> None:
        listing = textwrap.dedent(
            """
            List of devices attached
            headset            device usb:1-1 product:hollywood
            other              unauthorized
            """
        )
        self.assertEqual(frame_budget.parse_devices(listing), ["headset"])
        self.assertIsNone(frame_budget.device_error(["only"], ""))
        self.assertIn("no adb device", frame_budget.device_error([], "") or "")
        self.assertIn("more than one", frame_budget.device_error(["a", "b"], "") or "")
        self.assertIn(
            "ADB_TARGET=missing", frame_budget.device_error(["a"], "missing") or ""
        )
        self.assertIsNone(frame_budget.device_error(["a", "b"], "b"))

    def test_summarize_cli_prints_the_parse_and_not_a_device_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "surfaceflinger-latency.txt").write_text(
                _dump(PERIOD_90, _presents(PERIOD_90, 5))
            )
            (directory / "surfaceflinger-layer.txt").write_text("synthetic-layer\n")
            completed = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "tools" / "frame_budget.py"),
                    "summarize",
                    str(directory),
                ],
                check=False,
                text=True,
                capture_output=True,
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("surfaceflinger.refresh_hz=90", completed.stdout)
        self.assertIn("surfaceflinger.layer=synthetic-layer", completed.stdout)
        self.assertIn("ovr.app_cpu_time_ms=unavailable", completed.stdout)
        self.assertNotIn("Quest", completed.stdout)
        self.assertNotIn("Steam Frame", completed.stdout)
        self.assertNotIn("warning=", completed.stdout)

    def test_bytes_that_are_not_text_do_not_stop_the_summary(self) -> None:
        # Found by tools/fuzz_tools.py, capture_dir seed 4242 case 0: a
        # capture file holding a byte that is not UTF-8 raised
        # UnicodeDecodeError, so one bad byte cost the whole summary.
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            dump = _dump(PERIOD_90, _presents(PERIOD_90, 5)).encode()
            (directory / "surfaceflinger-latency.txt").write_bytes(
                dump + b"\xb6\xff 12 \x8e\n"
            )
            (directory / "ovr-metrics.csv").write_bytes(
                b"average_frame_rate,stale_frame_count\n90,0\n\xff\xfe,1\n88,\xae\n"
            )
            (directory / "surfaceflinger-layer.txt").write_bytes(b"layer\xff\n")
            summary = frame_budget.summarize_dir(directory, "")
        self.assertIn("surfaceflinger.frames=5", summary)
        self.assertIn("surfaceflinger.dropped_frames=0", summary)
        self.assertIn("ovr.rows=3", summary)
        self.assertIn("ovr.average_frame_rate=89.000", summary)
        self.assertIn("ovr.stale_frame_count_sum=1", summary)

    def test_capture_rejects_a_window_outside_the_rally_range(self) -> None:
        self.assertEqual(frame_budget.capture(0), 2)
        self.assertEqual(frame_budget.capture(frame_budget.MAX_SECONDS + 1), 2)

    def test_capture_rejects_non_finite_window_without_calling_adb(self) -> None:
        with mock.patch.object(frame_budget, "_run") as run_adb:
            for seconds in (math.nan, math.inf, -math.inf, -1.0):
                with self.subTest(seconds=seconds):
                    self.assertEqual(frame_budget.capture(seconds), 2)
        run_adb.assert_not_called()

    def test_capture_handles_pidof_timeout_cleanly(self) -> None:
        devices = subprocess.CompletedProcess(
            ["adb", "devices"], 0, "List of devices attached\nquest1\tdevice\n", ""
        )
        stderr = io.StringIO()
        with (
            mock.patch.object(frame_budget, "_run", return_value=devices),
            mock.patch.object(
                frame_budget,
                "_run_shell",
                side_effect=subprocess.TimeoutExpired(["adb", "shell", "pidof"], 20),
            ),
            contextlib.redirect_stderr(stderr),
        ):
            rc = frame_budget.capture(1.0)
        self.assertEqual(rc, 2)
        self.assertIn("timed out", stderr.getvalue())

    def test_capture_survives_layer_list_and_latency_clear_timeouts(self) -> None:
        devices = subprocess.CompletedProcess(
            ["adb", "devices"], 0, "List of devices attached\nquest1\tdevice\n", ""
        )
        ok_dump = _dump(PERIOD_90, _presents(PERIOD_90, 4))

        def fake_shell(command: frame_budget.AdbCommand, timeout: float = 20):
            if command == frame_budget.PIDOF:
                return subprocess.CompletedProcess(["adb"], 0, "1234\n", "")
            if command in (frame_budget.LAYER_LIST, frame_budget.LATENCY_CLEAR):
                raise subprocess.TimeoutExpired(
                    ["adb", "shell", command.remote], timeout
                )
            if command.remote.startswith("dumpsys SurfaceFlinger --latency"):
                return subprocess.CompletedProcess(["adb"], 0, ok_dump, "")
            return subprocess.CompletedProcess(["adb"], 0, "", "")

        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp)
            with (
                mock.patch.object(frame_budget, "ROOT", fake_root),
                mock.patch.object(frame_budget, "_run", return_value=devices),
                mock.patch.object(frame_budget, "_run_shell", side_effect=fake_shell),
                mock.patch.object(
                    frame_budget, "_newest_csv", return_value=(None, "no csv")
                ),
                mock.patch.object(frame_budget.time, "sleep"),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                rc = frame_budget.capture(0.01)
            self.assertEqual(rc, 0)
            runs = list((fake_root / "build" / "frame-budget").iterdir())
            self.assertEqual(len(runs), 1)
            summary = (runs[0] / "summary.txt").read_text()
            self.assertIn("surfaceflinger.frames=4", summary)
            self.assertIn("surfaceflinger.layer=not-found", summary)
            self.assertIn(
                "TIMEOUT", (runs[0] / "surfaceflinger-layers.txt").read_text()
            )

    def test_justfile_exposes_the_recipe(self) -> None:
        text = (ROOT / "justfile").read_text()
        self.assertIn("frame-budget seconds=", text)
        self.assertIn("tools/frame_budget.py capture --seconds", text)
        self.assertIn("frame-budget-commands:", text)

    def test_pidof_quotes_package_from_env(self) -> None:
        env = dict(os.environ, FRAME_BUDGET_PACKAGE="com.example.app; id")
        code = (
            "import sys; "
            f"sys.path.insert(0, {str(ROOT / 'tools')!r}); "
            "import frame_budget; "
            "print(frame_budget.PIDOF.remote, end='')"
        )
        completed = subprocess.run(
            [sys.executable, "-c", code],
            check=True,
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(completed.stdout, "pidof 'com.example.app; id'")


if __name__ == "__main__":
    unittest.main()
