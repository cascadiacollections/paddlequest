extends PaddleFuzz

## The ball's speed rules and the court that is supposed to contain it.
##
## ball.gd rewrites the ball's velocity on every physics tick: a pending swing,
## a bias out of vertical loops, the assist, then a floor and a ceiling on
## speed. Each rule is simple and they run in sequence on the same vector, so
## the cases worth worrying about are the ones where two of them meet - and
## nobody writes those down by hand.

## Inside faces of the walls plus the wall thickness, as in test_court.gd.
const OUT_MIN := Vector3(-3.2, -0.2, -6.45)
const OUT_MAX := Vector3(3.2, 4.7, 2.95)
## Not the court's layer, so the copies never collide with one another.
const SWEEP_LAYER := 2
const SWEEP_BALLS := 250
const SWING_BALLS := 100
## Relative slack on a speed comparison. The rules renormalise a float32
## vector several times over, and each pass costs a few parts in ten million.
const SLACK := 1e-4


## What ball.gd is handed by the physics server, without the physics server:
## the two things _integrate_forces reads and the one it writes. The engine
## class exists so a physics extension can implement the state in C++; here
## it lets the speed rules run a hundred thousand times with no scene stepping.
class FakeState:
	extends PhysicsDirectBodyState3DExtension
	var velocity := Vector3.ZERO
	var tick := 1.0 / 90.0

	func _get_linear_velocity() -> Vector3:
		return velocity

	func _set_linear_velocity(value: Vector3) -> void:
		velocity = value

	func _get_step() -> float:
		return tick


func before_each() -> void:
	await build_scene()
	# Only the physics, as in test_court.gd: no re-serves, no miss zone, no
	# out-of-court call, so nothing moves the ball but the test.
	game.set_process(false)
	(main.get_node("MissZone") as Area3D).monitoring = false


func _direction(rng: RandomNumberGenerator) -> Vector3:
	var dir := Vector3(rng.randf_range(-1, 1), rng.randf_range(-1, 1), rng.randf_range(-1, 1))
	return dir.normalized() if dir.length() > 0.01 else Vector3.FORWARD


func _in_court(rng: RandomNumberGenerator, margin: float) -> Vector3:
	return Vector3(
		rng.randf_range(-3.0 + margin, 3.0 - margin),
		rng.randf_range(margin, 4.5 - margin),
		rng.randf_range(-6.25 + margin, 2.75 - margin)
	)


## A speed from the range the rules have to cope with, weighted towards the
## places they change their mind: rest, the horizontal floor, the speed floor,
## the two ceilings, and a tracking glitch's worth of far too fast.
func _speed(rng: RandomNumberGenerator) -> float:
	var edges: Array = [0.0, 0.005, 0.01, 1.5, 5.0, 7.0, 16.0, 22.0]
	match rng.randi_range(0, 5):
		0:
			return pick(rng, edges)
		1:
			return maxf(0.0, pick(rng, edges) + rng.randf_range(-0.001, 0.001))
		2:
			return rng.randf_range(22.0, 2000.0)
	return rng.randf_range(0.0, 25.0)


func test_the_speed_rules_hold_for_any_velocity() -> void:
	ball.freeze = true
	var target := Node3D.new()
	add_child_autofree(target)
	ball.assist_target = target
	var state := FakeState.new()
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(10000):
			var rng := case_rng("speed_rules", fuzz_seed, case)
			var problem := _check_speed_rules(rng, state, target)
			if problem != "":
				flunk("speed_rules", fuzz_seed, case, problem)
			if flunked_enough():
				break
	assert_no_flunks("speed_rules")


