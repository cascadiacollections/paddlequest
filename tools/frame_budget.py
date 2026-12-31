"""Capture and summarize a Quest frame-budget sample.

No headset is required to summarize a dump. Capturing one is a separate
subcommand and needs adb. Nothing here edits project.godot, enables
foveation, or talks to a store.

    python3 tools/frame_budget.py commands
    python3 tools/frame_budget.py capture --seconds 60
    python3 tools/frame_budget.py summarize build/frame-budget/<stamp>

`capture` samples a rally that is already running. It enables OVR Metrics
Tool CSV recording, turns that tool's overlay off so the HUD is not part of
the sample, and polls `dumpsys SurfaceFlinger --latency` for the whole
window. A single latency dump only keeps the last 127 frames, which is
about a second at Quest refresh rates, so one dump after a 60 second rally
is only the tail.

SurfaceFlinger describes the app's Android window. On a Quest the eye
buffers are composited by the runtime, so that window may not be the eye
buffer. OVR Metrics Tool is the runtime's own frame stats. The summary
keeps them apart. App CPU time in milliseconds is not a column either tool
records; CPU utilization is not a substitute.
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import os
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# The foveation test build installs under its own name; see
# docs/foveation-test-build.md.
PACKAGE = (
    os.environ.get("FRAME_BUDGET_PACKAGE", "").strip()
    or "com.cascadiacollections.paddlequest"
)
OVR_PACKAGE = "com.oculus.ovrmonitormetricsservice"
OVR_RECEIVER = f"{OVR_PACKAGE}/.SettingsBroadcastReceiver"
OVR_CSV_DIR = f"/sdcard/Android/data/{OVR_PACKAGE}/files/CapturedMetrics"
# 127 present timestamps fit in the SurfaceFlinger ring. At 144 Hz that is
# 0.88 s, so a 0.5 s poll overlaps instead of leaving a gap. Quest rates are
# lower; the same interval covers them.
SAMPLE_INTERVAL_S = 0.5
MAX_SECONDS = 180.0
INT64_MAX = 9223372036854775807

# Stat keys from OVR Metrics Tool's documented broadcast list. Basic/Advanced
# in the UI do not include display_refresh_rate, so it is selected here too.
OVR_STATS = (
    "display_refresh_rate",
    "average_frame_rate",
    "stale_frame_count",
    "stale_frames_consecutive",
    "early_frame_count",
    "app_gpu_time_microseconds",
    "cpu_utilization_percentage",
    "gpu_utilization_percentage",
    # Recorded so a sample can show the runtime was at 0. Selecting the
    # column does not change project.godot or the runtime level.
    "foveation_level",
)

HEADER_ALIASES = {
    "average_fps": "average_frame_rate",
    "fps": "average_frame_rate",
    "app_gpu_time": "app_gpu_time_microseconds",
    "app_gpu_time_us": "app_gpu_time_microseconds",
    "app_gpu_time_milliseconds": "app_gpu_time_ms",
    "cpu_utilization": "cpu_utilization_percentage",
    "gpu_utilization": "gpu_utilization_percentage",
    "stale_frames": "stale_frame_count",
    "max_consecutive_stale_frames": "stale_frames_consecutive",
    "consecutive_stale_frames": "stale_frames_consecutive",
    "timestampms": "timestamp_ms",
    "timestamp_milliseconds": "timestamp_ms",
    "time_ms": "timestamp_ms",
    "time_milliseconds": "timestamp_ms",
    "timestamp_seconds": "timestamp_s",
    "time_s": "timestamp_s",
    "time_seconds": "timestamp_s",
}


@dataclass(frozen=True)
class AdbCommand:
    """One `adb shell` command. `remote` is what the device shell runs."""

    remote: str

    @property
    def shell(self) -> str:
        return "adb shell " + self.remote


def broadcast(action: str, stat: str | None = None) -> AdbCommand:
    remote = f"am broadcast -n {OVR_RECEIVER} -a {OVR_PACKAGE}.{action}"
    if stat is not None:
        remote += f" --es stat {stat}"
    return AdbCommand(remote)


def latency_command(layer: str | None) -> AdbCommand:
    remote = "dumpsys SurfaceFlinger --latency"
    if layer:
        remote += " " + shlex.quote(layer)
    return AdbCommand(remote)


# Run during a rally. Launching the OVR Metrics UI here would leave the game,
# so `am start omms://app` is documented as a one-time setup step and is not
# in this list. DISABLE_CSV is documented as cleanup and is not run either:
# the recording has to stay on until the CSV is pulled.
CAPTURE_SETUP: tuple[AdbCommand, ...] = (
    broadcast("DISABLE_OVERLAY"),
    broadcast("ENABLE_CSV"),
    *(broadcast("ENABLE_STAT", stat) for stat in OVR_STATS),
)


def pidof_command(package: str) -> AdbCommand:
    return AdbCommand(f"pidof {shlex.quote(package)}")


PIDOF = pidof_command(PACKAGE)
LAYER_LIST = AdbCommand("dumpsys SurfaceFlinger --list")
LATENCY_CLEAR = AdbCommand("dumpsys SurfaceFlinger --latency-clear")
LATENCY = AdbCommand("dumpsys SurfaceFlinger --latency")
OVR_START = AdbCommand("am start omms://app")
OVR_CSV_OFF = broadcast("DISABLE_CSV")


def documented_shell_commands() -> list[str]:
    """Exact commands the docs quote. Plain `adb`, no serial override."""
    commands = [
        PIDOF.shell,
        OVR_START.shell,
        *(command.shell for command in CAPTURE_SETUP),
        LAYER_LIST.shell,
        LATENCY_CLEAR.shell,
        LATENCY.shell,
        f"adb pull {OVR_CSV_DIR}/<file>.csv",
        OVR_CSV_OFF.shell,
    ]
    return commands


@dataclass(frozen=True)
class SurfaceFlingerReport:
    periods_ns: tuple[int, ...]
    samples: int
    frames: int
    refresh_hz: float | None
    average_frame_time_ms: float | None
    worst_frame_time_ms: float | None
    dropped_frames: int | None
    note: str | None


@dataclass(frozen=True)
class OvrReport:
    rows: int
    headers: tuple[str, ...]
    missing: tuple[str, ...]
    display_refresh_hz: tuple[float, ...]
    average_fps: float | None
    stale_frame_count_sum: float | None
    stale_frame_count_max: float | None
    consecutive_stale_max: float | None
    early_frame_count_sum: float | None
    app_gpu_time_ms_avg: float | None
    app_gpu_time_ms_worst: float | None
    cpu_utilization_pct_avg: float | None
    gpu_utilization_pct_avg: float | None
    foveation_levels: tuple[float, ...]
    timestamp_span_s: float | None
    note: str | None


def _is_digits(token: str) -> bool:
    # isdigit() alone also takes "²" and "③", which int() then refuses.
    return token.isascii() and token.isdigit()


def _median(values: list[int]) -> int:
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def parse_surfaceflinger(text: str) -> SurfaceFlingerReport:
    """Merge one or more `--latency` dumps.

    Each dump starts with the refresh period in nanoseconds, then up to 127
    rows of desiredPresentTime, actualPresentTime, frameReadyTime. Rows with
    no present timestamp yet (0 or INT64_MAX) are skipped. Repeated polls
    overlap, so frames are kept once, keyed by actualPresentTime.

    A dropped frame is a refresh interval in which no new frame was
    presented: round(delta / period) - 1, with half-periods rounded away
    from zero via integer arithmetic. That count is not OVR's stale-frame
    counter. GPU time and CPU time are not in this dump.
    """
    periods: list[int] = []
    frames: dict[int, None] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) not in (1, 3) or not all(_is_digits(part) for part in parts):
            continue
        # Only the period or actual-present timestamp is used. Bound its
        # decimal length before int() so a malformed line can't abort the dump.
        digits = (parts[0] if len(parts) == 1 else parts[1]).lstrip("0")
        if not digits or len(digits) > 19:  # INT64_MAX has 19 digits.
            continue
        value = int(digits)
        if value >= INT64_MAX:
            continue
        if len(parts) == 1:
            periods.append(value)
        else:
            frames[value] = None

    presents = sorted(frames)
    deltas = [cur - prev for prev, cur in zip(presents, presents[1:]) if cur > prev]
    average_ms = (sum(deltas) / len(deltas)) / 1_000_000 if deltas else None
    worst_ms = max(deltas) / 1_000_000 if deltas else None

    note = None
    refresh_hz = None
    dropped: int | None = None
    if not periods:
        note = "no refresh period in the dump"
    else:
        # Compare the full range, not the first poll, against the 0.5% tolerance.
        shortest = min(periods)
        if (max(periods) - shortest) * 200 >= shortest:
            listed = " ".join(str(period) for period in sorted(set(periods)))
            note = "refresh period changed during the capture: " + listed
        else:
            period = _median(periods)
            refresh_hz = 1_000_000_000 / period
            if deltas:
                dropped = 0
                for delta in deltas:
                    missed = ((delta + period // 2) // period) - 1
                    if missed > 0:
                        dropped += missed

    return SurfaceFlingerReport(
        periods_ns=tuple(periods),
        samples=len(periods),
        frames=len(presents),
        refresh_hz=refresh_hz,
        average_frame_time_ms=average_ms,
        worst_frame_time_ms=worst_ms,
        dropped_frames=dropped,
        note=note,
    )


def _normalize_header(header: str) -> str | None:
    text = header.strip().lower()
    timestamp = re.fullmatch(
        r"time(?:stamp)?\s*\(\s*(ms|milliseconds|s|seconds)\s*\)", text
    )
    if timestamp:
        unit = "ms" if timestamp[1].startswith("m") else "s"
        return f"timestamp_{unit}"
    if re.fullmatch(
        r"app[^a-z0-9()]+gpu[^a-z0-9()]+time\s*\(\s*(?:ms|milliseconds)\s*\)", text
    ):
        return "app_gpu_time_ms"
    if re.fullmatch(
        r"app[^a-z0-9()]+gpu[^a-z0-9()]+time\s*\(\s*(?:us|μs|µs|microseconds)\s*\)",
        text,
    ):
        return "app_gpu_time_microseconds"
    text = text.replace("μ", "u").replace("µ", "u")
    stripped = re.sub(r"\(.*?\)|\(.*$", "", text, flags=re.S)
    normalized = re.sub(r"[^a-z0-9]+", "_", stripped).strip("_")
    canonical = HEADER_ALIASES.get(normalized, normalized)
    # Exact parenthetical units were handled above. Ignore other parenthetical
    # timestamp and GPU-time headers: normalizing their punctuation can make
    # an ambiguous label like 'Timestamp (ms?)' look like a known metric.
    if ("(" in text or ")" in text) and canonical in {
        "timestamp",
        "timestamp_ms",
        "timestamp_s",
        "app_gpu_time_ms",
        "app_gpu_time_microseconds",
    }:
        return None
    return canonical


def _float_cell(raw: str | None) -> float | None:
    if raw is None:
        return None
    text = raw.strip()
    if not text or text.lower() in {"na", "n/a", "null", "-"}:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    # float() reads "nan" and "inf" too. One of either in a column would
    # replace that column's average with itself.
    return value if math.isfinite(value) else None


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def _timestamp_span_s(stamps: list[float], *, unit: str | None) -> float | None:
    """Infer units from the sample interval only for unlabeled timestamps."""
    ordered = sorted(stamps)
    if len(ordered) < 2 or ordered[0] == ordered[-1]:
        return None
    total = ordered[-1] - ordered[0]
    if unit is None:
        deltas = sorted(b - a for a, b in zip(ordered, ordered[1:]) if b > a)
        unit = "ms" if deltas[len(deltas) // 2] >= 50 else "s"
    return total / 1000.0 if unit == "ms" else total


def _is_nonblank_row(row: list[str]) -> bool:
    return any(field.strip() for field in row)


def parse_ovr_csv(text: str) -> OvrReport:
    """Read an OVR Metrics Tool CSV.

    Unknown headers are left unused rather than mapped to a nearby column.
    If multiple columns map to the same metric, the first wins.
    App GPU time is reported in milliseconds, with unlabeled values treated
    as microseconds. There is no app CPU time column to convert.
    """
    sample = text.lstrip("\ufeff")
    # newline="" is what the csv module asks for: it finds the row ends
    # itself, and without it a carriage return on its own is an error.
    reader = csv.reader(io.StringIO(sample, newline=""))
    # Ignore blank records before the header as well as among the data rows.
    fieldnames = next((row for row in reader if _is_nonblank_row(row)), [])
    index: dict[str, int] = {}
    timestamp_unit = None
    gpu_units_per_ms = 1000
    for column, original in enumerate(fieldnames):
        key = _normalize_header(original)
        if key is None:
            continue
        if key in {"timestamp_ms", "timestamp_s"}:
            if "timestamp" not in index:
                timestamp_unit = key.removeprefix("timestamp_")
            key = "timestamp"
        if key == "app_gpu_time_ms":
            key = "app_gpu_time_microseconds"
            if key not in index:
                gpu_units_per_ms = 1
        index.setdefault(key, column)

    wanted = {
        "display_refresh_rate": [],
        "average_frame_rate": [],
        "stale_frame_count": [],
        "stale_frames_consecutive": [],
        "early_frame_count": [],
        "app_gpu_time_microseconds": [],
        "cpu_utilization_percentage": [],
        "gpu_utilization_percentage": [],
        "foveation_level": [],
        "timestamp": [],
    }
    rows = 0
    for row in reader:
        if not _is_nonblank_row(row):
            continue
        rows += 1
        for key, bucket in wanted.items():
            column = index.get(key)
            if column is None or column >= len(row):
                continue
            value = _float_cell(row[column])
            if value is not None:
                bucket.append(value)

    required = (
        "display_refresh_rate",
        "average_frame_rate",
        "stale_frame_count",
        "app_gpu_time_microseconds",
        "cpu_utilization_percentage",
        "gpu_utilization_percentage",
    )
    missing = tuple(key for key in required if key not in index)
    note = None
    if rows == 0:
        note = "csv had no data rows"
    elif missing:
        note = "csv is missing columns: " + ",".join(missing)

    gpu = wanted["app_gpu_time_microseconds"]
    stale = wanted["stale_frame_count"]
    return OvrReport(
        rows=rows,
        headers=tuple(fieldnames),
        missing=missing,
        display_refresh_hz=tuple(
            sorted({round(value, 2) for value in wanted["display_refresh_rate"]})
        ),
        average_fps=_mean(wanted["average_frame_rate"]),
        stale_frame_count_sum=sum(stale) if stale else None,
        stale_frame_count_max=max(stale) if stale else None,
        consecutive_stale_max=(
            max(wanted["stale_frames_consecutive"])
            if wanted["stale_frames_consecutive"]
            else None
        ),
        early_frame_count_sum=(
            sum(wanted["early_frame_count"]) if wanted["early_frame_count"] else None
        ),
        app_gpu_time_ms_avg=_mean(gpu) / gpu_units_per_ms if gpu else None,
        app_gpu_time_ms_worst=max(gpu) / gpu_units_per_ms if gpu else None,
        cpu_utilization_pct_avg=_mean(wanted["cpu_utilization_percentage"]),
        gpu_utilization_pct_avg=_mean(wanted["gpu_utilization_percentage"]),
        foveation_levels=tuple(
            sorted({round(value, 2) for value in wanted["foveation_level"]})
        ),
        timestamp_span_s=_timestamp_span_s(wanted["timestamp"], unit=timestamp_unit),
        note=note,
    )


def _hz(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return "unavailable"
    rounded = round(value, 2)
    if abs(rounded - round(rounded)) < 1e-9:
        return str(int(round(rounded)))
    return f"{rounded:.2f}".rstrip("0").rstrip(".")


def _ms(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return "unavailable"
    return f"{value:.3f}"


def _count(value: float | int | None) -> str:
    if value is None or not math.isfinite(value):
        return "unavailable"
    number = float(value)
    if abs(number - round(number)) < 1e-6:
        return str(int(round(number)))
    return f"{number:.3f}"


def _hz_list(values: tuple[float, ...]) -> str:
    if not values:
        return "unavailable"
    return ",".join(_hz(value) for value in values)


def format_summary(
    surface: SurfaceFlingerReport | None,
    ovr: OvrReport | None,
    layer: str,
    warnings: tuple[str, ...] = (),
) -> str:
    lines = [
        "# Parsed capture. Copy measured values into the README frame-budget",
        "# table with the device name and the date. This file is not the baseline.",
        "# refresh rate: ovr.display_refresh_hz, otherwise surfaceflinger.refresh_hz",
        "# avg frame time: surfaceflinger.average_frame_time_ms",
        "# worst frame time: surfaceflinger.worst_frame_time_ms",
        "# dropped / stale frames: surfaceflinger.dropped_frames and ovr.stale_frame_count_sum",
        "# GPU time: ovr.app_gpu_time_ms_avg and ovr.app_gpu_time_ms_worst",
        "# CPU time: ovr.app_cpu_time_ms",
        "# App CPU time in milliseconds is not a column these tools record.",
        "# cpu_utilization_pct is utilization, not CPU time. Leave the README CPU cell as —.",
    ]
    if (
        ovr is not None
        and ovr.foveation_levels
        and any(level != 0 for level in ovr.foveation_levels)
    ):
        warnings = warnings + (
            "OVR Metrics recorded foveation_level other than 0. This sample is not the shipping baseline.",
        )
    for warning in warnings:
        lines.append("warning=" + warning)
    if surface is None:
        lines.append("surfaceflinger.note=no surfaceflinger dump")
        lines.append("surfaceflinger.layer=" + layer)
        for key in (
            "refresh_hz",
            "frames",
            "samples",
            "average_frame_time_ms",
            "worst_frame_time_ms",
            "dropped_frames",
        ):
            lines.append(f"surfaceflinger.{key}=unavailable")
    else:
        if surface.note:
            lines.append("surfaceflinger.note=" + surface.note)
        lines.append("surfaceflinger.layer=" + layer)
        lines.append("surfaceflinger.samples=" + str(surface.samples))
        if surface.samples > 1:
            lines.append(
                "# surfaceflinger samples were merged by actualPresentTime; "
                "overlapping polls are counted once"
            )
        lines.append("surfaceflinger.frames=" + str(surface.frames))
        lines.append("surfaceflinger.refresh_hz=" + _hz(surface.refresh_hz))
        lines.append(
            "surfaceflinger.average_frame_time_ms=" + _ms(surface.average_frame_time_ms)
        )
        lines.append(
            "surfaceflinger.worst_frame_time_ms=" + _ms(surface.worst_frame_time_ms)
        )
        lines.append("surfaceflinger.dropped_frames=" + _count(surface.dropped_frames))
    lines.append("surfaceflinger.gpu_time_ms=unavailable")
    lines.append("surfaceflinger.cpu_time_ms=unavailable")

    if ovr is None:
        lines.append("ovr.note=no csv")
        lines.append("ovr.rows=unavailable")
        for key in (
            "timestamp_span_s",
            "display_refresh_hz",
            "average_frame_rate",
            "stale_frame_count_sum",
            "stale_frame_count_max",
            "consecutive_stale_max",
            "early_frame_count_sum",
            "app_gpu_time_ms_avg",
            "app_gpu_time_ms_worst",
            "cpu_utilization_pct_avg",
            "gpu_utilization_pct_avg",
            "foveation_level",
        ):
            lines.append(f"ovr.{key}=unavailable")
    else:
        if ovr.note:
            lines.append("ovr.note=" + ovr.note)
        lines.append("ovr.rows=" + str(ovr.rows))
        lines.append("ovr.timestamp_span_s=" + _ms(ovr.timestamp_span_s))
        lines.append("ovr.display_refresh_hz=" + _hz_list(ovr.display_refresh_hz))
        lines.append("ovr.average_frame_rate=" + _ms(ovr.average_fps))
        lines.append("ovr.stale_frame_count_sum=" + _count(ovr.stale_frame_count_sum))
        lines.append("ovr.stale_frame_count_max=" + _count(ovr.stale_frame_count_max))
        lines.append("ovr.consecutive_stale_max=" + _count(ovr.consecutive_stale_max))
        lines.append("ovr.early_frame_count_sum=" + _count(ovr.early_frame_count_sum))
        lines.append("ovr.app_gpu_time_ms_avg=" + _ms(ovr.app_gpu_time_ms_avg))
        lines.append("ovr.app_gpu_time_ms_worst=" + _ms(ovr.app_gpu_time_ms_worst))
        lines.append(
            "ovr.cpu_utilization_pct_avg=" + _count(ovr.cpu_utilization_pct_avg)
        )
        lines.append(
            "ovr.gpu_utilization_pct_avg=" + _count(ovr.gpu_utilization_pct_avg)
        )
        lines.append("ovr.foveation_level=" + _hz_list(ovr.foveation_levels))
        if ovr.headers:
            # CSV headers can span lines; the summary uses one field per line.
            headers = ",".join(ovr.headers).replace("\\", "\\\\")
            headers = headers.replace("\r", r"\r").replace("\n", r"\n")
            lines.append("ovr.headers=" + headers)
    lines.append("ovr.app_cpu_time_ms=unavailable")
    return "\n".join(lines) + "\n"


def _package_pattern() -> re.Pattern[str]:
    return re.compile(rf"(?<![A-Za-z0-9_.]){re.escape(PACKAGE)}(?![A-Za-z0-9_.])")


def select_layer(list_text: str) -> str | None:
    """Pick the app's SurfaceFlinger layer, preferring a SurfaceView."""
    pattern = _package_pattern()
    matches = []
    for raw in list_text.splitlines():
        line = raw.strip()
        if pattern.search(line):
            matches.append(line)
    if not matches:
        return None
    views = [line for line in matches if "SurfaceView" in line]
    return views[0] if views else matches[0]


