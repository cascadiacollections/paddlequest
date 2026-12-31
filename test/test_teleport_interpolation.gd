extends PaddleTest

## Physics interpolation draws a node between its last two ticks. Moving one
## between ticks is drawn as a flight there until the next tick: a served ball
## flashed up mid-court on its way from wherever the last rally ended, and a
## respawned target or a reopened menu on its way from its last place.

const FAR := Vector3(2.0, 0.5, 1.5)


func before_each() -> void:
	await build_scene()
	await await_serve()


func test_a_served_ball_is_drawn_at_the_serve_point() -> void:
	await _assert_drawn_where_it_jumps(ball, func() -> void: game._serve())


func test_a_respawned_target_is_drawn_where_it_landed() -> void:
	var targets: Node3D = main.get_node("Targets")
	var target: Area3D = targets.get_child(0)
	await _assert_drawn_where_it_jumps(
		target,
		func() -> void:
			target.visible = false
			targets._relocate(target, 0)
			target.visible = true
	)


func test_a_reopened_menu_is_drawn_in_front_of_the_player() -> void:
	var menu: Node3D = main.get_node("PauseMenu")
	await _assert_drawn_where_it_jumps(
		menu,
		func() -> void:
			menu.close()
			menu.open()
	)


## Move `node` to FAR, let that settle, then `jump` and check the next frame.
## The flight shows only in a frame drawn before another tick has run, and
## clearly only early in the tick, so jump again until there is such a frame.
func _assert_drawn_where_it_jumps(node: Node3D, jump: Callable) -> void:
	for attempt in 100:
		node.global_position = FAR
		if node is RigidBody3D:
			node.linear_velocity = Vector3.ZERO
		await step(3 + attempt % 3)
		await get_tree().process_frame

		var tick := Engine.get_physics_frames()
		jump.call()
		await get_tree().process_frame
		if Engine.get_physics_frames() != tick or Engine.get_physics_interpolation_fraction() > 0.8:
			continue

		assert_gt(node.global_position.distance_to(FAR), 0.5, "precondition: it should have jumped")
		assert_almost_eq(
			node.get_global_transform_interpolated().origin,
			node.global_position,
			Vector3.ONE * 0.01,
			"%s should be drawn where it jumped to" % node.name
		)
		return
	fail_test("no frame was drawn between two ticks")
