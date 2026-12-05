@tool
class_name GlaLevel
extends Node3D
## A level from a Game Level Architect game package. build() makes ordinary nodes, so the scene can be saved and edited:
##   Geometry     the glb (its "-colonly" nodes are static collision)
##   Navigation   NavigationRegion3D baked from that collision (locked doors are not part of it)
##   PlayerSpawn, Exit, Enemies, Loot, Keys, Props   Marker3D nodes; the package's data is in their metadata
##   Doors        a StaticBody3D per locked doorway, metadata "lock": remove it when the key is taken
##   Lights       OmniLight3D per torch
## Groups: gla_player_spawn, gla_exit, gla_enemy, gla_loot, gla_key, gla_door, gla_prop.

const FORMAT := "gla-export/1"

@export_file("*.json") var package_path: String = ""
@export var agent_radius: float = 0.5
@export var agent_height: float = 1.75
## Highest step an agent walks up. The default step stairs rise 0.5 m or more; ramps need none of this.
@export var agent_max_climb: float = 0.25
@export var agent_max_slope: float = 50.0


## Builds the level of `json_path` and saves it as a scene. Returns "" or what went wrong.
static func save_scene(json_path: String, scene_path: String) -> String:
	var level: Node3D = load("res://addons/gla_import/gla_level.gd").new()
	level.name = json_path.get_file().get_basename().to_pascal_case()
	level.package_path = json_path
	var error: String = level.build()
	if not error:
		var packed := PackedScene.new()
		if packed.pack(level) != OK or ResourceSaver.save(packed, scene_path) != OK:
			error = "could not save " + scene_path
	level.free()
	return error


## (Re)builds the children from package_path. Returns "" or what went wrong.
func build() -> String:
	var text: String = FileAccess.get_file_as_string(package_path)
	var data: Variant = JSON.parse_string(text) if text else null
	if not data is Dictionary or data.get("format") != FORMAT:
		return "%s is not a %s package" % [package_path, FORMAT]
	var glb: String = package_path.get_base_dir().path_join(str(data["glb"]))
	var scene: PackedScene = load(glb) as PackedScene
	if scene == null:
		return "cannot load %s (is it imported?)" % glb
	for child: Node in get_children():
		if child.has_meta("gla_generated"):
			remove_child(child)
			child.free()
	var geometry: Node3D = scene.instantiate()
	_add(self, geometry, "Geometry")
	var gameplay: Dictionary = data["gameplay"] if data.get("gameplay") is Dictionary else {}
	var spawn: Variant = gameplay.get("player_spawn", data.get("entrance"))
	if spawn is Dictionary:
		_marker(self, "PlayerSpawn", "gla_player_spawn", spawn)
	if data.get("exit") is Dictionary:
		_marker(self, "Exit", "gla_exit", data["exit"])
	_markers("Enemies", "gla_enemy", gameplay.get("enemy_spawns", []))
	_markers("Loot", "gla_loot", gameplay.get("loot", []))
	_markers("Keys", "gla_key", gameplay.get("keys", []))
	_markers("Props", "gla_prop", data.get("props", []))
	_doors(data, gameplay.get("locks", []))
	_lights(data.get("lights", []))
	_navigation(geometry)
	return ""


## A descendant's transform relative to the level.
func _placement(node: Node) -> Transform3D:
	var result := Transform3D.IDENTITY
	while node != self:
		if node is Node3D:
			result = (node as Node3D).transform * result
		node = node.get_parent()
	return result


func _add(parent: Node, node: Node, title: String) -> Node:
	node.name = title
	if parent == self:
		node.set_meta("gla_generated", true)
	parent.add_child(node, true)
	node.owner = self
	return node


func _vector(a: Array) -> Vector3:
	return Vector3(a[0], a[1], a[2])


func _marker(parent: Node, title: String, group: String, info: Dictionary) -> Marker3D:
	var marker := Marker3D.new()
	_add(parent, marker, title)
	marker.position = _vector(info["pos"])
	if info.has("yaw"):
		marker.rotation.y = float(info["yaw"])
	marker.add_to_group(group, true)
	marker.set_meta("gla", info)
	return marker


func _markers(title: String, group: String, list: Array) -> void:
	var holder: Node = _add(self, Node3D.new(), title)
	for i: int in list.size():
		_marker(holder, "%s%02d" % [title.trim_suffix("s"), i + 1], group, list[i])


func _doors(data: Dictionary, locks: Array) -> void:
	var holder: Node = _add(self, Node3D.new(), "Doors")
	var tile: float = data.get("tile_size", 4.0)
	var height: float = data.get("wall_height", 3.0)
	for lock: Dictionary in locks:
		for way: Dictionary in lock["doors"]:
			var body := StaticBody3D.new()
			_add(holder, body, "Door%d" % int(lock["id"]))
			var size := Vector3(0.2, height, tile) if int(way["dir"][0]) != 0 else Vector3(tile, height, 0.2)
			body.position = _vector(way["pos"]) + Vector3(0, height / 2.0, 0)
			body.add_to_group("gla_door", true)
			body.set_meta("lock", int(lock["id"]))
			var shape := CollisionShape3D.new()
			shape.shape = BoxShape3D.new()
			shape.shape.size = size
			_add(body, shape, "Shape")
			var mesh := MeshInstance3D.new()
			mesh.mesh = BoxMesh.new()
			mesh.mesh.size = size
			_add(body, mesh, "Mesh")


func _lights(list: Array) -> void:
	var holder: Node = _add(self, Node3D.new(), "Lights")
	for info: Dictionary in list:
		var light := OmniLight3D.new()
		_add(holder, light, "Torch")
		light.position = _vector(info["pos"])
		var c: Array = info.get("color", [1.0, 0.6, 0.25])
		light.light_color = Color(c[0], c[1], c[2])
		light.omni_range = 9.0
		light.light_energy = clampf(float(info.get("energy_w", 60.0)) / 40.0, 0.5, 4.0)


func _navigation(geometry: Node3D) -> void:
	var mesh := NavigationMesh.new()
	mesh.cell_size = 0.25
	mesh.cell_height = 0.25
	mesh.agent_radius = agent_radius
	mesh.agent_height = agent_height
	mesh.agent_max_climb = agent_max_climb
	mesh.agent_max_slope = agent_max_slope
	var source := NavigationMeshSourceGeometryData3D.new()
	# read by hand: the server's own parser needs a node inside the running tree, an import is not
	for node: Node in geometry.find_children("*", "CollisionShape3D", true, false):
		var shape: Shape3D = (node as CollisionShape3D).shape
		if shape is ConcavePolygonShape3D:
			source.add_faces((shape as ConcavePolygonShape3D).get_faces(), _placement(node))
	if not source.has_data():                      # a package without collision: take what is visible
		for node: Node in geometry.find_children("*", "MeshInstance3D", true, false):
			source.add_mesh((node as MeshInstance3D).mesh, _placement(node))
	NavigationServer3D.bake_from_source_geometry_data(mesh, source)
	var region := NavigationRegion3D.new()
	region.navigation_mesh = mesh
	_add(self, region, "Navigation")