def parse_devices(text: str) -> list[str]:
    """Serials in the `device` state. Unauthorized and offline are skipped."""
    serials = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("List of devices"):
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            serials.append(parts[0])
    return serials


def device_error(serials: list[str], target: str) -> str | None:
    if target:
        if target not in serials:
            return f"ADB_TARGET={target} is not a ready device in `adb devices`"
        return None
    if len(serials) == 1:
        return None
    if not serials:
        return "no adb device is connected"
    return "more than one adb device is connected; set ADB_TARGET to the serial"


def _last_setting(pattern: str, text: str) -> re.Match[str] | None:
    matches = list(re.finditer(pattern, text, re.MULTILINE))
    return matches[-1] if matches else None


def _section_text(project_text: str, section: str) -> str:
    """Return the combined body of `section`, or `project_text` if headerless."""
    headers = list(
        re.finditer(
            r"^[ \t]*\[([^\[\]\r\n]+)\][ \t]*(?:;.*)?\r?$", project_text, re.MULTILINE
        )
    )
    if not headers:
        return project_text
    chunks: list[str] = []
    for idx, header in enumerate(headers):
        if header.group(1).strip() != section:
            continue
        start = header.end()
        end = headers[idx + 1].start() if idx + 1 < len(headers) else len(project_text)
        chunks.append(project_text[start:end])
    return "\n".join(chunks)


