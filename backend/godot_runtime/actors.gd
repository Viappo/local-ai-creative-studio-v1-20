extends RefCounted
## Giocatore e nemici (top-down e platform), creati da codice: nessuna scena da importare.


class TopdownPlayer extends CharacterBody2D:
	var speed := 180.0
	var frozen := false
	var facing := Vector2.DOWN
	var body: Polygon2D

	func setup(ts: int) -> void:
		speed = ts * 5.5
		collision_layer = 1
		collision_mask = 1
		var shape := CollisionShape2D.new()
		var c := CircleShape2D.new()
		c.radius = ts * 0.32
		shape.shape = c
		add_child(shape)
		body = Polygon2D.new()
		body.polygon = preload("res://level_base.gd").circle(ts * 0.36)
		body.color = Color(0.98, 0.82, 0.3)
		add_child(body)
		var eye := Polygon2D.new()
		eye.polygon = preload("res://level_base.gd").circle(ts * 0.08, 8)
		eye.color = Color(0.1, 0.1, 0.1)
		eye.position = Vector2(0, ts * 0.18)
		eye.name = "Eye"
		add_child(eye)

	func _physics_process(_delta: float) -> void:
		if frozen or GameState.in_dialogue:
			velocity = Vector2.ZERO
			return
		var dir := Input.get_vector("left", "right", "up", "down")
		if dir != Vector2.ZERO:
			facing = dir.normalized()
			get_node("Eye").position = facing * body.polygon[0].x * 0.5
		velocity = dir * speed
		move_and_slide()


class PlatformPlayer extends CharacterBody2D:
	var speed := 220.0
	var gravity := 1400.0
	var jump_velocity := -620.0
	var frozen := false
	var coyote := 0.0
	var buffer := 0.0
	var facing := 1.0

	func setup(ts: int) -> void:
		speed = ts * 7.0
		gravity = ts * 45.0
		jump_velocity = -sqrt(2.0 * gravity * ts * 4.3)  # salta poco piu di 4 tile
		var shape := CollisionShape2D.new()
		var r := RectangleShape2D.new()
		r.size = Vector2(ts * 0.6, ts * 0.9)
		shape.shape = r
		add_child(shape)
		var p := Polygon2D.new()
		p.polygon = preload("res://level_base.gd").rect(Vector2(ts * 0.62, ts * 0.92))
		p.color = Color(0.98, 0.82, 0.3)
		add_child(p)

	func _physics_process(delta: float) -> void:
		if frozen or GameState.in_dialogue:
			velocity.x = 0
		else:
			var dir := Input.get_axis("left", "right")
			if dir != 0:
				facing = sign(dir)
			velocity.x = dir * speed
			if Input.is_action_just_pressed("jump"):
				buffer = 0.12
		velocity.y += gravity * delta
		coyote = 0.1 if is_on_floor() else coyote - delta
		buffer -= delta
		if buffer > 0 and coyote > 0:
			velocity.y = jump_velocity
			buffer = 0
			coyote = 0
		if Input.is_action_just_released("jump") and velocity.y < 0:
			velocity.y *= 0.5  # salto piu basso se si rilascia il tasto
		move_and_slide()


class Enemy extends CharacterBody2D:
	var info: Dictionary = {}
	var ref := ""
	var hp := 3
	var ts := 32
	var level = null
	var home := Vector2.ZERO
	var dir := 1.0
	var use_gravity := false
	var alive := true
	var flash := 0.0
	var body: Polygon2D

	func setup(id: String, d: Dictionary, tile: int, lvl, gravity: bool) -> void:
		ref = id
		info = d
		hp = int(d.get("hp", 3))
		ts = tile
		level = lvl
		use_gravity = gravity
		collision_layer = 2
		collision_mask = 1
		var shape := CollisionShape2D.new()
		var r := RectangleShape2D.new()
		r.size = Vector2(ts * 0.7, ts * 0.7)
		shape.shape = r
		add_child(shape)
		body = Polygon2D.new()
		body.polygon = preload("res://level_base.gd").rect(Vector2(ts * 0.72, ts * 0.72))
		body.color = Color(0.85, 0.25, 0.3)
		add_child(body)

	func _physics_process(delta: float) -> void:
		if not alive:
			return
		if flash > 0:
			flash -= delta
			body.color = Color(1, 1, 1) if flash > 0 else Color(0.85, 0.25, 0.3)
		if GameState.in_dialogue:
			return
		var spd := float(info.get("speed", 80))
		var beh := str(info.get("behaviour", "patrol"))
		if use_gravity:
			velocity.y += ts * 45.0 * delta
			velocity.x = 0.0 if beh == "static" else dir * spd
			move_and_slide()
			if beh != "static" and (is_on_wall() or (is_on_floor() and not level.ground_ahead(global_position, dir))):
				dir = -dir
			return
		var to: Vector2 = level.player.global_position - global_position
		if beh == "chase" and to.length() < ts * 7:
			velocity = to.normalized() * spd
		elif beh == "patrol" or beh == "chase":
			velocity = Vector2(dir * spd, 0)
			if abs(position.x - home.x) > ts * 3:
				dir = -sign(position.x - home.x)
		else:
			velocity = Vector2.ZERO
		move_and_slide()
		if is_on_wall():
			dir = -dir

	func hit(n: int) -> bool:
		hp -= n
		flash = 0.15
		if hp <= 0:
			alive = false
			return true
		return false