func _check_speed_rules(rng: RandomNumberGenerator, state: FakeState, target: Node3D) -> String:
	var velocity := _direction(rng) * _speed(rng)
	if rng.randf() < 0.2:
		# Straight up or down, or nearly: the loop the bias exists to break.
		velocity = Vector3(rng.randf_range(-1.6, 1.6), velocity.y, rng.randf_range(-1.6, 1.6))
	var impulse := Vector3.ZERO
	if rng.randf() < 0.3:
		impulse = _direction(rng) * rng.randf_range(0.0, 12.0 * ball.swing_transfer)
	ball.global_position = _in_court(rng, 0.06)
	target.global_position = (
		ball.global_position if rng.randf() < 0.05 else _in_court(rng, 0.0) + _direction(rng)
	)
	ball.assist = pick(rng, [0.0, 0.05, 0.5, 1.0])
	ball._serving = rng.randf() < 0.25
	ball._max_speed = rng.randf_range(ball.base_max_speed, ball.absolute_max_speed)
	ball._pending_impulse = impulse
	state.velocity = velocity
	state.tick = pick(rng, [1.0 / 90.0, 1.0 / 72.0, 1.0 / 120.0, 1.0 / 30.0])

	ball._integrate_forces(state)

	var out := state.velocity
	var said := (
		"v=%s impulse=%s serving=%s max=%.3f assist=%.2f ball=%s target=%s -> %s"
		% [
			velocity,
			impulse,
			ball._serving,
			ball._max_speed,
			ball.assist,
			ball.global_position,
			target.global_position,
			out
		]
	)
	if not is_finite_vec3(out):
		return "velocity is not finite: " + said
	if ball._pending_impulse != Vector3.ZERO:
		return "the swing was not consumed: " + said
	var speed := out.length()
	if speed > ball._max_speed * (1.0 + SLACK):
		return "faster than the ceiling: " + said
	if not ball._serving and speed < ball.min_speed * (1.0 - SLACK):
		return "slower than the floor while in play: " + said
	# Nothing but the floor and the ceiling may change how fast the ball is
	# going. The bias and the assist both turn it, and a rule that turned it
	# and also sped it up would be a rally that accelerates on its own.
	var asked := (velocity + impulse).length()
	var floor_speed: float = 0.0 if ball._serving else ball.min_speed
	var wanted := clampf(asked, floor_speed, ball._max_speed)
	if asked > 0.011 and absf(speed - wanted) > maxf(wanted, 1.0) * 1e-3:
		return "speed changed from %.5f to %.5f, expected %.5f: %s" % [asked, speed, wanted, said]
	return _check_steering(
		velocity + impulse, out, target.global_position - ball.global_position, said
	)


## Which way the ball is going afterwards. Only the assist may turn a ball
## that is not stuck in a vertical loop, only on the way back from the wall,
## never during a serve, and only towards what it is steering for.
func _check_steering(intent: Vector3, out: Vector3, to_target: Vector3, said: String) -> String:
	var across := Vector2(intent.x, intent.z).length()
	if across < ball.min_horizontal + 0.001 or intent.length() < 0.011:
		return ""
	var kept := intent.normalized().dot(out.normalized())
	if ball._serving or ball.assist <= 0.0 or intent.z <= 0.0:
		if kept < 1.0 - SLACK:
			return "turned a ball the assist has no business with: " + said
	elif to_target.length() > 0.011:
		var aim := to_target.normalized()
		if out.normalized().dot(aim) < intent.normalized().dot(aim) - SLACK:
			return "the assist steered away from its target: " + said
	return ""


## game.gd only ever serves between two fixed markers. This serves between any
## two points of the court, because the markers are scene data and the next
## person to move one should not have to wonder whether the maths holds there.
func test_a_serve_between_any_two_points_is_sane() -> void:
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(3000):
			var rng := case_rng("serve", fuzz_seed, case)
			var from := _in_court(rng, 0.06)
			var toward := _in_court(rng, 0.06)
			if rng.randf() < 0.1:
				toward = Vector3(from.x, toward.y, from.z)
			ball._rally = 7
			ball._max_speed = ball.absolute_max_speed
			ball._serving = false
			ball._pending_impulse = Vector3.ONE
			ball.serve(from, toward)

			var out := ball.linear_velocity
			var flat := Vector2(toward.x - from.x, toward.z - from.z)
			# No steeper than 45 degrees. serve() crosses the floor at a fixed
			# speed, so a target nearly overhead takes more speed than there is.
			var shallow := flat.length() > 1.0 and absf(toward.y - from.y) <= flat.length()
			var said := "serve(%s, %s) -> %s" % [from, toward, out]
			var problem := ""
			if not is_finite_vec3(out):
				problem = "velocity is not finite: "
			elif not ball._serving or ball._rally != 0 or ball._pending_impulse != Vector3.ZERO:
				problem = "the last rally leaked into the serve: "
			elif not is_equal_approx(ball._max_speed, ball.base_max_speed):
				problem = "the speed ceiling was not reset: "
			elif (
				flat.length() > 0.01
				and absf(Vector2(out.x, out.z).length() - ball.serve_speed) > 0.001
			):
				problem = "not served at serve_speed across the floor: "
			elif flat.length() > 0.01 and Vector2(out.x, out.z).dot(flat) <= 0.0:
				problem = "served away from the target: "
			elif shallow and out.length() > ball.base_max_speed:
				problem = "served faster than the ceiling, which will clip the arc: "
			elif flat.length() > 1.0:
				# Where the arc is when it has crossed the floor distance.
				var flight: float = flat.length() / ball.serve_speed
				var drop: float = 0.5 * ball._gravity_accel() * flight * flight
				var arrives: float = from.y + out.y * flight - drop
				if absf(arrives - toward.y) > 0.01:
					problem = "the arc arrives at y=%.3f: " % arrives
			if problem != "":
				flunk("serve", fuzz_seed, case, problem + said)
			if flunked_enough():
				break
	assert_no_flunks("serve")