def shipping_warnings(project_text: str) -> tuple[str, ...]:
    """Flag a local project.godot that is not the shipping renderer."""
    warnings = []
    xr_text = _section_text(project_text, "xr")
    rendering_text = _section_text(project_text, "rendering")
    # Godot's ConfigFile applies the last assignment when a key repeats.
    foveation = _last_setting(
        r"^[ \t]*openxr/foveation_level[ \t]*=[ \t]*([^\s;]+)[ \t]*(?:;.*)?\r?$",
        xr_text,
    )
    if foveation is None:
        warnings.append(
            "project.godot has no xr/openxr/foveation_level. The shipping value is 0."
        )
    elif foveation.group(1) != "0":
        warnings.append(
            "project.godot has xr/openxr/foveation_level="
            + foveation.group(1)
            + ". The shipping baseline is 0 (level 2 is a black view on a Quest Pro)."
        )
    dynamic = _last_setting(
        r"^[ \t]*openxr/foveation_dynamic[ \t]*=[ \t]*([^\s;]+)[ \t]*(?:;.*)?\r?$",
        xr_text,
    )
    if dynamic is not None and dynamic.group(1) != "false":
        warnings.append(
            "project.godot has xr/openxr/foveation_dynamic="
            + dynamic.group(1)
            + ". The shipping baseline is false."
        )
    vrs = _last_setting(
        r"^[ \t]*vrs/mode[ \t]*=[ \t]*([^\s;]+)[ \t]*(?:;.*)?\r?$",
        rendering_text,
    )
    if vrs is not None and vrs.group(1) != "0":
        warnings.append(
            "project.godot has rendering/vrs/mode="
            + vrs.group(1)
            + ". The shipping baseline has VRS disabled (0)."
        )
    for key in ("renderer/rendering_method", "renderer/rendering_method.mobile"):
        method = _last_setting(
            rf'^[ \t]*{re.escape(key)}[ \t]*=[ \t]*"([^"]*)"[ \t]*(?:;.*)?\r?$',
            rendering_text,
        )
        if method is not None and method.group(1) != "mobile":
            warnings.append(
                f'{key} is "' + method.group(1) + '". The shipping renderer is mobile.'
            )
    return tuple(warnings)


