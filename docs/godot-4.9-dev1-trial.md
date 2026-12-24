# Godot 4.9 dev 1 trial

Opt-in check of this project on Godot 4.9-dev1. The editor, CI and exports
stay on the 4.8-stable pin.

## Pin

| Where | What |
|---|---|
| `.github/workflows/build.yml` | `GODOT_VERSION: 4.8` |
| `.devcontainer/Dockerfile` | `ARG GODOT_VERSION=4.8` |
| `project.godot` | `config/features` includes `4.8` |
| README requirements | Godot 4.8 (4.8-stable) with matching templates |

Nothing here bumps 4.8.

## How to run it

```bash
just trial-49
```

That is `tools/godot_49_trial.sh`. It downloads the official 4.9-dev1 editor
and export templates from `godotengine/godot-builds` into
`~/.cache/paddlequest/godot-trial`, checks them against the published
SHA-512 sums in `SHA512-SUMS.txt`, and runs import, the GUT suite, the
smoke run and both release exports on a copy of the project. With
`GODOT_TRIAL_SKIP_STABLE` unset it does the same exports on the stable pin
so the sizes are like-for-like. `ANDROID_HOME` must be set for the Quest
APK; without it the script still does the Linux arm64 export.

The script reads the stable version from the workflow and refuses to run if
the Dockerfile pin disagrees. It does not put a `godot` binary on `PATH`,
and it checks at the end that `project.godot`, `export_presets.cfg`, the
workflow and the devcontainer are unmodified.

CI: **Godot 4.9 trial** (`godot-4.9-trial.yml`, version input, default
`4.9-dev1`), `workflow_dispatch` only. It is not part of `build.yml` and
does not gate pull requests. The job is Linux-only (`ubuntu-latest`).

This trial uses the official binaries. It does not compile Godot, so it
does not check engine-build Python floors.

## 4.9-dev1 (24 Dec 2026)

`GODOT_TRIAL_TAG=4.9-dev1 bash tools/godot_49_trial.sh`, locally (JDK 21,
`ANDROID_HOME` set), after rebasing onto `origin/main` d319030. Vendors
5.1.0-stable, GUT 9.7.1. Exit 0, "trial finished clean". SHA-512
verification passed for `Godot_v4.9-dev1_linux.x86_64.zip` and
`Godot_v4.9-dev1_export_templates.tpz` against the 4.9-dev1
`SHA512-SUMS.txt`.

| | 4.8-stable | 4.9-dev1 |
|---|---|---|
| Editor | `4.8.stable.official.6b1d9928d` | `4.9.dev1.official.1d0a6fe97` |
| Template build key | `4.8.stable` | `4.9.dev1` |
| Commit in editor and template | `6b1d9928daae3867beddb1110a99468b4b09cf34` | `1d0a6fe97e8e19781f4915dafa6f745f795ce73e` |
| Imported resources | 66 | 66 |
| GUT | 18/18 scripts, 130/130 tests, 777 asserts | 18/18 scripts, 130/130 tests, 777 asserts |
| Smoke | exit 0, no script errors | exit 0, no script errors |
| `project.godot` / `export_presets.cfg` rewritten | no | no |

Template toolchain is unchanged from 4.8-stable: AGP 8.13.2, Gradle wrapper
8.14.5, compile/min/target SDK 36/24/36, build-tools 36.1.0, Java 17, NDK
29.0.14206865, `openxrVendorsVersion` `5.2.1-stable`. As on 4.8, the APK
did not take that vendors coordinate: both exports packaged the project's
`godotopenxrvendors` 5.1.0-stable (`libgodotopenxrvendors.so`
byte-identical, 3,898,192).

| Artifact | 4.8-stable | 4.9-dev1 | 4.9 − 4.8 |
|---|---:|---:|---:|
| Quest release APK | 79,175,466 | 78,453,642 | −721,824 (−0.9%) |
| Steam Frame `paddlequest.arm64` | 69,956,896 | 69,412,560 | −544,336 (−0.8%) |
| `libgodot_android.so` (in APK) | 65,168,288 | 64,438,432 | −729,856 |
| `libopenxr_loader.so` (in APK) | 1,662,216 | 1,661,048 | −1,168 |
| `linux_release.arm64` template | 68,216,816 | 67,672,176 | −544,640 |

The Steam Frame binary is a stripped aarch64 PIE (GNU/Linux 3.7.0) on both
engines.

### OpenXR 1.1.65

Godot 4.9-dev1's `thirdparty/README.md` records OpenXR 1.1.65
(GH-125104). The Android export template in this snapshot still declares
`openxrLoaderVersion: '1.1.63'`, the same coordinate 4.8-stable ships.
That matches the still-open Android follow-up GH-126804, which is not in
commit `1d0a6fe97`. The packaged `libopenxr_loader.so` is not
byte-identical to 4.8 (SHA-256 differs, 1,168 bytes smaller). Neither
`.so` contains a printable `1.1.63` or `1.1.65` string, so the APK does
not itself name the loader version. Headless smoke still fails to find an
OpenXR runtime on this machine, same as 4.8; a headset pass is what would
show whether the 1.1.65 engine loader and the 1.1.63 Android coordinate
disagree at runtime.

### `shaders/vignette.gdshader`

The comfort vignette shader imported with the rest of the project, packed
into the Quest APK as `assets/shaders/vignette.gdshader`, and the comfort
GUT cases (`test_the_vignette_starts_open_and_invisible`,
`test_the_vignette_closes_in_while_moving_and_opens_after`,
`test_the_vignette_stays_open_when_switched_off`) passed on 4.9-dev1.
Import, GUT and smoke logged no shader parse or compile error. Headless
cannot judge the headset appearance of the tunnel; `inner_radius` and
`softness` still need that pass.

### `xr_webview` Android plugin

The shim built (`assembleRelease`), the trial copy received
`XRWebView.gdap` plus `xr-webview-release.aar`, and the 4.9-dev1 Quest
export kept `plugins/XRWebView=true`. The APK dex contains
`XRWebViewBridge` (2 references, same as 4.8-stable), and the compiled
addon scripts are in the APK assets. 4.9-dev1 still accepts this v1
`.gdap` packaging. The shim Gradle build still warns that deprecated
features make it incompatible with Gradle 9.0; the build itself succeeded.

### Other log lines

- OpenXR fails to enumerate extensions and the game runs flat. Same on
  both engines; this machine has no runtime.
- `xr/openxr/extensions/hand_tracking` is missing. Same warning on both
  engines, from the vendors addon.
- Steam Frame export on both engines logs `Cannot set object script`
  while packing a GUT scene. The binary is still written.
- After the APK gradle build, both engines log `EditorSettings not
  instantiated yet` for `export/android/shutdown_adb_on_exit`. The APK
  was complete.
- 4.8-stable smoke still reports `1 resources still in use at exit` and
  leaked ObjectDB instances. The 4.9-dev1 smoke log did not.

Headless cannot boot a headset. Install a trial build, not the 4.8-stable
CI artifact, for any device pass on this snapshot.