func _outside(p: Vector3) -> bool:
	return (
		p.x < OUT_MIN.x
		or p.y < OUT_MIN.y
		or p.z < OUT_MIN.z
		or p.x > OUT_MAX.x
		or p.y > OUT_MAX.y
		or p.z > OUT_MAX.z
	)


## A copy of the game ball on a layer of its own, as in test_court.gd, so a
## batch of rallies runs side by side and each copy meets the court and the
## paddle but never another copy.
func _spawn(rng: RandomNumberGenerator, pos: Vector3, top_speed: float) -> RigidBody3D:
	var copy := ball.duplicate() as RigidBody3D
	copy.collision_layer = SWEEP_LAYER
	copy.collision_mask = 1
	copy.freeze = false
	main.add_child(copy)
	copy.assist_target = ball.assist_target
	copy.assist = pick(rng, [0.0, 0.5, 0.5, 1.0])
	copy.global_position = pos
	copy.linear_velocity = _direction(rng) * rng.randf_range(0.0, top_speed)
	copy.angular_velocity = _direction(rng) * rng.randf_range(0.0, 40.0)
	copy._serving = rng.randf() < 0.1
	copy._max_speed = rng.randf_range(ball.base_max_speed, ball.absolute_max_speed)
	copy.set_meta("start", "%s v=%s" % [pos, copy.linear_velocity])
	return copy


## Snap one, two or three coordinates to just inside a wall.
func _into_a_corner(rng: RandomNumberGenerator, pos: Vector3) -> Vector3:
	var lo := Vector3(-3.0, 0.0, -6.25) + Vector3.ONE * 0.061
	var hi := Vector3(3.0, 4.5, 2.75) - Vector3.ONE * 0.061
	for axis in 3:
		if rng.randf() < 0.6:
			pos[axis] = lo[axis] if rng.randf() < 0.5 else hi[axis]
	return pos


## What is wrong with a ball this frame, or "". `may_leave` is for the one
## test where getting out of the court is not the ball's fault.
func _ball_problem(copy: RigidBody3D, may_leave: bool) -> String:
	if not is_finite_vec3(copy.global_position):
		return "position went to %s" % copy.global_position
	if not is_finite_vec3(copy.linear_velocity):
		return "velocity went to %s" % copy.linear_velocity
	if copy.linear_velocity.length() > ball.absolute_max_speed * 1.1:
		return "was doing %.2f m/s" % copy.linear_velocity.length()
	if not may_leave and _outside(copy.global_position):
		return "left the court at %s" % copy.global_position
	return ""


## Step a batch for two seconds, calling `each_frame` first on every one.
## Returns how many balls ended up outside the court. A ball with a problem is
## reported and retired, so one bad ball is one line and not a hundred.
func _run_batch(
	balls: Array[RigidBody3D], may_leave: bool, each_frame: Callable, report: Callable
) -> int:
	var left := 0
	for frame in seconds(2.0):
		await get_tree().physics_frame
		each_frame.call()
		for i in balls.size():
			var copy := balls[i]
			if copy == null:
				continue
			var problem := _ball_problem(copy, may_leave)
			var gone := _outside(copy.global_position)
			if problem != "":
				var start: String = copy.get_meta("start")
				report.call("ball %d (%s) %s on frame %d" % [i, start, problem, frame])
			if problem != "" or gone:
				left += 1 if gone else 0
				copy.queue_free()
				balls[i] = null
	for copy in balls:
		if copy != null:
			copy.queue_free()
	await step(1)
	return left


