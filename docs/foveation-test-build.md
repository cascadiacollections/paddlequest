# Foveation test build

Issue #5. A Quest APK with foveation level 2, for finding out on a headset
whether the black view from Godot 4.7.2 is still there on 4.8. **Nobody has
run it on a headset yet.** The game itself still ships with
`xr/openxr/foveation_level=0`.

## What differs from the game

| | Game | Test build |
|---|---|---|
| `xr/openxr/foveation_level` | 0 | 2 |
| `rendering/vrs/mode` | 0 (disabled) | 2 (XR) |
| Package | `com.cascadiacollections.paddlequest` | `com.cascadiacollections.paddlequest.foveationtest` |
| Name in the library | Paddle Quest | Paddle Quest Foveation Test |

It installs beside the game, with its own save data. Neither replaces the
other.

The second row is there because of a change in 4.8. The engine now ignores
`foveation_level` unless the main viewport's VRS mode is XR, and logs a
warning instead. Setting level 2 alone, as was done on 4.7.2, would show a
normal picture on 4.8 with foveation off. Do not read that as a fix.

4.7.2 had no such check: it asked the runtime for subsampled swapchain images
at level 2 whatever the VRS mode was. That mismatch may be what produced the
black view, but it is a reading of the engine source, not something tested.

## Get it

From CI: open the latest **Foveation test build** run under Actions (or start
one with **Run workflow**), download `paddlequest-foveation-test-apk`, unzip
it, then:

```bash
adb uninstall com.cascadiacollections.paddlequest.foveationtest  # not on a first install
adb install paddleball-foveation-test.apk
```

Each CI run signs with a new throwaway key, so a second one will not install
over the first. The uninstall removes only the test build.

Locally, with the project's usual Android setup (`just setup`, `just shim`):

```bash
just deploy-foveation-test
```

That edits `project.godot` and `export_presets.cfg` for the length of the
export and then restores them. It refuses to start if either has uncommitted
changes.

There is no Steam Frame version. Off Android, Godot disables foveation while
3D MSAA is on, and this project uses it, so that test needs a different build.

## Check it

Watch the log while launching **Paddle Quest Foveation Test**:

```bash
adb logcat -c && adb logcat -s godot:V GodotOpenXR:V
```

1. The log should have `OpenXR: foveation=2`. If it also says
   `foveated rendering will have no effect`, foveation is off and the picture
   proves nothing.
2. Look at the court. Black with sound and tracking still running is the old
   bug. If it renders, look for blockiness toward the edges of the view, and
   open the jukebox: its panel is a composition layer, and those share
   swapchain setup with foveation.
3. If it renders, measure a rally, then the same rally in the game:

   ```bash
   FRAME_BUDGET_PACKAGE=com.cascadiacollections.paddlequest.foveationtest just frame-budget
   just frame-budget
   ```

   Compare `ovr.app_gpu_time_ms_avg`. The first summary should report
   `ovr.foveation_level=2` and warn that it is not the shipping baseline.
   Compare release builds with release builds; both APKs from CI are.

Write the result on issue #5 with the headset model, the Horizon OS version
and the commit. One good run on one headset is not enough to change the
shipping setting for the others.
