extends SceneTree
## Run by tools/test_godot_addon.sh inside a throwaway project.

var failed: int = 0


func check(title: String, ok: bool, detail: String = "") -> void:
	print(("[PASS] " if ok else "[FAIL] ") + title + ("" if ok else " -- " + detail))
	failed += 0 if ok else 1


func _initialize() -> void:
	var error: String = load("res://addons/gla_import/gla_level.gd").save_scene("res://level/demo.json", "res://level/demo.tscn")
	check("the package becomes a scene", error == "", error)
	var level: Node3D = (load("res://level/demo.tscn") as PackedScene).instantiate()
	root.add_child(level)
	await physics_frame
	var data: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://level/demo.json"))
	var gameplay: Dictionary = data["gameplay"]
	check("markers as in the package", level.get_node("Enemies").get_child_count() == gameplay["enemy_spawns"].size()
			and level.get_node("Keys").get_child_count() == gameplay["keys"].size() and level.get_node("Loot").get_child_count() == gameplay["loot"].size()
			and level.get_node("Lights").get_child_count() == data["lights"].size())
	check("doors for the locks", level.get_node("Doors").get_child_count() > 0)
	var region: NavigationRegion3D = level.get_node("Navigation")
	check("a navmesh is baked and saved", region.navigation_mesh.get_polygon_count() > 20, str(region.navigation_mesh.get_polygon_count()))
	var map: RID = region.get_navigation_map()
	NavigationServer3D.map_set_cell_size(map, 0.25)
	NavigationServer3D.map_set_cell_height(map, 0.25)
	for i: int in 10:
		await physics_frame
	var spawn: Vector3 = level.get_node("PlayerSpawn").position
	var targets: Array = [level.get_node("Exit")]
	for holder: String in ["Keys", "Enemies", "Loot"]:
		targets.append_array(level.get_node(holder).get_children())
	var cut: Array[String] = []
	for target: Node3D in targets:
		var path: PackedVector3Array = NavigationServer3D.map_get_path(map, spawn, target.position, true)
		if path.is_empty() or path[path.size() - 1].distance_to(target.position) > 1.2:
			cut.append("%s %s" % [target.name, target.position])
	check("the navmesh leads from the spawn to the exit (upper floor) and every key, enemy and loot", cut.is_empty(),
			"%d of %d: %s" % [cut.size(), targets.size(), str(cut.slice(0, 6))])
	var again: String = level.build()
	check("building again does not duplicate", again == "" and level.get_child_count() == 10, "%s %d" % [again, level.get_child_count()])
	if FileAccess.file_exists("res://tank.glb"):
		var tank: Node3D = (load("res://tank.glb") as PackedScene).instantiate()
		root.add_child(tank)
		var model: GDScript = load("res://addons/gla_import/gla_model.gd")
		var muzzle: Node3D = model.part(tank, "Barrel")
		var tip := func() -> Vector3: return muzzle.global_transform * Vector3(0, 0, 2.0)
		var level_tip: Vector3 = tip.call()
		check("vehicle: the gun faces +Z", level_tip.z > muzzle.global_position.z + 1.9)
		model.aim(tank, 0.0, 0.3)
		check("vehicle: elevation raises the gun", tip.call().y > level_tip.y + 0.4, str(tip.call()))
		model.aim(tank, PI / 2.0)
		check("vehicle: the turret turns", tip.call().x > muzzle.global_position.x + 1.9, str(tip.call()))
		check("vehicle: team colour is replaced", model.set_team_colour(tank, Color.BLUE) > 0)
	print("GODOT ADDON OK" if failed == 0 else "GODOT ADDON FAILED: %d" % failed)
	quit(failed)