def summarize_dir(path: Path, project_text: str | None = None) -> str:
    # errors="replace" on the capture files: a pull that was cut short or
    # was never text still gets a summary of whatever lines survive, and the
    # parsers below already skip a line they cannot read.
    latency_path = path / "surfaceflinger-latency.txt"
    surface = (
        parse_surfaceflinger(latency_path.read_text(errors="replace"))
        if latency_path.is_file()
        else None
    )
    csv_path = path / "ovr-metrics.csv"
    ovr = (
        parse_ovr_csv(csv_path.read_text(errors="replace"))
        if csv_path.is_file() and csv_path.stat().st_size
        else None
    )
    layer_path = path / "surfaceflinger-layer.txt"
    if layer_path.is_file():
        layer = layer_path.read_text(errors="replace").strip() or "unspecified"
    else:
        layer = "unspecified"
    if project_text is None and (ROOT / "project.godot").is_file():
        project_text = (ROOT / "project.godot").read_text()
    warnings = shipping_warnings(project_text) if project_text is not None else ()
    return format_summary(surface, ovr, layer, warnings)


def adb_prefix() -> list[str]:
    target = os.environ.get("ADB_TARGET", "").strip()
    if target:
        return ["adb", "-s", target]
    return ["adb"]


def _display(command: AdbCommand) -> str:
    target = os.environ.get("ADB_TARGET", "").strip()
    prefix = "adb" if not target else "adb -s " + shlex.quote(target)
    return prefix + " shell " + command.remote


