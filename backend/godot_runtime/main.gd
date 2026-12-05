extends Node2D
## Avvio del gioco: HUD, dialoghi, caricamento dei livelli per template, salvataggio rapido.

const LEVELS := {
	"topdown": preload("res://world_level.gd"),
	"platformer": preload("res://world_level.gd"),
	"puzzle": preload("res://puzzle_level.gd"),
	"point_click": preload("res://pointclick_level.gd"),
}

var hud: CanvasLayer
var dialog: CanvasLayer
var current: Node = null


func _ready() -> void:
	RenderingServer.set_default_clear_color(Color(0.04, 0.05, 0.07))
	hud = preload("res://hud.gd").new()
	add_child(hud)
	dialog = preload("res://dialogue_box.gd").new()
	add_child(dialog)
	GameState.level_requested.connect(load_level)
	var start := str(GameState.data.get("start_level", ""))
	if not GameState.data.get("qa", false) and GameState.load_game() and GameState.level_id != "":
		start = GameState.level_id
	load_level(start, {})
	var intro := str(GameState.data.get("intro_dialogue", ""))
	if intro != "" and not GameState.flags.get("intro_done", false):
		GameState.set_flag("intro_done")
		dialog.start(intro)


func load_level(id: String, spawn: Dictionary) -> void:
	var lv := GameState.level(id)
	if lv.is_empty():
		push_error("Livello inesistente: %s" % id)
		return
	if current != null:
		remove_child(current)
		current.queue_free()
	current = LEVELS[str(lv.get("family", GameState.family()))].new()
	current.dialog = dialog
	add_child(current)
	move_child(current, 0)
	GameState.level_id = id
	current.build(lv, spawn)
	GameState.notify("reach", id)
	GameState.say(str(lv.get("name", "")))


func _unhandled_input(event: InputEvent) -> void:
	if event.is_action_pressed("save"):
		GameState.save_game()
	elif event.is_action_pressed("load"):
		if GameState.load_game():
			load_level(GameState.level_id, {})
	elif event.is_action_pressed("use") and GameState.selected_item != "":
		GameState.use_item(GameState.selected_item)
