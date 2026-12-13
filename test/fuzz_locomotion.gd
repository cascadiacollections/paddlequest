extends PaddleFuzz

## Locomotion and the comfort vignette under stick input nobody would choose:
## every axis at once, values straddling the deadzone, frames that take half a
## second, a head that is a metre from the origin and looking at the floor.
##
## The XR origin is not a physics body. The only things between the player
## and the far side of a wall, or the inside of the floor, are the clamps in
## locomotion.gd - and a comfort option that misfires is worse than none.
##
## The sticks are driven through the keyboard actions locomotion.gd falls
## back to when no controller is tracked, at analog strengths, so this runs
## the real _process and not a copy of its arithmetic.

## Each locomotion axis as the pair of actions behind it, negative first.
const AXES := {
	"strafe": ["ui_left", "ui_right"],
	"crouch": ["ui_down", "ui_up"],
	"forward": ["ui_page_down", "ui_page_up"],
	"turn": ["ui_focus_prev", "ui_focus_next"],
}
## Frame times: the three display rates, a frame that did not advance, a
## sliver, and the hitches a headset produces when the app stalls.
const TICKS: Array[float] = [1.0 / 90.0, 1.0 / 72.0, 1.0 / 120.0, 0.0, 0.0001, 0.1, 0.5]
## Position tolerance, metres. The origin is moved by a difference of two
## float32 positions a few metres from zero.
const NEAR := 0.001

var origin: XROrigin3D
var camera: XRCamera3D
var vignette: MeshInstance3D
var _emitted: Array[bool] = []
## The test's own idea of whether the turn stick has been back to centre since
## the last snap. Kept here rather than read out of locomotion.gd, which would
## be asking the code under test whether it is right.
var _stick_centred := true


func before_each() -> void:
	await build_scene()
	origin = main.get_node("XROrigin3D")
	camera = origin.get_node("XRCamera3D")
	vignette = camera.get_node("Vignette")
	# Driven by hand below, one call per step, so the engine's own frames do
	# not slip an extra one in between.
	origin.set_process(false)
	vignette.set_process(false)
	game.set_process(false)
	origin.motion_changed.connect(func(moving: bool) -> void: _emitted.append(moving))


func after_each() -> void:
	_release_sticks()


func _release_sticks() -> void:
	for axis in AXES:
		for action in AXES[axis]:
			Input.action_release(action)


## Put everything a case can change back where a fresh scene has it, so a case
## replayed alone starts from the same place it did in the full run.
func _reset() -> void:
	_release_sticks()
	use_test_save()
	origin.transform = Transform3D.IDENTITY
	origin.set("_crouch", 0.0)
	origin.set("_turn_armed", true)
	origin.set("_moving", false)
	origin.set("_locked", false)
	origin.apply_comfort_settings()
	camera.transform = Transform3D(Basis.IDENTITY, Vector3(0.0, 1.6, 0.0))
	vignette.set("_amount", 0.0)
	vignette.set("_target", 0.0)
	vignette.apply_comfort_settings()
	vignette._apply()
	_emitted.clear()
	_stick_centred = true


func _stick_value(rng: RandomNumberGenerator) -> float:
	var dead: float = origin.deadzone
	match rng.randi_range(0, 5):
		0:
			return 0.0
		1:
			return pick(rng, [-1.0, 1.0])
		2:
			# Either side of the deadzone, where a held stick flickers.
			return pick(rng, [-1.0, 1.0]) * (dead + rng.randf_range(-0.01, 0.01))
	return rng.randf_range(-1.0, 1.0)


func _push_stick(axis: String, value: float) -> void:
	var actions: Array = AXES[axis]
	Input.action_release(actions[0])
	Input.action_release(actions[1])
	if value < 0.0:
		Input.action_press(actions[0], -value)
	elif value > 0.0:
		Input.action_press(actions[1], value)


func _move_the_head(rng: RandomNumberGenerator) -> void:
	# Roomscale: the head is wherever the player has walked to, and looking
	# wherever they like - straight down at the ball included.
	camera.position = Vector3(
		rng.randf_range(-1.2, 1.2), rng.randf_range(0.3, 2.0), rng.randf_range(-1.2, 1.2)
	)
	var pitch: float = pick(rng, [0.0, -PI / 2.0, PI / 2.0, rng.randf_range(-1.5, 1.5)])
	var roll: float = pick(rng, [0.0, 0.0, PI / 2.0, rng.randf_range(-1.0, 1.0)])
	camera.rotation = Vector3(pitch, rng.randf_range(-PI, PI), roll)


## What the pause menu does to locomotion: lock it, maybe change a comfort
## setting and have everything re-read it, and unlock it on the way out.
func _visit_the_menu(rng: RandomNumberGenerator) -> void:
	origin.set_locked(true)
	for change in rng.randi_range(0, 2):
		var key: String = pick(rng, SaveGame.DEFAULTS.keys())
		SaveGame.save_setting(key, rng.randf() < 0.5)
		origin.apply_comfort_settings()
		vignette.apply_comfort_settings()
	if rng.randf() < 0.7:
		origin.set_locked(false)


