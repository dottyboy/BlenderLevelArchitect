# -- Configure a moderate, varied level: corridor stairs, continuous
# elevation, and a ceiling all on at once, since those are exactly the
# features that touch GN or were only ever verified through the mock. --
scene.wfc_width = 22
scene.wfc_length = 22
scene.wfc_height = 3
scene.wfc_seed = 12345
scene.wfc_random_seed = False
scene.wfc_rooms_min = 8
scene.wfc_rooms_max = 14
scene.wfc_room_size_min = 3
scene.wfc_room_size_max = 6
scene.wfc_room_shape = 'MIXED'
scene.wfc_stairs_per_level = 3
scene.wfc_stair_room_width = 3
scene.wfc_stair_room_length = 4
scene.wfc_corridor_stairs = True
scene.wfc_sub_levels_per_floor = 1
scene.wfc_split_level_chance = 0.0
scene.wfc_elevation_chance = 0.6
scene.wfc_elevation_range = 1.0
scene.wfc_max_ramp_slope = 30.0
scene.wfc_tile_size = 2.0
scene.wfc_level_height = 3.0
scene.wfc_style = '0'
scene.wfc_simple_materials = True
scene.wfc_color_rooms = True
scene.wfc_floor_thickness = 0.1
scene.wfc_iso_mode = False
scene.wfc_add_ceiling = False
scene.wfc_ceiling_thickness = 0.1
scene.wfc_organic_amount = 0.0
scene.wfc_wall_height = 2.5
scene.wfc_wall_thickness = 0.2
scene.wfc_wall_cap_top = True
scene.wfc_wall_grouping = 'SINGLE'
scene.wfc_door_height = 2.2
scene.wfc_door_frame_thickness = 0.15
scene.wfc_door_grouping = 'SINGLE'
scene.wfc_door_merge_distance = 2
scene.wfc_stair_grouping = 'PER_FLOOR'
scene.wfc_stair_mesh_style = 'STAIRS'
scene.wfc_stair_steps = 6
scene.wfc_torch_chance = 0.2
scene.wfc_torch_height = 1.6
scene.wfc_torch_light_chance = 0.5
scene.wfc_max_lights = 100
scene.wfc_torch_light_energy = 60.0
scene.wfc_torch_light_color = (1.0, 0.55, 0.2)
scene.wfc_torch_light_radius = 0.25
scene.wfc_prop_chance = 0.12

# ==============================================================================
# Wall Height / Door Height / Level Height / Sub-Levels per Floor mutual
# sync -- user feedback: raising Sub-Levels per Floor shrinks the real
# headroom per slice (Level Height / Sub-Levels), but Wall Height (and,
# raised separately, Door Height -- same bug) used to be completely
# independent of that, so walls/doors routinely clipped through the floor
# above. Each of the four now nudges the others (via update= callbacks) to
# keep wall_height/door_height <= level_height / sub_levels_per_floor,
# preferring to grow Level Height before ever shrinking either height.
# ==============================================================================
scene.wfc_sub_levels_per_floor = 2
check(
    "Height sync: raising Sub-Levels grows Level Height instead of leaving Wall/Door Height clipping",
    scene.wfc_wall_height <= scene.wfc_level_height / scene.wfc_sub_levels_per_floor + 1e-6
    and scene.wfc_door_height <= scene.wfc_level_height / scene.wfc_sub_levels_per_floor + 1e-6,
    f"wall_height={scene.wfc_wall_height} door_height={scene.wfc_door_height} "
    f"level_height={scene.wfc_level_height} sub_levels={scene.wfc_sub_levels_per_floor}",
)
scene.wfc_level_height = 3.0
check(
    "Height sync: directly shrinking Level Height below what Wall/Door Height needs shrinks them to fit",
    scene.wfc_wall_height <= scene.wfc_level_height / scene.wfc_sub_levels_per_floor + 1e-6
    and scene.wfc_door_height <= scene.wfc_level_height / scene.wfc_sub_levels_per_floor + 1e-6,
    f"wall_height={scene.wfc_wall_height} door_height={scene.wfc_door_height} "
    f"level_height={scene.wfc_level_height} sub_levels={scene.wfc_sub_levels_per_floor}",
)
# Restore the scenario's own baseline before Step 1 actually runs.
scene.wfc_sub_levels_per_floor = 1
scene.wfc_level_height = 3.0
scene.wfc_door_height = 2.2
scene.wfc_wall_height = 2.5

