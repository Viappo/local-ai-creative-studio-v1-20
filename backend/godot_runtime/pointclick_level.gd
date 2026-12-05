extends "res://level_base.gd"
## Point & click: stanze con punti cliccabili. Clic = interagisci (raccogli, parla, vai, usa l'oggetto selezionato);
## clic destro = osserva.

var hotspots: Array = []


func build(level_data: Dictionary, _spawn: Dictionary) -> void:
	setup(level_data)
	if draw_empty:
		var bg := ColorRect.new()
		bg.size = Vector2(w * ts, h * ts)
		var hue := float(abs(str(lv.get("name", "")).hash()) % 360) / 360.0
		bg.color = Color.from_hsv(hue, 0.25, 0.22)
		bg.z_index = -10
		add_child(bg)
	draw_empty = false
	var i := 0
	for e in lv.get("entities", []):
		if e["type"] != "hotspot":
			continue
		var key := "%s:%d" % [str(lv.get("id", "")), i]
		var p: Dictionary = e.get("props", {})
		var b := Button.new()
		b.position = Vector2(int(e["x"]) * ts, int(e["y"]) * ts)
		b.size = Vector2(int(e.get("w", 1)) * ts, int(e.get("h", 1)) * ts)
		b.text = str(p.get("label", ""))
		b.flat = true
		var sb := StyleBoxFlat.new()
		sb.bg_color = Color(1, 1, 1, 0.06)
		sb.border_color = Color(1, 1, 1, 0.35)
		sb.set_border_width_all(1)
		sb.set_corner_radius_all(6)
		b.add_theme_stylebox_override("normal", sb)
		var sbh := sb.duplicate()
		sbh.bg_color = Color(0.3, 0.75, 1.0, 0.18)
		b.add_theme_stylebox_override("hover", sbh)
		var idx := hotspots.size()
		b.pressed.connect(func(): activate(idx))
		b.gui_input.connect(func(ev):
			if ev is InputEventMouseButton and ev.pressed and ev.button_index == MOUSE_BUTTON_RIGHT:
				look(idx))
		add_child(b)
		var gone: bool = GameState.taken.has(key)
		b.visible = not gone
		hotspots.append({"props": p, "ref": str(e.get("ref", "")), "button": b, "key": key})
		i += 1
	queue_redraw()


func look(i: int) -> void:
	GameState.say(str(hotspots[i]["props"].get("look", "Niente di particolare.")))


func activate(i: int) -> String:
	if i < 0 or i >= hotspots.size() or GameState.in_dialogue:
		return ""
	var hs: Dictionary = hotspots[i]
	var p: Dictionary = hs["props"]
	var sel := GameState.selected_item
	if sel != "" and str(p.get("use_item", "")) == sel:
		if p.get("consume", true):
			GameState.remove_item(sel)
		GameState.selected_item = ""
		if str(p.get("on_use_flag", "")) != "":
			GameState.set_flag(str(p["on_use_flag"]))
		if str(p.get("on_use_give", "")) != "":
			GameState.add_item(str(p["on_use_give"]))
		GameState.say(str(p.get("on_use_text", "Funziona!")))
		return "use"
	if sel != "":
		GameState.say("Non funziona.")
		return "wrong"
	if str(p.get("gives_item", "")) != "" and not GameState.taken.has(hs["key"]):
		GameState.taken[hs["key"]] = true
		GameState.add_item(str(p["gives_item"]))
		hs["button"].visible = false
		return "take"
	if str(p.get("dialogue", "")) != "" and dialog != null:
		if hs["ref"] != "":
			GameState.notify("talk", hs["ref"])
		dialog.start(str(p["dialogue"]))
		return "talk"
	if p.has("to_level"):
		var need := str(p.get("require_item", ""))
		var flag := str(p.get("require_flag", ""))
		if (need != "" and not GameState.has_item(need)) or (flag != "" and not GameState.flags.get(flag, false)):
			GameState.say(str(p.get("locked_text", "E chiuso.")))
			return "locked"
		var target := str(p.get("to_level", ""))
		if target == "":
			target = GameState.next_level_id(str(lv.get("id", "")))
		GameState.request_level.call_deferred(target, {})
		return "go"
	look(i)
	return "look"