def _run(args: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        adb_prefix() + args,
        check=False,
        text=True,
        capture_output=True,
        timeout=timeout,
    )


def _run_shell(
    command: AdbCommand, timeout: float = 20
) -> subprocess.CompletedProcess[str]:
    return _run(["shell", command.remote], timeout)


def _newest_csv() -> tuple[str | None, str]:
    try:
        listing = _run_shell(
            AdbCommand(f"find {shlex.quote(OVR_CSV_DIR)} -name '*.csv' -type f")
        )
    except subprocess.TimeoutExpired:
        return None, "find timed out"
    detail = (listing.stdout or "") + (listing.stderr or "")
    if listing.returncode != 0:
        return None, detail or "find failed"
    paths = [
        line.strip()
        for line in listing.stdout.splitlines()
        if line.strip().endswith(".csv")
    ]
    if not paths:
        return None, detail or "no csv files"
    newest = None
    newest_mtime = -1
    notes = [detail]
    for remote in paths:
        try:
            stamped = _run_shell(AdbCommand("stat -c %Y " + shlex.quote(remote)))
        except subprocess.TimeoutExpired:
            notes.append(f"stat timed out for {remote}")
            continue
        notes.append(stamped.stdout)
        notes.append(stamped.stderr)
        if stamped.returncode != 0:
            continue
        try:
            mtime = int(stamped.stdout.strip().split()[0])
        except (ValueError, IndexError):
            continue
        if mtime >= newest_mtime:
            newest_mtime = mtime
            newest = remote
    return newest or paths[-1], "\n".join(notes)