# ==============================================================================
# Step 1: Blueprint -- ceiling OFF first, to get a baseline poly count
# ==============================================================================
result = bpy.ops.object.generate_game_blueprint()
check("Blueprint: operator FINISHED", result == {'FINISHED'}, str(result))

blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)
check("Blueprint: object exists", blueprint_obj is not None)
check("Blueprint: has a Nodes modifier", any(m.type == 'NODES' for m in blueprint_obj.modifiers))

verts_no_ceiling, faces_no_ceiling = evaluated_counts(blueprint_obj)
check(
    "Blueprint: GN graph evaluates to non-empty geometry (ceiling off)",
    verts_no_ceiling > 0 and faces_no_ceiling > 0,
    f"verts={verts_no_ceiling} faces={faces_no_ceiling}",
)

# Regression check for a real bug: create_geometry_nodes_modifier() used to
# assign `mod.node_group = node_group` BEFORE any Bool/Float interface
# socket (and its intended default) existed, which silently locked that
# modifier's own per-input override to the socket type's built-in zero
# value (False/0.0) forever after -- a LATER `.default_value` write on the
# interface only affects a future/different modifier instance. Concretely:
# Color Rooms/Corridors defaults to True in the addon UI, but every
# freshly-generated level rendered with it OFF regardless, invisibly,
# because the checkbox never actually reached the modifier. floor_level_count
# in this scenario is small enough that room-slot indices start right after
# it, so if Color Rooms genuinely took effect, at least one face's
# material_index must land at or above that boundary.
gn_mod_for_materials = next(m for m in blueprint_obj.modifiers if m.type == 'NODES')
color_rooms_modifier_value = None
for item in gn_mod_for_materials.node_group.interface.items_tree:
    if getattr(item, "in_out", None) == 'INPUT' and item.name == "Color Rooms/Corridors":
        # See set_input()/find_input_socket_name() further down for why this
        # branches on Blender version -- .properties.inputs is 5.2+ only.
        if hasattr(gn_mod_for_materials, "properties"):
            color_rooms_modifier_value = getattr(gn_mod_for_materials.properties.inputs, item.identifier).value
        else:
            color_rooms_modifier_value = gn_mod_for_materials[item.identifier]
        break
check(
    "Blueprint: Color Rooms/Corridors modifier input matches its intended default",
    color_rooms_modifier_value is True,
    f"modifier-level value={color_rooms_modifier_value} (expected True, matching wfc_color_rooms default)",
)
room_material_indices = {
    p.material_index for p in blueprint_obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh().polygons
}
check(
    "Blueprint: at least one face actually got a room-pool material index (not just floor-level slots)",
    any(idx >= 8 for idx in room_material_indices),
    f"material indices present: {sorted(room_material_indices)}",
)

# Regression check: Solid Shading's "Texture" color mode -- a separate,
# simpler display path from "Material" that needs a real UV map, unlike
# EEVEE's node-tree evaluation which falls back to Generated coordinates
# without one -- had nothing to sample from, since the addon never
# generated a UV map at all. Every Simple Viewport Colors swatch is a
# flat single color, so a constant UV everywhere is sufficient; this only
# checks presence/coverage, not any particular value.
uv_check_mesh = blueprint_obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
check(
    "Blueprint: has a UV map, and every loop is covered",
    len(uv_check_mesh.uv_layers) > 0 and len(uv_check_mesh.uv_layers[0].data) == len(uv_check_mesh.loops),
    f"uv_layers={list(uv_check_mesh.uv_layers.keys())}",
)

