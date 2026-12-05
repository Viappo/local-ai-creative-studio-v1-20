extends Node2D
## Base dei livelli a griglia: mappa, collisioni unite per righe, sfondo, camera, utilita.

var lv: Dictionary = {}
var ts: int = 32
var tiles: Array = []
var w: int = 0
var h: int = 0
var dialog = null
var player: Node2D = null
var colors: Dictionary = {
	"#": Color(0.24, 0.27, 0.33), ".": Color(0.42, 0.5, 0.38), "~": Color(0.2, 0.42, 0.7), " ": Color(0.05, 0.06, 0.08),
	"=": Color(0.62, 0.48, 0.3), "^": Color(0.85, 0.3, 0.3),
}
var draw_empty := true


func setup(level_data: Dictionary) -> void:
	lv = level_data
	ts = int(lv.get("tile_size", 32))
	tiles = lv.get("tiles", [])
	h = tiles.size()
	w = str(tiles[0]).length() if h > 0 else 0
	var bg := str(lv.get("background", ""))
	if bg != "" and ResourceLoader.exists(bg):
		var s := Sprite2D.new()
		s.texture = load(bg)
		s.centered = false
		s.z_index = -10
		var size: Vector2 = s.texture.get_size()
		var k: float = max(w * ts / size.x, h * ts / size.y)
		s.scale = Vector2(k, k)
		s.modulate = Color(1, 1, 1, 0.9)
		add_child(s)
		draw_empty = false
	queue_redraw()


func ch(x: int, y: int) -> String:
	if y < 0 or y >= h or x < 0 or x >= w:
		return "#"
	return str(tiles[y])[x]


func cell_center(x: int, y: int) -> Vector2:
	return Vector2((x + 0.5) * ts, (y + 0.5) * ts)


func cell_of(p: Vector2) -> Vector2i:
	return Vector2i(int(floor(p.x / ts)), int(floor(p.y / ts)))


func add_static_rows(chars: String, one_way := false) -> int:
	## Collisioni: una forma rettangolare per ogni tratto orizzontale di tile pieni.
	var count := 0
	for y in range(h):
		var x := 0
		while x < w:
			if chars.find(ch(x, y)) == -1:
				x += 1
				continue
			var x0 := x
			while x < w and chars.find(ch(x, y)) != -1:
				x += 1
			var body := StaticBody2D.new()
			var shape := CollisionShape2D.new()
			var rect := RectangleShape2D.new()
			rect.size = Vector2((x - x0) * ts, ts if not one_way else ts * 0.3)
			shape.shape = rect
			shape.one_way_collision = one_way
			body.position = Vector2((x0 + x) * ts / 2.0, y * ts + (ts / 2.0 if not one_way else ts * 0.15))
			body.add_child(shape)
			add_child(body)
			count += 1
	return count


func spawn_cell(spawn: Dictionary) -> Vector2i:
	if spawn.has("x") and spawn.has("y"):
		return Vector2i(int(spawn["x"]), int(spawn["y"]))
	for e in lv.get("entities", []):
		if e["type"] == "player":
			return Vector2i(int(e["x"]), int(e["y"]))
	return Vector2i(1, 1)


func add_camera(target: Node2D) -> void:
	var cam := Camera2D.new()
	cam.limit_left = 0
	cam.limit_top = 0
	cam.limit_right = max(w * ts, 1280)
	cam.limit_bottom = max(h * ts, 720)
	cam.position_smoothing_enabled = true
	target.add_child(cam)
	cam.make_current()


static func circle(r: float, n := 18) -> PackedVector2Array:
	var pts := PackedVector2Array()
	for i in range(n):
		var a := TAU * i / n
		pts.append(Vector2(cos(a), sin(a)) * r)
	return pts


static func rect(sz: Vector2) -> PackedVector2Array:
	return PackedVector2Array([Vector2(-sz.x / 2, -sz.y / 2), Vector2(sz.x / 2, -sz.y / 2), Vector2(sz.x / 2, sz.y / 2),
		Vector2(-sz.x / 2, sz.y / 2)])


func make_visual(color: Color, size: float, shape := "circle", texture_path := "") -> Node2D:
	if texture_path != "" and ResourceLoader.exists(texture_path):
		var s := Sprite2D.new()
		s.texture = load(texture_path)
		var k: float = size / max(s.texture.get_size().x, s.texture.get_size().y)
		s.scale = Vector2(k, k)
		return s
	var p := Polygon2D.new()
	p.color = color
	p.polygon = circle(size / 2) if shape == "circle" else rect(Vector2(size, size))
	return p


func make_label(text: String, pos: Vector2) -> Label:
	var l := Label.new()
	l.text = text
	l.position = pos - Vector2(60, ts * 0.95)
	l.size = Vector2(120, 20)
	l.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	l.add_theme_font_size_override("font_size", 12)
	add_child(l)
	return l


func _draw() -> void:
	for y in range(h):
		for x in range(w):
			var c := ch(x, y)
			if c == " " and not draw_empty:
				continue
			if not draw_empty and (c == "." or c == " "):
				continue
			draw_rect(Rect2(x * ts, y * ts, ts, ts), colors.get(c, Color(0.3, 0.3, 0.3)))
			if c == "#":
				draw_rect(Rect2(x * ts, y * ts, ts, ts), Color(0, 0, 0, 0.25), false, 1.0)
			elif c == "^":
				draw_colored_polygon(PackedVector2Array([Vector2(x * ts, (y + 1) * ts), Vector2((x + 0.5) * ts, y * ts + 4),
					Vector2((x + 1) * ts, (y + 1) * ts)]), Color(0.9, 0.9, 0.95))
