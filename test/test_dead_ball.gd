extends PaddleTest

## Between a miss and the next serve the ball is dead. It used to keep scoring:
## the speed floor holds it at rally pace, so it bounces off the back wall and
## can reach the front wall inside serve_delay, which raised the rally (and
## could write a new best to disk) for a ball the player had already missed.
##
## Opening the menu in that window used to unfreeze the ball: the queued serve
## still fired, and serving toggles freeze off. On resume the game thought no
## ball was in play, so it ignored misses and the stall timer, and stayed stuck.


func before_each() -> void:
	await build_scene()
	await await_serve()


func best() -> int:
	for line in label_text().split("\n"):
		if line.begins_with("best"):
			return int(line.replace("best", "").strip_edges())
	return -1


func miss() -> void:
	ball.linear_velocity = Vector3.ZERO
	ball.global_position = (main.get_node("MissZone") as Area3D).global_position
	await step(5)
	assert_string_contains(label_text(), "Miss", "the ball should have been missed")


func test_a_missed_ball_off_the_front_wall_does_not_score() -> void:
	await miss()
	var best_before := best()

	# The missed ball comes back down the court fast and hits the front wall
	# before the re-serve.
	ball.global_position = Vector3(0.0, 1.7, WALL_Z + 0.5)
	ball.linear_velocity = Vector3(0.0, 0.0, -12.0)
	await step(15)

	assert_string_contains(label_text(), "Miss", "a dead ball should not replace the miss")
	assert_eq(rally(), -1, "a dead ball should not start a rally")
	assert_eq(best(), best_before, "a dead ball should not set a best")


func test_a_missed_ball_through_a_target_does_not_score() -> void:
	await miss()
	var target: Area3D = main.get_node("Targets").get_child(0)
	assert_true(target.monitoring, "precondition: the target is available")
	ball.linear_velocity = Vector3.ZERO
	ball.global_position = target.global_position
	await step(10)

	assert_eq(points(), 0, "a dead ball should not score a target bonus")
	assert_true(target.visible, "a dead ball should not darken the target")
	assert_true(target.monitoring, "the target should remain available for the next rally")


func test_the_menu_holds_a_pending_serve_until_it_closes() -> void:
	var menu: Node3D = main.get_node("PauseMenu")
	await miss()
	menu.open()

	await step(seconds(game.serve_delay + 0.5))
	assert_true(ball.freeze, "the ball should stay frozen while the menu is open")

	menu.close()
	await await_serve()
	assert_false(ball.freeze, "closing the menu should serve")
	assert_true(game._in_play, "the served ball should be in play")


func test_pausing_and_resuming_during_a_miss_preserves_the_miss_label() -> void:
	var menu: Node3D = main.get_node("PauseMenu")
	await miss()

	menu.open()
	await step(2)
	menu.close()
	await step(2)

	assert_false(game._in_play, "the dead ball is still waiting for the queued serve")
	assert_string_contains(
		label_text(), "Miss", "closing the menu before the re-serve must not replace the miss label"
	)
	assert_eq(rally(), -1, "closing the menu during a dead ball must not display rally 0")