def capture(seconds: float) -> int:
    if not math.isfinite(seconds) or seconds <= 0 or seconds > MAX_SECONDS:
        print(
            f"seconds must be greater than 0 and at most {MAX_SECONDS:g}",
            file=sys.stderr,
        )
        return 2
    target = os.environ.get("ADB_TARGET", "").strip()
    try:
        devices = _run(["devices"], timeout=10)
    except FileNotFoundError:
        print("adb is not on PATH", file=sys.stderr)
        return 2
    except subprocess.TimeoutExpired:
        print("adb devices timed out", file=sys.stderr)
        return 2
    error = device_error(parse_devices(devices.stdout), target)
    if error:
        print(error, file=sys.stderr)
        print("Commands: docs/frame-budget.md", file=sys.stderr)
        return 2

    try:
        running = _run_shell(PIDOF)
    except subprocess.TimeoutExpired:
        print("adb shell pidof timed out", file=sys.stderr)
        return 2
    if running.returncode != 0 or not running.stdout.strip():
        print("Paddle Quest is not running on the device.", file=sys.stderr)
        print(
            "Start a rally, then run this again while the rally is still going.",
            file=sys.stderr,
        )
        print("Launch with: just run", file=sys.stderr)
        return 2

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = ROOT / "build" / "frame-budget" / stamp
    out.mkdir(parents=True)
    print(f"writing {out}")

    setup_log = []
    for command in CAPTURE_SETUP:
        print(_display(command), flush=True)
        try:
            result = _run_shell(command)
        except subprocess.TimeoutExpired:
            setup_log.append(command.remote + "\nTIMEOUT\n")
            continue
        setup_log.append(
            "$ "
            + command.remote
            + "\n"
            + result.stdout
            + result.stderr
            + f"\nexit={result.returncode}\n"
        )
    (out / "ovr-setup.txt").write_text("".join(setup_log))
    (out / "commands.txt").write_text(
        "\n".join(
            [
                _display(PIDOF),
                *(_display(command) for command in CAPTURE_SETUP),
                _display(LAYER_LIST),
                _display(LATENCY_CLEAR),
                _display(LATENCY)
                + " [layer argument added when --list has the package]",
            ]
        )
        + "\n"
    )

    try:
        listed = _run_shell(LAYER_LIST)
    except subprocess.TimeoutExpired:
        (out / "surfaceflinger-layers.txt").write_text("TIMEOUT\n")
        layer = None
    else:
        (out / "surfaceflinger-layers.txt").write_text(listed.stdout + listed.stderr)
        layer = select_layer(listed.stdout)
    (out / "surfaceflinger-layer.txt").write_text((layer or "not-found") + "\n")
    if layer:
        print(f"surfaceflinger layer: {layer}")
    else:
        print(
            "package was not in `dumpsys SurfaceFlinger --list`; dumping without a layer name"
        )

    try:
        _run_shell(LATENCY_CLEAR)
    except subprocess.TimeoutExpired:
        print("dumpsys SurfaceFlinger --latency-clear timed out; continuing")
    chunks: list[str] = []
    started = time.monotonic()
    next_report = started
    try:
        while True:
            elapsed = time.monotonic() - started
            if elapsed >= seconds and chunks:
                break
            command = latency_command(layer)
            try:
                sample = _run_shell(command)
                text = sample.stdout or ""
                if sample.returncode != 0 and sample.stderr:
                    text += sample.stderr
                if text and not text.endswith("\n"):
                    text += "\n"
                chunks.append(text)
            except subprocess.TimeoutExpired:
                chunks.append("")
            now = time.monotonic()
            if now >= next_report:
                done = min(seconds, now - started)
                print(f"sampling {done:.0f}s / {seconds:.0f}s", flush=True)
                next_report = now + 5
            remaining = seconds - (time.monotonic() - started)
            if remaining <= 0:
                break
            time.sleep(min(SAMPLE_INTERVAL_S, remaining))
    except KeyboardInterrupt:
        print("interrupted; writing the samples collected so far")
        (out / "surfaceflinger-latency.txt").write_text("\n".join(chunks))
        _pull_and_summarize(out)
        return 130

    (out / "surfaceflinger-latency.txt").write_text("\n".join(chunks))
    return _pull_and_summarize(out)


