class_name GlaModel
extends RefCounted
## Helpers for models exported from Game Level Architect's Models mode. All of them face +Z in Godot.

const LOOPS: Array[String] = ["idle", "walk", "run", "sprint", "crouch", "aim", "jump_loop", "hang"]


## Makes the idle, walk and run kind of clips of a character loop; returns its AnimationPlayer (or null).
static func loop_animations(model: Node) -> AnimationPlayer:
	var players: Array[Node] = model.find_children("*", "AnimationPlayer", true, false)
	if players.is_empty():
		return null
	var player: AnimationPlayer = players[0]
	for title: String in player.get_animation_list():
		for prefix: String in LOOPS:
			if title.begins_with(prefix):
				player.get_animation(title).loop_mode = Animation.LOOP_LINEAR
	return player


static func part(model: Node, title: String) -> Node3D:
	return model.find_child(title, true, false) as Node3D


## yaw turns the turret (radians, 0 = forward), elevation raises the gun.
static func aim(vehicle: Node, yaw: float, elevation: float = 0.0) -> void:
	var turret: Node3D = part(vehicle, "Turret")
	if turret:
		turret.rotation.y = yaw
	var barrel: Node3D = part(vehicle, "Barrel")
	if barrel:
		barrel.rotation.x = -elevation


## Turns every wheel for `distance` metres driven forward.
static func roll(vehicle: Node, distance: float) -> void:
	for wheel: Node in vehicle.find_children("Wheel_*", "MeshInstance3D", true, false):
		var radius: float = maxf((wheel as MeshInstance3D).mesh.get_aabb().size.y / 2.0, 0.01)
		(wheel as MeshInstance3D).rotate_x(distance / radius)


## Paints the team parts (materials named GLA_Team_*) for this one vehicle.
static func set_team_colour(vehicle: Node, colour: Color) -> int:
	var painted: int = 0
	for node: Node in vehicle.find_children("*", "MeshInstance3D", true, false):
		var mesh: MeshInstance3D = node
		for i: int in mesh.mesh.get_surface_count():
			var material: Material = mesh.mesh.surface_get_material(i)
			if material is StandardMaterial3D and material.resource_name.begins_with("GLA_Team_"):
				var own: StandardMaterial3D = material.duplicate()
				own.albedo_color = colour
				mesh.set_surface_override_material(i, own)
				painted += 1
	return painted
