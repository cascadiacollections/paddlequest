extends PaddleFuzz

## The wall targets, over far more placements and far messier hits than
## test_targets.gd tries. Where a panel lands is a random draw on every
## respawn, so "it was in its band the three times the test looked" is not the
## same claim as "it is always in its band".

const TargetsScript := preload("res://scripts/targets.gd")

## The panels' collision box, from main.tscn. Half of it is how far a panel
## reaches past the point targets.gd places.
const PANEL_SIZE := Vector2(0.5, 0.5)
## The front wall's inside face, as the court's walls leave it.
const WALL_MIN := Vector2(-3.0, 0.0)
const WALL_MAX := Vector2(3.0, 4.5)


## A Targets node of its own with `rng_seed`, built by hand so the seed is in
## place before _ready runs.
func _seeded_targets(rng_seed: int) -> Node3D:
	var node := Node3D.new()
	node.set_script(TargetsScript)
	node.rng_seed = rng_seed
	for i in 3:
		node.add_child(Area3D.new())
	add_child(node)
	return node


func _panels(node: Node3D) -> Array[Area3D]:
	var panels: Array[Area3D] = []
	for child in node.get_children():
		if child is Area3D:
			panels.append(child)
	return panels


## True when two panels share some of the wall. The bands in targets.gd keep
## the panels' centres apart, but only by 0.2 m, and a panel is 0.5 m wide.
func _overlapping(node: Node3D) -> bool:
	var panels := _panels(node)
	for i in panels.size():
		for j in range(i + 1, panels.size()):
			var gap := (panels[i].position - panels[j].position).abs()
			if gap.x < PANEL_SIZE.x and gap.y < PANEL_SIZE.y:
				return true
	return false


## What is wrong with where the panels are, or "".
func _misplaced(node: Node3D) -> String:
	var bands := TargetsScript.BANDS
	var panels := _panels(node)
	for i in panels.size():
		var at := panels[i].position
		var band: Vector2 = bands[i % bands.size()]
		if not is_finite_vec3(at):
			return "panel %d is at %s" % [i, at]
		if at.x < band.x or at.x > band.y:
			return "panel %d at x=%.3f is outside its band %s" % [i, at.x, band]
		if at.y < node.height_range.x or at.y > node.height_range.y:
			return "panel %d at y=%.3f is outside %s" % [i, at.y, node.height_range]
		# All of it on the wall, not just its centre.
		if (
			at.x - PANEL_SIZE.x / 2.0 < WALL_MIN.x
			or at.x + PANEL_SIZE.x / 2.0 > WALL_MAX.x
			or at.y - PANEL_SIZE.y / 2.0 < WALL_MIN.y
			or at.y + PANEL_SIZE.y / 2.0 > WALL_MAX.y
		):
			return "panel %d at %s hangs off the wall" % [i, at]
	return ""


func test_every_seed_places_every_panel_on_the_wall_in_its_band() -> void:
	var layouts := 0
	var overlapping := 0
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(1500):
			var rng := case_rng("target_placement", fuzz_seed, case)
			var rng_seed := rng.randi_range(1, 2147483647)
			var node := _seeded_targets(rng_seed)
			var problem := _misplaced(node)
			layouts += 1
			overlapping += int(_overlapping(node))
			# Then the respawns, which draw from the same generator.
			for respawn in rng.randi_range(0, 12):
				if problem != "":
					break
				var index := rng.randi_range(0, 2)
				node._relocate(node.get_child(index), index)
				problem = _misplaced(node)
			node.free()
			if problem != "":
				flunk("target_placement", fuzz_seed, case, "rng_seed %d: %s" % [rng_seed, problem])
			if flunked_enough():
				break
	assert_no_flunks("target_placement")
	# Counted, not failed. Two neighbours can land close enough to share an
	# edge, and one ball through the shared part pays both. Keeping them apart
	# means moving the bands, which changes what the wall looks like to play
	# against, so the number is here for whoever makes that call.
	gut.p("overlapping: %d of %d opening layouts had two panels touching" % [overlapping, layouts])


## Hits in any order, on live panels and dark ones, by the ball and by things
## that are not the ball, with respawns landing in between. Each live panel
## pays once per hit, a dark one never pays, and every panel comes back.
func test_no_run_of_hits_double_pays_or_loses_a_panel() -> void:
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(40):
			var rng := case_rng("target_hits", fuzz_seed, case)
			var problem := await _play_hits(rng)
			if problem != "":
				flunk("target_hits", fuzz_seed, case, problem)
			if flunked_enough():
				break
	assert_no_flunks("target_hits")


func _play_hits(rng: RandomNumberGenerator) -> String:
	await case_start()
	# Panels and nothing else. In the main scene the game would serve partway
	# through and the real ball would add hits of its own to the ones below.
	var targets := _seeded_targets(rng.randi_range(1, 2147483647))
	targets.respawn_delay = pick(rng, [0.03, 0.1, 0.3])
	var paid: Array[int] = []
	targets.target_hit.connect(func(bonus: int) -> void: paid.append(bonus))
	var ball_body := RigidBody3D.new()
	ball_body.freeze = true
	var bystander := StaticBody3D.new()
	targets.add_child(ball_body)
	targets.add_child(bystander)
	var problem := await _hit_the_panels(
		rng, targets, _panels(targets), [ball_body, bystander], paid
	)
	targets.free()
	return problem


func _hit_the_panels(
	rng: RandomNumberGenerator,
	targets: Node3D,
	panels: Array[Area3D],
	bodies: Array[Node3D],
	paid: Array[int]
) -> String:
	for event in rng.randi_range(3, 30):
		var panel: Area3D = pick(rng, panels)
		var live := panel.monitoring
		var before := paid.size()
		var by_ball := rng.randf() < 0.8
		panel.body_entered.emit(bodies[0] if by_ball else bodies[1])
		var owed := 1 if live and by_ball else 0
		if paid.size() - before != owed:
			return (
				"a hit by %s on a %s panel paid %d times"
				% [
					"the ball" if by_ball else "something else",
					"live" if live else "dark",
					paid.size() - before
				]
			)
		if owed == 1 and (paid[-1] != targets.bonus or panel.visible):
			return "a struck panel paid %d and stayed lit=%s" % [paid[-1], panel.visible]
		# At least one frame: Godot applies the monitoring change deferred,
		# and no body enters the same area twice inside one physics step.
		await step(pick(rng, [1, 1, 2, 5, 12, 30]))
		for other in panels:
			if other.visible != other.monitoring:
				return "a panel is lit=%s but detecting=%s" % [other.visible, other.monitoring]

	# The respawn is a SceneTreeTimer; give the longest one time to land.
	await step(seconds(targets.respawn_delay) + 4)
	for i in panels.size():
		if not (panels[i].visible and panels[i].monitoring):
			return "panel %d never came back" % i
	return _misplaced(targets)
