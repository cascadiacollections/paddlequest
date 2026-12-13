# Fuzzing

The regression suite checks the inputs somebody thought of. The fuzz suite
makes up inputs nobody did - thousands of broken save files, ball velocities
that are infinite or not numbers at all, every button pressed in every order
- and checks the things that have to stay true whatever went in: nothing
throws, nothing goes NaN, a clamp holds, the game never ends up with no ball
in play and no way to get one.

GDScript has no coverage-guided fuzzer, so this is seeded random and
property testing. The game's half runs inside GUT (`test/fuzz_*.gd`); the
tools' half is a stdlib `unittest` file (`tools/fuzz_tools.py`).

## Running it

```bash
just fuzz                                  # the default run, well under a minute
FUZZ_SCALE=20 just fuzz                    # 20 times the cases
FUZZ_SEEDS=1,2,3,4,5,6 just fuzz           # other seeds
FUZZ_SEEDS=4242 FUZZ_ONLY=713 just fuzz    # replay one case
just fuzz -gselect=fuzz_ball               # one GUT file
python3 tools/fuzz_tools.py StampFuzz      # one class of the tools' half
```

| Variable | Meaning | Default |
|---|---|---|
| `FUZZ_SEEDS` | Comma-separated integer seeds | `4242,90210,31337` |
| `FUZZ_SCALE` | Multiplies every target's case count | `1` |
| `FUZZ_ONLY` | Run only this case number of each seed | unset |

The defaults are fixed on purpose. CI runs the same cases on every commit,
so a red run means the commit broke something, not that a new seed got
lucky. Looking for new bugs is what `FUZZ_SCALE` and `FUZZ_SEEDS` are for,
locally or from the **Build APK** workflow's `fuzz_scale` input on a manual
run.

`just fuzz` needs what `just test` needs: `just setup` for GUT, and one
`godot --headless --import` so the engine knows the `PaddleFuzz` class.

## Replaying a failure

Each case draws from a generator seeded by the target's name, the seed and
the case number, and by nothing else. Case 713 of seed 4242 is the same
input whether it runs alone or as one of a million. A failure says which:

```
[game_flow] a ball in play at (0.0, 1.845128, -4.917149) made no progress
and was never re-served, after: other key, by_button, ball stalled, ...
      replay: FUZZ_SEEDS=90210 FUZZ_ONLY=13
```

Put those two variables in front of `just fuzz` (the tools' half prints the
whole command). `FUZZ_ONLY` applies to every target, so the others each run
their own case 13 as well, which takes a second.

Two things keep a replay honest for the targets that simulate frames:

- The suite runs with `--fixed-fps 90`. A frame is then 1/90 s of game time
  however long it took, so physics and timers do not depend on how busy the
  machine was. It also stops the engine waiting on the wall clock, which is
  why a two-second rally costs 180 frames and not two seconds.
- Each case waits for the top of a physics frame before it starts and gives
  `targets.gd` a seed of its own, because left alone that script seeds
  itself from the clock.

`fuzz_game_flow.gd` builds a new scene for every case, and its replays have
matched the original run to the last digit printed. The ball batches in
`fuzz_ball.gd` share one court between cases. There a replay fails the same
ball on the same frame, but the position it reports can differ in the sixth
decimal place, because the physics engine keeps some ordering from one batch
to the next. Those messages also give the ball's starting position and
velocity, which is what a pinned test is written from.

## What it covers

| File | Drives | Holds it to |
|---|---|---|
| `test/fuzz_save_game.gd` | Save files that are malformed, truncated, bit-flipped, huge, or not text | Loading never throws and reads usable values; a file that parses reads as what it says; the next score and setting still save; a refused write leaves the file alone |
| `test/fuzz_ball.gd` | `_integrate_forces` with any velocity; serves between any two points; hundreds of balls in the real court, with and without a swinging paddle | Speed stays finite, under the ceiling and over the floor; the steering assist only acts on a ball returning to the wall; a serve arrives where it was aimed; no ball leaves the court |
| `test/fuzz_locomotion.gd` | Every stick axis at once, at any strength, over frames of any length, with the menu locking and unlocking | The head stays inside the court; crouch stays in range; a snap turn turns once per push; the origin stays upright and unscaled after 20,000 turns; the vignette follows the motion |
| `test/fuzz_game_flow.gd` | Buttons, keys, held sticks and a teleported ball, in any order, against the whole scene | Menu, ball, locomotion and score agree with each other after every event; scores only go up and only for a ball in play; left alone, the game serves again and keeps something happening |
| `test/fuzz_targets.gd` | Any placement seed; hits on live and dark panels by the ball and by other bodies | Every panel stays on the wall in its band; a hit pays once; every panel comes back |
| `test/fuzz_web_panel.gd` | URLs built from parts, and URL-shaped pieces in any order; ray hits anywhere on or off the panel | `is_allowed` lets through exactly the https URLs whose host is on the list; the touch and the cursor land on the same point; the cursor script is always something a page can parse |
| `tools/fuzz_tools.py` | Latency dumps, OVR CSVs and capture directories that are damaged or are not that kind of file; version names with any characters; random secrets | The parsers never raise and add up to the frames and rows they were given; a stamp changes two lines of the preset and nothing else; a release plan never depends on a secret's value |

Two numbers are printed and not failed on, because what to do about them is
a design decision:

- `overlapping: N of M opening layouts had two panels touching`. The bands
  in `targets.gd` keep panel centres 0.2 m apart and a panel is 0.5 m wide,
  so about one layout in 25 starts with two panels sharing an edge.
- `pinned: N of M balls were pushed out of the court by the paddle`. A
  paddle held inside a wall can push the ball through it; the game calls
  that a miss at once. It does not happen with the paddle in open court.

## When it finds something

Fix the bug, then pin the failing input as an ordinary `test_*` case with
the seed and case number in a comment. The regression suite then keeps it
fixed without re-rolling the dice, and the fuzzer goes on looking for the
next one. `test_court.gd`, `test_frame_budget.py`, `test_stamp_version.py`
and `test_release_channel.py` each carry cases that arrived this way.

If the property was wrong and not the game - a tolerance too tight, an
input no player or file could produce - fix the property and say why in a
comment next to it. A property loosened to get a pass, with no reason given,
is a test that no longer checks anything.

## What it does not do

- It is not coverage-guided. It finds what random input from these
  generators reaches, and a generator that never builds a shape never tests
  it. Changing a file's rules means looking at whether its generator still
  aims at them.
- It runs on the CI runner's x86, in a headless engine. Nothing here
  exercises OpenXR, the Android WebView, or ARM floating point.
- The fuzz files are `fuzz_*.gd`, not `test_*.gd`, so `just test` and the
  regression step in CI do not run them and stay as fast as they were. CI
  runs them in a step of their own, with the same guard against a file GUT
  silently skipped.
