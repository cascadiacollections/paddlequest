# Frame budget baseline

Issue #4. No rally frame budget has been recorded. This is how to capture
one on a Quest, and which numbers to write down for Steam Frame once a
build is running there. The table below is empty on purpose. Fill it from
a capture. Do not invent the cells, and do not copy the jukebox probe
(`FPS=90/90`, `Stale=0`) into it. That probe is a different scene.

The capture does not edit `project.godot`. Shipping settings stay as they
are, including the mobile renderer and `xr/openxr/foveation_level=0`.
Level 2 renders a black view on a Quest Pro with Godot 4.7.2 while audio
and tracking continue (issue #5). Selecting the `foveation_level` column
in OVR Metrics Tool only records the runtime value. It does not turn
foveation on.

Godot is pinned at 4.8. The level 2 result above is from 4.7.2 and has not
been re-checked on 4.8.

## Numbers to record

One continuous rally of about 60 seconds, per device:

| Column | What to write |
|---|---|
| Refresh rate | Display rate the compositor ran |
| Avg frame time | Mean time between presented frames |
| Worst frame time | Longest gap between presented frames |
| Dropped / stale frames | Frames the compositor reused or skipped |
| GPU time | App GPU time for a frame, when the tool reports it |
| CPU time | App CPU time for a frame, when the tool reports it |

OVR Metrics Tool reports app GPU time and CPU utilization. It does not
report app CPU time in milliseconds. SurfaceFlinger reports present
intervals and missed refreshes. It does not split GPU and CPU. Leave a
cell as — when that capture did not measure it. CPU utilization is not
CPU time.

## Placeholder

The same table is in the README under **Measuring it**. That copy is the
one to update after a capture, with the device name (Quest 3, Quest 3S, or
Quest Pro, or Steam Frame) and the date. Both rows are unmeasured.

| Device | Date | Refresh rate | Avg frame time | Worst frame time | Dropped / stale frames | GPU time | CPU time |
|---|---|---|---|---|---|---|---|
| Quest | — | — | — | — | — | — | — |
| Steam Frame | — | — | — | — | — | — | — |

## Quest

Install [OVR Metrics Tool](https://www.meta.com/experiences/ovr-metrics-tool/2372625889463779/)
from the Horizon Store **before** launching Paddle Quest. Installing it
while the game is running force-closes the game. Opening the tool's UI
leaves the game, so do that before the rally too.

Connect the headset (`just devices`). With both USB and Wi-Fi connected,
set `ADB_TARGET` the same way `just deploy` does. Start a rally, then:

```bash
just frame-budget
```

That samples for 60 seconds. `just frame-budget 30` samples for 30 instead.
The game has to already be in the rally; the recipe does not launch it.
Output lands in `build/frame-budget/<utc>/summary.txt`. Copy the measured
lines into the README table. The recipe does not edit the README.

`just frame-budget-commands` prints the commands below. It does not need a
headset.

### Commands

One-time, before the rally. This opens the OVR Metrics Tool UI:

```bash
adb shell am start omms://app
```

Then, with the rally already running, `just frame-budget` runs:

```bash
adb shell pidof com.cascadiacollections.paddlequest
adb shell am broadcast -n com.oculus.ovrmonitormetricsservice/.SettingsBroadcastReceiver -a com.oculus.ovrmonitormetricsservice.DISABLE_OVERLAY
adb shell am broadcast -n com.oculus.ovrmonitormetricsservice/.SettingsBroadcastReceiver -a com.oculus.ovrmonitormetricsservice.ENABLE_CSV
adb shell am broadcast -n com.oculus.ovrmonitormetricsservice/.SettingsBroadcastReceiver -a com.oculus.ovrmonitormetricsservice.ENABLE_STAT --es stat display_refresh_rate
adb shell am broadcast -n com.oculus.ovrmonitormetricsservice/.SettingsBroadcastReceiver -a com.oculus.ovrmonitormetricsservice.ENABLE_STAT --es stat average_frame_rate
adb shell am broadcast -n com.oculus.ovrmonitormetricsservice/.SettingsBroadcastReceiver -a com.oculus.ovrmonitormetricsservice.ENABLE_STAT --es stat stale_frame_count
adb shell am broadcast -n com.oculus.ovrmonitormetricsservice/.SettingsBroadcastReceiver -a com.oculus.ovrmonitormetricsservice.ENABLE_STAT --es stat stale_frames_consecutive
adb shell am broadcast -n com.oculus.ovrmonitormetricsservice/.SettingsBroadcastReceiver -a com.oculus.ovrmonitormetricsservice.ENABLE_STAT --es stat early_frame_count
adb shell am broadcast -n com.oculus.ovrmonitormetricsservice/.SettingsBroadcastReceiver -a com.oculus.ovrmonitormetricsservice.ENABLE_STAT --es stat app_gpu_time_microseconds
adb shell am broadcast -n com.oculus.ovrmonitormetricsservice/.SettingsBroadcastReceiver -a com.oculus.ovrmonitormetricsservice.ENABLE_STAT --es stat cpu_utilization_percentage
adb shell am broadcast -n com.oculus.ovrmonitormetricsservice/.SettingsBroadcastReceiver -a com.oculus.ovrmonitormetricsservice.ENABLE_STAT --es stat gpu_utilization_percentage
adb shell am broadcast -n com.oculus.ovrmonitormetricsservice/.SettingsBroadcastReceiver -a com.oculus.ovrmonitormetricsservice.ENABLE_STAT --es stat foveation_level
adb shell dumpsys SurfaceFlinger --list
adb shell dumpsys SurfaceFlinger --latency-clear
adb shell dumpsys SurfaceFlinger --latency
```

When `--list` contains `com.cascadiacollections.paddlequest`, the latency
command gains that layer as its last argument (a `SurfaceView[...]` line
wins over a background layer). The bare command above is the fallback, and
it is what a one-shot dump looks like. The summary names the layer it
actually used.

After the window, the newest CSV under this directory is pulled. `<file>.csv`
stands in for that name:

```bash
adb pull /sdcard/Android/data/com.oculus.ovrmonitormetricsservice/files/CapturedMetrics/<file>.csv
```

CSV recording stays on. Turn it off when you are done:

```bash
adb shell am broadcast -n com.oculus.ovrmonitormetricsservice/.SettingsBroadcastReceiver -a com.oculus.ovrmonitormetricsservice.DISABLE_CSV
```

These are the broadcasts Meta documents for OVR Metrics Tool (report mode
and the stat keys). `ENABLE_STAT` selects a column. The overlay is turned
off for the sample so the HUD is not in the frame time. `Basic` in the
tool's UI does not include `display_refresh_rate`; the broadcast selects
it. If `summary.txt` says a column is missing, the CSV on the device was
recorded without that stat. Select it and sample again.

### Why the recipe polls

`dumpsys SurfaceFlinger --latency` prints the refresh period, then the last
127 frames: `desiredPresentTime`, `actualPresentTime`, `frameReadyTime`, in
nanoseconds. At 90 Hz that ring is about 1.4 seconds. At 120 Hz it is about
a second. At 144 Hz it is under a second. One dump after a 60 second rally
is only the tail.

The recipe clears the ring, then dumps every 0.5 seconds and merges rows by
`actualPresentTime`, so overlapping polls are not double-counted. Re-run a
saved directory with:

```bash
python3 tools/frame_budget.py summarize build/frame-budget/<stamp>
```

### How to read the summary

`summary.txt` is a parse of the files just captured. It is not a baseline
until those values are copied into the README with the device and the date.

| README column | Summary line |
|---|---|
| Refresh rate | `ovr.display_refresh_hz`, otherwise `surfaceflinger.refresh_hz` |
| Avg frame time | `surfaceflinger.average_frame_time_ms` |
| Worst frame time | `surfaceflinger.worst_frame_time_ms` |
| Dropped / stale frames | `surfaceflinger.dropped_frames` and `ovr.stale_frame_count_sum`, each labeled |
| GPU time | `ovr.app_gpu_time_ms_avg` and `ovr.app_gpu_time_ms_worst` |
| CPU time | `ovr.app_cpu_time_ms` |

`surfaceflinger.dropped_frames` counts refresh intervals where no new frame
was presented. `ovr.stale_frame_count_sum` is OVR Metrics Tool's stale-frame
counter, summed across CSV rows. Those rows are periodic samples, not
individual frames; `ovr.timestamp_span_s` is the span they cover. The two
counters are different. A steady SurfaceFlinger cadence can sit next to a
non-zero stale count, because a stale frame is the previous frame reused on
time. Write both, labeled.

`ovr.app_gpu_time_*` is `app_gpu_time_microseconds` converted to
milliseconds. `ovr.cpu_utilization_pct_avg` is utilization of the worst
core, not frame CPU time. Leave the CPU time cell as — while
`ovr.app_cpu_time_ms=unavailable`.

On a Quest the eye buffers go through the runtime compositor. SurfaceFlinger
describes the app's Android window, which may not be that eye buffer. Keep
the OVR numbers beside it, and keep the layer name from the summary so a
later reader can see which window was dumped.

`ovr.foveation_level` should be `0` for a shipping baseline. A warning in
the summary means this sample is not that baseline.

## Steam Frame

`just build-frame` produces the arm64 binary. The commands on this page read
Quest tools and do not apply to it. SteamVR's own recorder does: see step 9
of [the headset checklist](godot-4.8-headset-checklist.md). Write the same
columns in the Steam Frame row.
Until that session exists, the row stays —.
