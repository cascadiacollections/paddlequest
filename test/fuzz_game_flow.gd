extends PaddleFuzz

## The game loop and the pause menu under buttons mashed in any order.
##
## Serving, missing, the stall timer, the queued re-serve and the menu are five
## small state machines that share a ball. Every bug test_dead_ball.gd exists
## for was two of them disagreeing about whose turn it was: a serve that came
## due behind the menu, a dead ball that still scored. Those were found by
## playing. This looks for the next one by doing what a player's hands and a
## bouncing ball do - press, hold, open, close, miss, get stuck - a few
## thousand events at a time in no sensible order, and asking after each one
## whether the pieces still agree. At the end of every case it takes its hands
## off and waits: whatever happened, the game has to serve again.
##
## Events go in where the game takes them: the controllers' button_pressed
## signal, _unhandled_input, the keyboard actions the menu and locomotion fall
## back to. The ball is moved by hand, as test_scoring.gd moves it.

const BUTTONS: Array[String] = [
	"menu_button",
	"menu_button",
	"ax_button",
	"by_button",
	"trigger_click",
	"grip_click",
	"primary_click",
	"not_a_button",
	"",
]
const HELD_ACTIONS: Array[String] = ["ui_up", "ui_down", "ui_left", "ui_right"]
## Frames to let pass after an event. Mostly few, so events land on top of one
## another; sometimes enough to cross serve_delay or the menu's repeat delay.
const WAITS: Array[int] = [0, 0, 1, 1, 2, 5, 12, 30, 60, 130]

var menu: Node3D
var origin: XROrigin3D
var paddle: AnimatableBody3D
var targets: Node3D
var _trail: PackedStringArray = []
var _best_seen := 0
var _points_seen := 0
var _in_play_seen := false
## The longest a queued serve can still be away: the scene queues its first
## one in _ready, at the shipped delay, before a case gets to shorten it.
var _longest_delay := 0.0


func after_each() -> void:
	_release_keys()
	await drop_scene()


func _release_keys() -> void:
	for action in HELD_ACTIONS:
		Input.action_release(action)


func _begin_case(rng: RandomNumberGenerator) -> void:
	_release_keys()
	await fresh_scene(rng.randi())
	menu = main.get_node("PauseMenu")
	origin = main.get_node("XROrigin3D")
	paddle = main.get_node("Paddle")
	targets = main.get_node("Targets")
	_trail = PackedStringArray()
	_best_seen = 0
	_points_seen = 0
	_in_play_seen = false
	# Headless the game believes it is running flat, where Esc quits the
	# process - and the test run with it. In the headset Esc opens the menu,
	# which is the path worth fuzzing, so tell it that is where it is.
	game.set("_xr", true)
	_longest_delay = game.serve_delay
	if rng.randf() < 0.5:
		# Shorter timers put the serve and the stall inside the event stream
		# instead of mostly after it. The shipped values run the other half.
		game.serve_delay = pick(rng, [0.05, 0.3])
		game.stall_timeout = pick(rng, [0.4, 1.5])
		targets.respawn_delay = pick(rng, [0.05, 0.4])


func _press(action: String) -> InputEventAction:
	var event := InputEventAction.new()
	event.action = action
	event.pressed = true
	return event


## Whether the next accept would pick Quit. activate() then calls
## get_tree().quit(), which is correct and would end the test run, so the one
## thing this fuzzer never does is confirm that row.
func _would_quit() -> bool:
	return menu.is_open() and menu.selected_item() == menu.QUIT


## One random event, and a word for it to go in the trail a failure prints.
func _do_event(rng: RandomNumberGenerator) -> String:
	var kind := rng.randi_range(0, 15)
	if kind <= 8:
		return _press_something(rng, kind)
	if kind <= 14:
		return _move_something(rng, kind)
	return "wait"


## The player's side of it: controller buttons, keys, held sticks.
func _press_something(rng: RandomNumberGenerator, kind: int) -> String:
	var did := "skip"
	match kind:
		0, 1, 2, 3:
			var button: String = pick(rng, BUTTONS)
			var hand: String = pick(rng, ["LeftHand", "RightHand"])
			if not (button in ["ax_button", "trigger_click"] and _would_quit()):
				(origin.get_node(hand) as XRController3D).button_pressed.emit(button)
				did = button
		4:
			if not _would_quit():
				game._unhandled_input(_press("ui_accept"))
				did = "accept"
		5:
			game._unhandled_input(_press("ui_cancel"))
			did = "cancel"
		6:
			game._unhandled_input(_press(pick(rng, ["ui_left", "ui_text_submit", "ui_focus_next"])))
			did = "other key"
		_:
			var action: String = pick(rng, HELD_ACTIONS)
			if rng.randf() < 0.6:
				Input.action_press(action)
				did = "hold " + action
			else:
				Input.action_release(action)
				did = "release " + action
	return did


