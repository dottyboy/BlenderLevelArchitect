@tool
extends EditorPlugin
## Project > Tools > Import Game Level Architect package...: pick the .json, get <name>.tscn next to it.

const MENU := "Import Game Level Architect package..."
const GlaLevel := preload("gla_level.gd")

var dialog: EditorFileDialog


func _enter_tree() -> void:
	dialog = EditorFileDialog.new()
	dialog.file_mode = EditorFileDialog.FILE_MODE_OPEN_FILE
	dialog.access = EditorFileDialog.ACCESS_RESOURCES
	dialog.filters = PackedStringArray(["*.json ; Game package"])
	dialog.title = MENU
	dialog.file_selected.connect(_import)
	EditorInterface.get_base_control().add_child(dialog)
	add_tool_menu_item(MENU, func() -> void: dialog.popup_centered_ratio(0.6))


func _exit_tree() -> void:
	remove_tool_menu_item(MENU)
	dialog.queue_free()


func _import(json_path: String) -> void:
	var out: String = json_path.get_basename() + ".tscn"
	var error: String = GlaLevel.save_scene(json_path, out)
	if error:
		push_error("Game Level Architect: " + error)
		return
	EditorInterface.get_resource_filesystem().scan()
	EditorInterface.open_scene_from_path(out)
