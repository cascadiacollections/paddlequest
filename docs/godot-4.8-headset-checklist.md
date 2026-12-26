# Godot 4.8 headset checklist

One session covering every check that needs a headset, on the pinned
**4.8-stable** (`4.8.stable.official.6b1d9928d`). **Nothing here has been run
yet.** The last headset results in this repo are from a Quest Pro on 4.7.2.

It covers paddle latency (#2), Steam Frame grip (#3), frame budget (#4),
foveation (#5), the comfort vignette, and the jukebox cursor (#19, closed with
its headset check still open).

The order matters. The baseline comes before anything that changes a setting,
and foveation comes last because it can black out the view. With only one of
the two headsets to hand, do that headset's part.

## Before you put a headset on

Build everything first, from a clean `main`. `just setup` and `just shim` only
need running once per clone.

```bash
just setup && just shim
just build-frame

# Build B for the latency comparison: interpolation off.
sed -i 's|^common/physics_interpolation=true|common/physics_interpolation=false|' project.godot
just build-release && cp build/paddleball-release.apk build/interp-off.apk
git checkout -- project.godot

# Build A: the shipping settings.
just build-release && cp build/paddleball-release.apk build/interp-on.apk
```

- Install [OVR Metrics Tool](https://www.meta.com/experiences/ovr-metrics-tool/2372625889463779/)
  on the Quest now. Installing it later force-closes the game.
- Write down the commit, each headset's model and its OS version.
- If an install fails with `INSTALL_FAILED_UPDATE_INCOMPATIBLE`, the build on
  the headset was signed with another key, as CI's are. Run `just uninstall`
  and try again. That erases the best score and settings.

## Part 1: Quest

### 1. Launch, menu and save

```bash
adb install -r build/interp-on.apk
just log        # in a second terminal; leave it running
just run
```

- [ ] The court appears and both hands track. Not a black view with sound.
- [ ] The log says `OpenXR: foveation=0` and gives the refresh rate. Expect 90
      on a Quest Pro and 120 on a Quest 3 if the runtime offers it.
- [ ] The jukebox on the left wall shows its video, the right way up, with no
      ghosting. The court uses hole punch (`enable_hole_punch = true`), which
      the earlier Quest Pro run did not cover. You cannot point at it here:
      only the probe scene in step 5 has a cursor.
- [ ] Open the menu mid-rally and choose Resume. The ball carries on from where
      it was, and the world never locks to your head while the menu is open.
- [ ] Set a best score, turn Comfort vignette off, choose Quit, and relaunch.
      Both come back. Turn the vignette on again for step 2.

### 2. Comfort vignette

- [ ] Strafe, then move forward and back. The edges darken while you move and
      clear when you stop, with no hard ring and no visible edge to the quad.
- [ ] Both eyes match. Close one, then the other.
- [ ] Turn Snap turn off in the menu and turn smoothly. The vignette holds for
      the whole turn. Then turn Snap turn back on.
- [ ] Decide whether it is strong enough to help.

Expect it to be too faint. By the geometry in `scenes/main.tscn` (a 4 m quad,
0.5 m from the eye), the view stays clear to about 48 degrees off centre, and
is only about 12% darker at 55 degrees, near the edge of a Quest's view. If you
can hardly see it, try `inner_radius` 0.15 and `softness` 0.15 in
`shaders/vignette.gdshader`: clear to about 31 degrees, fully dark by about 50.
Those two numbers are calculated, not tested. A snap turn moves you in a single
frame, so seeing almost no vignette on one is expected.

### 3. Frame budget baseline (#4)

Still on `interp-on.apk`. Run `adb shell am start omms://app` once, return to
the game, start a rally, and then:

```bash
just frame-budget     # keep the rally going for 60 seconds
```

- [ ] The summary says `ovr.foveation_level` is 0 and lists no missing columns.
- [ ] Copy the numbers into the README table under **Measuring it**.
- [ ] On a Quest 3, note whether it held 120 Hz. If it did not, that is the case
      for setting `MAX_REFRESH_RATE` to 90 in `scripts/xr_boot.gd`.

[frame-budget.md](frame-budget.md) explains each number, and how to turn CSV
recording off again.

### 4. Paddle latency (#2)

Play a few rallies on `interp-on.apk`, then swap and repeat. Swap at least
twice. If someone else can do the installs without telling you which is which,
the answer is worth more.

```bash
adb install -r build/interp-off.apk && just run
adb install -r build/interp-on.apk && just run
```

- [ ] Swing slowly and then fast. Does the paddle feel attached to your hand, or
      does it trail? Note which build felt better, and whether you could tell.
- [ ] Watch only the ball. Is it smoother with interpolation on?

If the paddle trails, the first fix to try is setting `physics_interpolation_mode`
to Off on the Paddle node alone, which keeps the ball smooth.

### 5. Jukebox cursor

```bash
just probe     # replaces the game with the two-panel test scene
```

Use the right-hand panel, aiming with the right controller and its trigger. The
scene taps the panel itself about 12 seconds after it loads, so wait for the
video to pause before you start.

- [ ] A dot follows your aim. Point at the play button and at the ends of the
      timeline: a tap lands where the dot is, within a few pixels.
- [ ] A tap toggles playback and a drag along the timeline seeks.
- [ ] The dot disappears as soon as you aim off the panel.
- [ ] Drag off the edge with the trigger held. The status text says
      `last=CANCEL sent`, and the next tap works normally.

Afterwards, put the game back with `adb install -r build/interp-on.apk`.

### 6. Foveation, last (#5)

This uses a separate APK, **Paddle Quest Foveation Test**, which installs beside
the game. It is added by #72; until that merges, run these commands from that
pull request's branch. Its `docs/foveation-test-build.md` has the full steps,
including a prebuilt APK from CI.

```bash
just deploy-foveation-test     # can be built at your desk beforehand
```

Do not edit `foveation_level` by hand instead. On 4.8, level 2 does nothing
unless the viewport's VRS mode is XR, so you would see a normal picture with
foveation off.

Keep `just log` running and open the test build from the headset's library.

- [ ] The log says `OpenXR: foveation=2` and does **not** say
      `foveated rendering will have no effect`. Otherwise the result does not
      count, however good the picture looks.
- [ ] Is there a picture, or a black view with sound and tracking still going?
      Black is the 4.7.2 bug. Record it and stop here.
- [ ] If there is a picture, check for blockiness toward the edges of the view,
      and that the jukebox still shows its video.
- [ ] If there is a picture, record a rally and compare `ovr.app_gpu_time_ms_avg`
      with step 3. The summary warns that foveation is on; that is expected here.

```bash
FRAME_BUDGET_PACKAGE=com.cascadiacollections.paddlequest.foveationtest just frame-budget
```

## Part 2: Steam Frame

### 7. Install and launch

Follow [Valve's instructions](https://partner.steamgames.com/doc/steamframe/loadgames):
turn on Developer Mode, pair the SteamOS DevKit Client, and use Title Upload
with these values.

| Field | Value |
|---|---|
| Local Folder | a folder holding only `paddlequest.arm64` |
| Start Command | `paddlequest.arm64` |
| Runtime | Steam Linux Runtime 3.0 ARM64 (Sniper) |

- [ ] The court appears and both hands track.
- [ ] A/X and B/Y on the right controller re-serve. Menu on the right and View
      on the left both open the pause menu.
- [ ] Repeat the vignette checks from step 2.

There is no jukebox check here. The panel needs an Android WebView, and this is
a Linux build.

### 8. Paddle grip (#3)

The Frame entry in `PROFILE_GRIPS` in `scripts/paddle.gd` is a copy of the Quest
Touch numbers, so expect it to be off. Hold the controller like a paddle, change
one number at a time, then run `just build-frame` and upload again.

| If the blade sits | Change in `offset` |
|---|---|
| too far left or right | x (more is right) |
| too low or high | y (more is up; now 0.228) |
| too close or too far ahead | z (more negative is further ahead; now -0.133) |
| at the wrong angle | `tilt`, in degrees |

These directions are relative to the controller, not the room.

- [ ] The handle meets your hand, with the blade above and ahead of it.
- [ ] A gentle tap and a hard swing still send the ball at clearly different
      speeds. Moving the offset moves the point the swing is measured from.
- [ ] Write down the final `offset` and `tilt`.

### 9. Frame budget (#4)

In the Quick Access Menu, open Performance, then turn on **Record VR
Performance** ([Valve's guide](https://partner.steamgames.com/doc/steamframe/debugging)).
Keep **Show Perf Overlay In VR** off while recording. Rally for 60 seconds, then
stop. The CSV is on the headset in `/home/steamos/.local/share/Steam/logs`,
named `perfrecording-<appid>-<date>.csv`.

- [ ] Fill in the Steam Frame row of the README table, including the refresh rate.
- [ ] Play again with the overlay on and note anything yellow or red.

Foveation is not tested on Steam Frame in this session. Off Android, Godot turns
it off while 3D MSAA is on, and this project uses MSAA, so that part of #5 needs
a different build.

## Results

Fill this in as you go. An empty cell means not tested.

| # | Check | Device and OS | Result | Notes |
|---|---|---|---|---|
| 1 | Launch, menu, save | | | |
| 2 | Vignette, Quest | | | |
| 3 | Frame budget, Quest | | | |
| 4 | Paddle latency | | | |
| 5 | Jukebox cursor | | | |
| 6 | Foveation, Quest | | | |
| 7 | Launch and vignette, Frame | | | |
| 8 | Paddle grip | | | |
| 9 | Frame budget, Frame | | | |

Then update the README: **Frame pacing** for #2, **Per-device grip offsets** for
#3, **Measuring it** for #4 and #5, **Comfort** for the vignette, and the
jukebox's **Still unproven** paragraph for the cursor.
