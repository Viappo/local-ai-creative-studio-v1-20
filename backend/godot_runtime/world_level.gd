extends "res://level_base.gd"
## Livelli con giocatore: RPG top-down, adventure e platform 2D. NPC, oggetti, nemici, porte, uscite, cartelli.

const Actors := preload("res://actors.gd")

var side := false
var combat := false
var things: Array = []
var attack_cd := 0.0
var hurt_cd := 0.0
var trigger_lock := -1
var start_pos := Vector2.ZERO
var swing: Polygon2D


func build(level_data: Dictionary, spawn: Dictionary) -> void:
	setup(level_data)
	side = str(lv.get("family", "")) == "platformer"
	combat = bool(GameState.data.get("combat", false))
	if side:
		add_static_rows("#")
		add_static_rows("=", true)
		player = Actors.PlatformPlayer.new()
	else:
		add_static_rows("#~ ")
		player = Actors.TopdownPlayer.new()
	player.setup(ts)
	var c := spawn_cell(spawn)
	start_pos = cell_center(c.x, c.y)
	player.position = start_pos
	add_child(player)
	add_camera(player)
	swing = Polygon2D.new()
	swing.polygon = circle(ts * 1.4, 24)
	swing.color = Color(1, 1, 1, 0.25)
	swing.visible = false
	player.add_child(swing)
	var i := 0
	for e in lv.get("entities", []):
		_spawn(e, i)
		i += 1


func _spawn(e: Dictionary, index: int) -> void:
	var t := str(e["type"])
	var ref := str(e.get("ref", ""))
	var pos := cell_center(int(e["x"]), int(e["y"]))
	var key := "%s:%d" % [str(lv.get("id", "")), index]
	var th := {"type": t, "ref": ref, "props": e.get("props", {}), "pos": pos, "alive": true, "key": key, "node": null}
	match t:
		"npc":
			var n := GameState.npc(ref)
			if n.is_empty():
				return
			var b := StaticBody2D.new()
			var s := CollisionShape2D.new()
			var r := RectangleShape2D.new()
			r.size = Vector2(ts * 0.7, ts * 0.7)
			s.shape = r
			b.add_child(s)
			b.add_child(make_visual(Color(str(n.get("color", "#4f8cff"))), ts * 0.8, "circle", str(n.get("sprite", ""))))
			b.position = pos
			add_child(b)
			make_label(str(n.get("name", "")), pos)
			th["node"] = b
		"item":
			if GameState.taken.has(key):
				return
			var it := GameState.item(ref)
			if it.is_empty():
				return
			var v := make_visual(Color(1, 0.85, 0.2), ts * 0.5, "rect", str(it.get("icon", "")))
			v.position = pos
			v.rotation = 0.0 if v is Sprite2D else PI / 4
			add_child(v)
			th["node"] = v
		"enemy":
			if GameState.taken.has(key):
				return
			var d := GameState.enemy(ref)
			if d.is_empty():
				return
			var en := Actors.Enemy.new()
			en.setup(ref, d, ts, self, side)
			en.position = pos
			en.home = pos
			add_child(en)
			th["node"] = en
		"door", "exit", "goal":
			var col := Color(0.55, 0.35, 0.2) if t == "door" else Color(0.3, 0.85, 0.45)
			var v := make_visual(col, ts * 0.9, "rect")
			v.position = pos
			add_child(v)
			th["node"] = v
			if t == "door" and str(th["props"].get("require_item", "")) != "":
				make_label("chiusa", pos)
		"sign":
			var v := make_visual(Color(0.8, 0.7, 0.5), ts * 0.6, "rect")
			v.position = pos
			add_child(v)
			th["node"] = v
		_:
			return
	things.append(th)


func ground_ahead(p: Vector2, dir: float) -> bool:
	var c := cell_of(p + Vector2(dir * ts * 0.5, 0))
	var below := ch(c.x, c.y + 1)
	return below == "#" or below == "="