func _bench_the_game_ball() -> void:
	# The game's own ball sits these out, out of everyone's way.
	ball.freeze = true
	ball.collision_layer = 0


func test_no_rally_leaves_the_court_or_goes_nan() -> void:
	_bench_the_game_ball()
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(3):
			var rng := case_rng("rally", fuzz_seed, case)
			await case_start()
			var balls: Array[RigidBody3D] = []
			for i in SWEEP_BALLS:
				# Hard against a wall as often as out in the open: a ball that
				# starts a hair off a surface is the one that finds a seam.
				var pos := _in_court(rng, 0.061 if rng.randf() < 0.3 else 0.3)
				if rng.randf() < 0.3:
					pos = _into_a_corner(rng, pos)
				balls.append(_spawn(rng, pos, 30.0))
			await _run_batch(
				balls,
				false,
				func() -> void: pass,
				func(what: String) -> void: flunk("rally", fuzz_seed, case, what)
			)
			if flunked_enough():
				break
	assert_no_flunks("rally")


## A hand swinging the paddle about inside a box, one waypoint to the next, at
## up to `top_speed`. With `jump_chance` it also teleports now and then, which
## is what tracking does when it loses the controller and finds it again.
class Swing:
	var hand: XRController3D
	var rng: RandomNumberGenerator
	var lo: Vector3
	var hi: Vector3
	var top_speed: float
	var jump_chance: float
	var goal: Vector3
	var goal_basis: Basis
	var speed := 1.0

	func _anywhere() -> Vector3:
		return Vector3(
			rng.randf_range(lo.x, hi.x), rng.randf_range(lo.y, hi.y), rng.randf_range(lo.z, hi.z)
		)

	func _any_basis() -> Basis:
		var euler := Vector3(
			rng.randf_range(-PI, PI), rng.randf_range(-PI, PI), rng.randf_range(-PI, PI)
		)
		return Basis.from_euler(euler)

	func start() -> void:
		goal = _anywhere()
		goal_basis = _any_basis()
		hand.global_transform = Transform3D(goal_basis, goal)

	func advance(tick: float) -> void:
		var here := hand.global_position
		if here.distance_to(goal) < 0.01:
			# Mostly an arm's sweep from here, sometimes clear across the box.
			goal = _anywhere()
			if rng.randf() < 0.7:
				var reach := Vector3(
					rng.randf_range(-1.2, 1.2),
					rng.randf_range(-1.2, 1.2),
					rng.randf_range(-1.2, 1.2)
				)
				goal = (here + reach).clamp(lo, hi)
			goal_basis = _any_basis()
			speed = rng.randf_range(0.2, top_speed)
		if rng.randf() < jump_chance:
			here = _anywhere()
		else:
			here = here.move_toward(goal, speed * tick)
		var basis := hand.global_transform.basis.slerp(goal_basis, 0.15).orthonormalized()
		hand.global_transform = Transform3D(basis, here)


## Balls thrown at a paddle that is being swung about. Returns how many ended
## up outside the court.
func _swing_batch(
	rng: RandomNumberGenerator, wall_gap: float, jump_chance: float, report: Callable
) -> int:
	await case_start()
	var paddle: AnimatableBody3D = main.get_node("Paddle")
	var swing := Swing.new()
	swing.hand = main.get_node("XROrigin3D/RightHand")
	swing.rng = rng
	swing.lo = Vector3(-3.0, 0.0, -6.25) + Vector3.ONE * wall_gap
	swing.hi = Vector3(3.0, 4.5, 2.75) - Vector3.ONE * wall_gap
	swing.top_speed = paddle.max_swing_speed
	swing.jump_chance = jump_chance
	swing.start()
	# Headless there is no headset, so the paddle would otherwise follow the
	# mouse. This puts it on the controller node, which the test moves.
	paddle.set_flat_mode(false)
	paddle.reset_swing()
	await step(2)

	var balls: Array[RigidBody3D] = []
	for i in SWING_BALLS:
		# Within arm's length of the blade, or most of them never meet it.
		var pos := swing.goal + _direction(rng) * rng.randf_range(0.08, 0.5)
		pos = pos.clamp(Vector3(-2.93, 0.07, -6.18), Vector3(2.93, 4.43, 2.68))
		balls.append(_spawn(rng, pos, ball.absolute_max_speed))
	return await _run_batch(
		balls, wall_gap < 0.5, func() -> void: swing.advance(1.0 / PHYSICS_HZ), report
	)


