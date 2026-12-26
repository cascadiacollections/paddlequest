# Paddle Quest — Godot 4 VR demo for Meta Quest 3/3S

# just evaluates backticks eagerly at load, so this must not fail on a machine
# without mise - otherwise every recipe dies, including on CI and in the
# container. Falls back to whatever JAVA_HOME is already set to.
jdk := `mise where java@temurin-21 2>/dev/null || echo "${JAVA_HOME:-}"`
apk := "build/paddleball.apk"
apk_release := "build/paddleball-release.apk"
apk_foveation := "build/paddleball-foveation-test.apk"
frame_bin := "build/paddlequest.arm64"
openxr_vendors := "5.1.0-stable"
gut_version := "9.7.1"

# With both USB and Wi-Fi transports connected, adb refuses to guess. Set
# ADB_TARGET to a serial or ip:port to pick one, e.g.
#   ADB_TARGET=192.168.1.121:5555 just deploy
device := env_var_or_default("ADB_TARGET", "")
adb := if device == "" { "adb" } else { "adb -s " + device }

# Fetch the OpenXR vendors addon. It is gitignored because it is 82MB of
# prebuilt binaries for every platform; this pulls the pinned release.
setup:
    #!/usr/bin/env bash
    set -euo pipefail
    if [ -d addons/godotopenxrvendors ]; then
      echo "godotopenxrvendors already installed"; exit 0
    fi
    tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
    curl -fsSL -o "$tmp/addon.zip" \
      "https://github.com/GodotVR/godot_openxr_vendors/releases/download/{{openxr_vendors}}/godotopenxrvendorsaddon.zip"
    unzip -q "$tmp/addon.zip" -d "$tmp"
    mkdir -p addons
    cp -r "$tmp/asset/addons/godotopenxrvendors" addons/
    echo "installed godotopenxrvendors {{openxr_vendors}}"

    if [ ! -d addons/gut ]; then
      curl -fsSL -o "$tmp/gut.zip" \
        "https://github.com/bitwes/Gut/archive/refs/tags/v{{gut_version}}.zip"
      unzip -q "$tmp/gut.zip" -d "$tmp/gut"
      cp -r "$tmp/gut/Gut-{{gut_version}}/addons/gut" addons/
      echo "installed gut {{gut_version}}"
    fi

# Play flat on the desktop (mouse moves the paddle, Esc quits).
play:
    godot

# Open the project in the editor.
edit:
    godot -e

# Headless smoke test: boots the scene, runs the rally loop, exits.
check:
    godot --headless --quit-after 1200

# Regenerate the paddle mesh from tools/make_paddle.py.
paddle:
    blender --background --python tools/make_paddle.py
    @ls -lh assets/paddle.glb

# Regenerate the impact sounds from tools/make_sounds.py (stdlib only).
sounds:
    python3 tools/make_sounds.py

# Regenerate the Android launcher icons from icon.svg (stdlib only).
icons:
    python3 tools/make_icons.py

# Regression suite (GUT), headless.
test:
    godot --headless -s addons/gut/gut_cmdln.gd -gdir=res://test -gexit -gprefix=test_

# Fuzz suite: seeded random and hostile input against the tools
# (tools/fuzz_tools.py) and the game logic (test/fuzz_*.gd, under GUT). The
# seeds are fixed, so two runs of the same tree run the same cases, and a
# failure prints the seed and case number that replay it:
#   FUZZ_SEEDS=4242 FUZZ_ONLY=713 just fuzz
#   FUZZ_SCALE=20 just fuzz                  # 20 times the cases, for a long run
#   just fuzz -gselect=fuzz_ball             # one file; the rest goes to GUT
# --fixed-fps 90 makes a frame 1/90 s of game time however long it took to
# run, which is what lets a failing case be replayed, and it stops the
# engine waiting for the wall clock: a two-second rally costs 180 frames,
# not two seconds. See docs/fuzzing.md.
fuzz *gut_args:
    python3 tools/fuzz_tools.py
    godot --headless --fixed-fps 90 -s addons/gut/gut_cmdln.gd -gdir=res://test -gexit -gprefix=fuzz_ {{gut_args}}

# Opt-in Godot trial build (4.9-dev1 unless GODOT_TRIAL_TAG names another
# godot-builds tag). Downloads that editor and its matching templates into a
# cache, and does not install them over `godot` on PATH. Editor, CI and
# exports stay on the pin in build.yml and the devcontainer.
trial-49:
    bash tools/godot_49_trial.sh

# Prove the suite can fail by reintroducing the serve-sag bug.
# Restores via git rather than a temp copy: if this is interrupted mid-run,
# `git checkout -- scripts/ball.gd` always puts the tree back. An earlier
# version used a trap and left a broken file behind when it was killed.
test-mutation:
    #!/usr/bin/env bash
    set -uo pipefail
    if [ -n "$(git status --porcelain scripts/ball.gd)" ]; then
      echo "scripts/ball.gd has uncommitted changes; commit or stash first"
      exit 1
    fi
    trap 'git checkout -- scripts/ball.gd' EXIT INT TERM
    python3 - <<'EOF'
    import re
    p = "scripts/ball.gd"
    s = open(p).read()
    s = re.sub(
        r"linear_velocity = flat\.normalized\(\).*?\n\t\)\n",
        "linear_velocity = (toward - from).normalized() * serve_speed\n",
        s, flags=re.S,
    )
    open(p, "w").write(s)
    EOF
    if just test > /tmp/mutation.log 2>&1; then
      echo "MUTATION SURVIVED - the suite does not cover the serve trajectory"
      exit 1
    fi
    echo "mutation caught, suite has teeth"