# ==============================================================================
# Regression check for a real bug found from user feedback (backface
# culling on, floors read as fully transparent from a top-down view): at
# Floor Thickness 0.0, the floor cube's top and bottom faces become fully
# coincident, Merge By Distance welds them into one, and Blender's own
# duplicate-face cleanup kept only the DOWNWARD-facing one -- every single
# floor face pointed -Z, none pointed +Z. Fixed by clamping the floor (and
# ceiling) cube's actual thickness to stay comfortably above Merge
# Distance's own welding tolerance, so top/bottom can never truly coincide.
# Confirmed the fix with exactly the reported scenario (RECT rooms, 0.0
# Floor Thickness, sub-levels, RAMP stairs) before writing this permanent
# check with a smaller scenario for speed.
scene.wfc_floor_thickness = 0.0
result = bpy.ops.object.generate_game_blueprint()
check("Zero-thickness floor: Blueprint regenerate FINISHED", result == {'FINISHED'}, str(result))
blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)
zt_mesh = blueprint_obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
up_count = 0
down_count = 0
for poly in zt_mesh.polygons:
    verts = [zt_mesh.vertices[vi].co for vi in poly.vertices]
    if max(v.z for v in verts) - min(v.z for v in verts) > 0.01:
        continue  # a side face, not a top/bottom cap -- skip
    normal = (verts[1] - verts[0]).cross(verts[2] - verts[0]).normalized()
    if normal.z > 0.5:
        up_count += 1
    elif normal.z < -0.5:
        down_count += 1
check(
    "Zero-thickness floor: both top (+Z) and bottom (-Z) faces survive per tile, not just one",
    up_count > 0 and up_count == down_count,
    f"up={up_count} down={down_count}",
)
scene.wfc_floor_thickness = 0.1
result = bpy.ops.object.generate_game_blueprint()
check("Zero-thickness floor: scenario Blueprint restored FINISHED", result == {'FINISHED'}, str(result))
blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)

# ==============================================================================
# Style mode (Simple Viewport Colors off) never had any coverage in this
# suite before -- it used to be a flat 2-slot system (one corridor look,
# one room look, uniform across the whole level) until per-room/per-floor
# coloring was added to match Simple mode. Confirms real per-room and
# per-floor-level material variety, not everything clamped to one shared
# slot the way the old 2-slot system was.
# ==============================================================================
scene.wfc_simple_materials = False
result = bpy.ops.object.generate_game_blueprint()
check("Style mode: Blueprint regenerate FINISHED", result == {'FINISHED'}, str(result))
blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)
style_mesh = blueprint_obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
style_material_indices = {p.material_index for p in style_mesh.polygons}
style_floor_level_count = len(addon.FLOOR_RAMP_HEX)
check(
    "Style mode: more than one floor-level material index is actually used",
    len({idx for idx in style_material_indices if idx < style_floor_level_count}) > 1,
    f"indices used: {sorted(style_material_indices)}",
)
check(
    "Style mode: multiple distinct room-pool material indices are actually used",
    len({idx for idx in style_material_indices if idx >= style_floor_level_count}) > 1,
    f"indices used: {sorted(style_material_indices)}",
)
sample_style_mat = blueprint_obj.data.materials[next(iter(
    idx for idx in style_material_indices if idx >= style_floor_level_count
))]
check(
    "Style mode: a room face resolves to a real per-room style material, not a shared default",
    sample_style_mat.name.startswith(f"{addon.STYLE_MATERIAL_NAME['0']}_Room_")
    or sample_style_mat.name.endswith("_Entrance") or sample_style_mat.name.endswith("_Exit"),
    f"resolved to {sample_style_mat.name}",
)