## The world's side: the ball put somewhere the rules have an opinion about.
func _move_something(rng: RandomNumberGenerator, kind: int) -> String:
	var did := "paddle moved"
	match kind:
		9:
			ball.linear_velocity = Vector3.ZERO
			ball.global_position = (main.get_node("MissZone") as Area3D).global_position
			did = "ball to miss zone"
		10:
			ball.linear_velocity = Vector3.ZERO
			ball.global_position = pick(
				rng, [Vector3(-4.0, 2.0, 0.0), Vector3(0.0, 6.0, -2.0), Vector3(0.0, -1.0, -3.0)]
			)
			did = "ball out of court"
		11:
			var panel: Area3D = targets.get_child(rng.randi_range(0, 2))
			ball.linear_velocity = Vector3.ZERO
			ball.global_position = panel.global_position
			did = "ball to target"
		12:
			ball.global_position = Vector3(rng.randf_range(-2.5, 2.5), 1.7, WALL_Z + 0.5)
			ball.linear_velocity = Vector3(0.0, 0.0, -12.0)
			did = "ball at front wall"
		13:
			# Dead still in mid-air, or going straight up and down.
			ball.global_position = Vector3(0.0, 2.0, -3.0)
			ball.linear_velocity = pick(rng, [Vector3.ZERO, Vector3(0.0, 6.0, 0.0)])
			did = "ball stalled"
		_:
			paddle.set("_flat_aim", Vector2(rng.randf_range(-1.2, 1.2), rng.randf_range(-0.8, 0.8)))
	return did


## What has to be true between any two events, whatever they were. `panel`
## also reads the menu against the settings file, which is worth doing after an
## event and not on every frame in between.
func _check_state(panel := false) -> String:
	var problem := _menu_problem()
	if problem == "":
		problem = _score_problem()
	if problem == "" and panel and menu.is_open():
		problem = _check_menu_panel()
	return problem


## The pause menu and everything it is meant to hold still.
func _menu_problem() -> String:
	var open: bool = menu.is_open()
	var problem := ""
	if menu.visible != open:
		problem = "menu open=%s but visible=%s" % [open, menu.visible]
	elif not menu.ITEMS.has(menu.selected_item()):
		problem = "the menu selection is off the list"
	elif ball.freeze != open:
		problem = "ball frozen=%s with the menu open=%s" % [ball.freeze, open]
	elif origin.get("_locked") != open:
		problem = "locomotion locked=%s with the menu open=%s" % [origin.get("_locked"), open]
	elif open and game.get("_in_play"):
		problem = "a rally is in play behind the open menu"
	elif game.get("_serve_on_close") and not open:
		problem = "a serve is waiting for a menu that is not open"
	elif get_tree().paused:
		problem = "the scene tree is paused"
	elif not (is_finite_vec3(ball.global_position) and is_finite_vec3(ball.linear_velocity)):
		problem = "the ball is at %s doing %s" % [ball.global_position, ball.linear_velocity]
	return problem


## The scores, against what they were the last time this looked.
func _score_problem() -> String:
	var in_play: bool = game.get("_in_play")
	var best: int = game.get("_best")
	var points: int = game.get("_points")
	var rally_now: int = game.get("_rally")
	var text := label_text()
	var problem := ""
	if best < _best_seen or points < _points_seen:
		problem = (
			"a score went down: best %d -> %d, points %d -> %d"
			% [_best_seen, best, _points_seen, points]
		)
	elif rally_now > best or rally_now < 0:
		problem = "rally %d with best %d" % [rally_now, best]
	elif points % targets.bonus != 0:
		problem = "%d points is not a whole number of targets" % points
	elif best != _best_seen and SaveGame.load_best() != best:
		problem = "best is %d on screen and %d on disk" % [best, SaveGame.load_best()]
	# A dead ball is still moving and still hits things. None of it counts.
	elif (best != _best_seen or points != _points_seen) and not (in_play or _in_play_seen):
		problem = "scored (best %d, %d points) with no ball in play" % [best, points]
	elif not text.contains("best  %d" % best) or not text.contains("%d pts" % points):
		problem = (
			"the label says '%s' with best %d and %d points" % [text.c_escape(), best, points]
		)
	_best_seen = best
	_points_seen = points
	_in_play_seen = in_play
	return problem