def _pull_and_summarize(out: Path) -> int:
    remote, note = _newest_csv()
    pull_note = note
    csv_path = out / "ovr-metrics.csv"
    if remote:
        try:
            pulled = _run(["pull", remote, str(csv_path)], timeout=60)
        except subprocess.TimeoutExpired:
            pull_note += "\nadb pull timed out\n"
            if csv_path.exists():
                csv_path.unlink()
        else:
            pull_note += f"\n$ adb pull {remote}\n{pulled.stdout}{pulled.stderr}\nexit={pulled.returncode}\n"
            if pulled.returncode != 0 and csv_path.exists():
                csv_path.unlink()
    else:
        pull_note += (
            "\nNo OVR Metrics CSV. Install OVR Metrics Tool before launching the game, "
            "then enable CSV recording. The commands are in docs/frame-budget.md.\n"
        )
    (out / "ovr-pull.txt").write_text(pull_note)

    project = ROOT / "project.godot"
    project_text = project.read_text() if project.is_file() else None
    summary = summarize_dir(out, project_text)
    (out / "summary.txt").write_text(summary)
    print(summary, end="")
    print(f"summary: {out / 'summary.txt'}")
    print("Copy measured values into the README table. This did not edit the README.")
    recorded = set(summary.splitlines())
    surface_empty = (
        "surfaceflinger.frames=0" in recorded
        or "surfaceflinger.note=no surfaceflinger dump" in recorded
    )
    ovr_rows = next((line for line in recorded if line.startswith("ovr.rows=")), "")
    ovr_empty = ovr_rows in {"ovr.rows=unavailable", "ovr.rows=0"}
    if surface_empty and ovr_empty:
        return 1
    return 0


def _print_commands() -> None:
    for command in documented_shell_commands():
        print(command)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Capture or summarize a Quest frame budget."
    )
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("commands", help="print the documented adb commands")
    capture_parser = sub.add_parser("capture", help="sample a running Quest rally")
    capture_parser.add_argument("--seconds", type=float, default=60.0)
    summarize_parser = sub.add_parser("summarize", help="summarize a capture directory")
    summarize_parser.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    if args.action == "commands":
        _print_commands()
        return 0
    if args.action == "capture":
        return capture(args.seconds)
    directory = args.directory
    if not directory.is_dir():
        print(f"not a directory: {directory}", file=sys.stderr)
        return 2
    summary = summarize_dir(directory)
    sys.stdout.write(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