# Regression check for the "viewport_color" Color Attribute feature: style
# materials never set diffuse_color at all before (their look came purely
# from the node tree), which left them invisible to Solid Shading's
# "Material" color mode AND to a diffuse_color-driven Color Attribute
# palette. _finish_material now also sets mat.diffuse_color = tint whenever
# a tint is given.
room_pool_indices = sorted(idx for idx in style_material_indices if idx >= style_floor_level_count)[:2]
if len(room_pool_indices) >= 2:
    style_room_colors = {
        idx: tuple(blueprint_obj.data.materials[idx].diffuse_color) for idx in room_pool_indices
    }
    check(
        "Style mode: room-pool materials have a real, distinct diffuse_color (not left at the default)",
        len(set(style_room_colors.values())) > 1,
        f"diffuse_color per material index: {style_room_colors}",
    )

scene.wfc_simple_materials = True
result = bpy.ops.object.generate_game_blueprint()
check("Style mode: scenario Blueprint restored to Simple materials FINISHED", result == {'FINISHED'}, str(result))
blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)

# ==============================================================================
# Per-Floor Overrides (WFC_FloorProfile) -- new feature, no coverage before
# this. Two layers: direct solver-level checks of the resolver math itself
# (fast, precise, no full generation needed), then a real end-to-end
# generation exercising the Add operator + CollectionProperty + material
# building together.
# ==============================================================================
profile_solver = addon.WFC_Level_Solver(
    width=10, length=10, height=5, room_count=5,
    floor_profiles=[
        {'floor_index': 0, 'room_size_min': 2, 'room_size_max': 3, 'room_shape': 'RECT', 'style': '0'},
        {'floor_index': 4, 'room_size_min': 8, 'room_size_max': 10, 'room_shape': 'ROUND', 'style': '1'},
    ],
)
check(
    "Per-Floor Overrides: floor at/before the first breakpoint resolves to it exactly",
    profile_solver._room_size_for_floor(0) == (2, 3) and profile_solver._room_shape_for_floor(0) == 'RECT',
    f"size={profile_solver._room_size_for_floor(0)} shape={profile_solver._room_shape_for_floor(0)}",
)
check(
    "Per-Floor Overrides: floor at/after the last breakpoint resolves to it exactly",
    profile_solver._room_size_for_floor(4) == (8, 10) and profile_solver._room_shape_for_floor(4) == 'ROUND',
    f"size={profile_solver._room_size_for_floor(4)} shape={profile_solver._room_shape_for_floor(4)}",
)
mid_size = profile_solver._room_size_for_floor(2)
check(
    "Per-Floor Overrides: a floor between two breakpoints interpolates room size, "
    "strictly between the two breakpoints' own values",
    2 < mid_size[0] < 8 and 3 < mid_size[1] < 10,
    f"floor 2 (halfway between floor 0 and floor 4) resolved to {mid_size}",
)
check(
    "Per-Floor Overrides: room_shape is a step function, not interpolated -- a floor between "
    "breakpoints keeps the LAST one at or before it, not some blend",
    profile_solver._room_shape_for_floor(2) == 'RECT',
    f"floor 2 shape={profile_solver._room_shape_for_floor(2)}",
)
empty_solver = addon.WFC_Level_Solver(
    width=10, length=10, height=3, room_count=5,
    room_size_min=2, room_size_max=4, room_shape='MIXED',
)
check(
    "Per-Floor Overrides: an empty floor_profiles list falls back to the flat scene values "
    "everywhere (backward compatible with every generation before this feature existed)",
    empty_solver._room_size_for_floor(1) == (2, 4) and empty_solver._room_shape_for_floor(1) == 'MIXED',
)

# End-to-end: two breakpoints far apart in both room size and style, real
# generation through the actual operators (Add Floor Override + Generate
# Blueprint), Style mode on so the material-style side gets exercised too.
scene.wfc_floor_profiles.clear()
bpy.ops.object.wfc_floor_profile_add()
fp0 = scene.wfc_floor_profiles[-1]
fp0.floor_index, fp0.room_size_min, fp0.room_size_max, fp0.room_shape, fp0.style = 0, 2, 2, 'RECT', '0'
bpy.ops.object.wfc_floor_profile_add()
fp1 = scene.wfc_floor_profiles[-1]
fp1.floor_index, fp1.room_size_min, fp1.room_size_max, fp1.room_shape, fp1.style = 3, 7, 7, 'RECT', '1'
check(
    "Per-Floor Overrides: Add operator populated the CollectionProperty as expected",
    len(scene.wfc_floor_profiles) == 2,
    f"count={len(scene.wfc_floor_profiles)}",
)