func _check_menu_panel() -> String:
	var lines: PackedStringArray = (menu.get_node("Label") as Label3D).text.split("\n")
	var marked := 0
	for line in lines:
		if line.begins_with("> "):
			marked += 1
			if not line.begins_with("> " + menu.LABELS[menu.selected_item()]):
				return "the panel marks '%s', the selection is %s" % [line, menu.selected_item()]
	if marked != 1:
		return "the panel marks %d rows" % marked
	for key in SaveGame.DEFAULTS:
		var wanted: String = (
			menu.LABELS[key] + (":  on" if SaveGame.load_setting(key) else ":  off")
		)
		if not "\n".join(lines).contains(wanted):
			return "the panel does not say '%s'" % wanted
	if origin.get("_snap_turn") != SaveGame.load_setting("snap_turn"):
		return "locomotion is not running the snap turn setting"
	if origin.get("_seated") != SaveGame.load_setting("seated"):
		return "locomotion is not running the seated setting"
	return ""


## Opening the menu has to remember the ball's motion and closing it has to
## give it back, or a resumed rally drops dead where it was paused.
func _check_pause_keeps_motion(was_open: bool, was_moving: Vector3, waiting: bool) -> String:
	if not was_open and menu.is_open() and game.get("_held_velocity") != was_moving:
		return "paused a ball doing %s and held %s" % [was_moving, game.get("_held_velocity")]
	if was_open and not menu.is_open() and not waiting:
		if ball.linear_velocity != game.get("_held_velocity"):
			return (
				"resumed at %s, was holding %s" % [ball.linear_velocity, game.get("_held_velocity")]
			)
	return ""


## Step until `done` or for `frames`, checking the state on every one. Returns
## what broke, or "" - in which case `done` says whether it got there.
func _watch_until(done: Callable, frames: int) -> String:
	for frame in frames:
		if done.call():
			return ""
		await get_tree().physics_frame
		var problem := _check_state()
		if problem != "":
			return problem
	return ""


## Hands off. The menu is closed if it was open, and from there the game has
## to get a ball into play by itself and then keep something happening.
func _check_it_recovers() -> String:
	_release_keys()
	if menu.is_open():
		menu.toggle()
	var serving := func() -> bool:
		return game.get("_in_play") and not ball.freeze and not game._ball_out_of_court()
	var problem := await _watch_until(serving, seconds(_longest_delay + 0.5))
	if problem != "":
		return problem
	if not serving.call():
		return (
			"no ball in play %.1f s after the last input (in_play=%s, frozen=%s, at %s)"
			% [_longest_delay + 0.5, game.get("_in_play"), ball.freeze, ball.global_position]
		)
	# In play is not the same as alive: a ball that can neither score nor be
	# missed is the wedge the stall timer exists for. Something has to happen
	# - a return, a miss, a re-serve - within that timer plus the four seconds
	# it takes the slowest ball to get from the front wall to the paddle and
	# back, which is the longest a live rally goes between two of them.
	var token: int = game.get("_serve_token")
	var rally_then: int = game.get("_rally")
	var moving_on := func() -> bool:
		return game.get("_serve_token") != token or game.get("_rally") != rally_then
	problem = await _watch_until(moving_on, seconds(game.stall_timeout + 4.0))
	if problem != "":
		return problem
	if not moving_on.call():
		return (
			"a ball in play at %s made no progress and was never re-served" % ball.global_position
		)
	return _check_state(true)


func _play_case(rng: RandomNumberGenerator) -> String:
	await _begin_case(rng)
	for event in rng.randi_range(5, 40):
		var was_open: bool = menu.is_open()
		var was_moving := ball.linear_velocity
		var waiting: bool = game.get("_serve_on_close")
		_trail.append(_do_event(rng))
		var problem := _check_pause_keeps_motion(was_open, was_moving, waiting)
		if problem == "":
			problem = _check_state(true)
		for frame in pick(rng, WAITS):
			if problem != "":
				break
			await get_tree().physics_frame
			problem = _check_state()
		if problem != "":
			return "%s, after: %s" % [problem, ", ".join(_trail.slice(-10))]
	var stuck := await _check_it_recovers()
	return "" if stuck == "" else "%s, after: %s" % [stuck, ", ".join(_trail.slice(-10))]


func test_no_order_of_inputs_wedges_the_game() -> void:
	for fuzz_seed in fuzz_seeds():
		for case in fuzz_cases(25):
			var rng := case_rng("game_flow", fuzz_seed, case)
			var problem := await _play_case(rng)
			if problem != "":
				flunk("game_flow", fuzz_seed, case, problem)
			if flunked_enough():
				break
	assert_no_flunks("game_flow")
