extends PaddleTest

## The court is six boxes. They used to meet only at their inside edges, which
## left a notch along every corner, and a fast ball aimed into one went
## straight out of the court. Nothing noticed until the stall timer re-served
## six seconds later. The colliders now overlap, and game.gd calls a ball that
## gets out anyway a miss at once.

## Inside faces of the walls, plus the wall thickness. Past this the ball has
## gone through a wall or out through a corner.
const OUT_MIN := Vector3(-3.2, -0.2, -6.45)
const OUT_MAX := Vector3(3.2, 4.7, 2.95)

## Random in-court states, fired in every direction at rally speeds. On the
## old court 11 of these 2,000 got out.
const SWEEP_SEED := 4242
const SWEEP_BATCHES := 4
const SWEEP_BATCH := 500
## Not the court's layer, so the copies never collide with one another.
const SWEEP_LAYER := 2


func before_each() -> void:
	await build_scene()


## Only the physics: no re-serves, no miss zone, no out-of-court call, so a
## ball that escapes keeps going and the test sees it.
func _physics_only() -> void:
	game.set_process(false)
	(main.get_node("MissZone") as Area3D).monitoring = false


func _launch(pos: Vector3, velocity: Vector3, max_speed: float) -> void:
	ball.linear_velocity = Vector3.ZERO
	ball.angular_velocity = Vector3.ZERO
	ball.global_position = pos
	ball.linear_velocity = velocity
	ball._serving = false
	ball._max_speed = max_speed


func _outside(p: Vector3) -> bool:
	return (
		p.x < OUT_MIN.x
		or p.y < OUT_MIN.y
		or p.z < OUT_MIN.z
		or p.x > OUT_MAX.x
		or p.y > OUT_MAX.y
		or p.z > OUT_MAX.z
	)


## Frames until the ball leaves the court, or -1 if it stays in.
func _escape_frame(frames: int) -> int:
	for f in frames:
		await get_tree().physics_frame
		if _outside(ball.global_position):
			return f
	return -1


func test_a_ball_into_the_top_left_back_corner_stays_in() -> void:
	# Found by fuzzing: this went out past x = -3.17 within a few frames.
	_physics_only()
	_launch(Vector3(-2.793, 4.365, 1.081), Vector3(-14.78, 11.51, 10.94), 22.0)
	var out := await _escape_frame(seconds(2.0))
	assert_eq(out, -1, "the ball should bounce out of the corner, not through it")


func test_random_rallies_never_leave_the_court() -> void:
	# At real time, one ball at a time, this many two-second rallies would
	# take most of an hour. They run side by side instead: copies of the game
	# ball on a layer of their own, so they hit the court and the paddle but
	# never each other.
	_physics_only()
	# The game's own ball sits this one out, out of everyone's way.
	ball.freeze = true
	ball.collision_layer = 0
	var rng := RandomNumberGenerator.new()
	rng.seed = SWEEP_SEED
	var escaped: Array[String] = []
	for batch in SWEEP_BATCHES:
		var balls: Array[RigidBody3D] = []
		var starts: Array[String] = []
		for i in SWEEP_BATCH:
			var copy := ball.duplicate() as RigidBody3D
			copy.collision_layer = SWEEP_LAYER
			copy.collision_mask = 1
			copy.freeze = false
			main.add_child(copy)
			copy.assist_target = ball.assist_target
			var pos := Vector3(
				rng.randf_range(-2.9, 2.9), rng.randf_range(0.1, 4.4), rng.randf_range(-6.1, 2.6)
			)
			var dir := Vector3(
				rng.randf_range(-1, 1), rng.randf_range(-1, 1), rng.randf_range(-1, 1)
			)
			var velocity := dir.normalized() * rng.randf_range(5.0, 22.0)
			copy.global_position = pos
			copy.linear_velocity = velocity
			copy._serving = false
			copy._max_speed = rng.randf_range(ball.base_max_speed, ball.absolute_max_speed)
			balls.append(copy)
			starts.append("%s v=%s" % [pos, velocity])

		for f in seconds(2.0):
			await get_tree().physics_frame
			for i in balls.size():
				if balls[i] != null and _outside(balls[i].global_position):
					escaped.append(starts[i])
					balls[i].queue_free()
					balls[i] = null
		for copy in balls:
			if copy != null:
				copy.queue_free()
		await step(1)
	assert_eq(escaped.size(), 0, "balls that left the court: %s" % [escaped])


func test_a_ball_outside_the_court_is_a_miss_at_once() -> void:
	await await_serve()
	assert_true(game._in_play, "the served ball should be in play")
	ball.linear_velocity = Vector3.ZERO
	ball.global_position = Vector3(-4.0, 2.0, 0.0)
	await step(3)
	assert_string_contains(label_text(), "Miss", "an escaped ball should be called a miss")
	assert_false(game._in_play, "and taken out of play until the re-serve")


func test_a_ball_against_a_wall_is_not_called_out() -> void:
	var inside := [
		Vector3(-3.0, 2.0, 0.0),
		Vector3(3.15, 2.0, 0.0),
		Vector3(0.0, -0.1, 0.0),
		Vector3(0.0, 4.6, -6.3),
		Vector3(2.9, 0.1, 2.8),
	]
	for p in inside:
		ball.global_position = p
		assert_false(game._ball_out_of_court(), "%s is in the court" % p)

	for p in [Vector3(-3.5, 2.0, 0.0), Vector3(0.0, 5.0, 0.0), Vector3(0.0, 2.0, 3.2)]:
		ball.global_position = p
		assert_true(game._ball_out_of_court(), "%s is out" % p)
