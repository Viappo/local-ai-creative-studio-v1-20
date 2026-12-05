extends CanvasLayer
## HUD: punti vita, esperienza, missioni, inventario, messaggi, vittoria/sconfitta, aiuto ai comandi.

var stats: Label
var quests_label: Label
var inv_bar: HBoxContainer
var msg: Label
var msg_timer := 0.0
var end_panel: PanelContainer
var end_label: Label
var help: Label
var last_message := ""


func _ready() -> void:
	layer = 10
	stats = Label.new()
	stats.position = Vector2(16, 10)
	stats.add_theme_font_size_override("font_size", 20)
	add_child(stats)
	quests_label = Label.new()
	quests_label.anchor_left = 0.62
	quests_label.anchor_right = 0.99
	quests_label.position.y = 10
	quests_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	quests_label.add_theme_font_size_override("font_size", 16)
	add_child(quests_label)
	inv_bar = HBoxContainer.new()
	inv_bar.anchor_top = 1.0
	inv_bar.anchor_bottom = 1.0
	inv_bar.position = Vector2(16, -56)
	add_child(inv_bar)
	msg = Label.new()
	msg.anchor_left = 0.2
	msg.anchor_right = 0.8
	msg.position.y = 46
	msg.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	msg.add_theme_font_size_override("font_size", 20)
	msg.add_theme_color_override("font_color", Color(1, 0.85, 0.3))
	add_child(msg)
	help = Label.new()
	help.anchor_top = 1.0
	help.anchor_bottom = 1.0
	help.anchor_left = 0.5
	help.anchor_right = 0.99
	help.position.y = -28
	help.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	help.add_theme_font_size_override("font_size", 13)
	help.modulate = Color(1, 1, 1, 0.7)
	help.text = str(GameState.data.get("help", ""))
	add_child(help)
	end_panel = PanelContainer.new()
	end_panel.anchor_left = 0.3
	end_panel.anchor_right = 0.7
	end_panel.anchor_top = 0.35
	end_panel.anchor_bottom = 0.6
	var v := VBoxContainer.new()
	end_panel.add_child(v)
	end_label = Label.new()
	end_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	end_label.add_theme_font_size_override("font_size", 30)
	v.add_child(end_label)
	var again := Button.new()
	again.text = "Nuova partita"
	again.pressed.connect(func():
		end_panel.visible = false
		get_tree().paused = false
		GameState.new_game())
	v.add_child(again)
	end_panel.visible = false
	end_panel.process_mode = Node.PROCESS_MODE_ALWAYS
	add_child(end_panel)
	GameState.changed.connect(refresh)
	GameState.message.connect(show_message)
	GameState.game_over.connect(func(): _end("Game over"))
	GameState.victory.connect(func(): _end("Vittoria!"))
	refresh()


func _end(text: String) -> void:
	end_label.text = text
	end_panel.visible = true


func show_message(text: String) -> void:
	last_message = text
	msg.text = text
	msg_timer = 3.0


func _process(delta: float) -> void:
	if msg_timer > 0:
		msg_timer -= delta
		if msg_timer <= 0:
			msg.text = ""


func refresh() -> void:
	var fam := GameState.family()
	var parts: Array = []
	if fam == "topdown" or fam == "platformer":
		parts.append("Vita %d/%d" % [GameState.hp, GameState.max_hp])
	if GameState.xp > 0:
		parts.append("XP %d" % GameState.xp)
	stats.text = "   ".join(parts)
	var lines: Array = []
	for qid in GameState.quests:
		var q: Dictionary = GameState.data.get("quests", {}).get(qid, {})
		var st: Dictionary = GameState.quests[qid]
		lines.append(("✓ " if st["state"] == "done" else "• ") + str(q.get("name", qid)))
		if st["state"] == "active":
			for o in q.get("objectives", []):
				lines.append("   %s %d/%d" % [o.get("text", o["type"]), int(st["progress"].get(o["id"], 0)), int(o.get("count", 1))])
	quests_label.text = "\n".join(lines)
	for c in inv_bar.get_children():
		c.queue_free()
	for id in GameState.inventory:
		var it := GameState.item(id)
		var b := Button.new()
		b.toggle_mode = true
		b.button_pressed = GameState.selected_item == id
		b.text = "%s x%d" % [it.get("name", id), GameState.inventory[id]]
		b.tooltip_text = str(it.get("description", ""))
		var icon := str(it.get("icon", ""))
		if icon != "" and ResourceLoader.exists(icon):
			b.icon = load(icon)
			b.expand_icon = true
			b.custom_minimum_size = Vector2(140, 44)
		var item_id: String = id
		b.pressed.connect(func():
			if GameState.use_item(item_id):
				return
			GameState.selected_item = "" if GameState.selected_item == item_id else item_id
			refresh())
		inv_bar.add_child(b)
