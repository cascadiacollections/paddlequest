extends Node3D

## Solo wall bounce: keep the ball off the back of the court. Every clean return
## off the front wall extends the rally and nudges the ball faster.

@export var serve_delay := 1.2
## Re-serve automatically if nothing has been hit for this long, so a stuck
## ball cannot wedge the game.
@export var stall_timeout := 6.0
## Inside faces of the court walls. The colliders overlap at the corners so a
## ball cannot squeeze out between them, but if one ever does get out it is a
## miss straight away rather than a ball the player waits stall_timeout for.
@export var court_min := Vector3(-3.0, 0.0, -6.25)
@export var court_max := Vector3(3.0, 4.5, 2.75)
## How far past an inside face counts as out. More than the walls are thick,
## so a ball pressed into a wall by a fast frame is not called out.
@export var out_margin := 0.3

@onready var _ball: RigidBody3D = $Ball
@onready var _paddle: AnimatableBody3D = $Paddle
@onready var _camera: XRCamera3D = $XROrigin3D/XRCamera3D
@onready var _label: Label3D = $ScoreLabel
@onready var _miss_zone: Area3D = $MissZone
@onready var _serve_point: Marker3D = $ServePoint
@onready var _wall_target: Marker3D = $WallTarget
@onready var _targets: Node3D = $Targets
@onready var _left: XRController3D = $XROrigin3D/LeftHand
@onready var _right: XRController3D = $XROrigin3D/RightHand
@onready var _menu: Node3D = $PauseMenu
@onready var _origin: XROrigin3D = $XROrigin3D

var _rally := 0
var _best := 0
var _points := 0
var _in_play := false
var _was_in_play := false
var _xr := false
var _since_progress := 0.0
## Bumped on every serve so a queued serve that has been superseded by a manual
## reset does not fire a second ball.
var _serve_token := 0
## A queued serve came due while the menu was open. Serving then would unfreeze
## the ball behind the menu, so it waits for the menu to close.
var _serve_on_close := false
## The ball's motion when the menu froze it. Freezing makes the body static,
## and the physics server zeroes a static body's velocity, so without this a
## resumed rally drops dead from wherever it was paused.
var _held_velocity := Vector3.ZERO
var _held_spin := Vector3.ZERO


func _ready() -> void:
	_xr = XRBoot.start(get_viewport())
	_paddle.set_flat_mode(not _xr)
	if not _xr:
		# XRCamera3D is only driven by the headset, so place it by hand and make
		# it current when we are running flat.
		_camera.position = Vector3(0.0, 1.6, 0.0)
		_camera.current = true

	_ball.assist_target = _paddle
	_ball.wall_hit.connect(_on_wall_hit)
	_ball.paddle_hit.connect(_on_paddle_hit)
	_miss_zone.body_entered.connect(_on_miss)
	_targets.can_accept_hit = func() -> bool: return _in_play
	_targets.target_hit.connect(_on_target_hit)
	_left.button_pressed.connect(_on_button)
	_right.button_pressed.connect(_on_button)
	_menu.opened.connect(_on_menu_opened)
	_menu.closed.connect(_on_menu_closed)
	# A snap turn carries the hand a quarter of a metre in one frame. That is
	# not a swing, and read as one it launches the next ball the paddle meets.
	_origin.snap_turned.connect(_paddle.reset_swing)

	_best = SaveGame.load_best()
	_refresh_label("Swing to start")
	_queue_serve()


func _unhandled_input(event: InputEvent) -> void:
	if event.is_action_pressed("ui_cancel"):
		# Flat runs quit outright, as they always have. In the headset there
		# is nowhere to quit to, so Esc opens the menu instead - which is
		# also the only way out of the game from inside it.
		if _xr:
			_menu.toggle()
		else:
			get_tree().quit()
	elif _menu.is_open():
		if event.is_action_pressed("ui_accept"):
			_menu.activate()
	elif event.is_action_pressed("ui_accept"):
		_serve()


