extends Node3D
## Plays a Game Level Architect game package (level/demo.glb + level/demo.json). The glb's "-colonly" nodes become static
## collision when Godot imports it; the json says where the doors, keys, loot, enemies and exit are.
##
##   godot --path . --import                      once, and after replacing the level
##   godot --path .                               WASD or arrows to walk; take a key to open its doors; reach the green light
##   godot --headless --path . -- --selftest      prints SELFTEST OK
##   godot --path . -- --shot out.png             saves a screenshot (needs a display)

const RADIUS: float = 0.3
const HEIGHT: float = 1.6
const SPEED: float = 5.0
const STEP: float = 0.35
const COLOURS: Array[Color] = [Color(0.95, 0.75, 0.1), Color(0.2, 0.6, 1.0), Color(0.9, 0.3, 0.8), Color(0.3, 0.9, 0.5)]

var package: Dictionary
var gameplay: Dictionary
var tile: float
var player: CharacterBody3D
var camera: Camera3D
var doors: Dictionary = {}          # lock id -> Array of door bodies
var keys_held: Array[int] = []
var label: Label


func _ready() -> void:
	package = JSON.parse_string(FileAccess.get_file_as_string("res://level/demo.json"))
	gameplay = package["gameplay"]
	tile = package["tile_size"]
	var scene: PackedScene = load("res://level/demo.glb")
	add_child(scene.instantiate())
	_add_light()
	_add_player(_v(gameplay["player_spawn"]["pos"]))
	for lock: Dictionary in gameplay["locks"]:
		_add_doors(lock)
	for key: Dictionary in gameplay["keys"]:
		var id: int = int(key["opens"])
		_add_pickup(_v(key["pos"]), _colour(id), 0.25, func() -> void: _take_key(id))
	for item: Dictionary in gameplay["loot"]:
		_add_pickup(_v(item["pos"]), Color(0.8, 0.5, 0.2) if item["tier"] == "common" else Color(1.0, 0.2, 0.2), 0.35, Callable())
	for enemy: Dictionary in gameplay["enemy_spawns"]:
		_add_marker(_v(enemy["pos"]), Color(0.7, 0.1, 0.1))
	for trigger: Dictionary in gameplay["triggers"]:
		if trigger["type"] == "level_exit":
			_add_exit(_v(trigger["pos"]))
	var hud := CanvasLayer.new()
	label = Label.new()
	label.position = Vector2(16, 12)
	hud.add_child(label)
	add_child(hud)
	_say("Find the keys, then the green exit.")
	var args: PackedStringArray = OS.get_cmdline_user_args()
	if "--selftest" in args:
		_selftest()
	elif "--shot" in args:
		_shot(args[args.find("--shot") + 1])


func _v(a: Array) -> Vector3:
	return Vector3(a[0], a[1], a[2])


func _colour(id: int) -> Color:
	return COLOURS[(id - 1) % COLOURS.size()]


func _say(text: String) -> void:
	label.text = text


func _material(colour: Color) -> StandardMaterial3D:
	var m := StandardMaterial3D.new()
	m.albedo_color = colour
	m.emission_enabled = true
	m.emission = colour * 0.4
	return m


func _mesh(mesh: Mesh, colour: Color) -> MeshInstance3D:
	var node := MeshInstance3D.new()
	node.mesh = mesh
	node.material_override = _material(colour)
	return node


func _add_light() -> void:
	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-60, 35, 0)
	add_child(sun)
	var env := WorldEnvironment.new()
	env.environment = Environment.new()
	env.environment.background_mode = Environment.BG_COLOR
	env.environment.background_color = Color(0.08, 0.08, 0.1)
	env.environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.environment.ambient_light_color = Color(0.55, 0.55, 0.6)
	add_child(env)


func _add_player(at: Vector3) -> void:
	player = CharacterBody3D.new()
	var shape := CollisionShape3D.new()
	var capsule := CapsuleShape3D.new()
	capsule.radius = RADIUS
	capsule.height = HEIGHT
	shape.shape = capsule
	shape.position.y = HEIGHT / 2.0
	player.add_child(shape)
	var body := CapsuleMesh.new()
	body.radius = RADIUS
	body.height = HEIGHT
	var visual: MeshInstance3D = _mesh(body, Color(0.9, 0.9, 0.9))
	visual.position.y = HEIGHT / 2.0
	player.add_child(visual)
	player.position = at + Vector3(0, 0.1, 0)
	add_child(player)
	camera = Camera3D.new()
	add_child(camera)
	_follow()


