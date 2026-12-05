extends Node
## Stato del gioco (autoload): dati, inventario, flag, quest, punti vita, salvataggio. Generato da Local AI Creative Studio.

signal changed
signal message(text: String)
signal level_requested(level_id: String, spawn: Dictionary)
signal game_over
signal victory

const SAVE_PATH := "user://salvataggio.json"

var data: Dictionary = {}
var flags: Dictionary = {}
var inventory: Dictionary = {}
var quests: Dictionary = {}
var hp: int = 5
var max_hp: int = 5
var xp: int = 0
var level_id: String = ""
var selected_item: String = ""
var in_dialogue: bool = false
var taken: Dictionary = {}


func _ready() -> void:
	var f := FileAccess.open("res://data.json", FileAccess.READ)
	if f == null:
		push_error("data.json mancante")
		return
	var parsed = JSON.parse_string(f.get_as_text())
	if typeof(parsed) != TYPE_DICTIONARY:
		push_error("data.json non valido")
		return
	data = parsed
	max_hp = int(data.get("player", {}).get("hp", 5))
	hp = max_hp
	_register_input()


func _register_input() -> void:
	var actions: Dictionary = data.get("input", {})
	for action in actions:
		if not InputMap.has_action(action):
			InputMap.add_action(action)
		for key_name in actions[action]:
			var code := OS.find_keycode_from_string(str(key_name))
			if code == KEY_NONE:
				push_error("Tasto sconosciuto: %s" % key_name)
				continue
			var ev := InputEventKey.new()
			ev.physical_keycode = code
			InputMap.action_add_event(action, ev)


func family() -> String:
	return str(data.get("family", "topdown"))


func level(id: String) -> Dictionary:
	for lv in data.get("levels", []):
		if lv["id"] == id:
			return lv
	return {}


func next_level_id(id: String) -> String:
	var levels: Array = data.get("levels", [])
	for i in range(levels.size()):
		if levels[i]["id"] == id and i + 1 < levels.size():
			return levels[i + 1]["id"]
	return ""


func item(id: String) -> Dictionary:
	return data.get("items", {}).get(id, {})


func npc(id: String) -> Dictionary:
	return data.get("npcs", {}).get(id, {})


func enemy(id: String) -> Dictionary:
	return data.get("enemies", {}).get(id, {})


func say(text: String) -> void:
	message.emit(text)


func has_item(id: String) -> bool:
	return int(inventory.get(id, 0)) > 0


func add_item(id: String, n: int = 1) -> void:
	if id == "":
		return
	inventory[id] = int(inventory.get(id, 0)) + n
	say("Hai preso: %s" % item(id).get("name", id))
	notify("collect", id, n)
	changed.emit()


func remove_item(id: String, n: int = 1) -> void:
	inventory[id] = max(0, int(inventory.get(id, 0)) - n)
	if inventory[id] == 0:
		inventory.erase(id)
		if selected_item == id:
			selected_item = ""
	changed.emit()


func use_item(id: String) -> bool:
	var it := item(id)
	if it.is_empty() or not has_item(id):
		return false
	var heal := int(it.get("effect", {}).get("hp", 0))
	if it.get("type", "") == "consumable" and heal != 0:
		hp = clampi(hp + heal, 0, max_hp)
		remove_item(id)
		say("%s: %+d punti vita" % [it.get("name", id), heal])
		changed.emit()
		return true
	return false


func set_flag(name: String, value = true) -> void:
	flags[name] = value
	changed.emit()


func damage(n: int) -> void:
	if n <= 0:
		return
	hp = max(0, hp - n)
	changed.emit()
	if hp == 0:
		game_over.emit()


func gain_xp(n: int) -> void:
	xp += n
	changed.emit()


func start_quest(id: String) -> void:
	var q: Dictionary = data.get("quests", {}).get(id, {})
	if q.is_empty() or quests.has(id):
		return
	quests[id] = {"state": "active", "progress": {}}
	say("Nuova missione: %s" % q.get("name", id))
	# gli oggetti gia nell'inventario contano subito
	for o in q.get("objectives", []):
		if o["type"] == "collect" and has_item(o["target"]):
			quests[id]["progress"][o["id"]] = min(int(o.get("count", 1)), int(inventory[o["target"]]))
	_check_quest(id)
	changed.emit()


func complete_quest(id: String) -> void:
	if not quests.has(id) or quests[id]["state"] == "done":
		return
	quests[id]["state"] = "done"
	var q: Dictionary = data.get("quests", {}).get(id, {})
	for r in q.get("rewards", []):
		add_item(r["item"], int(r.get("count", 1)))
	say("Missione completata: %s" % q.get("name", id))
	changed.emit()
	var all_done := true
	for qid in data.get("quests", {}):
		if not quests.has(qid) or quests[qid]["state"] != "done":
			all_done = false
	if all_done and data.get("win_on_quests", false):
		victory.emit()


func notify(kind: String, target: String, n: int = 1) -> void:
	for qid in quests:
		if quests[qid]["state"] != "active":
			continue
		var q: Dictionary = data.get("quests", {}).get(qid, {})
		for o in q.get("objectives", []):
			if o["type"] == kind and o["target"] == target:
				var p: Dictionary = quests[qid]["progress"]
				p[o["id"]] = min(int(o.get("count", 1)), int(p.get(o["id"], 0)) + n)
		_check_quest(qid)


func _check_quest(qid: String) -> void:
	var q: Dictionary = data.get("quests", {}).get(qid, {})
	for o in q.get("objectives", []):
		if int(quests[qid]["progress"].get(o["id"], 0)) < int(o.get("count", 1)):
			return
	complete_quest(qid)


func snapshot() -> Dictionary:
	return {"version": 2, "flags": flags, "inventory": inventory, "quests": quests, "hp": hp, "xp": xp,
		"level": level_id, "taken": taken}


func has_save() -> bool:
	return FileAccess.file_exists(SAVE_PATH)


func save_game() -> bool:
	var f := FileAccess.open(SAVE_PATH, FileAccess.WRITE)
	if f == null:
		push_error("Salvataggio non riuscito")
		return false
	f.store_string(JSON.stringify(snapshot()))
	say("Partita salvata")
	return true


func load_game() -> bool:
	if not has_save():
		return false
	var f := FileAccess.open(SAVE_PATH, FileAccess.READ)
	var d = JSON.parse_string(f.get_as_text()) if f else null
	if typeof(d) != TYPE_DICTIONARY:
		push_error("Salvataggio illeggibile")
		return false
	flags = d.get("flags", {})
	inventory = {}
	for k in d.get("inventory", {}):
		inventory[k] = int(d["inventory"][k])
	quests = d.get("quests", {})
	hp = int(d.get("hp", max_hp))
	xp = int(d.get("xp", 0))
	level_id = str(d.get("level", ""))
	taken = d.get("taken", {})
	changed.emit()
	return true


func new_game() -> void:
	flags = {}
	inventory = {}
	quests = {}
	taken = {}
	hp = max_hp
	xp = 0
	selected_item = ""
	changed.emit()
	level_requested.emit(str(data.get("start_level", "")), {})


func request_level(id: String, spawn: Dictionary = {}) -> void:
	if id == "":
		victory.emit()
		return
	if level(id).is_empty():
		push_error("Livello inesistente: %s" % id)
		return
	level_requested.emit(id, spawn)
