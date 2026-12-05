extends SceneTree
## QA automatico (sez. 22): carica ogni livello, prova i comandi (input), percorre tutti i dialoghi, prova
## salvataggio e caricamento. Stampa QA_OK se tutto va bene, altrimenti QA_FAIL con il motivo.

var failures: Array = []
var report := {}


func fail(msg: String) -> void:
	failures.append(msg)
	push_error("QA: " + msg)


func _initialize() -> void:
	_run.call_deferred()


func _frames(n: int) -> void:
	for i in range(n):
		await physics_frame


func _run() -> void:
	var gs = root.get_node("GameState")
	gs.data["qa"] = true
	var main = load("res://main.tscn").instantiate()
	root.add_child(main)
	await _frames(3)
	var fam: String = gs.family()
	var levels: Array = gs.data.get("levels", [])
	var input_ok := 0
	for lv in levels:
		main.load_level(lv["id"], {})
		await _frames(4)
		var level = main.current
		if level == null:
			fail("livello %s non caricato" % lv["name"])
			continue
		if fam == "topdown" or fam == "platformer":
			if level.player == null:
				fail("livello %s senza giocatore" % lv["name"])
				continue
			var moved := false
			for a in ["right", "left", "down", "up"]:
				if fam == "platformer" and a in ["down", "up"]:
					continue
				var p0: Vector2 = level.player.global_position
				Input.action_press(a)
				await _frames(12)
				Input.action_release(a)
				await _frames(2)
				if level.player.global_position.distance_to(p0) > 4.0:
					moved = true
					break
			if fam == "platformer":
				await _frames(30)
				var y0: float = level.player.global_position.y
				Input.action_press("jump")
				var min_y := y0
				for i in range(20):
					await physics_frame
					min_y = min(min_y, level.player.global_position.y)
				Input.action_release("jump")
				if y0 - min_y < 8.0:
					fail("livello %s: il salto non solleva il giocatore" % lv["name"])
			if not moved:
				fail("livello %s: i comandi di movimento non spostano il giocatore" % lv["name"])
			else:
				input_ok += 1
			if gs.data.get("combat", false):
				level.attack()
		elif fam == "puzzle":
			var m0: int = level.moves
			for a in ["right", "left", "down", "up"]:
				Input.action_press(a)
				await process_frame
				await process_frame
				Input.action_release(a)
				await process_frame
				if level.moves > m0:
					break
			if level.moves == m0:
				fail("livello %s: nessuna mossa possibile con i comandi" % lv["name"])
			else:
				input_ok += 1
			level.undo()
		elif fam == "point_click":
			if level.hotspots.size() == 0:
				fail("stanza %s senza punti interattivi" % lv["name"])
			else:
				var before: String = main.hud.last_message
				level.look(0)
				if main.hud.last_message == before and before != "":
					fail("stanza %s: il clic non produce risposta" % lv["name"])
				input_ok += 1
		if main.dialog.is_open():
			main.dialog.close()
			await _frames(2)
	report["levels"] = levels.size()
	report["input_ok"] = input_ok
	# dialoghi: ogni albero si percorre fino alla fine seguendo la prima scelta disponibile
	var dialogues: Dictionary = gs.data.get("dialogues", {})
	var done := 0
	for did in dialogues:
		if not main.dialog.start(did):
			fail("dialogo %s non avviabile" % did)
			continue
		var steps := 0
		while main.dialog.is_open() and steps < 80:
			if main.dialog.choices().size() > 0:
				main.dialog.choose(0)
			else:
				main.dialog.advance()
			steps += 1
			await process_frame
		if main.dialog.is_open():
			fail("dialogo %s non termina (ciclo senza uscita)" % did)
			main.dialog.close()
		else:
			done += 1
		await _frames(2)
	report["dialogues"] = done
	# salvataggio e caricamento
	gs.set_flag("qa_flag", 7)
	var first_item := ""
	for k in gs.data.get("items", {}):
		first_item = k
		break
	if first_item != "":
		gs.inventory[first_item] = 3
	var lvl_before: String = gs.level_id
	if not gs.save_game():
		fail("salvataggio non riuscito")
	gs.flags = {}
	gs.inventory = {}
	gs.level_id = ""
	if not gs.load_game():
		fail("caricamento non riuscito")
	elif gs.flags.get("qa_flag", 0) != 7 or (first_item != "" and int(gs.inventory.get(first_item, 0)) != 3) or gs.level_id != lvl_before:
		fail("il caricamento non ripristina lo stato salvato")
	DirAccess.remove_absolute(ProjectSettings.globalize_path(gs.SAVE_PATH))
	if failures.is_empty():
		print("QA_OK levels=%d input=%d dialogues=%d" % [report["levels"], report["input_ok"], report["dialogues"]])
		quit(0)
	else:
		print("QA_FAIL " + " | ".join(failures))
		quit(1)