func _follow() -> void:
	camera.position = player.position + Vector3(0, 13, 7)
	camera.look_at(player.position)


## A door fills the way between two cells; "dir" points through it.
func _add_doors(lock: Dictionary) -> void:
	var id: int = int(lock["id"])
	doors[id] = []
	for way: Dictionary in lock["doors"]:
		var size := Vector3(0.2, package["wall_height"], tile)
		if int(way["dir"][0]) == 0:
			size = Vector3(tile, package["wall_height"], 0.2)
		var door := StaticBody3D.new()
		var shape := CollisionShape3D.new()
		var box := BoxShape3D.new()
		box.size = size
		shape.shape = box
		door.add_child(shape)
		var slab := BoxMesh.new()
		slab.size = size
		door.add_child(_mesh(slab, _colour(id)))
		door.position = _v(way["pos"]) + Vector3(0, size.y / 2.0, 0)
		add_child(door)
		doors[id].append(door)


func _area(at: Vector3, radius: float, on_enter: Callable) -> Area3D:
	var area := Area3D.new()
	var shape := CollisionShape3D.new()
	var sphere := SphereShape3D.new()
	sphere.radius = radius
	shape.shape = sphere
	area.add_child(shape)
	area.position = at + Vector3(0, 0.6, 0)
	area.body_entered.connect(func(body: Node3D) -> void:
		if body == player:
			on_enter.call())
	add_child(area)
	return area


func _add_pickup(at: Vector3, colour: Color, size: float, on_take: Callable) -> void:
	var holder: Array[Area3D] = []
	var area: Area3D = _area(at, 0.5, func() -> void:
		if on_take.is_valid():
			on_take.call()
		holder[0].queue_free())
	holder.append(area)
	var box := BoxMesh.new()
	box.size = Vector3.ONE * size
	area.add_child(_mesh(box, colour))


func _add_marker(at: Vector3, colour: Color) -> void:
	var capsule := CapsuleMesh.new()
	capsule.radius = 0.25
	capsule.height = 1.4
	var node: MeshInstance3D = _mesh(capsule, colour)
	node.position = at + Vector3(0, 0.7, 0)
	add_child(node)


func _add_exit(at: Vector3) -> void:
	var area: Area3D = _area(at, 0.7, func() -> void: _say("Exit reached. Level complete!"))
	var disc := CylinderMesh.new()
	disc.top_radius = 0.6
	disc.bottom_radius = 0.6
	disc.height = 0.1
	var node: MeshInstance3D = _mesh(disc, Color(0.1, 0.9, 0.2))
	node.position.y = -0.55
	area.add_child(node)


func _take_key(id: int) -> void:
	keys_held.append(id)
	for door: Node in doors.get(id, []):
		door.queue_free()
	doors.erase(id)
	_say("Key %d taken: its doors are open." % id)


func _physics_process(delta: float) -> void:
	var dir := Vector3.ZERO
	dir.x = Input.get_axis("ui_left", "ui_right") + float(Input.is_physical_key_pressed(KEY_D)) - float(Input.is_physical_key_pressed(KEY_A))
	dir.z = Input.get_axis("ui_up", "ui_down") + float(Input.is_physical_key_pressed(KEY_S)) - float(Input.is_physical_key_pressed(KEY_W))
	walk(dir.limit_length(1.0), delta)
	_follow()


## One physics step of walking; climbs steps up to STEP high.
func walk(dir: Vector3, delta: float) -> void:
	var fall: float = player.velocity.y - 20.0 * delta
	player.velocity = dir * SPEED
	player.velocity.y = 0.0 if player.is_on_floor() else fall
	var motion: Vector3 = dir * SPEED * delta
	if player.is_on_floor() and motion != Vector3.ZERO and player.test_move(player.global_transform, motion):
		var raised: Transform3D = player.global_transform.translated(Vector3(0, STEP, 0))
		if not player.test_move(raised, motion):
			player.global_position.y += STEP
	player.floor_snap_length = STEP
	player.floor_max_angle = deg_to_rad(55.0)       # the ramps climb at up to 45 degrees
	player.move_and_slide()


func _fail(text: String) -> void:
	printerr("SELFTEST FAILED: " + text)
	get_tree().quit(1)


