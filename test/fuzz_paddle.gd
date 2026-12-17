extends PaddleFuzz

## The paddle's swing sample and what ball.gd makes of it.
##
## A kinematic body reports no velocity, so paddle.gd measures its own across
## physics frames, smooths it and clamps it, and ball.gd multiplies the part
## along the blade's face straight into an impulse. Tracking is the input, and
## tracking glitches: a frame of jitter, a controller that jumps on being found
## again, a pose that is not a number at all.

## Relative slack on a speed comparison, as in fuzz_ball.gd.
const SLACK := 1e-4
## Poses a tracker can hand over that are not a hand position: not a number,
## infinite, or a long way off. Not past a billion metres: the physics server
## refuses a body that far out, which is its own error and not this one.
const HOSTILE_AIM: Array[float] = [0.0, -0.0, 1e-30, 1e9, -1e9, INF, -INF, NAN]

var paddle: AnimatableBody3D


func before_each() -> void:
	await build_scene()
	game.set_process(false)
	paddle = main.get_node("Paddle")
	# The test drives the sampler one tick at a time, with ticks of its choosing.
	paddle.set_physics_process(false)
	paddle.reset_swing()


func _aim(rng: RandomNumberGenerator) -> Vector2:
	var aim := Vector2(rng.randf_range(-1.5, 1.5), rng.randf_range(-1.0, 1.0))
	for axis in 2:
		if rng.randf() < 0.15:
			aim[axis] = pick(rng, HOSTILE_AIM)
	return aim


## Frames of steady motion after which the sample has to have caught up: what
## is left of a clamped sample going the other way is under 1e-4 of it.
func _settle_frames(smoothing: float) -> int:
	if smoothing >= 1.0:
		return 2
	return int(ceil(log(1e-4) / log(1.0 - smoothing))) + 2


func _tick(rng: RandomNumberGenerator) -> float:
	if rng.randf() < 0.1:
		return pick(rng, [0.0, -1.0 / 90.0, 1e-7, 0.5])
	return pick(rng, [1.0 / 90.0, 1.0 / 72.0, 1.0 / 120.0, 1.0 / 30.0])


## Any run of poses, good and bad, at any tick: the sample is always a number
## under the clamp and the collider is never put anywhere that is not one. Then
## the hand moves steadily, and the sample has to find it.
func test_the_swing_sample_survives_any_run_of_poses() -> void:
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(3000):
			var rng := case_rng("swing_sample", fuzz_seed, case)
			var problem := _check_sample(rng)
			if problem != "":
				flunk("swing_sample", fuzz_seed, case, problem)
			if flunked_enough():
				break
	assert_no_flunks("swing_sample")


func _check_sample(rng: RandomNumberGenerator) -> String:
	paddle.reset_swing()
	paddle.swing_smoothing = pick(rng, [0.1, 0.6, 0.6, 1.0])
	paddle.set("_flat_aim", Vector2.ZERO)
	paddle._physics_process(1.0 / 90.0)
	var trail: Array[String] = []
	for i in rng.randi_range(1, 12):
		var aim := _aim(rng)
		var tick := _tick(rng)
		trail.append("%s@%s" % [aim, tick])
		paddle.set("_flat_aim", aim)
		paddle._physics_process(tick)
		var swing: Vector3 = paddle.swing_velocity
		if not is_finite_vec3(swing):
			return "swing went to %s after %s" % [swing, trail]
		if swing.length() > paddle.max_swing_speed * (1.0 + SLACK):
			return "swing of %.3f past the clamp after %s" % [swing.length(), trail]
		if not paddle.global_transform.is_finite():
			return "paddle put at %s after %s" % [paddle.global_transform, trail]

	# Steady motion along x from wherever the hand is now, or from the origin
	# if that is not anywhere.
	var tick := 1.0 / 90.0
	var step_x := rng.randf_range(-0.2, 0.2)
	var aim: Vector2 = paddle.get("_flat_aim")
	if not (is_finite(aim.x) and is_finite(aim.y)) or absf(aim.x) > 1e6 or absf(aim.y) > 1e6:
		aim = Vector2.ZERO
	for i in _settle_frames(paddle.swing_smoothing):
		aim.x += step_x
		paddle.set("_flat_aim", aim)
		paddle._physics_process(tick)
	var want: float = minf(absf(step_x) / tick, paddle.max_swing_speed)
	var got: float = paddle.swing_velocity.length()
	if absf(got - want) > maxf(want * 0.02, 0.01):
		return "a steady %.3f m/s read as %.3f after %s" % [want, got, trail]
	return ""


## The impulse a swing hands the ball: a number, no bigger than the clamp
## allows, along the face and never into the paddle, whichever way the blade
## points and whatever the sample says.
func test_a_swing_only_pushes_the_ball_off_the_face() -> void:
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(10000):
			var rng := case_rng("swing_push", fuzz_seed, case)
			var problem := _check_push(rng)
			if problem != "":
				flunk("swing_push", fuzz_seed, case, problem)
			if flunked_enough():
				break
	assert_no_flunks("swing_push")