func _on_button(button: String) -> void:
	# Menu opens and closes the menu; it no longer re-serves. A and B still
	# do. On Steam Frame all four face buttons live on the right controller,
	# and ax_button/by_button cover them in pairs.
	if button == "menu_button":
		_menu.toggle()
		return
	if _menu.is_open():
		if button in ["ax_button", "trigger_click"]:
			_menu.activate()
		return
	if button in ["ax_button", "by_button"]:
		_serve()


func _process(delta: float) -> void:
	if not _in_play or _menu.is_open():
		return
	if _ball_out_of_court():
		_miss()
		return
	_since_progress += delta
	if _since_progress > stall_timeout:
		_refresh_label("Stuck - reserving")
		_queue_serve()


func _queue_serve() -> void:
	_in_play = false
	_serve_token += 1
	var token := _serve_token
	await get_tree().create_timer(serve_delay).timeout
	if token != _serve_token:
		return
	if _menu.is_open():
		_serve_on_close = true
		return
	_serve()


func _serve() -> void:
	_serve_token += 1
	_serve_on_close = false
	_rally = 0
	_in_play = true
	_since_progress = 0.0
	# ball.serve() resets its own speed ceiling; it is not ours to poke.
	_ball.serve(_serve_point.global_position, _wall_target.global_position)
	_refresh_label()


func _on_wall_hit(rally: int) -> void:
	# Between a miss and the next serve the ball is dead, but the speed floor
	# keeps it at rally pace and it can reach the front wall before the
	# re-serve. That is not a return, and must not set a best.
	if not _in_play:
		return
	_rally = rally
	if _rally > _best:
		_best = _rally
		# Written on improvement rather than on a timer or at exit: a headset
		# app is closed by taking it off, and there is no shutdown to hook.
		SaveGame.save_best(_best)
	_since_progress = 0.0
	_refresh_label()


## Gameplay stops, tracking does not. get_tree().paused would take the XR
## camera with it and lock the world to the player's head, which is the
## fastest way to make someone ill.
func _on_menu_opened() -> void:
	_was_in_play = _in_play
	_in_play = false
	_held_velocity = _ball.linear_velocity
	_held_spin = _ball.angular_velocity
	_ball.freeze = true
	_origin.set_locked(true)


func _on_menu_closed() -> void:
	_ball.freeze = false
	_ball.linear_velocity = _held_velocity
	_ball.angular_velocity = _held_spin
	_origin.set_locked(false)
	if _serve_on_close:
		# The serve came due behind the menu. Give the player the usual
		# delay to get ready rather than serving the instant it closes.
		_serve_on_close = false
		_queue_serve()
		return
	# The rally is still where the player left it; serving again would be a
	# surprise. The stall timer restarts so a long pause does not instantly
	# trip it.
	_since_progress = 0.0
	_in_play = _was_in_play
	if _in_play:
		_refresh_label()


func _on_paddle_hit(_impact: float) -> void:
	_since_progress = 0.0
	_paddle.pulse()


func _on_target_hit(bonus: int) -> void:
	if not _in_play:
		return
	_points += bonus
	_since_progress = 0.0
	_refresh_label()


func _on_miss(body: Node3D) -> void:
	if not _in_play or body != _ball:
		return
	_miss()


func _miss() -> void:
	_refresh_label("Miss!")
	_queue_serve()


func _ball_out_of_court() -> bool:
	var p := _ball.global_position
	var lo := court_min - Vector3.ONE * out_margin
	var hi := court_max + Vector3.ONE * out_margin
	return p.x < lo.x or p.y < lo.y or p.z < lo.z or p.x > hi.x or p.y > hi.y or p.z > hi.z


func _refresh_label(message := "") -> void:
	if message != "":
		_label.text = "%s\nbest  %d\n%d pts" % [message, _best, _points]
	else:
		_label.text = "rally  %d\nbest  %d\n%d pts" % [_rally, _best, _points]