func _selftest() -> void:
	set_physics_process(false)
	await get_tree().physics_frame
	await get_tree().physics_frame
	var bodies: int = find_children("*", "StaticBody3D", true, false).size()
	var door_count: int = 0
	for list: Array in doors.values():
		door_count += list.size()
	if not gameplay["exit_reachable"]:
		return _fail("the package says the exit is cut off")
	if bodies <= door_count:
		return _fail("the glb brought no static collision")
	var space: PhysicsDirectSpaceState3D = get_world_3d().direct_space_state
	var spots: Array = [gameplay["player_spawn"]] + gameplay["keys"] + gameplay["loot"] + gameplay["enemy_spawns"]
	var probe := SphereShape3D.new()
	probe.radius = 0.25
	for spot: Dictionary in spots:
		var at: Vector3 = _v(spot["pos"])
		var ray := PhysicsRayQueryParameters3D.create(at + Vector3(0, 0.8, 0), at + Vector3(0, -0.8, 0), 0xFFFFFFFF, [player.get_rid()])
		if space.intersect_ray(ray).is_empty():
			return _fail("no floor under %s" % str(at))
		var query := PhysicsShapeQueryParameters3D.new()
		query.shape = probe
		query.transform.origin = at + Vector3(0, 0.9, 0)
		query.exclude = [player.get_rid()]
		if not space.intersect_shape(query, 1).is_empty():
			return _fail("something solid stands on %s" % str(at))
	for i: int in 90:                                   # stand still: the floor must hold the player
		walk(Vector3.ZERO, 1.0 / 60.0)
		await get_tree().physics_frame
	if absf(player.position.y - float(gameplay["player_spawn"]["pos"][1])) > 0.3:
		return _fail("the player fell to %s" % str(player.position))
	for dir: Vector3 in [Vector3.RIGHT, Vector3.LEFT, Vector3.FORWARD, Vector3.BACK]:
		for i: int in 360:                              # walk into the walls: they must stop the player
			walk(dir, 1.0 / 60.0)
			await get_tree().physics_frame
		if player.position.y < -1.0:
			return _fail("walked out of the level going %s" % str(dir))
	var opened: int = doors.size()
	for key: Dictionary in gameplay["keys"]:
		_take_key(int(key["opens"]))
	if not doors.is_empty():
		return _fail("doors left shut after taking every key")
	var cells: Array[String] = []
	for stair: Dictionary in package["stairs"]:
		cells.append("%d %d %d" % [stair["floor"], stair["cell"][0], stair["cell"][1]])
	var runs: int = 0
	var climbed: int = 0
	var rise: float = package["level_height"]
	for stair: Dictionary in package["stairs"]:             # one stairwell may be several cells in a row
		var dx: int = int(stair["dir"][0])
		var dy: int = -int(stair["dir"][1])                 # cells count north, the engine's z counts south
		var x: int = int(stair["cell"][0])
		var y: int = int(stair["cell"][1])
		if "%d %d %d" % [stair["floor"], x - dx, y - dy] in cells:
			continue                                        # not the first cell of its run
		var length: int = 1
		while "%d %d %d" % [stair["floor"], x + dx * length, y + dy * length] in cells:
			length += 1
		runs += 1
		var way := Vector3(stair["dir"][0], 0, stair["dir"][1])
		var foot: Vector3 = _v(stair["pos"]) - way * tile
		player.position = foot + Vector3(0, 0.1, 0)
		player.velocity = Vector3.ZERO
		for i: int in 20:
			walk(Vector3.ZERO, 1.0 / 60.0)
			await get_tree().physics_frame
		var start: float = player.position.y
		var best: float = start
		for i: int in int(tile * (length + 1) / SPEED * 60.0) + 30:
			walk(way, 1.0 / 60.0)
			await get_tree().physics_frame
			best = maxf(best, player.position.y)
		if best >= float(stair["pos"][1]) + rise - 0.3:
			climbed += 1
		else:
			print("stair at %s (%d cells): from %.2f only to %.2f" % [str(stair["pos"]), length, start, best])
	if climbed < runs:
		return _fail("climbed %d of %d stairwells" % [climbed, runs])
	print("SELFTEST OK: %d static bodies, %d spots on solid floor, %d locks opened, %d stairwells climbed" % [bodies, spots.size(), opened, climbed])
	get_tree().quit(0)


func _shot(path: String) -> void:
	for i: int in 30:
		await get_tree().process_frame
	camera.position = Vector3(player.position.x, 45, player.position.z + 25)
	var middle := Vector3(19, 0, -19)
	camera.position = middle + Vector3(0, 40, 22)
	camera.look_at(middle)
	set_physics_process(false)
	for i: int in 10:
		await get_tree().process_frame
	get_viewport().get_texture().get_image().save_png(path)
	get_tree().quit(0)
