extends CanvasLayer
## Dialoghi ramificati con ritratti, scelte condizionate e azioni (flag, oggetti, missioni).

var panel: PanelContainer
var portrait: TextureRect
var speaker: Label
var body: RichTextLabel
var choices_box: VBoxContainer
var dialogue: Dictionary = {}
var node_id: String = ""
var open := false
var _visible_choices: Array = []


func _ready() -> void:
	layer = 20
	panel = PanelContainer.new()
	panel.anchor_left = 0.05
	panel.anchor_right = 0.95
	panel.anchor_top = 0.66
	panel.anchor_bottom = 0.97
	var sb := StyleBoxFlat.new()
	sb.bg_color = Color(0.05, 0.07, 0.11, 0.94)
	sb.border_color = Color(0.3, 0.75, 1.0)
	sb.set_border_width_all(2)
	sb.set_corner_radius_all(10)
	sb.set_content_margin_all(14)
	panel.add_theme_stylebox_override("panel", sb)
	add_child(panel)
	var row := HBoxContainer.new()
	row.add_theme_constant_override("separation", 16)
	panel.add_child(row)
	portrait = TextureRect.new()
	portrait.custom_minimum_size = Vector2(150, 150)
	portrait.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	portrait.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
	row.add_child(portrait)
	var col := VBoxContainer.new()
	col.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	row.add_child(col)
	speaker = Label.new()
	speaker.add_theme_font_size_override("font_size", 22)
	speaker.add_theme_color_override("font_color", Color(0.45, 0.85, 1.0))
	col.add_child(speaker)
	body = RichTextLabel.new()
	body.fit_content = true
	body.size_flags_vertical = Control.SIZE_EXPAND_FILL
	body.add_theme_font_size_override("normal_font_size", 20)
	col.add_child(body)
	choices_box = VBoxContainer.new()
	col.add_child(choices_box)
	panel.visible = false


func is_open() -> bool:
	return open


func start(dialogue_id: String) -> bool:
	var d: Dictionary = GameState.data.get("dialogues", {}).get(dialogue_id, {})
	if d.is_empty():
		push_error("Dialogo inesistente: %s" % dialogue_id)
		return false
	dialogue = d
	open = true
	GameState.in_dialogue = true
	panel.visible = true
	_show(str(d.get("start", "")))
	return true


func _show(id: String) -> void:
	var nodes: Dictionary = dialogue.get("nodes", {})
	if id == "" or not nodes.has(id):
		if id != "":
			push_error("Battuta inesistente: %s" % id)
		close()
		return
	node_id = id
	var n: Dictionary = nodes[id]
	for a in n.get("actions", []):
		_act(a)
	if not open:
		return
	speaker.text = str(n.get("speaker", ""))
	body.text = str(n.get("text", ""))
	var tex_path := str(n.get("portrait", ""))
	portrait.texture = load(tex_path) if tex_path != "" and ResourceLoader.exists(tex_path) else null
	portrait.visible = portrait.texture != null
	for c in choices_box.get_children():
		c.queue_free()
	_visible_choices = []
	for c in n.get("choices", []):
		if c.get("require_item", "") != "" and not GameState.has_item(c["require_item"]):
			continue
		if c.get("require_flag", "") != "" and not GameState.flags.get(c["require_flag"], false):
			continue
		_visible_choices.append(c)
		var b := Button.new()
		b.text = "%d. %s" % [_visible_choices.size(), c.get("text", "...")]
		b.alignment = HORIZONTAL_ALIGNMENT_LEFT
		var target := str(c.get("target", ""))
		b.pressed.connect(func(): _show(target))
		choices_box.add_child(b)


func choices() -> Array:
	return _visible_choices


func choose(i: int) -> void:
	if i >= 0 and i < _visible_choices.size():
		_show(str(_visible_choices[i].get("target", "")))


func advance() -> void:
	if not open:
		return
	if _visible_choices.size() > 0:
		return
	var n: Dictionary = dialogue.get("nodes", {}).get(node_id, {})
	_show(str(n.get("next", "")))


func close() -> void:
	open = false
	panel.visible = false
	node_id = ""
	await get_tree().process_frame
	GameState.in_dialogue = false


func _act(a: Dictionary) -> void:
	match str(a.get("type", "")):
		"set_flag":
			GameState.set_flag(str(a.get("flag", "")), a.get("value", true))
		"give_item":
			GameState.add_item(str(a.get("item", "")), int(a.get("count", 1)))
		"take_item":
			GameState.remove_item(str(a.get("item", "")), int(a.get("count", 1)))
		"start_quest":
			GameState.start_quest(str(a.get("quest", "")))
		"complete_quest":
			GameState.complete_quest(str(a.get("quest", "")))
		"end":
			close()


func _unhandled_input(event: InputEvent) -> void:
	if not open:
		return
	if event.is_action_pressed("interact") or event.is_action_pressed("confirm"):
		advance()
		get_viewport().set_input_as_handled()
	elif event is InputEventKey and event.pressed and not event.echo:
		var k: int = event.keycode - KEY_1
		if k >= 0 and k < _visible_choices.size():
			choose(k)
			get_viewport().set_input_as_handled()