# Lint and format check, the same set CI gates on. Needs
# `pip install gdtoolkit==4.5.0 ruff==0.14.0`.
lint:
    #!/usr/bin/env bash
    set -euo pipefail
    for f in scripts/*.gd test/*.gd; do
      gdparse "$f" > /dev/null || { echo "failed to parse: $f"; exit 1; }
    done
    echo "all GDScript parses"
    gdformat --check scripts/ test/
    gdlint scripts/ test/
    ruff check tools/
    ruff format --check tools/
    python3 tools/make_sounds.py --check
    python3 tools/test_make_icons.py
    python3 tools/check_cursor_page.py
    python3 tools/test_frame_budget.py
    python3 tools/test_stamp_version.py
    python3 tools/test_foveation_test_build.py

# Apply the formatters rather than just checking them.
format:
    gdformat scripts/ test/
    ruff format tools/

# Build a debug APK: bigger and slower, but carries the remote debugger.
build:
    JAVA_HOME={{jdk}} ANDROID_HOME=$HOME/Android/Sdk \
      godot --headless --export-debug "Quest" {{apk}}
    @ls -lh {{apk}}

# Build a release APK. Roughly half the size and without debug overhead;
# this is what you demo. Keystore comes from the environment so nothing
# machine-specific or secret lands in export_presets.cfg.
build-release:
    JAVA_HOME={{jdk}} ANDROID_HOME=$HOME/Android/Sdk \
      GODOT_ANDROID_KEYSTORE_RELEASE_PATH="${GODOT_ANDROID_KEYSTORE_RELEASE_PATH:-$HOME/.local/share/godot/keystores/debug.keystore}" \
      GODOT_ANDROID_KEYSTORE_RELEASE_USER="${GODOT_ANDROID_KEYSTORE_RELEASE_USER:-androiddebugkey}" \
      GODOT_ANDROID_KEYSTORE_RELEASE_PASSWORD="${GODOT_ANDROID_KEYSTORE_RELEASE_PASSWORD:-android}" \
      godot --headless --export-release "Quest" {{apk_release}}
    @ls -lh {{apk_release}}

deploy-release: build-release
    {{adb}} install -r {{apk_release}}

# What version a build would identify as. CI stamps this automatically.
version:
    @python3 tools/stamp_version.py --check

# Write that version into export_presets.cfg. Only needed for a local build
# you intend to keep or hand to someone - it modifies a tracked file, so
# revert it afterwards rather than committing the result.
stamp-version:
    python3 tools/stamp_version.py

# --- Steam Frame -----------------------------------------------------
# Frame runs SteamOS on ARM, so the standalone build is a Linux arm64
# binary rather than an APK - no Gradle, no SDK, no keystore. The Meta
# vendor plugin is Quest-only and is not part of this preset.
#
# Needs the linux arm64 export template, which ships in the same
# export_templates bundle the Quest build already uses.
build-frame:
    godot --headless --export-release "Steam Frame" {{frame_bin}}
    @ls -lh {{frame_bin}}

build-frame-debug:
    godot --headless --export-debug "Steam Frame" {{frame_bin}}
    @ls -lh {{frame_bin}}

# --- Foveation test build (issue #5) ----------------------------------
# Foveation level 2 in an APK of its own, installed beside the game. The
# shipping setting stays 0: the change is made for the length of the export
# and reverted on the way out, including if this is interrupted. A release
# export, so its frame times compare with build-release, but always signed
# with the local debug key. See docs/foveation-test-build.md.
build-foveation-test:
    #!/usr/bin/env bash
    set -euo pipefail
    if [ -n "$(git status --porcelain project.godot export_presets.cfg)" ]; then
      echo "project.godot or export_presets.cfg has uncommitted changes; commit or stash first"
      exit 1
    fi
    trap 'git checkout -- project.godot export_presets.cfg' EXIT INT TERM
    python3 tools/foveation_test_build.py apply
    JAVA_HOME={{jdk}} ANDROID_HOME=$HOME/Android/Sdk \
      GODOT_ANDROID_KEYSTORE_RELEASE_PATH="$HOME/.local/share/godot/keystores/debug.keystore" \
      GODOT_ANDROID_KEYSTORE_RELEASE_USER=androiddebugkey \
      GODOT_ANDROID_KEYSTORE_RELEASE_PASSWORD=android \
      godot --headless --export-release "Quest" {{apk_foveation}}
    python3 tools/foveation_test_build.py verify --expect test {{apk_foveation}}
    ls -lh {{apk_foveation}}

deploy-foveation-test: build-foveation-test
    {{adb}} install -r {{apk_foveation}}

install:
    {{adb}} install -r {{apk}}

deploy: build install

log:
    {{adb}} logcat -s godot:V GodotOpenXR:V

# Sample a Quest rally that is already running and write a frame-budget
# summary under build/frame-budget/. Default window is 60 seconds. Needs
# adb. Does not launch the game, edit project.godot, or change foveation.
# See docs/frame-budget.md for the commands and the columns to copy back.
frame-budget seconds="60":
    python3 tools/frame_budget.py capture --seconds {{seconds}}

# Print those adb commands. No headset required.
frame-budget-commands:
    python3 tools/frame_budget.py commands

devices:
    adb devices -l

# Launch the installed app without taking the headset off.
run:
    {{adb}} shell monkey -p com.cascadiacollections.paddlequest -c android.intent.category.LAUNCHER 1

uninstall:
    {{adb}} uninstall com.cascadiacollections.paddlequest

# --- Wi-Fi deployment -------------------------------------------------
# One-time, with the headset on USB: flip adb into TCP mode and connect.
# After this the cable can come out and `just deploy` works over the air.
wifi-setup:
    adb tcpip 5555
    @sleep 2
    @echo "Headset IP: $(adb shell ip route | awk '{print $9}')"
    adb connect $(adb shell ip route | awk '{print $9}'):5555

# Reconnect over Wi-Fi in a later session (headset must be awake).
wifi-connect ip:
    adb connect {{ip}}:5555

wifi-off:
    adb disconnect
    adb usb

# Desktop stand-in for the in-page cursor. No headset and no composition
# layer: a Control the size of the embed's CSS viewport, with the same dot.
# Press C to toggle it. `-- --uv=0.25,0.5` pins the dot for a screenshot.
cursor-preview:
    godot res://scenes/dev/cursor_preview.tscn

# --- Jukebox probe ----------------------------------------------------
# Deploys scenes/dev/jukebox_probe.tscn in place of the game: two composition
# layer quads side by side, one fed by a SubViewport and one by an Android
# surface, with the state that print() does not reach logcat on a Label3D
# between them. Debugging aid for the panel, not something to ship.
#
# project.godot is a tracked file, so the main scene swap is reverted on the
# way out - including if this is interrupted mid-build.
probe:
    #!/usr/bin/env bash
    set -euo pipefail
    if [ -n "$(git status --porcelain project.godot)" ]; then
      echo "project.godot has uncommitted changes; commit or stash first"
      exit 1
    fi
    trap 'git checkout -- project.godot' EXIT INT TERM
    sed -i 's|^run/main_scene=.*|run/main_scene="res://scenes/dev/jukebox_probe.tscn"|' project.godot
    just build
    just install
    {{adb}} shell am force-stop com.cascadiacollections.paddlequest
    just run

# Build the addon's Android plugin and install it where the export looks.
#
# WebSettings, WebViewClient and WebChromeClient cannot be reached from
# GDScript - see addons/xr_webview/android - so the panel needs this AAR in the
# build before JavaScript can be turned on. res://android/plugins is the only
# directory the Android exporter scans for .gdap descriptors, and it is
# generated and gitignored, so a fresh clone runs this the way it runs
# `just setup`. CI runs it too; without it the export quietly ships a panel
# that cannot run JavaScript.
shim:
    #!/usr/bin/env bash
    set -euo pipefail
    cd addons/xr_webview/android
    # Unlike the export recipes, this one has to run on CI too, where the SDK
    # is wherever the runner put it rather than under $HOME. JAVA_HOME needs
    # no such treatment: {{jdk}} already falls back to the ambient one when
    # mise is absent, and preferring the ambient one would hand Gradle the
    # JDK 25 it does not support on a machine that has both.
    JAVA_HOME={{jdk}} ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/Sdk}" \
      ./gradlew assembleRelease --console=plain -q
    cd ../../..
    mkdir -p android/plugins
    cp addons/xr_webview/android/build/outputs/aar/xr-webview-release.aar android/plugins/
    cp addons/xr_webview/android/XRWebView.gdap android/plugins/
    ls -lh android/plugins/

# Prove the Android plugin actually reached the APK.
#
# Godot detects a .gdap, writes no entry for it in the export preset, defaults
# it to off, and exports successfully with the class absent - a green build and
# a panel with no JavaScript. Reading the dex is the only honest check.
verify-shim target=apk:
    #!/usr/bin/env bash
    set -euo pipefail
    # Every dex, not just the first: a multidex build is free to put the class
    # in classes2.dex, and a check that only reads classes.dex would then fail
    # for the wrong reason. -a because dex is binary and grep otherwise reports
    # a match instead of counting them.
    count="$(unzip -p {{target}} 'classes*.dex' | grep -ac XRWebViewBridge || true)"
    if [ "$count" -eq 0 ]; then
      echo "XRWebViewBridge is in no classes*.dex of {{target}}; the panel would"
      echo "ship without JavaScript. Check plugins/XRWebView=true in export_presets.cfg."
      exit 1
    fi
    echo "XRWebViewBridge present in the dex ($count references)"