prev_width, prev_length, prev_height = scene.wfc_width, scene.wfc_length, scene.wfc_height
prev_style, prev_simple = scene.wfc_style, scene.wfc_simple_materials
scene.wfc_width = 26
scene.wfc_length = 26
scene.wfc_height = 4
scene.wfc_simple_materials = False
scene.wfc_style = '0'
result = bpy.ops.object.generate_game_blueprint()
check("Per-Floor Overrides: end-to-end Blueprint regenerate FINISHED", result == {'FINISHED'}, str(result))
blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)

pf_mesh = blueprint_obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh()
pf_room_ids = addon._read_polygon_values(pf_mesh, "room_id")
pf_logical_floors = addon._read_polygon_values(pf_mesh, "logical_floor")
rooms_by_floor = {}
for room_id, floor in zip(pf_room_ids, pf_logical_floors):
    if room_id >= 0:
        rooms_by_floor.setdefault(floor, set()).add(room_id)
floor0_tiles = sum(1 for rid, fl in zip(pf_room_ids, pf_logical_floors) if fl == 0 and rid >= 0)
floor3_tiles = sum(1 for rid, fl in zip(pf_room_ids, pf_logical_floors) if fl == 3 and rid >= 0)
floor0_rooms = len(rooms_by_floor.get(0, ()))
floor3_rooms = len(rooms_by_floor.get(3, ()))
check(
    "Per-Floor Overrides: floor 3 (7x7 rooms) actually carved more floor tiles per room than "
    "floor 0 (2x2 rooms), confirming the size breakpoints reached real carving, not just the "
    "solver's own room list",
    floor0_rooms > 0 and floor3_rooms > 0 and (floor3_tiles / floor3_rooms) > (floor0_tiles / floor0_rooms) * 2,
    f"floor0: {floor0_tiles} tiles / {floor0_rooms} rooms, floor3: {floor3_tiles} tiles / {floor3_rooms} rooms",
)

floor0_slot_mat = blueprint_obj.data.materials[0]
floor3_slot_mat = blueprint_obj.data.materials[3]
check(
    "Per-Floor Overrides: floor-level material slots 0 and 3 resolved to DIFFERENT styles "
    "(Dungeon vs Cave Rock), matching the two breakpoints",
    floor0_slot_mat.name.startswith(addon.STYLE_MATERIAL_NAME['0'])
    and floor3_slot_mat.name.startswith(addon.STYLE_MATERIAL_NAME['1']),
    f"slot 0={floor0_slot_mat.name} slot 3={floor3_slot_mat.name}",
)

room_style_names = set()
for room_id in rooms_by_floor.get(3, ()):
    mat = blueprint_obj.data.materials[room_id + 8]  # floor_level_count is always 8 (len(FLOOR_RAMP_HEX))
    room_style_names.add(mat.name)
check(
    "Per-Floor Overrides: rooms on floor 3 resolved to Cave Rock room materials specifically",
    len(room_style_names) > 0 and all(n.startswith(addon.STYLE_MATERIAL_NAME['1']) for n in room_style_names),
    f"floor 3 room material names: {room_style_names}",
)

scene.wfc_floor_profiles.clear()
scene.wfc_width, scene.wfc_length, scene.wfc_height = prev_width, prev_length, prev_height
scene.wfc_style, scene.wfc_simple_materials = prev_style, prev_simple
result = bpy.ops.object.generate_game_blueprint()
check("Per-Floor Overrides: scenario Blueprint restored FINISHED", result == {'FINISHED'}, str(result))
blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)
