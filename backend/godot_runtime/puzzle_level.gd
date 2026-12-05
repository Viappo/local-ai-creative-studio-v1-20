extends "res://level_base.gd"
## Puzzle a casse: spingi tutte le casse sugli obiettivi. Annulla, ricomincia, contatore delle mosse.

var walls := {}
var targets := {}
var boxes := {}
var pos := Vector2i.ZERO
var moves := 0
var history: Array = []
var solved := false
var counter: Label


func build(level_data: Dictionary, _spawn: Dictionary) -> void:
	setup(level_data)
	for y in range(h):
		for x in range(w):
			var c := ch(x, y)
			var p := Vector2i(x, y)
			if c == "#":
				walls[p] = true
			if c in [".", "*", "+"]:
				targets[p] = true
			if c in ["$", "*"]:
				boxes[p] = true
			if c in ["@", "+"]:
				pos = p
	counter = Label.new()
	counter.position = Vector2(0, -28)
	counter.add_theme_font_size_override("font_size", 18)
	add_child(counter)
	position = Vector2(max(0, (1280 - w * ts) / 2), max(40, (720 - h * ts) / 2))
	_update()


func try_move(d: Vector2i) -> bool:
	if solved:
		return false
	var n := pos + d
	if walls.has(n):
		return false
	if boxes.has(n):
		var b := n + d
		if walls.has(b) or boxes.has(b):
			return false
		history.append([pos, boxes.duplicate()])
		boxes.erase(n)
		boxes[b] = true
	else:
		history.append([pos, boxes.duplicate()])
	pos = n
	moves += 1
	_update()
	if is_solved():
		solved = true
		var par := int(lv.get("par_moves", 0))
		GameState.say("Risolto in %d mosse%s" % [moves, (" (record %d spinte)" % par) if par > 0 else ""])
		GameState.notify("reach", str(lv.get("id", "")) + ":solved")
		var nxt := GameState.next_level_id(str(lv.get("id", "")))
		get_tree().create_timer(1.0).timeout.connect(func(): GameState.request_level(nxt, {}))
	return true


func is_solved() -> bool:
	for b in boxes:
		if not targets.has(b):
			return false
	return boxes.size() > 0


func undo() -> void:
	if history.is_empty() or solved:
		return
	var last: Array = history.pop_back()
	pos = last[0]
	boxes = last[1]
	moves += 1
	_update()


func reset() -> void:
	solved = false
	history.clear()
	moves = 0
	walls.clear()
	targets.clear()
	boxes.clear()
	build(lv, {})


func _update() -> void:
	counter.text = "Mosse: %d   (Z annulla, R ricomincia)" % moves
	queue_redraw()


func _process(_delta: float) -> void:
	if GameState.in_dialogue:
		return
	for a in [["left", Vector2i.LEFT], ["right", Vector2i.RIGHT], ["up", Vector2i.UP], ["down", Vector2i.DOWN]]:
		if Input.is_action_just_pressed(a[0]):
			try_move(a[1])
	if Input.is_action_just_pressed("undo"):
		undo()
	if Input.is_action_just_pressed("reset"):
		reset()


func _draw() -> void:
	for y in range(h):
		for x in range(w):
			var p := Vector2i(x, y)
			var r := Rect2(x * ts, y * ts, ts, ts)
			draw_rect(r, Color(0.22, 0.25, 0.3) if walls.has(p) else Color(0.12, 0.14, 0.18))
			if targets.has(p):
				draw_circle(r.get_center(), ts * 0.18, Color(0.3, 0.85, 0.5))
	for b in boxes:
		var r := Rect2(b.x * ts + 6, b.y * ts + 6, ts - 12, ts - 12)
		draw_rect(r, Color(0.35, 0.8, 0.45) if targets.has(b) else Color(0.8, 0.55, 0.25))
		draw_rect(r, Color(0, 0, 0, 0.4), false, 2.0)
	draw_circle(Vector2((pos.x + 0.5) * ts, (pos.y + 0.5) * ts), ts * 0.33, Color(0.98, 0.82, 0.3))
