class_name PaddleFuzz
extends PaddleTest

## Shared rig for the fuzz suite. A fuzz_*.gd file throws a large number of
## seeded random and deliberately hostile inputs at one part of the game and
## checks what must stay true whatever went in: nothing throws, nothing goes
## NaN, a clamp holds, a state machine never wedges.
##
## GDScript has no coverage-guided fuzzer, so this is random and property
## testing inside GUT. What makes it usable is that every case can be replayed:
## a case draws from a generator seeded by (seed, target, case number) and
## nothing else, so case 713 of seed 4242 is the same input whether it is run
## alone or as one of a million. A failure names the pair that reproduces it.
##
## Three environment variables steer a run. None of them is needed in CI.
##   FUZZ_SEEDS  comma-separated integers, in place of DEFAULT_SEEDS
##   FUZZ_SCALE  multiplies every target's case count; 20 is a long local run
##   FUZZ_ONLY   run just this case number of each seed, to replay a failure
##
## These files are fuzz_*.gd rather than test_*.gd on purpose: `just test` and
## the CI regression suite select on the test_ prefix and stay as fast as they
## were, and `just fuzz` selects on fuzz_. A bug the fuzzer finds gets pinned
## as an ordinary test_ case with the failing input written out, so the
## regression suite keeps it fixed without re-rolling the dice.

## Fixed, so that CI runs the same cases on every commit and a red build means
## the commit broke something rather than that a new seed got lucky.
const DEFAULT_SEEDS: Array[int] = [4242, 90210, 31337]
## Failures kept per test. One is a bug report, two hundred are a log nobody
## reads; a case loop stops once it has this many.
const MAX_FAILURES := 5
## Stand-ins for "a number nobody meant to put here".
const HOSTILE_FLOATS: Array[float] = [
	0.0, -0.0, 1.0, -1.0, 0.5, 1e-30, -1e-30, 1e-7, 1e9, -1e9, 3.4e38, -3.4e38, INF, -INF, NAN
]

var _failures: Array[String] = []
var _cases_run := 0


## The seeds this run covers.
func fuzz_seeds() -> Array[int]:
	var raw := OS.get_environment("FUZZ_SEEDS").strip_edges()
	if raw.is_empty():
		return DEFAULT_SEEDS
	var seeds: Array[int] = []
	for token in raw.split(",", false):
		if not token.strip_edges().is_valid_int():
			fail_test("FUZZ_SEEDS wants comma-separated integers, got '%s'" % raw)
			return DEFAULT_SEEDS
		seeds.append(int(token.strip_edges()))
	return seeds if not seeds.is_empty() else DEFAULT_SEEDS


## The case numbers to run for one seed, given the count a target runs by
## default. Each target passes a default sized to what one of its cases costs:
## a pure function gets tens of thousands, a two-second rally gets dozens.
func fuzz_cases(default_count: int) -> Array:
	var only := OS.get_environment("FUZZ_ONLY").strip_edges()
	if not only.is_empty():
		if only.is_valid_int() and int(only) >= 0:
			return [int(only)]
		fail_test("FUZZ_ONLY wants a case number, got '%s'" % only)
	return range(maxi(1, int(ceil(default_count * _scale()))))


func _scale() -> float:
	var raw := OS.get_environment("FUZZ_SCALE").strip_edges()
	if raw.is_empty():
		return 1.0
	if not raw.is_valid_float() or float(raw) <= 0.0:
		fail_test("FUZZ_SCALE wants a positive number, got '%s'" % raw)
		return 1.0
	return float(raw)


## The generator for one case. Keyed on the target as well as the seed, so two
## targets given the same seed do not walk the same sequence.
func case_rng(target: String, fuzz_seed: int, case: int) -> RandomNumberGenerator:
	_cases_run += 1
	var rng := RandomNumberGenerator.new()
	rng.seed = hash("%s/%d/%d" % [target, fuzz_seed, case])
	return rng


## Record a broken invariant. Not an assert: a loop of a hundred thousand
## cases that formats a message per case spends its time formatting.
func flunk(target: String, fuzz_seed: int, case: int, what: String) -> void:
	if _failures.size() < MAX_FAILURES:
		_failures.append(
			"[%s] %s\n      replay: FUZZ_SEEDS=%d FUZZ_ONLY=%d" % [target, what, fuzz_seed, case]
		)


## Whether the case loop should give up. See MAX_FAILURES.
func flunked_enough() -> bool:
	return _failures.size() >= MAX_FAILURES


## The one assert a fuzz test ends on. Says how much ran, so a log shows the
## volume behind a pass, and lists what broke with how to replay it.
func assert_no_flunks(target: String) -> void:
	gut.p("%s: %d cases, seeds %s" % [target, _cases_run, fuzz_seeds()])
	assert_gt(_cases_run, 0, "%s ran no cases at all" % target)
	assert_eq(_failures.size(), 0, "%s broke:\n    %s" % [target, "\n    ".join(_failures)])
	_failures = []
	_cases_run = 0


## Usually a float in [lo, hi], now and then one of HOSTILE_FLOATS.
func hostile_float(rng: RandomNumberGenerator, lo: float, hi: float) -> float:
	if rng.randf() < 0.15:
		return HOSTILE_FLOATS[rng.randi() % HOSTILE_FLOATS.size()]
	return rng.randf_range(lo, hi)


func pick(rng: RandomNumberGenerator, from: Array) -> Variant:
	return from[rng.randi() % from.size()]


func is_finite_vec3(v: Vector3) -> bool:
	return is_finite(v.x) and is_finite(v.y) and is_finite(v.z)


## A scene of its own for one case, replacing the last one. The regression
## tests get theirs from before_each; a fuzz test goes through hundreds, and a
## case that inherited the last case's ball and score could not be replayed
## alone. Nor could one whose wall targets were somewhere else each time, which
## is where an unseeded targets.gd puts them - hence `targets_seed`.
func fresh_scene(targets_seed: int) -> void:
	await drop_scene()
	await case_start()
	use_test_save()
	main = MAIN.instantiate()
	main.get_node("Targets").set("rng_seed", maxi(1, absi(targets_seed)))
	add_child(main)
	game = main
	ball = main.get_node("Ball")
	await step(2)


## Wait for the top of a physics frame. GUT starts a test wherever in the
## frame it happens to be, and every case after the first starts wherever the
## last one stopped waiting. A timer started from two different points in a
## frame comes due a frame apart, and that is enough for a case to play out
## differently alone than it did in the run that found it.
func case_start() -> void:
	await get_tree().physics_frame


func drop_scene() -> void:
	if is_instance_valid(main):
		main.queue_free()
		await step(1)
	main = null
	game = null
	ball = null


## Let GUT fail the test on any engine or script error except the ones whose
## text contains an entry of `expected` - the errors the code under test is
## documented to log and carry on from. Call it before the test ends.
func forgive_errors(expected: Array[String]) -> void:
	for error in get_errors():
		for text in expected:
			if error.contains_text(text):
				error.handled = true
				break