## Whether the head is within `slack` of being inside the walking bounds.
func _inside(head: Vector3, slack := 0.0) -> bool:
	return (
		head.x >= origin.bounds_min.x - slack
		and head.x <= origin.bounds_max.x + slack
		and head.z >= origin.bounds_min.y - slack
		and head.z <= origin.bounds_max.y + slack
	)


func _flat(v: Vector3) -> Vector2:
	return Vector2(v.x, v.z)


## One frame of locomotion, and everything that must be true after it.
func _check_frame(tick: float) -> String:
	# What the frame was given, read before it runs.
	var f := {
		"strafe": origin._read_stick().x,
		"crouch_stick": origin._read_stick().y,
		"forward": origin._read_forward(),
		"turn": origin._read_turn(),
		"tick": tick,
		"was": origin.transform,
		"head": camera.global_position,
		"view": camera.global_transform.basis,
		"crouch": origin.get("_crouch"),
		"sent": _emitted.size(),
	}
	var locked: bool = origin.get("_locked")

	origin._process(tick)

	var now := origin.transform
	f["now"] = now
	f["moved"] = camera.global_position - f["head"]
	var said := (
		"strafe=%.3f crouch=%.3f forward=%.3f turn=%.3f tick=%.4f head=%s origin=%s -> %s"
		% [f.strafe, f.crouch_stick, f.forward, f.turn, tick, f.head, f.was.origin, now.origin]
	)
	var problem := ""
	if not (is_finite_vec3(now.origin) and is_finite_vec3(origin.rotation)):
		problem = "the origin is not finite: "
	elif locked:
		if now != f.was or _emitted.size() != f.sent:
			problem = "locomotion moved while locked: "
	else:
		for check: Callable in [_head_problem, _height_problem, _turn_problem, _cue_problem]:
			if problem == "":
				problem = check.call(f)
	return problem + said if problem != "" else ""


## Where the head went.
func _head_problem(f: Dictionary) -> String:
	var head: Vector3 = f.head
	var moved: Vector3 = f.moved
	var reach: float = origin.speed * f.tick * (absf(f.strafe) + absf(f.forward))
	var problem := ""
	if _inside(head) and not _inside(camera.global_position, NEAR):
		problem = "the head left the court: "
	elif _inside(head) and _flat(moved).length() > reach + NEAR:
		problem = "moved %.4f m in a frame that allows %.4f: " % [moved.length(), reach]
	elif absf(f.strafe) < 0.001 and absf(f.forward) < 0.001 and _flat(moved).length() > NEAR:
		# Turning included: it has to pivot about the head, not swing it.
		problem = "the head moved with no move input: "
	else:
		problem = _check_heading(f.strafe, f.forward, f.view, head, moved)
	return problem


## Height: crouch and seated, and nothing else.
func _height_problem(f: Dictionary) -> String:
	var was: float = f.crouch
	var stick: float = f.crouch_stick
	var depth: float = origin.get("_crouch")
	var dead: float = origin.deadzone
	var limit: float = origin.crouch_speed * f.tick + 0.00001
	var seated_drop: float = origin.seated_drop if origin.get("_seated") else 0.0
	var height: float = f.now.origin.y
	var problem := ""
	if depth < 0.0 or depth > origin.crouch_depth:
		problem = "crouch depth is %.4f: " % depth
	elif absf(depth - was) > limit:
		problem = "crouched %.4f m in one frame: " % absf(depth - was)
	elif (stick < -dead and depth < was) or (stick > dead and depth > was):
		problem = "crouched the wrong way: "
	elif absf(stick) <= dead and depth != was:
		problem = "crouch drifted with the stick centred: "
	elif absf(height - (-depth - seated_drop)) > 0.00001:
		problem = "origin height is %.4f: " % height
	return problem


func _turn_problem(f: Dictionary) -> String:
	return _check_turn(f.turn, f.tick, f.was, f.now)


## The vignette's cue: one signal per change, and it ends up agreeing.
func _cue_problem(f: Dictionary) -> String:
	var problem := ""
	for i in range(f.sent, _emitted.size()):
		if _emitted[i] == (_emitted[i - 1] if i > 0 else false):
			problem = "motion_changed repeated itself: "
	if problem == "" and not _emitted.is_empty() and _emitted[-1] != origin.get("_moving"):
		problem = "motion_changed disagrees with the motion: "
	return problem


## A move with only one stick pushed goes the way the player is facing or
## square to it, measured across the floor - unless a wall cut it short.
func _check_heading(
	strafe: float, forward: float, view: Basis, head: Vector3, moved: Vector3
) -> String:
	var step := _flat(moved)
	# Up against a bound afterwards means the clamp may have bent the step.
	var stopped_by_wall := not _inside(head + moved, -0.01)
	if not _inside(head) or stopped_by_wall or step.length() < 0.0001:
		return ""
	if absf(strafe) < 0.001 and absf(forward) > 0.001:
		var ahead := _flat(-view.z).normalized() * signf(forward)
		if step.normalized().dot(ahead) < 0.999:
			return "forward did not go where the player is looking: "
	if absf(forward) < 0.001 and absf(strafe) > 0.001:
		var right := _flat(view.x).normalized() * signf(strafe)
		if step.normalized().dot(right) < 0.999:
			return "strafe did not go to the player's side: "
	return ""


