extends PaddleTest

## What counts as a return. The rally is the number of times the ball has come
## back to the front wall off the serve or the paddle; each one also raises the
## speed ceiling by rally_gain.
##
## Every front-wall contact used to count. A near-vertical ball by the front
## wall is pushed back into it on every tick by the horizontal speed floor, so
## it chattered against the wall - 29 hits in two seconds with nobody near it -
## and each hit raised the rally, wrote a new best to disk, took the speed
## ceiling to its hard limit and reset the stall timer that exists to rescue
## exactly that ball. Found by fuzzing; the two pinned launches below are the
## worst it turned up.

## Position and velocity of two balls that chattered on main: one by the right
## wall, one under the ceiling.
const CHATTER := [
	[Vector3(2.761227, 1.41923, -5.719544), Vector3(1.098373, -14.61063, -0.250719)],
	[Vector3(1.172931, 4.14806, -5.6298), Vector3(1.219785, -12.96309, -0.893945)],
]

var wall_hits := 0


func before_each() -> void:
	await build_scene()
	await await_serve()
	wall_hits = 0
	ball.wall_hit.connect(func(_rally: int): wall_hits += 1)


func _front_wall() -> Node:
	return main.get_node("Court/FrontWall")


func _paddle() -> Node:
	return main.get_node("Paddle")


## A fresh serve, then the ball put somewhere by hand, as if it had got there
## in play. The serve has not reached the wall yet, so the first front-wall
## touch is still the serve's and counts once.
func _launch(pos: Vector3, velocity: Vector3) -> void:
	game._serve()
	await step(1)
	ball._serving = false
	ball.angular_velocity = Vector3.ZERO
	ball.global_position = pos
	ball.linear_velocity = velocity


func test_a_ball_chattering_on_the_front_wall_scores_once() -> void:
	for launch in CHATTER:
		await _launch(launch[0], launch[1])
		wall_hits = 0
		await step(seconds(2.0))
		assert_lte(rally(), 1, "no return, no rally: launched at %s %s" % launch)
		assert_lte(wall_hits, 1, "a wall the ball never left is one hit")
		assert_lte(
			ball.get("_max_speed"),
			ball.base_max_speed * ball.rally_gain + 0.001,
			"the speed ceiling should not climb with no return"
		)


func test_the_stall_timer_rescues_a_ball_chattering_on_the_front_wall() -> void:
	game.stall_timeout = 1.0
	var launch: Array = CHATTER[1]
	await _launch(launch[0], launch[1])
	var token: int = game.get("_serve_token")
	var reserved := await step_until(
		func(): return "Stuck" in label_text() or game.get("_serve_token") != token,
		seconds(game.stall_timeout + 1.0)
	)
	assert_true(reserved, "a ball making no progress should be re-served")


func test_a_return_scores_and_a_second_touch_does_not() -> void:
	game.set_process(false)
	ball.serve(Vector3(0.0, 1.25, 1.5), Vector3(0.0, 1.25, WALL_Z))
	ball._on_body_entered(_front_wall())
	assert_eq(ball.get("_rally"), 1, "the serve reaching the wall is the first point")
	ball._on_body_entered(_front_wall())
	assert_eq(ball.get("_rally"), 1, "touching the wall again without a return is not a point")
	ball._on_body_entered(_paddle())
	ball._on_body_entered(_front_wall())
	assert_eq(ball.get("_rally"), 2, "back off the paddle and into the wall is a point")
	ball._on_body_entered(_paddle())
	ball._on_body_entered(_paddle())
	ball._on_body_entered(_front_wall())
	ball._on_body_entered(_front_wall())
	assert_eq(ball.get("_rally"), 3, "two touches of the paddle are still one return")


func test_a_serve_rearms_the_count() -> void:
	game.set_process(false)
	ball.serve(Vector3(0.0, 1.25, 1.5), Vector3(0.0, 1.25, WALL_Z))
	ball._on_body_entered(_front_wall())
	ball.serve(Vector3(0.0, 1.25, 1.5), Vector3(0.0, 1.25, WALL_Z))
	ball._on_body_entered(_front_wall())
	assert_eq(ball.get("_rally"), 1, "a new serve starts at zero and its wall hit counts")


## The difficulty curve: the ceiling after n returns is base * gain^n, held at
## the absolute limit, never falling and never past it.
func test_the_speed_ceiling_follows_its_curve() -> void:
	game.set_process(false)
	ball.serve(Vector3(0.0, 1.25, 1.5), Vector3(0.0, 1.25, WALL_Z))
	var last: float = ball.get("_max_speed")
	for n in range(1, 40):
		if n > 1:
			ball._on_body_entered(_paddle())
		ball._on_body_entered(_front_wall())
		var ceiling: float = ball.get("_max_speed")
		var expected := minf(ball.base_max_speed * pow(ball.rally_gain, n), ball.absolute_max_speed)
		assert_almost_eq(ceiling, expected, 0.001, "ceiling after %d returns" % n)
		assert_gte(ceiling, last, "the ceiling never drops within a rally")
		assert_lte(ceiling, ball.absolute_max_speed, "the ceiling never passes the hard limit")
		last = ceiling
	assert_eq(ball.get("_rally"), 39, "every return counted")