func _physics_process(delta: float) -> void:
	if player == null:
		return
	attack_cd -= delta
	hurt_cd -= delta
	if swing.visible and attack_cd < 0.2:
		swing.visible = false
	var inside := -1
	for i in range(things.size()):
		var th: Dictionary = things[i]
		if not th["alive"]:
			continue
		if th["type"] == "enemy":
			var en = th["node"]
			if en == null or not en.alive:
				continue
			th["pos"] = en.global_position
			if hurt_cd <= 0 and player.global_position.distance_to(en.global_position) < ts * 0.75:
				if side and player.velocity.y > 0 and player.global_position.y < en.global_position.y - ts * 0.3:
					player.velocity.y = player.jump_velocity * 0.6  # salto sulla testa
					_kill(i)
				else:
					GameState.damage(int(en.info.get("damage", 1)))
					hurt_cd = 1.0
					var away: Vector2 = (player.global_position - en.global_position).normalized()
					player.position += away * ts * 0.5
			continue
		var d := player.global_position.distance_to(th["pos"])
		if th["type"] == "item" and d < ts * 0.6:
			th["alive"] = false
			GameState.taken[th["key"]] = true
			GameState.add_item(th["ref"])
			th["node"].queue_free()
		elif th["type"] in ["door", "exit", "goal"] and d < ts * 0.6:
			inside = i
			if trigger_lock != i:
				trigger_lock = i
				_trigger(th)
	if inside == -1:
		trigger_lock = -1
	if side:
		var c := cell_of(player.global_position)
		if ch(c.x, c.y) == "^" or ch(c.x, c.y + 1) == "^" and player.is_on_floor():
			_respawn()
		elif player.global_position.y > (h + 2) * ts:
			_respawn()
	if GameState.in_dialogue:
		return
	if Input.is_action_just_pressed("interact"):
		interact()
	if combat and Input.is_action_just_pressed("attack"):
		attack()


func _respawn() -> void:
	if hurt_cd > 0:
		player.position = start_pos
		player.velocity = Vector2.ZERO
		return
	GameState.damage(1)
	hurt_cd = 1.0
	player.position = start_pos
	player.velocity = Vector2.ZERO


func interact() -> bool:
	var best := -1
	var bd := ts * 1.6
	for i in range(things.size()):
		var th: Dictionary = things[i]
		if th["alive"] and th["type"] in ["npc", "sign", "door"]:
			var d := player.global_position.distance_to(th["pos"])
			if d < bd:
				bd = d
				best = i
	if best == -1:
		return false
	var th: Dictionary = things[best]
	if th["type"] == "sign":
		GameState.say(str(th["props"].get("text", "...")))
	elif th["type"] == "door":
		_trigger(th)
	else:
		talk(th["ref"])
	return true


func talk(npc_id: String) -> void:
	var n := GameState.npc(npc_id)
	GameState.notify("talk", npc_id)
	for qid in GameState.data.get("quests", {}):
		var q: Dictionary = GameState.data["quests"][qid]
		if str(q.get("giver", "")) == npc_id and not GameState.quests.has(qid):
			GameState.start_quest(qid)
	var dlg := str(n.get("dialogue", ""))
	if dlg != "" and dialog != null:
		dialog.start(dlg)
	else:
		GameState.say("%s: %s" % [n.get("name", ""), n.get("line", "...")])


func attack() -> int:
	if attack_cd > 0:
		return 0
	attack_cd = 0.35
	swing.visible = true
	var hits := 0
	for i in range(things.size()):
		var th: Dictionary = things[i]
		if th["type"] == "enemy" and th["alive"] and th["node"] != null and th["node"].alive:
			if player.global_position.distance_to(th["node"].global_position) < ts * 1.5:
				hits += 1
				if th["node"].hit(1):
					_kill(i)
	return hits


func _kill(i: int) -> void:
	var th: Dictionary = things[i]
	var en = th["node"]
	en.alive = false
	th["alive"] = false
	GameState.taken[th["key"]] = true
	GameState.gain_xp(int(en.info.get("xp", 1)))
	GameState.notify("defeat", th["ref"])
	var drop: Vector2 = en.global_position
	for l in en.info.get("loot", []):
		if randf() <= float(l.get("chance", 1.0)):
			var v := make_visual(Color(1, 0.85, 0.2), ts * 0.5, "rect", str(GameState.item(l["item"]).get("icon", "")))
			v.position = drop
			add_child(v)
			things.append({"type": "item", "ref": l["item"], "props": {}, "pos": drop, "alive": true,
				"key": th["key"] + ":loot", "node": v})
	en.queue_free()


func _trigger(th: Dictionary) -> void:
	var p: Dictionary = th["props"]
	var need := str(p.get("require_item", ""))
	if need != "" and not GameState.has_item(need):
		GameState.say("Serve: %s" % GameState.item(need).get("name", need))
		return
	if need != "" and p.get("consume", false):
		GameState.remove_item(need)
	var target := str(p.get("to_level", ""))
	if target == "" and th["type"] in ["exit", "goal"]:
		target = GameState.next_level_id(str(lv.get("id", "")))
	var spawn := {}
	if p.has("spawn_x"):
		spawn = {"x": int(p["spawn_x"]), "y": int(p.get("spawn_y", 1))}
	GameState.request_level.call_deferred(target, spawn)