## One push of the stick is one snap; a held stick is not a second one.
func _check_turn(turn: float, tick: float, was: Transform3D, now: Transform3D) -> String:
	var expected := 0.0
	if absf(turn) < origin.deadzone:
		_stick_centred = true
	elif not origin.get("_snap_turn"):
		expected = origin.smooth_turn_speed * turn * tick
	elif _stick_centred:
		_stick_centred = false
		expected = origin.snap_turn_degrees * signf(turn)
	var yaw := wrapf(now.basis.get_euler().y - was.basis.get_euler().y, -PI, PI)
	if absf(wrapf(yaw + deg_to_rad(expected), -PI, PI)) > 0.0005:
		return "turned %.3f degrees, expected %.3f: " % [-rad_to_deg(yaw), expected]
	# Yaw and nothing else, however many turns deep.
	if now.basis.y.distance_to(Vector3.UP) > 0.0005 or absf(now.basis.determinant() - 1.0) > 0.001:
		return "the origin is no longer upright and unscaled (%s): " % now.basis
	return ""


func _check_vignette(tick: float) -> String:
	var enabled: bool = vignette.get("_enabled")
	var target: float = vignette.get("_target")
	var before: float = vignette.get("_amount")
	var wanted := 1.0 if origin.get("_moving") and enabled else 0.0
	if target != wanted:
		return "the vignette is heading for %.1f with moving=%s" % [target, origin.get("_moving")]

	vignette._process(tick)

	var amount: float = vignette.get("_amount")
	var said := " (amount %.5f -> %.5f, target %.1f, tick %.4f)" % [before, amount, target, tick]
	if not is_finite(amount) or amount < 0.0 or amount > 1.0:
		return "vignette amount out of range" + said
	if absf(amount - target) > absf(before - target) or (amount - target) * (before - target) < 0.0:
		return "the vignette moved away from or past its target" + said
	if vignette.visible != (amount > 0.001):
		return "vignette visible=%s" % vignette.visible + said
	var shown: float = vignette.get_active_material(0).get_shader_parameter("amount")
	if not is_equal_approx(shown, amount):
		return "the shader was left at %.5f" % shown + said
	return ""


func test_no_stick_input_gets_the_player_out_of_the_court() -> void:
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(400):
			var rng := case_rng("locomotion", fuzz_seed, case)
			_reset()
			for frame in rng.randi_range(5, 80):
				match rng.randi_range(0, 9):
					0, 1, 2:
						_push_stick(pick(rng, AXES.keys()), _stick_value(rng))
					3:
						for axis in AXES:
							_push_stick(axis, _stick_value(rng))
					4:
						_move_the_head(rng)
					5:
						if rng.randf() < 0.4:
							_visit_the_menu(rng)
					6:
						if rng.randf() < 0.3:
							origin.set_locked(not origin.get("_locked"))
				var tick: float = pick(rng, TICKS) if rng.randf() < 0.3 else TICKS[0]
				var problem := _check_frame(tick)
				if problem == "":
					problem = _check_vignette(tick)
				if problem != "":
					flunk("locomotion", fuzz_seed, case, "frame %d: %s" % [frame, problem])
					break
			if flunked_enough():
				break
	assert_no_flunks("locomotion")


## Smooth turn rotates the origin a little on every frame the stick is held,
## each one a float32 matrix product on top of the last. An hour of that must
## not leave the player's world sheared or a different size.
func test_a_long_session_of_turning_does_not_warp_the_world() -> void:
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(4):
			var rng := case_rng("turn_drift", fuzz_seed, case)
			_reset()
			origin.set("_snap_turn", rng.randf() < 0.2)
			camera.position = Vector3(rng.randf_range(-1, 1), 1.6, rng.randf_range(-1, 1))
			var head := camera.global_position
			for turn in 20000:
				origin._turn(rng.randf_range(-1.0, 1.0), 1.0 / PHYSICS_HZ)
				if turn % 7 == 0:
					origin._turn(0.0, 1.0 / PHYSICS_HZ)
			var basis := origin.transform.basis
			var skew := maxf(
				absf(basis.x.dot(basis.y)),
				maxf(absf(basis.y.dot(basis.z)), absf(basis.x.dot(basis.z)))
			)
			var stretch := maxf(
				absf(basis.x.length() - 1.0),
				maxf(absf(basis.y.length() - 1.0), absf(basis.z.length() - 1.0))
			)
			var slid := camera.global_position.distance_to(head)
			if skew > 0.001 or stretch > 0.001 or slid > 0.01:
				var said := "skew %.5f, stretch %.5f, head slid %.4f m" % [skew, stretch, slid]
				flunk("turn_drift", fuzz_seed, case, "after 20000 turns: " + said)
			else:
				gut.p("turn_drift: skew %.6f stretch %.6f slid %.5f" % [skew, stretch, slid], 2)
	assert_no_flunks("turn_drift")