## The blade is 26 cm from the grip and 22 cm from centre to corner, so a hand
## kept 60 cm off every wall is a paddle that never touches one.
func test_a_swing_in_open_court_never_knocks_the_ball_out() -> void:
	_bench_the_game_ball()
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(5):
			var rng := case_rng("swing", fuzz_seed, case)
			await _swing_batch(
				rng, 0.6, 0.0, func(what: String) -> void: flunk("swing", fuzz_seed, case, what)
			)
			if flunked_enough():
				break
	assert_no_flunks("swing")


## The paddle is kinematic and the walls are static, so a ball caught between
## the two has nowhere to go and the solver puts it through the wall. That is
## not asserted against here: there is nothing in ball.gd to fix, and game.gd
## calls a ball outside the court a miss at once (test_court.gd pins that).
## What must still hold with the paddle in the walls and jumping about is that
## the ball stays a ball - finite, and no faster than the ceiling. The count
## of balls pinned out is printed, so a change to the court or the paddle that
## moves it shows up in the log.
func test_a_paddle_in_the_walls_cannot_break_the_ball() -> void:
	_bench_the_game_ball()
	var pinned_out := 0
	var thrown := 0
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(4):
			var rng := case_rng("pinned", fuzz_seed, case)
			pinned_out += await _swing_batch(
				rng, -0.3, 0.02, func(what: String) -> void: flunk("pinned", fuzz_seed, case, what)
			)
			thrown += SWING_BALLS
			if flunked_enough():
				break
	gut.p(
		"pinned: %d of %d balls were pushed out of the court by the paddle" % [pinned_out, thrown]
	)
	assert_no_flunks("pinned")


## A rally point is a ball coming back to the front wall off the serve or the
## paddle, so between two paddle touches the wall pays at most once. Balls by
## the front wall, steep and slow as often as not, are the ones that used to
## chatter against it and pay on every touch (test_rally.gd has two).
func test_the_wall_pays_once_per_return() -> void:
	_bench_the_game_ball()
	# In an array because a lambda gets its own copy of a plain local.
	var chattered := [0]
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(2):
			var rng := case_rng("wall_pays", fuzz_seed, case)
			await case_start()
			var balls: Array[RigidBody3D] = []
			for i in SWEEP_BALLS:
				var pos := _in_court(rng, 0.061)
				pos.z = rng.randf_range(-6.25 + 0.061, -5.0)
				var copy := _spawn(rng, pos, 30.0)
				if rng.randf() < 0.6:
					copy.linear_velocity = Vector3(
						rng.randf_range(-2.0, 2.0),
						rng.randf_range(-16.0, 16.0),
						rng.randf_range(-2.0, 1.0)
					)
					copy.set_meta("start", "%s v=%s" % [pos, copy.linear_velocity])
				copy.set_meta("paid", 0)
				copy.paddle_hit.connect(func(_impact: float) -> void: copy.set_meta("paid", 0))
				copy.wall_hit.connect(
					func(_rally: int) -> void:
						var paid: int = copy.get_meta("paid") + 1
						copy.set_meta("paid", paid)
						if paid == 2:
							chattered[0] += 1
							flunk(
								"wall_pays",
								fuzz_seed,
								case,
								"ball (%s) scored twice with no return" % copy.get_meta("start")
							)
				)
				balls.append(copy)
			await _run_batch(
				balls,
				false,
				func() -> void: pass,
				func(what: String) -> void: flunk("wall_pays", fuzz_seed, case, what)
			)
			if flunked_enough():
				break
	gut.p("wall_pays: %d balls scored twice without a return" % chattered[0])
	assert_no_flunks("wall_pays")