func _check_push(rng: RandomNumberGenerator) -> String:
	var euler := Vector3(
		rng.randf_range(-PI, PI), rng.randf_range(-PI, PI), rng.randf_range(-PI, PI)
	)
	paddle.global_transform = Transform3D(Basis.from_euler(euler), Vector3(0.0, 1.3, -0.45))
	var dir := Vector3(rng.randf_range(-1, 1), rng.randf_range(-1, 1), rng.randf_range(-1, 1))
	var speed := rng.randf_range(0.0, paddle.max_swing_speed)
	if rng.randf() < 0.1:
		speed = pick(rng, [0.0, paddle.max_swing_speed])
	paddle.swing_velocity = dir.normalized() * speed if dir.length() > 0.01 else Vector3.ZERO
	ball._pending_impulse = Vector3.ZERO
	ball._apply_swing(paddle)

	var impulse: Vector3 = ball._pending_impulse
	var face := -paddle.global_transform.basis.z
	var said := "swing=%s face=%s -> %s" % [paddle.swing_velocity, face, impulse]
	if not is_finite_vec3(impulse):
		return "impulse is not a number: " + said
	if impulse.length() > paddle.max_swing_speed * ball.swing_transfer * (1.0 + SLACK):
		return "impulse bigger than the clamp allows: " + said
	if impulse.dot(face) < -1e-5:
		return "impulse pulls the ball into the paddle: " + said
	if impulse.cross(face).length() > 1e-4 * maxf(impulse.length(), 1.0):
		return "impulse is not along the face: " + said
	var along: float = paddle.swing_velocity.dot(face)
	var want: float = maxf(along, 0.0) * ball.swing_transfer
	if absf(impulse.length() - want) > 1e-4 * maxf(want, 1.0):
		return "impulse %.5f, expected %.5f: %s" % [impulse.length(), want, said]
	return ""


## A paddle held still gives back what it was hit with, less the bounce, and
## never more. Only the swing may add speed, and the speed floor may lift a
## slow ball to it. Balls are thrown at a still blade from every side; each
## one's speed just after its first touch is held to the fastest it was going
## just before, plus what gravity can add in between.
func test_a_paddle_at_rest_adds_no_speed() -> void:
	ball.freeze = true
	ball.collision_layer = 0
	# Where the paddle already is, held there by its own _physics_process with
	# the mouse aim at rest. Not moved there by hand: a paddle put somewhere
	# with one write of its transform hands that jump to the first ball that
	# touches it, frames later (see the pull request that added this test).
	paddle.set("_flat_aim", Vector2.ZERO)
	paddle.set_physics_process(true)
	await step(10)
	var blade := paddle.global_position
	var hits := [0]
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(2):
			var rng := case_rng("still_paddle", fuzz_seed, case)
			await case_start()
			await _still_paddle_batch(rng, blade, hits, fuzz_seed, case)
			if flunked_enough():
				break
	gut.p("still_paddle: %d balls met the paddle" % hits[0])
	assert_gt(hits[0], 0, "no ball reached the paddle, so nothing was checked")
	assert_no_flunks("still_paddle")


func _still_paddle_batch(
	rng: RandomNumberGenerator, blade: Vector3, hits: Array, fuzz_seed: int, case: int
) -> void:
	var frames := 6
	# Gravity at the ball's gravity_scale, over the frames either side of a hit.
	var gravity_slack: float = 9.8 * ball.gravity_scale * (2 * frames) / PHYSICS_HZ
	var balls: Array[RigidBody3D] = []
	for i in 60:
		var dir := Vector3(rng.randf_range(-1, 1), rng.randf_range(-1, 1), rng.randf_range(-1, 1))
		dir = dir.normalized() if dir.length() > 0.01 else Vector3.FORWARD
		var copy := ball.duplicate() as RigidBody3D
		copy.collision_layer = 2
		copy.collision_mask = 1
		copy.freeze = false
		main.add_child(copy)
		copy.assist = 0.0
		copy._serving = false
		copy._max_speed = ball.absolute_max_speed
		var start := blade + dir * rng.randf_range(0.25, 1.0)
		var aim := blade + Vector3(rng.randf_range(-0.1, 0.1), rng.randf_range(-0.1, 0.1), 0.0)
		copy.global_position = start
		copy.linear_velocity = (aim - start).normalized() * rng.randf_range(0.5, 16.0)
		copy.set_meta("start", "%s v=%s" % [start, copy.linear_velocity])
		copy.set_meta("speeds", [])
		copy.set_meta("hit", -1)
		copy.paddle_hit.connect(
			func(_impact: float) -> void:
				if copy.get_meta("hit") == -1:
					copy.set_meta("hit", 0)
		)
		balls.append(copy)

	for frame in frames * 4:
		await get_tree().physics_frame
		for copy in balls:
			var speeds: Array = copy.get_meta("speeds")
			speeds.append(copy.linear_velocity.length())
			var hit: int = copy.get_meta("hit")
			if hit == 0:
				copy.set_meta("hit", speeds.size())
				hits[0] += 1
			elif hit > 0 and speeds.size() == hit + frames:
				var before: float = speeds.slice(maxi(0, hit - frames - 1), hit - 1).max()
				var after: float = speeds.back()
				var allowed: float = maxf(before, copy.min_speed) * 1.02 + gravity_slack
				if after > allowed:
					flunk(
						"still_paddle",
						fuzz_seed,
						case,
						(
							"ball (%s) left a still paddle at %.3f m/s, came in at %.3f"
							% [copy.get_meta("start"), after, before]
						)
					)
	for copy in balls:
		copy.queue_free()
	await step(1)
