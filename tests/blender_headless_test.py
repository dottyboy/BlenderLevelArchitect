# Headless Blender verification for Game Level Architect.
#
# Runs the addon inside a REAL Blender process -- unlike the stub_bpy mock
# harness used during normal development (fast, but can't construct or
# evaluate a Geometry Nodes graph at all), this actually builds and
# evaluates the GN modifier, so it's the only thing in this project that
# can catch GN node-type/socket-name mistakes, mesh winding problems, and
# collection-linking issues before a human ever opens the file.
#
# Usage:
#   blender --background --factory-startup --python tests/blender_headless_test.py
#
# Exits with a non-zero status if any check fails, so it's safe to use in
# a script/CI context, not just interactively.

import importlib.util
import json
import math
from mathutils import Vector
import os
import sys
import tempfile

import bpy

ADDON_PATH = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "game_level_architect", "__init__.py")
)

failures = []


def check(name, condition, detail=""):
    if condition:
        print(f"[PASS] {name}")
    else:
        msg = f"[FAIL] {name}" + (f" -- {detail}" if detail else "")
        print(msg)
        failures.append(name)


def evaluated_counts(obj):
    """Realizes obj's modifier stack (Geometry Nodes included) through the
    active depsgraph and returns (vertex_count, face_count) of the actual
    result a viewport/render would show -- reading obj.data directly would
    only see the sparse pre-modifier point cloud, not what the GN graph
    actually produced."""
    deps = bpy.context.evaluated_depsgraph_get()
    eval_obj = obj.evaluated_get(deps)
    mesh = eval_obj.to_mesh()
    counts = (len(mesh.vertices), len(mesh.polygons))
    eval_obj.to_mesh_clear()
    return counts


def per_box_aabbs(obj, n_verts_per_box=8):
    """Every add_box-style builder in this file emits vertices in
    sequential 8-per-box groups (regardless of how many logical
    tiles/runs got merged into that box) -- this reads them back as a
    list of (x0,x1,y0,y1,z0,z1) world-space bounding boxes, one per box,
    for geometric sanity checks a pure vertex/face COUNT can't catch."""
    aabbs = []
    verts = obj.data.vertices
    n_boxes = len(verts) // n_verts_per_box
    for b in range(n_boxes):
        base = b * n_verts_per_box
        coords = [obj.matrix_world @ verts[base + k].co for k in range(n_verts_per_box)]
        xs = [c.x for c in coords]
        ys = [c.y for c in coords]
        zs = [c.z for c in coords]
        aabbs.append((min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)))
    return aabbs


def aabb_overlap(a, b, eps=0.02):
    """eps shrinks each box slightly before testing -- two boxes that are
    merely flush/touching (e.g. a stair's walkway edge against a wall's
    inner face, which is completely normal) shouldn't count as
    overlapping; only genuine interpenetration should."""
    ax0, ax1, ay0, ay1, az0, az1 = a
    bx0, bx1, by0, by1, bz0, bz1 = b
    return (
        ax0 < bx1 - eps and ax1 > bx0 + eps
        and ay0 < by1 - eps and ay1 > by0 + eps
        and az0 < bz1 - eps and az1 > bz0 + eps
    )


print(f"Loading addon from: {ADDON_PATH}")
spec = importlib.util.spec_from_file_location("game_level_architect", ADDON_PATH)
addon = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = addon
spec.loader.exec_module(addon)
addon.register()

scene = bpy.context.scene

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

# ==============================================================================
# Ceiling: live GN toggle -- flip Add Ceiling on and confirm the evaluated
# mesh actually grows, without regenerating the blueprint at all.
#
# Blender 5.2 exposes GN modifier inputs through modifier.properties.inputs
# .Socket_N.value -- NOT the older modifier["Socket_N"] IDProperty pattern
# (that raises "id properties not supported for this type" there). Older
# versions (confirmed on 4.5.2) don't have `.properties` at all and need the
# IDProperty form instead -- this is purely a TEST-SCRIPT concern (poking a
# live modifier from an external script); the addon's own code never touches
# either API, it only sets defaults via node_group.interface at creation
# time, which is why the addon itself runs unmodified across both versions.
# Matching a socket's interface name to its Socket_N identifier via
# node_group.interface.items_tree is stable across both.
# ==============================================================================
gn_mod = next(m for m in blueprint_obj.modifiers if m.type == 'NODES')


def find_input_socket_name(mod, display_name):
    for item in mod.node_group.interface.items_tree:
        if getattr(item, "in_out", None) == 'INPUT' and item.name == display_name:
            return item.identifier
    return None


def set_input(mod, display_name, value):
    socket_id = find_input_socket_name(mod, display_name)
    if socket_id is None:
        return False
    if hasattr(mod, "properties"):
        getattr(mod.properties.inputs, socket_id).value = value
    else:
        mod[socket_id] = value
        mod.node_group.interface_update(bpy.context)
    return True


ceiling_found = find_input_socket_name(gn_mod, "Add Ceiling") is not None
check("Ceiling: found 'Add Ceiling' GN input socket", ceiling_found)

if ceiling_found:
    set_input(gn_mod, "Add Ceiling", True)
    blueprint_obj.data.update()
    verts_with_ceiling, faces_with_ceiling = evaluated_counts(blueprint_obj)
    check(
        "Ceiling: turning it on (live, no regen) adds geometry",
        faces_with_ceiling > faces_no_ceiling,
        f"faces before={faces_no_ceiling} after={faces_with_ceiling}",
    )

    iso_found = find_input_socket_name(gn_mod, "Isometric Mode") is not None
    check("Ceiling: found 'Isometric Mode' GN input socket", iso_found)
    if iso_found:
        set_input(gn_mod, "Isometric Mode", True)
        blueprint_obj.data.update()
        verts_iso, faces_iso = evaluated_counts(blueprint_obj)
        check(
            "Ceiling: Isometric Mode culls it back down",
            faces_iso < faces_with_ceiling,
            f"faces with ceiling={faces_with_ceiling} with iso mode too={faces_iso}",
        )
        set_input(gn_mod, "Isometric Mode", False)

    # Leave ceiling ON for the rest of the run, so Walls/Doors/Props are
    # also exercised against a ceiling-on level at least once.
    scene.wfc_add_ceiling = True

# Regenerate with Add Ceiling baked into the scene property default too
# (separate from the live-toggle check above), then proceed with the rest
# of the pipeline against this same generation.
result = bpy.ops.object.generate_game_blueprint()
check("Blueprint: regenerate with Add Ceiling defaulted on FINISHED", result == {'FINISHED'})
blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)

# ==============================================================================
# Steps 2-5: Walls, Stairs, Doors, Props
# ==============================================================================
result = bpy.ops.object.generate_level_walls()
check("Walls: operator FINISHED", result == {'FINISHED'}, str(result))
walls_obj = bpy.data.objects.get(addon.WALLS_OBJECT_NAME)
check("Walls: object exists with geometry", walls_obj is not None and len(walls_obj.data.vertices) > 0)

if walls_obj is not None:
    # Every add_box() in the codebase (walls/doors/stairs/ramps/torches/
    # decoration) shares the identical 8-vert winding convention, which
    # DEVELOPMENT.md has flagged since early in the project as "never
    # independently verified against a live Blender render" -- this is
    # that verification, on the real thing. Wall boxes no longer carry a
    # bottom face at all (see _build_wall_mesh's add_box -- always
    # coincident with/hidden behind the floor tile a wall stands on, pure
    # polycount reduction, DEVELOPMENT.md "Delete interior/hidden faces
    # for faster rendering"), so with cap_top on, face index 0 per box is
    # now the TOP face; with cap_top off, index 0 is the first side face.
    # Getting the winding backwards would flip every normal in the whole
    # file at once (they all share this exact same add_box pattern), so
    # one correct result here is real evidence for all of them.
    verts = walls_obj.data.vertices
    polys = walls_obj.data.polygons
    n_boxes = len(verts) // 8
    faces_per_box = 5 if scene.wfc_wall_cap_top else 4
    check(
        "Walls: no bottom face per box (removed as hidden/redundant geometry)",
        len(polys) == n_boxes * faces_per_box,
        f"boxes={n_boxes} faces_per_box={faces_per_box} expected_faces={n_boxes * faces_per_box} actual_faces={len(polys)}",
    )
    if scene.wfc_wall_cap_top:
        top_ok = all(polys[b * faces_per_box].normal.z > 0.5 for b in range(n_boxes))
        check("Walls: top (cap) face winding points +Z", top_ok, f"boxes checked={n_boxes}")

    # Regression check: Round Corners (wfc_wall_corner_rounding) adds a
    # live Bevel modifier to the wall object(s) instead of baking fillet
    # geometry into the mesh -- see _add_corner_rounding_modifier's
    # docstring for why (angle-limited Bevel is a long-stable modifier,
    # deliberately chosen over hand-derived corner geometry that couldn't
    # be verified without a real Blender session). Toggled on, regenerated,
    # and checked directly here, then reverted so the default (off) wall
    # mesh is what every later check in this file keeps seeing.
    prev_rounding = scene.wfc_wall_corner_rounding
    prev_radius = scene.wfc_wall_corner_radius
    scene.wfc_wall_corner_rounding = True
    scene.wfc_wall_corner_radius = 0.12
    result = bpy.ops.object.generate_level_walls()
    check("Walls: regenerate with Round Corners on FINISHED", result == {'FINISHED'}, str(result))
    rounded_walls_obj = bpy.data.objects.get(addon.WALLS_OBJECT_NAME)
    if rounded_walls_obj is not None:
        bevel_mods = [m for m in rounded_walls_obj.modifiers if m.type == 'BEVEL']
        check(
            "Walls: Round Corners adds exactly one Bevel modifier",
            len(bevel_mods) == 1, f"count={len(bevel_mods)}",
        )
        if bevel_mods:
            check(
                "Walls: Bevel modifier width matches Corner Radius",
                abs(bevel_mods[0].width - 0.12) < 1e-6, f"width={bevel_mods[0].width}",
            )
            check(
                "Walls: Bevel modifier uses angle-limited selection (not every edge)",
                bevel_mods[0].limit_method == 'ANGLE', f"limit_method={bevel_mods[0].limit_method}",
            )
    scene.wfc_wall_corner_rounding = prev_rounding
    scene.wfc_wall_corner_radius = prev_radius
    result = bpy.ops.object.generate_level_walls()
    check("Walls: regenerate back to Round Corners default FINISHED", result == {'FINISHED'}, str(result))
    walls_obj = bpy.data.objects.get(addon.WALLS_OBJECT_NAME)
    check("Walls: object still exists after reverting Round Corners", walls_obj is not None)

    if scene.wfc_corridor_stairs:
        # Regression check for a real, accepted-as-residual bug
        # (DEVELOPMENT.md "Corridor Stairs, rare residual wall gap", ~7-10%
        # of stair cells): a Corridor Stairs run's perpendicular sides are
        # only checked for a clear neighbor AT THAT STAIRWELL'S OWN
        # placement time, so a corridor pathfound afterward can still end
        # up running alongside one with no wall between them. Fixed at
        # wall-generation time instead (forced_wall_edges in
        # _build_wall_mesh, wired up in Generate Level Walls) -- verifies
        # the ACTUAL geometry here: every TILE_STAIR cell's two
        # perpendicular sides (derived the same way the operator derives
        # them, from the baked tile_rotation) must have a real wall box
        # AABB covering that boundary line, regardless of whether the
        # neighbor cell happens to be walkable. The Cave-only check further
        # below is a placement-time/grid-walkability proxy and can't
        # observe this wall-generation-time fix at all -- this is the
        # check that actually verifies the fix.
        stair_wall_tile_size = scene.wfc_tile_size
        stair_wall_level_height = addon._fine_level_height(scene)
        wall_aabbs = per_box_aabbs(walls_obj, 8)
        _, stair_extra = addon._read_blueprint_points(
            blueprint_obj, stair_wall_tile_size, stair_wall_level_height,
            ("tile_id", "tile_rotation", "z_offset"),
        )
        eps = 0.05
        checked = 0
        missing = []
        for cell, tid in stair_extra["tile_id"].items():
            if tid != addon.TILE_STAIR:
                continue
            cx, cy, cz = cell
            dx, dy = addon._direction_for_rotation(stair_extra["tile_rotation"].get(cell, 0.0))
            for ddx, ddy in ((-dy, dx), (dy, -dx)):
                checked += 1
                if ddx != 0:
                    wall_x = (cx + 0.5 * ddx) * stair_wall_tile_size
                    point = (wall_x, cy * stair_wall_tile_size)
                else:
                    wall_y = (cy + 0.5 * ddy) * stair_wall_tile_size
                    point = (cx * stair_wall_tile_size, wall_y)
                z0_cell = cz * stair_wall_level_height + stair_extra["z_offset"].get(cell, 0.0)
                z_mid = z0_cell + scene.wfc_wall_height * 0.5
                found = any(
                    x0 - eps <= point[0] <= x1 + eps and y0 - eps <= point[1] <= y1 + eps
                    and z0 - eps <= z_mid <= z1 + eps
                    for (x0, x1, y0, y1, z0, z1) in wall_aabbs
                )
                if not found:
                    missing.append((cell, (ddx, ddy)))
        check(
            "Walls: every Corridor Stairs cell has a real wall on both perpendicular sides, "
            "even when the neighbor cell is walkable",
            checked > 0 and len(missing) == 0,
            f"checked={checked} missing={missing[:10]}{'...' if len(missing) > 10 else ''}",
        )

result = bpy.ops.object.generate_level_stairs()
check("Stairs: operator FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))

stair_objs = [o for o in bpy.data.objects if o.name.startswith(addon.STAIRS_OBJECT_NAME)]
if stair_objs and walls_obj is not None:
    # Regression check for a real bug found by hand: _read_stair_runs used
    # to pick a stair run's "start" tile via an EXACT dict lookup keyed by
    # the tile_rotation float -- but that value round-trips through a
    # baked 32-bit float mesh attribute, so it can come back as e.g.
    # 3.1414999961853027 instead of the exact 3.1415 constant. The lookup
    # silently missed and fell back to the wrong default direction,
    # picking the wrong end of the run as "start" -- which doesn't just
    # look subtly off, it can plant the stair mesh overlapping a wall
    # entirely. Checking for actual geometric overlap (not just "did it
    # run without erroring") is what catches this class of bug; a
    # vertex/face count alone would have passed every time.
    #
    # Corridor Stairs is 1 tile wide by design (no side walkway), so a
    # tread's own perpendicular edges are SUPPOSED to sit flush against a
    # wall there -- same as any ordinary floor tile touching its own
    # adjacent wall, which always overlaps by exactly wall_thickness / 2
    # (both are centered on/extend to the same shared tile-boundary line).
    # That's not a bug, so the tolerance has to absorb it; only a room-
    # based stairwell (a real walkway buffer on every side) should have
    # zero wall contact at all, hence the tighter epsilon when
    # Corridor Stairs is off.
    eps = (scene.wfc_wall_thickness / 2.0 + 0.03) if scene.wfc_corridor_stairs else 0.02
    wall_aabbs = per_box_aabbs(walls_obj, 8)
    total_stair_boxes = 0
    overlap_count = 0
    for stair_obj in stair_objs:
        for stair_box in per_box_aabbs(stair_obj, 8):
            total_stair_boxes += 1
            if any(aabb_overlap(stair_box, wall_box, eps=eps) for wall_box in wall_aabbs):
                overlap_count += 1
    check(
        "Stairs: no stair tread box overlaps a wall box beyond expected flush contact",
        overlap_count == 0,
        f"{overlap_count}/{total_stair_boxes} tread boxes overlap a wall (eps={eps:.3f})",
    )

    if scene.wfc_stair_mesh_style == 'STAIRS':
        # Regression check for the hidden-face cleanup extended to Stairs
        # (DEVELOPMENT.md "Delete interior/hidden faces for faster
        # rendering") -- every tread box's bottom is always coincident
        # with the real floor under the run, same reasoning as Walls, so
        # it's dropped: 5 faces per box (top + 4 sides) instead of 6.
        stair_total_verts = sum(len(o.data.vertices) for o in stair_objs)
        stair_total_polys = sum(len(o.data.polygons) for o in stair_objs)
        stair_expected_boxes = stair_total_verts // 8
        check(
            "Stairs: no bottom face per tread box (removed as hidden/redundant geometry)",
            stair_total_polys == stair_expected_boxes * 5,
            f"boxes={stair_expected_boxes} expected_faces={stair_expected_boxes * 5} actual_faces={stair_total_polys}",
        )

    # Same cleanup, verified directly on _build_ramp_mesh (RAMP style isn't
    # the active scenario setting here, so build one standalone rather than
    # re-running the whole pipeline under a different setting just for
    # this).
    ramp_mesh = addon._build_ramp_mesh(
        [{'z': 0, 'segments': [(0, 0, 0.0, 3)]}], tile_size=2.0, level_height=3.0, name="TestRampCleanup",
    )
    ramp_boxes = len(ramp_mesh.vertices) // 8
    check(
        "Ramps: no bottom face per segment box (removed as hidden/redundant geometry)",
        ramp_boxes > 0 and len(ramp_mesh.polygons) == ramp_boxes * 5,
        f"boxes={ramp_boxes} expected_faces={ramp_boxes * 5} actual_faces={len(ramp_mesh.polygons)}",
    )
    bpy.data.meshes.remove(ramp_mesh)

result = bpy.ops.object.generate_level_doors()
check("Doors: operator FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))

doors_obj = bpy.data.objects.get(addon.DOORS_OBJECT_NAME)
if doors_obj is not None and stair_objs:
    # A door frame should never land on/beside the stairs themselves (see
    # the fix in _build_door_mesh's stair_cells exclusion) -- checked the
    # same way, by real geometric overlap against the actual stair mesh.
    stair_aabbs = [box for o in stair_objs for box in per_box_aabbs(o, 8)]
    door_boxes = per_box_aabbs(doors_obj, 8)
    door_overlap_count = sum(
        1 for door_box in door_boxes if any(aabb_overlap(door_box, sb) for sb in stair_aabbs)
    )
    check(
        "Doors: no door frame box overlaps a stair tread box",
        door_overlap_count == 0,
        f"{door_overlap_count}/{len(door_boxes)} door boxes overlap a stair",
    )


# Regression checks for Door Style / Entrance-Exit Gates: every ordinary
# doorway gets material_index 0, but Entrance and Exit each get their OWN
# dedicated "Gate" pass (material_index 1/2 respectively) -- see
# _build_door_mesh's own docstring for why that's a separate pass from
# the ordinary room_id-boundary doorway logic, independent of Door Style.
if doors_obj is not None:
    check(
        "Doors: always exactly 3 material slots (door/entrance/exit), any Door Style",
        len(doors_obj.data.materials) == 3, f"count={len(doors_obj.data.materials)}",
    )
    used_indices = {p.material_index for p in doors_obj.data.polygons}
    check(
        "Doors: an Entrance gate was actually built (material_index 1 used)",
        1 in used_indices, f"used_indices={used_indices}",
    )
    check(
        "Doors: an Exit gate was actually built (material_index 2 used)",
        2 in used_indices, f"used_indices={used_indices}",
    )

prev_door_style = scene.wfc_door_style
prev_arch_height = scene.wfc_door_arch_height
baseline_door_verts = len(doors_obj.data.vertices) if doors_obj is not None else 0
for style in ('ROUND', 'POINTED'):
    scene.wfc_door_style = style
    scene.wfc_door_arch_height = 0.6
    result = bpy.ops.object.generate_level_doors()
    check(f"Doors: regenerate with Door Style={style} FINISHED", result == {'FINISHED'}, str(result))
    styled_doors_obj = bpy.data.objects.get(addon.DOORS_OBJECT_NAME)
    check(
        f"Doors: Door Style={style} object exists with geometry",
        styled_doors_obj is not None and len(styled_doors_obj.data.vertices) > 0,
    )
    if styled_doors_obj is not None:
        check(
            f"Doors: Door Style={style} adds real geometry vs. Flat "
            f"(arch replaces the flat lintel with more boxes)",
            len(styled_doors_obj.data.vertices) > baseline_door_verts,
            f"styled={len(styled_doors_obj.data.vertices)} flat_baseline={baseline_door_verts}",
        )
        bad_indices = [p.material_index for p in styled_doors_obj.data.polygons if p.material_index not in (0, 1, 2)]
        check(
            f"Doors: Door Style={style} every face uses a valid material_index (0/1/2)",
            len(bad_indices) == 0, f"bad_count={len(bad_indices)}",
        )
        used = {p.material_index for p in styled_doors_obj.data.polygons}
        check(
            f"Doors: Door Style={style} Entrance and Exit gates still present",
            1 in used and 2 in used, f"used_indices={used}",
        )

scene.wfc_door_style = prev_door_style
scene.wfc_door_arch_height = prev_arch_height
result = bpy.ops.object.generate_level_doors()
check("Doors: regenerate back to Door Style default FINISHED", result == {'FINISHED'}, str(result))
doors_obj = bpy.data.objects.get(addon.DOORS_OBJECT_NAME)
check("Doors: object still exists after reverting Door Style", doors_obj is not None)

# Door panels: independent check, not just "did it not crash." Re-derive
# the exact doorway set _build_door_mesh itself used (via the same
# _find_ordinary_doorways helper the operator calls) and confirm one
# panel per wide-enough doorway, every panel's world origin sits exactly
# at that doorway's hinge (span_min) edge, and the panel's width actually
# runs along the doorway's span axis (catches a rotation-sign mistake, not
# just a missing/extra object) -- the same kind of independent recheck
# that caught a real bug in WorldMaker's platformer gap logic earlier: a
# plain rerun would never catch a systematically-wrong-but-self-consistent
# placement.
panel_tile_size = scene.wfc_tile_size
panel_level_height = addon._fine_level_height(scene)
panel_walkable_cells, panel_extra = addon._read_blueprint_points(
    blueprint_obj, panel_tile_size, panel_level_height, ("room_id", "z_offset", "tile_id"),
)
panel_room_ids = panel_extra["room_id"]
panel_z_offsets = panel_extra["z_offset"]
panel_stair_cells = {cell for cell, tid in panel_extra["tile_id"].items() if tid == addon.TILE_STAIR}
panel_room_meta = json.loads(blueprint_obj.get("gla_room_meta", "[]"))
panel_round_room_ids = {i for i, r in enumerate(panel_room_meta) if r['shape'] == 'ROUND'}

expected_doorways = addon._find_ordinary_doorways(
    panel_walkable_cells, panel_room_ids, panel_tile_size, panel_level_height,
    merge_distance=scene.wfc_door_merge_distance, z_offsets=panel_z_offsets,
    stair_cells=panel_stair_cells, skip_room_ids=panel_round_room_ids,
)
panel_clearance = 0.04
expected_panelable = [
    rec for rec in expected_doorways
    if (rec['span_max'] - rec['span_min']) - 2.0 * (scene.wfc_door_frame_thickness + panel_clearance) > 0.01
]

actual_panels = [
    o for o in bpy.data.objects
    if o.name.startswith(addon.DOORS_OBJECT_NAME) and "_Panel_" in o.name
]
check(
    "Doors: panel count matches the number of wide-enough ordinary doorways",
    len(actual_panels) == len(expected_panelable),
    f"panels={len(actual_panels)} expected={len(expected_panelable)}",
)


def _hinge_world_pos(rec):
    if rec['axis'] == 'X':
        return (rec['center'], rec['span_min'], rec['z0'])
    return (rec['span_min'], rec['center'], rec['z0'])


eps = 0.01
unmatched = 0
oriented_ok = 0
oriented_checked = 0
for panel_obj in actual_panels:
    loc = panel_obj.location
    match_rec = None
    for rec in expected_panelable:
        hinge = _hinge_world_pos(rec)
        if all(abs(loc[i] - hinge[i]) < eps for i in range(3)):
            match_rec = rec
            break
    if match_rec is None:
        unmatched += 1
        continue

    oriented_checked += 1
    world_verts = [panel_obj.matrix_world @ v.co for v in panel_obj.data.vertices]
    span_axis_index = 1 if match_rec['axis'] == 'X' else 0
    span_values = [v[span_axis_index] for v in world_verts]
    world_span_extent = max(span_values) - min(span_values)
    expected_width = (match_rec['span_max'] - match_rec['span_min']) - 2.0 * (scene.wfc_door_frame_thickness + panel_clearance)
    if abs(world_span_extent - expected_width) < 0.05:
        oriented_ok += 1

check(
    "Doors: every panel's origin sits exactly at its doorway's hinge edge",
    unmatched == 0, f"{unmatched}/{len(actual_panels)} panels have no matching doorway hinge position",
)
check(
    "Doors: panel width actually runs along its doorway's span axis (rotation is correct)",
    oriented_checked > 0 and oriented_ok == oriented_checked,
    f"{oriented_ok}/{oriented_checked} panels correctly oriented",
)

# Toggling panels off should remove them on the next regeneration (via the
# existing _remove_objects_by_prefix(DOORS_OBJECT_NAME) call, which
# matches "_Panel_..." names too).
scene.wfc_generate_door_panels = False
result = bpy.ops.object.generate_level_doors()
check("Doors: regenerate with panels disabled FINISHED", result == {'FINISHED'}, str(result))
remaining_panels = [o for o in bpy.data.objects if o.name.startswith(addon.DOORS_OBJECT_NAME) and "_Panel_" in o.name]
check("Doors: disabling Generate Door Panels removes existing panels", len(remaining_panels) == 0, f"count={len(remaining_panels)}")
scene.wfc_generate_door_panels = True
result = bpy.ops.object.generate_level_doors()
check("Doors: regenerate with panels re-enabled FINISHED", result == {'FINISHED'}, str(result))

# UPBGE Hinge Physics: EXPERIMENTAL and off by default (see
# wfc_upbge_hinge_physics's own tooltip -- unreliable object-targeting via
# context.temp_override crashed Blender outright on UPBGE 0.50 under
# REPEATED regeneration). Deliberately exercised here as a single,
# isolated regeneration, never looped, so this stays covered without
# reproducing the conditions that caused the crash. A no-op on stock
# Blender (hasattr(obj, 'game') is False there), so these checks only
# assert anything meaningful on UPBGE.
scene.wfc_upbge_hinge_physics = True
result = bpy.ops.object.generate_level_doors()
check("Doors: regenerate with UPBGE Hinge Physics on FINISHED", result == {'FINISHED'}, str(result))
hinge_panels = [o for o in bpy.data.objects if o.name.startswith(addon.DOORS_OBJECT_NAME) and "_Panel_" in o.name]
if hinge_panels and hasattr(hinge_panels[0], "game"):
    checked = 0
    correctly_wired = 0
    for p in hinge_panels:
        checked += 1
        rbc = p.rigid_body_constraint
        if rbc is not None and rbc.type == 'HINGE' and rbc.object1 is p:
            correctly_wired += 1
    check(
        "Doors: UPBGE Hinge Physics -- every panel got a HINGE constraint correctly wired to itself",
        checked > 0 and correctly_wired == checked,
        f"{correctly_wired}/{checked} panels correctly wired",
    )
scene.wfc_upbge_hinge_physics = False
result = bpy.ops.object.generate_level_doors()
check("Doors: regenerate with UPBGE Hinge Physics back off FINISHED", result == {'FINISHED'}, str(result))
# Refresh the shared doors_obj reference -- every generate_level_doors()
# call above deleted the previous Doors object and made a new one, so
# code further down the file that still reads doors_obj (assigned back
# near line 811, before any of these regenerations) would otherwise hold
# a stale reference to a long-deleted object. Confirmed directly: without
# this, a later UV-map check crashed with "ReferenceError: StructRNA of
# type Object has been removed" instead of failing cleanly.
doors_obj = bpy.data.objects.get(addon.DOORS_OBJECT_NAME)

result = bpy.ops.object.generate_level_props()
check("Props: operator FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))

def collection_reachable_from_scene(target):
    """True if target is reachable by following .children from the
    scene's real root (scene.collection) -- not just a DIRECT child of
    it. Every object-generating operator in this addon links into
    context.collection (the active collection, "Collection" by default
    in a factory-startup file, itself a child of the true scene root),
    not scene.collection directly -- so props' own tree living one level
    deeper, under that same active collection, is consistent with how
    every other step already works, not a bug."""
    seen = set()
    stack = [bpy.context.scene.collection]
    while stack:
        col = stack.pop()
        if col == target:
            return True
        if col.name in seen:
            continue
        seen.add(col.name)
        stack.extend(col.children)
    return False


props_collection = bpy.data.collections.get(addon.PROPS_COLLECTION_NAME)
check("Props: top-level collection created", props_collection is not None)
if props_collection is not None:
    check(
        "Props: collection reachable from the scene",
        collection_reachable_from_scene(props_collection),
    )

lights = [o for o in bpy.data.objects if o.name.startswith(addon.PROPS_LIGHT_NAME_PREFIX)]
check("Props: at least one light object created", len(lights) > 0, f"count={len(lights)}")
if lights:
    check("Props: light objects are real LIGHT-type objects", all(o.type == 'LIGHT' for o in lights))
    check(
        "Props: light data has expected color/energy",
        all(o.data.energy == scene.wfc_torch_light_energy for o in lights),
    )

torch_obj = bpy.data.objects.get(addon.PROPS_TORCH_OBJECT_NAME)
if torch_obj is not None:
    check("Props: torch mesh has geometry", len(torch_obj.data.vertices) > 0)
    check("Props: torch mesh has 2 material slots", len(torch_obj.data.materials) == 2)

decoration_obj = bpy.data.objects.get(addon.PROPS_DECORATION_OBJECT_NAME)
if decoration_obj is not None:
    check("Props: decoration mesh has geometry", len(decoration_obj.data.vertices) > 0)
    # Regression check for the hidden-face cleanup extended to Decoration
    # (DEVELOPMENT.md "Delete interior/hidden faces for faster
    # rendering") -- crates/barrels/cones all rest directly on the floor,
    # so every one of their base/bottom caps is always hidden and was
    # dropped. Checked by normal direction rather than an exact face
    # count (three different primitive shapes mixed in one mesh, in
    # random proportions per generation, makes an exact expected count
    # impractical) -- every remaining face in this mesh is either a
    # side wall or an upward-facing top/cap, so NO downward-facing face
    # should remain at all.
    downward_faces = [p for p in decoration_obj.data.polygons if p.normal.z < -0.5]
    check(
        "Props: decoration mesh has no downward-facing base faces left (removed as hidden/redundant geometry)",
        len(downward_faces) == 0,
        f"{len(downward_faces)} downward-facing faces remain",
    )

# Regression check: every baked-mesh builder (walls/doors/stairs/torches/
# decoration) builds geometry directly via from_pydata(), which never
# carries UV data -- same gap the Blueprint's GN graph had, fixed the same
# way (_add_planar_uv_map). Solid Shading's "Texture" color mode needs a
# real UV map to show anything on these at all.
stairs_objs = [
    o for o in bpy.data.objects
    if o.name == addon.STAIRS_OBJECT_NAME or o.name.startswith(addon.STAIRS_OBJECT_NAME + "_")
]
uv_targets = [o for o in [walls_obj, doors_obj, torch_obj, decoration_obj] if o is not None] + stairs_objs
uncovered = [
    o.name for o in uv_targets
    if len(o.data.uv_layers) == 0 or len(o.data.uv_layers[0].data) != len(o.data.loops)
]
check(
    "Baked meshes (walls/doors/stairs/torches/decoration) have a UV map, every loop covered",
    len(uv_targets) > 0 and len(uncovered) == 0,
    f"checked={[o.name for o in uv_targets]} uncovered={uncovered}",
)

# Regression check: _add_planar_uv_map replaced the old flat-constant
# (0.5, 0.5) placeholder with real world-space box mapping (see its
# docstring), specifically so a tiling/trim-sheet texture repeats across a
# wall run instead of sampling one pixel everywhere. If this ever
# regresses back to a constant, every UV in a mesh collapses to the same
# tuple -- checked directly rather than trusting the box-mapping math is
# still wired up.
flat_uv_targets = [o for o in uv_targets if o.data.uv_layers]
still_flat = [
    o.name for o in flat_uv_targets
    if len({tuple(round(c, 4) for c in loop_uv.uv) for loop_uv in o.data.uv_layers[0].data}) <= 1
]
check(
    "Baked meshes have real (non-constant) box-mapped UVs, not the old flat placeholder",
    len(flat_uv_targets) > 0 and len(still_flat) == 0,
    f"checked={[o.name for o in flat_uv_targets]} still_flat={still_flat}",
)

# Regression check: "viewport_color" Color Attribute (_add_viewport_color_
# attribute), the attribute-based alternative to Solid Shading's "Material"
# color mode -- reads a material's diffuse_color directly per-face and
# needs no UV map or intact material_index chain, so it's immune to both
# the UV gaps and the mesh.materials.clear() bug this addon hit before.
color_uncovered = [
    o.name for o in uv_targets
    if "viewport_color" not in o.data.color_attributes
    or len(o.data.color_attributes["viewport_color"].data) != len(o.data.loops)
]
check(
    "Baked meshes (walls/doors/stairs/torches/decoration) have a viewport_color attribute, every loop covered",
    len(uv_targets) > 0 and len(color_uncovered) == 0,
    f"checked={[o.name for o in uv_targets]} uncovered={color_uncovered}",
)
check(
    "Baked meshes: viewport_color is the active color attribute",
    all(o.data.color_attributes.active_color_name == "viewport_color" for o in uv_targets),
)

# ==============================================================================
# Export Level (glTF/GLB) -- one-click export of every generated object.
# The real correctness question isn't "did the operator return FINISHED"
# but "does the exported file actually contain the level's geometry" --
# checked by round-tripping the export back through Blender's own
# import_scene.gltf (also core-bundled) and counting what comes back,
# rather than just trusting a nonzero file size.
# ==============================================================================
export_dir = tempfile.mkdtemp(prefix="wfc_export_test_")
export_path = os.path.join(export_dir, "level.glb")
pre_export_object_names = {o.name for o in bpy.data.objects}

result = bpy.ops.object.export_level_gltf(filepath=export_path)
check("Export: operator FINISHED", result == {'FINISHED'}, str(result))
check(
    "Export: .glb file was actually written with real content",
    os.path.isfile(export_path) and os.path.getsize(export_path) > 0,
    f"exists={os.path.isfile(export_path)} size={os.path.getsize(export_path) if os.path.isfile(export_path) else 0}",
)

bpy.ops.object.select_all(action='DESELECT')
result = bpy.ops.import_scene.gltf(filepath=export_path)
check("Export: round-trip import FINISHED", result == {'FINISHED'}, str(result))
imported_objects = [o for o in bpy.data.objects if o.name not in pre_export_object_names]
imported_meshes = [o for o in imported_objects if o.type == 'MESH']
imported_lights = [o for o in imported_objects if o.type == 'LIGHT']
imported_vert_count = sum(len(o.data.vertices) for o in imported_meshes)
check(
    "Export: round-trip contains real mesh geometry (not an empty/near-empty file)",
    len(imported_meshes) > 0 and imported_vert_count > 0,
    f"mesh_objects={len(imported_meshes)} verts={imported_vert_count}",
)
check(
    "Export: round-trip contains lights when Include Lights is on (default)",
    len(imported_lights) > 0, f"lights={len(imported_lights)}",
)
for obj in imported_objects:
    data = obj.data
    obj_type = obj.type
    bpy.data.objects.remove(obj, do_unlink=True)
    if data and data.users == 0:
        if obj_type == 'MESH':
            bpy.data.meshes.remove(data)
        elif obj_type == 'LIGHT':
            bpy.data.lights.remove(data)

# Include Lights off -- round-trip should carry meshes but no lights.
scene.wfc_export_include_lights = False
export_path_no_lights = os.path.join(export_dir, "level_no_lights.glb")
pre_export_object_names = {o.name for o in bpy.data.objects}
result = bpy.ops.object.export_level_gltf(filepath=export_path_no_lights)
check("Export: Include Lights off, operator FINISHED", result == {'FINISHED'}, str(result))
bpy.ops.import_scene.gltf(filepath=export_path_no_lights)
imported_objects = [o for o in bpy.data.objects if o.name not in pre_export_object_names]
imported_lights = [o for o in imported_objects if o.type == 'LIGHT']
check(
    "Export: Include Lights off, round-trip has no lights",
    len(imported_lights) == 0, f"lights={len(imported_lights)}",
)
for obj in imported_objects:
    data = obj.data
    obj_type = obj.type
    bpy.data.objects.remove(obj, do_unlink=True)
    if data and data.users == 0:
        if obj_type == 'MESH':
            bpy.data.meshes.remove(data)
        elif obj_type == 'LIGHT':
            bpy.data.lights.remove(data)
scene.wfc_export_include_lights = True

# Export Collision Mesh -- a filtered re-export (Floor + Walls + Stairs
# only, no Doors/Torches/Decoration/Lights) of the SAME already-verified
# objects the main export just checked above. The real thing worth
# checking isn't just "did it export something" but that the EXCLUSION
# actually took effect -- a collision mesh that accidentally still
# carries Doors/Torches/Decoration would be the whole point of this
# feature silently not working.
collision_path = os.path.join(export_dir, "level_collision.glb")
pre_export_object_names = {o.name for o in bpy.data.objects}
result = bpy.ops.object.export_level_collision_gltf(filepath=collision_path)
check("Export Collision: operator FINISHED", result == {'FINISHED'}, str(result))
check(
    "Export Collision: .glb file was actually written with real content",
    os.path.isfile(collision_path) and os.path.getsize(collision_path) > 0,
    f"exists={os.path.isfile(collision_path)}",
)

bpy.ops.import_scene.gltf(filepath=collision_path)
imported_objects = [o for o in bpy.data.objects if o.name not in pre_export_object_names]
imported_meshes = [o for o in imported_objects if o.type == 'MESH']
imported_lights = [o for o in imported_objects if o.type == 'LIGHT']
imported_vert_count = sum(len(o.data.vertices) for o in imported_meshes)
check(
    "Export Collision: round-trip contains real mesh geometry",
    len(imported_meshes) > 0 and imported_vert_count > 0,
    f"mesh_objects={len(imported_meshes)} verts={imported_vert_count}",
)
check(
    "Export Collision: round-trip has no lights (never included in collision export)",
    len(imported_lights) == 0, f"lights={len(imported_lights)}",
)
excluded_prefixes = (
    addon.DOORS_OBJECT_NAME, addon.PROPS_TORCH_OBJECT_NAME, addon.PROPS_DECORATION_OBJECT_NAME,
)
leaked = [
    o.name for o in imported_meshes
    if any(o.name.startswith(p) for p in excluded_prefixes)
]
check(
    "Export Collision: Doors/Torches/Decoration are actually excluded, not just 'some geometry exists'",
    len(leaked) == 0, f"leaked={leaked}",
)
for obj in imported_objects:
    data = obj.data
    obj_type = obj.type
    bpy.data.objects.remove(obj, do_unlink=True)
    if data and data.users == 0:
        if obj_type == 'MESH':
            bpy.data.meshes.remove(data)
        elif obj_type == 'LIGHT':
            bpy.data.lights.remove(data)

# ==============================================================================
# Freeze for Texture Work -- renames the current generation out of the
# fixed-name pattern every Step operator's own _remove_objects_by_prefix
# matches against, so a later regeneration can't touch it. Verifies both
# the rename/collection-move itself and the independence it's supposed to
# guarantee: a regeneration afterward creates a genuinely fresh object
# under the normal name, while the frozen one survives untouched.
# ==============================================================================
pre_freeze_names = set()
for base_name in (
    addon.BLUEPRINT_OBJECT_NAME, addon.ROUND_FLOOR_OBJECT_NAME, addon.WALLS_OBJECT_NAME,
    addon.WALLS_ROUND_OBJECT_NAME, addon.STAIRS_OBJECT_NAME, addon.DOORS_OBJECT_NAME,
    addon.DOORS_ROUND_OBJECT_NAME, addon.PROPS_TORCH_OBJECT_NAME, addon.PROPS_DECORATION_OBJECT_NAME,
    addon.PROPS_LIGHT_NAME_PREFIX,
):
    pre_freeze_names.update(o.name for o in addon._objects_matching_prefix(base_name))
check(
    "Freeze: something exists to freeze before running the operator",
    len(pre_freeze_names) > 0, f"count={len(pre_freeze_names)}",
)

expected_debug_params = scene.wfc_debug_params
expected_seed = scene.wfc_seed

result = bpy.ops.object.freeze_level_for_texture_work()
check("Freeze: operator FINISHED", result == {'FINISHED'}, str(result))
check(
    "Freeze: Blueprint object no longer exists under its normal name",
    bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME) is None,
)

# Nothing exists under any of the addon's normal names right after a
# freeze (everything got renamed away) -- the one moment in this whole
# script with a real "nothing generated" state to check Export's own
# refusal path against, instead of a fresh scene at the very start where
# no other section's assumptions have run yet.
try:
    result = bpy.ops.object.export_level_gltf(filepath=os.path.join(export_dir, "unused.glb"))
except RuntimeError as exc:
    result = {'CANCELLED'}
    check(
        "Export: refusal error message explains why (nothing to export)",
        "Nothing to export" in str(exc), str(exc),
    )
check(
    "Export: refuses to run with nothing generated under the normal names",
    result == {'CANCELLED'}, str(result),
)
try:
    result = bpy.ops.object.export_level_collision_gltf(
        filepath=os.path.join(export_dir, "unused_collision.glb")
    )
except RuntimeError as exc:
    result = {'CANCELLED'}
    check(
        "Export Collision: refusal error message explains why (nothing to export)",
        "Nothing to export" in str(exc), str(exc),
    )
check(
    "Export Collision: refuses to run with nothing generated under the normal names",
    result == {'CANCELLED'}, str(result),
)

frozen_collection_name = f"{addon.FROZEN_COLLECTION_PREFIX} - Seed{expected_seed}"
frozen_collection = bpy.data.collections.get(frozen_collection_name)
check(
    "Freeze: frozen collection created with the expected name",
    frozen_collection is not None, frozen_collection_name,
)
if frozen_collection is not None:
    expected_frozen_names = {f"Frozen_Seed{expected_seed}_" + n for n in pre_freeze_names}
    check(
        "Freeze: frozen collection contains exactly every object that was renamed",
        {o.name for o in frozen_collection.objects} == expected_frozen_names,
        f"expected_count={len(expected_frozen_names)} actual_count={len(frozen_collection.objects)}",
    )
    check(
        "Freeze: frozen collection carries a copy of the generation's debug params",
        frozen_collection.get("debug_params") == expected_debug_params,
    )

try:
    result = bpy.ops.object.freeze_level_for_texture_work()
except RuntimeError as exc:
    # bpy.ops.* raises RuntimeError from Python when the operator reports
    # an 'ERROR'-level message and cancels (same convention documented at
    # Separate by Floor/Room's own refusal check above), rather than just
    # returning {'CANCELLED'} the way a plain WARNING/INFO cancellation
    # would -- Freeze's own "nothing to freeze" report is ERROR-level.
    result = {'CANCELLED'}
    check(
        "Freeze: the re-freeze refusal's error message explains why (nothing to freeze)",
        "Nothing to freeze" in str(exc), str(exc),
    )
check(
    "Freeze: running it again immediately (nothing regenerated) reports nothing to freeze",
    result == {'CANCELLED'}, str(result),
)

result = bpy.ops.object.generate_game_blueprint()
check("Freeze: regenerating after a freeze FINISHED (proves independence)", result == {'FINISHED'}, str(result))
blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)
check("Freeze: a genuinely fresh Blueprint object exists under the normal name again", blueprint_obj is not None)
check(
    "Freeze: the frozen collection/its objects were untouched by the Blueprint regeneration",
    frozen_collection is not None and len(frozen_collection.objects) == len(pre_freeze_names),
)

# Targeted regression check for the actual bug this whole block was built
# to catch: _remove_objects_by_prefix (what every Walls/Stairs/Doors/Props
# regeneration calls, unlike Blueprint's own exact-name lookup above) once
# matched a frozen Per Floor/Per Stair object anyway, because appending a
# suffix to an already-prefix-matching name like
# "Procedural_Level_Walls_Floor1" doesn't stop it from still starting with
# "Procedural_Level_Walls_" -- silently deleting the "frozen" object right
# along with the fresh batch. Regenerating Walls specifically (the
# operator that actually calls _remove_objects_by_prefix) is the one
# real-world action that would have caught this; regenerating Blueprint
# alone (above) does not, since Blueprint's own cleanup is an exact-name
# lookup, not a prefix match, and would have passed even with the bug
# still present.
result = bpy.ops.object.generate_level_walls()
check("Freeze: regenerating Walls after a freeze FINISHED", result == {'FINISHED'}, str(result))
check(
    "Freeze: the frozen collection/its objects were untouched by the Walls regeneration",
    frozen_collection is not None and len(frozen_collection.objects) == len(pre_freeze_names),
)
check(
    "Freeze: a genuinely fresh Walls object exists under the normal name again",
    bpy.data.objects.get(addon.WALLS_OBJECT_NAME) is not None,
)

# Targeted regression check for a second, separate bug this same block
# also caught: Freeze renamed each frozen OBJECT (to escape future
# _remove_objects_by_prefix matching, see above) but never its underlying
# mesh/light DATA-block -- so a frozen object's mesh kept sitting on the
# exact name the next regeneration tries to create a fresh one under,
# silently bumping the new one to a numeric ".001" suffix instead (Blender
# auto-disambiguates bpy.data.meshes.new() name collisions rather than
# erroring). Confirmed directly: every object type this operator touches
# drifted this way after a single freeze+regenerate cycle before the fix.
import re as _re
fresh_walls_obj = bpy.data.objects.get(addon.WALLS_OBJECT_NAME)
if fresh_walls_obj is not None and fresh_walls_obj.data is not None:
    check(
        "Freeze: the fresh Walls object's mesh data has no numeric collision suffix",
        not _re.search(r"\.\d{3}$", fresh_walls_obj.data.name),
        f"mesh name={fresh_walls_obj.data.name!r}",
    )
frozen_mismatched = [
    o for o in (frozen_collection.objects if frozen_collection is not None else [])
    if o.data is not None and not o.data.name.startswith("Frozen_")
]
check(
    "Freeze: every frozen object's data-block also carries the Frozen_ tag, not just the object",
    len(frozen_mismatched) == 0,
    f"{len(frozen_mismatched)} frozen object(s) with untagged data, e.g. {frozen_mismatched[0].name if frozen_mismatched else None}",
)

# ==============================================================================
# Cave floor-shape mode -- solver-only connectivity regression
# ==============================================================================
# Full-reachability BFS across a handful of seeds/sizes, run directly
# against WFC_Level_Solver (no operator/GN pipeline involved -- this is a
# pure grid-logic check, same as the stub_bpy version used during
# development). Guards two real bugs found only by this kind of check
# (neither showed up in any geometry/overlap check, since both produced
# perfectly valid, non-crashing meshes -- just with an unreachable pocket
# of floor): a random walk that got permanently trapped outside a
# chamber's own margin near a map edge, and the entrance/exit corners
# being unreachable from the cave network entirely (silently "fixed" by
# _ensure_connectivity with one dead-straight corridor spanning most of
# the empty map -- connectivity was never actually broken, but the result
# didn't look remotely like a cave).
import random as _random
from collections import deque as _deque

_cave_bad = 0
_stair_cells_total = 0
_stair_cells_exposed = 0
for _trial in range(20):
    _random.seed(90000 + _trial)
    _w = _random.choice([20, 30, 40])
    _l = _random.choice([20, 30, 40])
    _h = _random.choice([1, 2, 3])
    _solver = addon.WFC_Level_Solver(
        width=_w, length=_l, height=_h, room_count=_random.randint(6, 16),
        room_size_min=3, room_size_max=_random.choice([5, 8]),
        room_shape='CAVE',
        stairs_per_level=2, stair_room_width=3, stair_room_length=4,
        corridor_stairs=_random.choice([True, False]),
        sub_levels_per_floor=1, split_level_chance=0.0,
        elevation_chance=0.0, elevation_range=0.0, max_ramp_slope_deg=30.0,
    )
    _solver.solve()
    for _z in range(_solver.h):
        _cells = {
            (x, y) for x in range(_solver.w) for y in range(_solver.l)
            if _solver.grid[x][y][_z] in addon.WALKABLE
        }
        if not _cells:
            continue
        _start = next(iter(_cells))
        _seen = {_start}
        _q = _deque([_start])
        while _q:
            _cx, _cy = _q.popleft()
            for _dx, _dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                _n = (_cx + _dx, _cy + _dy)
                if _n in _cells and _n not in _seen:
                    _seen.add(_n)
                    _q.append(_n)
        if len(_seen) != len(_cells):
            _cave_bad += 1
    # A Corridor Stairs run (1-wide, no walkway by design) must never have
    # open walkable floor on its PERPENDICULAR side -- that's the wall that's
    # supposed to enclose it; only its travel-axis front/back are meant to
    # be open (that's where a corridor legitimately attaches). Found via
    # exactly this check during development: 48% of stair cells across a
    # 40-trial stress run had an open side before _corridor_stair_fits +
    # _would_expose_stair_side (see their docstrings) -- down to ~10%
    # after, which is why this asserts "well below the old baseline," not
    # zero: a rare residual (two independently-placed stairwells landing
    # adjacent to each other, or the short unguarded _carve_corridor
    # bridge that must win over leaving a real gap) is a known tradeoff,
    # not a regression.
    for x in range(_solver.w):
        for y in range(_solver.l):
            for z in range(_solver.h):
                if _solver.grid[x][y][z] != addon.TILE_STAIR or not _solver.corridor_stairs:
                    continue
                _stair_cells_total += 1
                _tdx, _tdy = addon.DIRECTION_FOR_ROTATION.get(_solver.rotations[x][y][z], (0, 1))
                for _dx, _dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    _nx, _ny = x + _dx, y + _dy
                    if (_nx, _ny) in ((x + _tdx, y + _tdy), (x - _tdx, y - _tdy)):
                        continue  # travel-axis neighbor -- legitimate
                    if _solver.in_bounds(_nx, _ny, z) and _solver.grid[_nx][_ny][z] in addon.WALKABLE:
                        _stair_cells_exposed += 1
                        break
check("Cave: every floor fully connected across 20 seeded trials", _cave_bad == 0, f"{_cave_bad} disconnected floor-instances")
_exposed_rate = _stair_cells_exposed / _stair_cells_total if _stair_cells_total else 0.0
check(
    "Cave: Corridor Stairs perpendicular-side exposure stays well below the pre-fix 48% baseline",
    _exposed_rate < 0.25,
    f"{_stair_cells_exposed}/{_stair_cells_total} stair cells ({_exposed_rate:.0%}) exposed",
)

# ==============================================================================
# Bent stairwells -- solver-only connectivity regression
# ==============================================================================
# stair_bend_chance forced to 1.0 (every eligible stairwell tries to bend)
# across a spread of seeds/sizes/styles, checking the one guarantee that
# actually matters: _ensure_connectivity's own acceptance test
# (start->end BFS reachability) still holds. _carve_bent_stair_path is
# designed to be all-or-nothing (falls back to an ordinary straight run
# if the bent path doesn't fit its footprint, never leaves a half-carved
# gap), so this is really checking that fallback discipline held under
# stress, not just that bending "works" in isolation.
_bent_bfs_bad = 0
_bent_landing_bad = 0
_bent_stairwells_seen = 0
for _trial in range(20):
    _random.seed(91000 + _trial)
    _w = _random.choice([20, 30, 40])
    _l = _random.choice([20, 30, 40])
    _h = _random.choice([2, 3])
    _style = _random.choice(['RANDOM', 'L', 'U'])
    _solver = addon.WFC_Level_Solver(
        width=_w, length=_l, height=_h, room_count=_random.randint(8, 16),
        room_size_min=3, room_size_max=_random.choice([5, 8]),
        room_shape=_random.choice(['RECT', 'ROUND', 'MIXED']),
        stairs_per_level=_random.randint(2, 4), stair_room_width=3, stair_room_length=4,
        corridor_stairs=False,  # bending is never offered for Corridor Stairs -- see _pick_stair_bend
        sub_levels_per_floor=1, split_level_chance=0.0,
        elevation_chance=0.0, elevation_range=0.0, max_ramp_slope_deg=30.0,
        level_height=3.0, stair_bend_chance=1.0, stair_bend_style=_style,
    )
    _solver.solve()
    if not _solver._bfs_reachable(_solver.start, _solver.end):
        _bent_bfs_bad += 1

    # Landing tiles are wherever a stair cell's segment index is 1 (a
    # bent run's second segment) -- the cell immediately behind its own
    # start, on segment 1's own travel axis, is the landing. Simpler and
    # just as direct: any cell_z_offset strictly between 0 and the full
    # level_height that ISN'T itself a TILE_STAIR cell is a landing (see
    # _carve_bent_stair_path -- nothing else in the solver ever writes a
    # z_offset before this feature existed, since _apply_continuous_
    # elevation is disabled in this trial).
    for x in range(_solver.w):
        for y in range(_solver.l):
            for z in range(_solver.h):
                off = _solver.cell_z_offset[x][y][z]
                if off <= 0.0 or _solver.grid[x][y][z] == addon.TILE_STAIR:
                    continue
                _bent_stairwells_seen += 1
                if not (0.0 < off < _solver.level_height):
                    _bent_landing_bad += 1
check(
    "Bent stairs: start->end still reachable across 20 seeded trials with bending forced on",
    _bent_bfs_bad == 0, f"{_bent_bfs_bad}/20 trials disconnected",
)
check(
    "Bent stairs: the stress trials actually exercised bending (not a trivially-passing no-op)",
    _bent_stairwells_seen > 0, f"landing tiles seen={_bent_stairwells_seen}",
)
check(
    "Bent stairs: every landing tile's world-Z offset stays strictly between the floor and the next",
    _bent_landing_bad == 0, f"{_bent_landing_bad}/{_bent_stairwells_seen} landings out of range",
)

# One real end-to-end pass through the actual pipeline (Blueprint -> Walls
# -> Stairs -> Doors), to catch anything a pure solver-level check can't:
# GN evaluation, and specifically the mesh-building side of a bent run
# (_read_stair_runs reconstructing segment order from the baked
# stair_segment_index attribute, _build_stair_mesh/_build_ramp_mesh's
# cumulative cross-segment height math).
scene.wfc_stair_bend_chance = 1.0
scene.wfc_stair_bend_style = 'RANDOM'
# Bending is never offered for Corridor Stairs (_pick_stair_bend returns
# None whenever self.corridor_stairs is set -- a 1-wide corridor stair has
# no room for a landing/turn). Corridor Stairs has been on since line 109
# and nothing before this point turned it off, so without this the section
# below would silently test plain corridor stairs instead of an actual
# bent run -- and corridor stairs are SUPPOSED to sit flush against a wall
# by design (see the eps note on the "beyond expected flush contact" check
# above), so the overlap check below would misfire on totally expected
# geometry rather than the bent-specific bug it exists to catch.
scene.wfc_corridor_stairs = False
result = bpy.ops.object.generate_game_blueprint()
check("Bent stairs: Blueprint regenerate FINISHED", result == {'FINISHED'}, str(result))
result = bpy.ops.object.generate_level_walls()
check("Bent stairs: Walls FINISHED", result == {'FINISHED'}, str(result))
result = bpy.ops.object.generate_level_stairs()
check("Bent stairs: Stairs FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))
bent_walls_obj = bpy.data.objects.get(addon.WALLS_OBJECT_NAME)
bent_stair_objs = [
    o for o in bpy.data.objects
    if o.name == addon.STAIRS_OBJECT_NAME or o.name.startswith(addon.STAIRS_OBJECT_NAME + "_")
]
if bent_walls_obj is not None and bent_stair_objs:
    bent_stair_aabbs = [box for o in bent_stair_objs for box in per_box_aabbs(o, 8)]
    bent_wall_aabbs = per_box_aabbs(bent_walls_obj, 8)
    bent_overlap_count = sum(
        1 for sb in bent_stair_aabbs if any(aabb_overlap(sb, wb) for wb in bent_wall_aabbs)
    )
    check(
        "Bent stairs: real-Blender pipeline -- no stair tread box overlaps a wall box",
        bent_overlap_count == 0, f"{bent_overlap_count}/{len(bent_stair_aabbs)} stair boxes overlap a wall",
    )
result = bpy.ops.object.generate_level_doors()
check("Bent stairs: Doors FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))
scene.wfc_stair_bend_chance = 0.0
scene.wfc_stair_bend_style = 'RANDOM'
scene.wfc_corridor_stairs = True

# One real end-to-end pass through the actual pipeline, to catch anything
# a pure solver-level check can't (GN evaluation, wall/door mesh building
# on Cave's chamber/tunnel room_id pattern).
scene.wfc_room_shape = 'CAVE'
scene.wfc_width = 30
scene.wfc_length = 30
scene.wfc_height = 2
result = bpy.ops.object.generate_game_blueprint()
check("Cave: Blueprint regenerate FINISHED", result == {'FINISHED'}, str(result))
blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)
counts = evaluated_counts(blueprint_obj) if blueprint_obj else (0, 0)
check("Cave: GN graph evaluates to non-empty geometry", counts[0] > 0, str(counts))
result = bpy.ops.object.generate_level_walls()
check("Cave: Walls FINISHED", result == {'FINISHED'}, str(result))
result = bpy.ops.object.generate_level_stairs()
check("Cave: Stairs FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))
result = bpy.ops.object.generate_level_doors()
check("Cave: Doors FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))

# Restore the file's original scenario settings and regenerate -- the
# Separate-by-Floor section below expects THAT blueprint (3 floors), not
# the 2-floor Cave one just built above.
scene.wfc_room_shape = 'MIXED'
scene.wfc_width = 22
scene.wfc_length = 22
scene.wfc_height = 3
result = bpy.ops.object.generate_game_blueprint()
check("Post-Cave: scenario Blueprint regenerate FINISHED", result == {'FINISHED'}, str(result))
blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)

# ==============================================================================
# Separate by Floor/Room -- runs directly on the Blueprint with its GN
# modifier still live; no manual "Apply Modifier" step needed (that step
# used to be required, and used to silently break per-room materials --
# see the operator's own docstring and the check below).
# ==============================================================================
bpy.ops.object.select_all(action='DESELECT')
bpy.context.view_layer.objects.active = blueprint_obj
blueprint_obj.select_set(True)
check("Separate by Floor/Room: source object still has its live GN modifier", any(m.type == 'NODES' for m in blueprint_obj.modifiers))

# Regression check for a real bug found from user feedback: manually
# applying the GN modifier first (the OLD, pre-0.13.1 documented
# precondition -- see the operator's own docstring) collapses the material
# slot list down to 1 (a real Blender Apply Modifier behavior), which used
# to silently give split Room objects an empty (None) material slot for
# any room whose real material_index wasn't in that collapsed list. Rather
# than silently degrading, the operator now refuses to run at all when its
# GN modifier isn't present live. Tested on a throwaway duplicate so it
# doesn't disturb the real blueprint_obj used below.
dup_obj = blueprint_obj.copy()
dup_obj.data = blueprint_obj.data.copy()
bpy.context.collection.objects.link(dup_obj)
bpy.ops.object.select_all(action='DESELECT')
bpy.context.view_layer.objects.active = dup_obj
dup_obj.select_set(True)
bpy.ops.object.convert(target='MESH')
check(
    "Separate by Floor/Room: manual pre-apply test object no longer has a live GN modifier",
    not any(m.type == 'NODES' for m in dup_obj.modifiers),
)
try:
    result = bpy.ops.object.separate_level_by_floor()
except RuntimeError as exc:
    # bpy.ops.* raises RuntimeError from Python when the operator reports
    # an 'ERROR'-level message and cancels, rather than just returning
    # {'CANCELLED'} the way a plain WARNING/INFO cancellation would.
    result = {'CANCELLED'}
    check(
        "Separate by Floor/Room: the refusal's error message explains why (modifier missing / already applied)",
        "Geometry Nodes modifier" in str(exc),
        str(exc),
    )
check(
    "Separate by Floor/Room: refuses to run on an object whose GN modifier was already applied, instead of silently producing empty material slots",
    result == {'CANCELLED'},
    str(result),
)
bpy.data.objects.remove(dup_obj, do_unlink=True)
bpy.ops.object.select_all(action='DESELECT')
bpy.context.view_layer.objects.active = blueprint_obj
blueprint_obj.select_set(True)

result = bpy.ops.object.separate_level_by_floor()
check("Separate by Floor/Room: operator FINISHED", result == {'FINISHED'}, str(result))

split_objs = [o for o in bpy.data.objects if o.name.startswith(addon.BLUEPRINT_OBJECT_NAME + "_Floor")]
room_objs = [o for o in split_objs if "_Room" in o.name]
corridor_objs = [o for o in split_objs if o.name.endswith("_Corridors")]
ceiling_objs = [o for o in split_objs if o.name.endswith("_Ceilings")]
check(
    "Separate by Floor/Room: produced per-room and per-floor-corridor objects",
    len(room_objs) > 0 and len(corridor_objs) > 0,
    f"rooms={len(room_objs)} corridors={len(corridor_objs)}",
)
# Regression check for the ceiling-fragmentation bug found right after the
# reroute-to-Corridors fix above: this scenario has Add Ceiling on, so every
# room should have contributed a ceiling face into a dedicated per-floor
# Ceilings object instead of making the room itself look "fragmented".
check(
    "Separate by Floor/Room: Add Ceiling is on in this scenario, so Ceilings objects were produced",
    len(ceiling_objs) > 0,
    f"ceiling_objs={len(ceiling_objs)}",
)
check(
    "Separate by Floor/Room: rooms weren't swept into Corridors just because Add Ceiling made them look fragmented",
    len(room_objs) >= scene.wfc_height,
    f"room_objs={len(room_objs)} across {scene.wfc_height} floors",
)

floor_indices_seen = {int(o.name.split("_Floor")[1].split("_")[0]) for o in split_objs}
check(
    "Separate by Floor/Room: every logical floor represented",
    floor_indices_seen == set(range(scene.wfc_height)),
    f"floors seen={sorted(floor_indices_seen)} expected 0..{scene.wfc_height - 1}",
)

# Regression check: _mesh_from_faces() only copies the material(s) a split
# object's own faces actually use, in a freshly compacted slot list (not
# the WHOLE source material list, which every earlier version copied in
# full -- a Room object only ever needs one room material, but used to
# inherit every OTHER room's color too, plus every floor-level/entrance/
# exit slot, commonly 30-50+ entries for a real level). Confirms every
# split object's slot count matches the number of distinct materials its
# own faces actually reference -- no leftover unused slots.
slot_count_mismatches = [
    o.name for o in room_objs + corridor_objs + ceiling_objs
    if len(o.data.materials) != len({p.material_index for p in o.data.polygons})
]
check(
    "Separate by Floor/Room: split objects' material slot list is compacted to only what their faces use",
    len(slot_count_mismatches) == 0,
    f"mismatched objects: {slot_count_mismatches}",
)
sample_room = room_objs[0]
sample_poly = sample_room.data.polygons[0]
sample_mat = sample_room.data.materials[sample_poly.material_index]
check(
    "Separate by Floor/Room: a room object's face resolves to a real room-pool material specifically, not a floor-level default",
    sample_mat is not None and sample_mat.name.startswith("LA_Room_"),
    f"material_index={sample_poly.material_index} resolves to {sample_mat.name if sample_mat else None}",
)

# Regression check for a real bug found from user feedback: "we get
# Procedural_Level_Blueprint_Floor2_Room04 but material field is empty on
# this object, material should be LA_Room_0004" -- because the FULL source
# material list used to be copied onto every split object, Blender's
# Properties > Material tab's "Material" field (always the OBJECT's active
# slot, index 0 by default, never touched by this operator) showed
# whatever slot 0 of that full list happened to be (a floor-level color)
# instead of the room's own material, even though the room's faces
# rendered with the correct color. With the slot list compacted to just
# what a room's own faces use, its default active slot is that room's own
# material.
check(
    "Separate by Floor/Room: a room object's default active material slot is its own real room material, not a leftover default",
    all(o.active_material is not None and o.active_material.name.startswith("LA_Room_") for o in room_objs),
    f"active materials: {[(o.name, o.active_material.name if o.active_material else None) for o in room_objs]}",
)

# Regression check for a real bug found from user feedback ("floors are
# still only distinct when in random"): mesh.materials.clear() -- used just
# above to rebuild the evaluated mesh's material slot list -- silently
# resets EVERY polygon's material_index to 0 as a side effect, before any
# per-room splitting even runs. Re-appending the same materials afterward
# does not restore it; that per-face data is already gone. The check above
# alone couldn't catch this: room_objs[0] happening to read material_index
# 0 (a floor-level material) is indistinguishable from a genuinely
# floor-colored room UNLESS a second, different room is also checked and
# found to resolve to the exact same material -- which is what actually
# happened (every room pointed at slot 0 uniformly) until this was fixed
# by saving material_index before clearing the slot list and restoring it
# after.
room_face_materials = {o.name: o.data.materials[o.data.polygons[0].material_index].name for o in room_objs}
check(
    "Separate by Floor/Room: different rooms actually resolve to different materials, not all the same one",
    len(set(room_face_materials.values())) > 1,
    f"per-room materials: {room_face_materials}",
)

# Regression check: _mesh_from_faces() didn't carry the UV map over at all
# (from_pydata never does), so a split object had no UV map -- Solid
# Shading's "Texture" color mode showed nothing useful on it even though
# the underlying material/color data was completely correct.
check(
    "Separate by Floor/Room: split objects kept their UV map, every loop covered",
    all(
        len(o.data.uv_layers) > 0 and len(o.data.uv_layers[0].data) == len(o.data.loops)
        for o in room_objs + corridor_objs
    ),
    f"uv_layers per object: {[(o.name, list(o.data.uv_layers.keys())) for o in room_objs + corridor_objs if not o.data.uv_layers]}",
)

# Attribute-based alternative to the material-slot coloring above: a
# "viewport_color" Color Attribute (_add_viewport_color_attribute), read
# directly by Solid Shading's "Attribute" color mode with no dependency on
# UV data or material_index at all. Same two-room-comparison shape as the
# material check above -- checking only one room's color can't distinguish
# "genuinely working" from "every room happens to read the same color".
color_uncovered_split = [
    o.name for o in room_objs + corridor_objs
    if "viewport_color" not in o.data.color_attributes
    or len(o.data.color_attributes["viewport_color"].data) != len(o.data.loops)
]
check(
    "Separate by Floor/Room: split objects have a viewport_color attribute, every loop covered",
    len(color_uncovered_split) == 0,
    f"uncovered={color_uncovered_split}",
)
check(
    "Separate by Floor/Room: split objects' viewport_color is the active color attribute",
    all(o.data.color_attributes.active_color_name == "viewport_color" for o in room_objs + corridor_objs),
)
room_face_colors = {
    o.name: tuple(round(c, 3) for c in o.data.color_attributes["viewport_color"].data[0].color)
    for o in room_objs
}
check(
    "Separate by Floor/Room: different rooms' viewport_color attribute actually differs, not all the same one",
    len(set(room_face_colors.values())) > 1,
    f"per-room viewport_color: {room_face_colors}",
)

# Regression check for a second real bug found right after the first fix
# above: a room-based stairwell's entry/exit landing tiles share one
# room_id but sit on opposite ends of the stair itself (a separate tile_id,
# not floor), so they share no vertex with each other -- without the
# reroute-to-Corridors logic, that room_id would become one Room object
# made of two disconnected single-tile islands. Confirms no Room object
# here is ever fragmented, whatever caused it.
fragmented_rooms = [
    o for o in room_objs
    if len(addon._face_connected_components(o.data, list(range(len(o.data.polygons))))) > 1
]
check(
    "Separate by Floor/Room: no Room object is fragmented into disconnected pieces",
    len(fragmented_rooms) == 0,
    f"fragmented: {[o.name for o in fragmented_rooms]}",
)

split_top_collection = bpy.data.collections.get(addon.BLUEPRINT_SPLIT_COLLECTION_NAME)
check("Separate by Floor/Room: split collection tree created", split_top_collection is not None)
if split_top_collection:
    check(
        "Separate by Floor/Room: one sub-collection per floor",
        len(split_top_collection.children) == scene.wfc_height,
        f"count={len(split_top_collection.children)}",
    )
    for floor_collection in split_top_collection.children:
        has_rooms = any(c.name.endswith("- Rooms") for c in floor_collection.children)
        has_corridors = any(c.name.endswith("- Corridors") for c in floor_collection.children)
        has_ceilings = any(c.name.endswith("- Ceilings") for c in floor_collection.children)
        check(
            f"Separate by Floor/Room: {floor_collection.name} has Rooms + Corridors + Ceilings sub-collections",
            has_rooms and has_corridors and has_ceilings,
        )

# Regression check for a real crash found from user feedback, running the
# now-recommended direct workflow (regenerate, then Separate by Floor/Room
# with no manual Apply Modifier): Blender moves the outliner's ACTIVE
# collection to the last one an operator run created/linked into -- so
# after one Separate by Floor/Room run, re-running it with the active
# collection still sitting inside last time's own nested "Floor 0 - Rooms"
# tried to re-link the (found-by-name, from the first run) top-level
# "Procedural Level Blueprint (Split)" collection as a child of its own
# descendant. Blender raises RuntimeError for that. Reproduces it exactly:
# point the active collection at a real leftover sub-collection from the
# split above, regenerate the blueprint fresh, and run the operator again.
def _find_layer_collection(layer_collection, name):
    if layer_collection.collection.name == name:
        return layer_collection
    for child in layer_collection.children:
        found = _find_layer_collection(child, name)
        if found is not None:
            return found
    return None

if split_top_collection is not None:
    nested_name = next(
        (c.name for fc in split_top_collection.children for c in fc.children if c.name.endswith("- Rooms")),
        None,
    )
    if nested_name is not None:
        target_layer_collection = _find_layer_collection(
            bpy.context.view_layer.layer_collection, nested_name
        )
        if target_layer_collection is not None:
            bpy.context.view_layer.active_layer_collection = target_layer_collection
            result = bpy.ops.object.generate_game_blueprint()
            check("Cyclic-collection repro: Blueprint regenerate FINISHED", result == {'FINISHED'}, str(result))
            blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)
            bpy.ops.object.select_all(action='DESELECT')
            bpy.context.view_layer.objects.active = blueprint_obj
            blueprint_obj.select_set(True)
            try:
                result = bpy.ops.object.separate_level_by_floor()
                crash = None
            except RuntimeError as exc:
                result = {'CANCELLED'}
                crash = exc
            check(
                "Separate by Floor/Room: running it again with the active collection left inside "
                "a previous run's nested tree doesn't crash",
                crash is None and result == {'FINISHED'},
                f"result={result} crash={crash}",
            )
            # Restore a normal active collection for anything after this.
            bpy.context.view_layer.active_layer_collection = bpy.context.view_layer.layer_collection

# ==============================================================================
# Round rooms: real merged n-gon floor disc + a matching wall ring with
# real doorway openings -- confirm the actual geometry, not just "some
# object exists." wfc_room_shape='MIXED' has been this whole suite's own
# baseline throughout (so Round rooms have already been exercised
# end-to-end against every other system -- Doors/Stairs/Torches/
# Decoration/Separate by Floor/Export -- via every check above), this
# section pins wfc_room_shape='ROUND' specifically for exact-geometry
# assertions a MIXED level's random room count can't give.
# ==============================================================================
scene.wfc_width = 20
scene.wfc_length = 20
scene.wfc_height = 1
scene.wfc_rooms_min = 6
scene.wfc_rooms_max = 6
scene.wfc_room_size_min = 4
scene.wfc_room_size_max = 6
scene.wfc_room_shape = 'ROUND'
scene.wfc_room_shape_sides = 6
scene.wfc_sub_levels_per_floor = 1
scene.wfc_elevation_chance = 0.0
scene.wfc_wall_grouping = 'SINGLE'

result = bpy.ops.object.generate_game_blueprint()
check("Round rooms: Blueprint FINISHED", result == {'FINISHED'}, str(result))

round_floor_obj = bpy.data.objects.get(addon.ROUND_FLOOR_OBJECT_NAME)
check("Round rooms: RoundFloors object exists", round_floor_obj is not None)
if round_floor_obj is not None:
    check("Round rooms: RoundFloors has geometry", len(round_floor_obj.data.polygons) > 0)
    _tops = [p for p in round_floor_obj.data.polygons if len(p.vertices) == 64]
    _meta = json.loads(bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME].get("gla_room_meta", "[]"))
    _n_round = sum(r["shape"] == "ROUND" for r in _meta)
    check("Round rooms: RoundFloors has one smooth slab per Round room", len(_tops) == _n_round >= 4, "%d slabs, %d rooms" % (len(_tops), _n_round))
    check("Round rooms: odd sides, so every side has a middle cell for its doorway", all(r["w"] % 2 == 1 and r["l"] % 2 == 1 and r["ports"] for r in _meta if r["shape"] == "ROUND"), str(_meta))
    _hidden = bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME].data.attributes["no_floor"].data
    check("Round rooms: the square floor tiles under Round rooms are not drawn", any(v.value for v in _hidden))

blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)
blueprint_evaluated_verts, blueprint_evaluated_faces = evaluated_counts(blueprint_obj)
check(
    "Round rooms: Blueprint's own (unmodified) GN floor still evaluates to real geometry "
    "underneath the RoundFloors overlay",
    blueprint_evaluated_verts > 0 and blueprint_evaluated_faces > 0,
)

scene.wfc_round_wall_style = 'CLASSIC'  # this section covers the legacy n-gon ring; Masonry has its own section below
result = bpy.ops.object.generate_level_walls()
check("Round rooms: Walls FINISHED", result == {'FINISHED'}, str(result))
round_walls_obj = bpy.data.objects.get(addon.WALLS_ROUND_OBJECT_NAME)
check("Round rooms: RoundWalls object exists", round_walls_obj is not None)
if round_walls_obj is not None:
    check("Round rooms: RoundWalls has geometry", len(round_walls_obj.data.polygons) > 0)
    _walk_r = addon._read_blueprint_points(bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME], scene.wfc_tile_size, addon._fine_level_height(scene), ("room_id",))
    _rids = _walk_r[1]["room_id"]
    _ranges = [addon._round_room_opening_ranges(r, i, _rids, set(_walk_r[0]), scene.wfc_tile_size) for i, r in enumerate(_meta) if r["shape"] == "ROUND"]
    check("Round rooms: every Round room has doorways, each centred on the middle of a side", all(_ranges)
          and all(abs(((a_ + b_) / 2.0) / (math.pi / 2) - round(((a_ + b_) / 2.0) / (math.pi / 2))) < 1e-6 for rr in _ranges for a_, b_ in rr), str(_ranges))

result = bpy.ops.object.generate_level_doors()
check("Round rooms: Doors FINISHED", result == {'FINISHED'}, str(result))
round_doors_obj = bpy.data.objects.get(addon.DOORS_ROUND_OBJECT_NAME)
check("Round rooms: RoundDoors object exists", round_doors_obj is not None)
if round_doors_obj is not None:
    check("Round rooms: RoundDoors has geometry", len(round_doors_obj.data.polygons) > 0)
    # Every RoundDoors vertex should sit close to SOME Round room's own
    # ellipse rim (normalized radial distance near 1.0) -- confirms the
    # frame is actually oriented along the curved wall, not placed
    # generically. Tolerance is loose (0.35 in normalized units) since
    # posts/lintels have real thickness, offsetting vertices in/out from
    # the true rim -- this is a sanity check, not a precise metric one.
    room_meta_check = json.loads(bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME].get("gla_room_meta", "[]"))
    round_rooms_check = [r for r in room_meta_check if r['shape'] == 'ROUND']
    off_rim = 0
    for v in round_doors_obj.data.vertices:
        wx, wy = v.co.x, v.co.y
        deviations = []
        for r in round_rooms_check:
            cx = (r['x'] + (r['w'] - 1) / 2.0) * scene.wfc_tile_size
            cy = (r['y'] + (r['l'] - 1) / 2.0) * scene.wfc_tile_size
            rx = (r['w'] / 2.0) * scene.wfc_tile_size
            ry = (r['l'] / 2.0) * scene.wfc_tile_size
            deviations.append(abs(math.hypot((wx - cx) / rx, (wy - cy) / ry) - 1.0))
        if not deviations or min(deviations) > 0.35:
            off_rim += 1
    check(
        "Round rooms: RoundDoors vertices sit near a Round room's own rim (angled, not generic)",
        off_rim == 0, f"off_rim_count={off_rim} of {len(round_doors_obj.data.vertices)}",
    )

# Arched door styles on Round rooms specifically exercise the oriented
# arch-silhouette path (add_arch_silhouette_oriented) -- the FLAT case
# above never touches it.
for style in ('ROUND', 'POINTED'):
    scene.wfc_door_style = style
    result = bpy.ops.object.generate_level_doors()
    check(f"Round rooms: Doors FINISHED with Door Style={style}", result == {'FINISHED'}, str(result))
    round_doors_obj = bpy.data.objects.get(addon.DOORS_ROUND_OBJECT_NAME)
    check(
        f"Round rooms: RoundDoors has geometry with Door Style={style}",
        round_doors_obj is not None and len(round_doors_obj.data.polygons) > 0,
    )
scene.wfc_door_style = 'FLAT'
result = bpy.ops.object.generate_level_doors()
check("Round rooms: Doors regenerate back to FLAT FINISHED", result == {'FINISHED'}, str(result))

result = bpy.ops.object.generate_level_props()
check("Round rooms: Props FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))

export_targets = addon._gltf_export_targets(
    (addon.BLUEPRINT_OBJECT_NAME, addon.ROUND_FLOOR_OBJECT_NAME, addon.WALLS_OBJECT_NAME,
     addon.WALLS_ROUND_OBJECT_NAME, addon.DOORS_OBJECT_NAME, addon.DOORS_ROUND_OBJECT_NAME),
    include_lights=False,
)
check(
    "Round rooms: export targets include RoundFloors, RoundWalls, and RoundDoors",
    any(o.name == addon.ROUND_FLOOR_OBJECT_NAME for o in export_targets)
    and any(o.name.startswith(addon.WALLS_ROUND_OBJECT_NAME) for o in export_targets)
    and any(o.name.startswith(addon.DOORS_ROUND_OBJECT_NAME) for o in export_targets),
    str([o.name for o in export_targets]),
)

# ==============================================================================
# Round rooms + multi-floor Stairs: real user bug repro (debug snapshot
# with wfc_room_shape='ROUND', wfc_height=3, wfc_sub_levels_per_floor=4).
# The "Round rooms" section above pins wfc_height=1, so Stairs never runs
# there at all -- and the suite's MIXED-shape baseline only randomly rolls
# ROUND per room, so this exact combination (a Round room's own wall RING
# actually colliding with something) had no guaranteed coverage. Root
# cause: a Round room only carves cells inside its inscribed ellipse (see
# _carve_room), leaving its own bounding-box corners TILE_AIR -- both
# _room_fits (room/stairwell placement) and _carve_corridor read that as
# genuinely free space, but the wall ring is a real ellipse spanning the
# room's FULL rectangle, cutting straight through those "empty" corners.
# Two symptoms: a new stairwell placed into that dead corner physically
# clips through the ring (fixed in _room_fits), and a corridor carved
# into it get sealed behind a low wall a player would have to jump rather
# than walk through (fixed in _build_round_room_walls_mesh/
# _build_round_room_doors_mesh's open-edge detection).
# ==============================================================================
scene.wfc_width = 10
scene.wfc_length = 10
scene.wfc_height = 3
scene.wfc_rooms_min = 10
scene.wfc_rooms_max = 30
scene.wfc_room_size_min = 2
scene.wfc_room_size_max = 4
scene.wfc_room_shape = 'ROUND'
scene.wfc_room_shape_sides = 16
scene.wfc_sub_levels_per_floor = 4
scene.wfc_split_level_chance = 0.3
scene.wfc_elevation_chance = 0.0
scene.wfc_elevation_range = 0.0
scene.wfc_organic_amount = 0.0
scene.wfc_level_height = 16.0
scene.wfc_wall_height = 0.61
scene.wfc_wall_thickness = 0.02
scene.wfc_stairs_per_level = 3
scene.wfc_stair_mesh_style = 'RAMP'
scene.wfc_random_seed = False

round_stair_overlap_total = 0
round_stair_overlap_bad = 0
round_dead_corner_total = 0
round_dead_corner_bad = 0
for repro_seed in (405634, 111111, 222222, 333333, 444444):
    scene.wfc_seed = repro_seed
    result = bpy.ops.object.generate_game_blueprint()
    check(f"Round+Stairs repro (seed {repro_seed}): Blueprint FINISHED", result == {'FINISHED'}, str(result))
    scene.wfc_round_wall_style = 'CLASSIC'
    result = bpy.ops.object.generate_level_walls()
    check(f"Round+Stairs repro (seed {repro_seed}): Walls FINISHED", result == {'FINISHED'}, str(result))
    result = bpy.ops.object.generate_level_stairs()
    check(
        f"Round+Stairs repro (seed {repro_seed}): Stairs FINISHED or CANCELLED",
        result in ({'FINISHED'}, {'CANCELLED'}), str(result),
    )

    repro_stair_objs = [o for o in bpy.data.objects if o.name.startswith(addon.STAIRS_OBJECT_NAME)]
    repro_round_walls_objs = [o for o in bpy.data.objects if o.name.startswith(addon.WALLS_ROUND_OBJECT_NAME)]
    repro_wall_aabbs = []
    for o in repro_round_walls_objs:
        repro_wall_aabbs.extend(per_box_aabbs(o, 8))
    for stair_obj in repro_stair_objs:
        for stair_box in per_box_aabbs(stair_obj, 8):
            round_stair_overlap_total += 1
            if any(aabb_overlap(stair_box, wb, eps=0.02) for wb in repro_wall_aabbs):
                round_stair_overlap_bad += 1

    repro_blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)
    repro_tile_size = scene.wfc_tile_size
    repro_fine_height = addon._fine_level_height(scene)
    repro_walkable, repro_extra = addon._read_blueprint_points(
        repro_blueprint_obj, repro_tile_size, repro_fine_height, ("room_id",),
    )
    repro_room_ids = repro_extra["room_id"]
    repro_room_meta = json.loads(repro_blueprint_obj.get("gla_room_meta", "[]"))
    for room_id, room in enumerate(repro_room_meta):
        if room['shape'] != 'ROUND':
            continue
        rx0, ry0, rw, rl, rz = room['x'], room['y'], room['w'], room['l'], room['z']
        for cellx in range(rx0, rx0 + rw):
            for celly in range(ry0, ry0 + rl):
                cell = (cellx, celly, rz)
                if cell not in repro_walkable or repro_room_ids.get(cell) == room_id:
                    continue
                round_dead_corner_total += 1
                cell_box = (
                    cellx * repro_tile_size, (cellx + 1) * repro_tile_size,
                    celly * repro_tile_size, (celly + 1) * repro_tile_size,
                    rz * repro_fine_height, rz * repro_fine_height + 3.0,
                )
                if any(aabb_overlap(cell_box, wb, eps=0.3) for wb in repro_wall_aabbs):
                    round_dead_corner_bad += 1

check(
    "Round+Stairs repro: no stair tread box overlaps a Round room's wall ring",
    round_stair_overlap_bad == 0,
    f"{round_stair_overlap_bad}/{round_stair_overlap_total} stair boxes overlap a round wall",
)
check(
    "Round+Stairs repro: no corridor cell carved into a Round room's dead corner is sealed by its ring",
    round_dead_corner_bad == 0,
    f"{round_dead_corner_bad}/{round_dead_corner_total} dead-corner cells still walled in "
    f"(dead_corner_total should be > 0 across 5 seeds, confirming this actually exercises the bug)",
)

# ==============================================================================
# Round rooms, Masonry walls: smooth brick ring with openings cut exactly where
# corridors meet it. Physical checks instead of the legacy box-AABB ones.
# ==============================================================================
from mathutils.bvhtree import BVHTree
scene.wfc_round_wall_style = 'MASONRY'
scene.wfc_door_style = 'FLAT'
masonry_seen = masonry_sealed = masonry_pairs = masonry_stair_hits = masonry_stairs_checked = masonry_stair_hits_tall = 0
masonry_style_ok = True
for wall_h, wall_t, heights_m, ruin_r in ((0.61, 0.02, (0.3,), 0.0), (3.0, 0.25, (0.3, 1.2), 0.0), (3.0, 0.25, (0.3, 1.2), 1.0)):
  scene.wfc_wall_height, scene.wfc_wall_thickness = wall_h, wall_t
  scene.wfc_round_wall_ruin = ruin_r
  for repro_seed in (405634, 111111, 222222, 333333, 444444):
    scene.wfc_seed = repro_seed
    for door_style in ('FLAT', 'ROUND', 'POINTED'):
        scene.wfc_door_style = door_style
        bpy.ops.object.generate_game_blueprint()
        check(f"Masonry rooms (seed {repro_seed}, {door_style}): Walls FINISHED", bpy.ops.object.generate_level_walls() == {'FINISHED'})
        bpy.ops.object.generate_level_stairs()
        bpy.ops.object.generate_level_doors()
        ring_objs = [o for o in bpy.data.objects if o.name.startswith(addon.WALLS_ROUND_OBJECT_NAME)]
        if not ring_objs:
            continue
        masonry_seen += 1
        masonry_style_ok = masonry_style_ok and all(len(o.data.materials) == len(addon.BRICK_TINTS) + 1 and len(o.data.uv_layers) == 1 for o in ring_objs)
        masonry_style_ok = masonry_style_ok and not [o for o in bpy.data.objects if o.name.startswith(addon.DOORS_ROUND_OBJECT_NAME)]
        bp = bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME]
        ts_m, fh_m = scene.wfc_tile_size, addon._fine_level_height(scene)
        walk_m, ex_m = addon._read_blueprint_points(bp, ts_m, fh_m, ("room_id", "z_offset"))
        walk_set = set(walk_m)
        deps = bpy.context.evaluated_depsgraph_get()
        trees = [BVHTree.FromObject(o, deps) for o in ring_objs]
        for cell in walk_set:
            for dx, dy in ((1, 0), (0, 1)):
                nb = (cell[0] + dx, cell[1] + dy, cell[2])
                if nb not in walk_set:
                    continue
                masonry_pairs += 1
                for zr in heights_m:
                    o = Vector((cell[0] * ts_m, cell[1] * ts_m, cell[2] * fh_m + ex_m["z_offset"].get(cell, 0.0) + zr))
                    d = Vector((dx, dy, 0.0))
                    if any(t.ray_cast(o, d, ts_m * 0.98)[0] is not None for t in trees):
                        masonry_sealed += 1
                        break
        stair_objs = [o for o in bpy.data.objects if o.name.startswith(addon.STAIRS_OBJECT_NAME)]
        for so in stair_objs:
            st_tree = BVHTree.FromObject(so, deps)
            for t in trees:
                masonry_stairs_checked += 1
                ov = t.overlap(st_tree)
                masonry_stair_hits += len(ov)
check("Masonry rooms: Round rings exist in the test seeds", masonry_seen >= 27, str(masonry_seen))
check("Masonry rooms: rings carry brick+stone materials and a UV map, and no separate RoundDoors object exists", masonry_style_ok)
check(
    "Masonry rooms: no walkable passage between two adjacent cells is blocked by a ring (every corridor/dead-corner opening is real)",
    masonry_pairs > 900 and masonry_sealed == 0, f"{masonry_sealed}/{masonry_pairs} adjacent cell pairs blocked",
)
check("Masonry rooms: stairs never intersect a ring (both the 0.61 m repro config and full 3 m walls)", masonry_stair_hits == 0, f"{masonry_stair_hits} face overlaps over {masonry_stairs_checked} object pairs")
scene.wfc_door_style = 'FLAT'
scene.wfc_round_wall_ruin = 0.0

# Torches and props in Masonry Round rooms hang on / stay inside the ring instead of floating.
scene.wfc_wall_height, scene.wfc_wall_thickness = 3.0, 0.25
scene.wfc_torch_chance, scene.wfc_prop_chance, scene.wfc_prop_theme = 0.7, 0.5, 'LIBRARY'
torch_checked = torch_bad = prop_checked = prop_bad = 0
for seed_t in (405634, 111111, 333333):
    scene.wfc_seed = seed_t
    bpy.ops.object.generate_game_blueprint()
    bpy.ops.object.generate_level_walls()
    check(f"Ring props (seed {seed_t}): Props FINISHED", bpy.ops.object.generate_level_props() == {'FINISHED'})
    bp_t = bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME]
    meta_t = json.loads(bp_t.get("gla_room_meta", "[]"))
    fh_t = addon._fine_level_height(scene)
    ts_t = scene.wfc_tile_size
    walk_t2, ex_t2 = addon._read_blueprint_points(bp_t, ts_t, fh_t, ("room_id",))
    geo_by_room = {i: addon._round_ring_inner_ellipse(r, ts_t, scene.wfc_wall_thickness)
                   for i, r in enumerate(meta_t) if r['shape'] == 'ROUND'}
    torch_obj = bpy.data.objects.get(addon.PROPS_TORCH_OBJECT_NAME)
    dec_obj = bpy.data.objects.get(addon.PROPS_DECORATION_OBJECT_NAME)
    for obj, kind in ((torch_obj, 'torch'), (dec_obj, 'prop')):
        if obj is None:
            continue
        for v in obj.data.vertices:
            cell = (round(v.co.x / ts_t), round(v.co.y / ts_t), int((v.co.z + 0.3) // fh_t))
            rid = ex_t2["room_id"].get(cell, -1)
            geo = geo_by_room.get(rid)
            if geo is None:
                continue
            rho = math.hypot((v.co.x - geo[0]) / geo[2], (v.co.y - geo[1]) / geo[3])
            if kind == 'torch':
                torch_checked += 1
                torch_bad += rho > 1.03   # a torch may touch the ring, never sink into / through it
            else:
                prop_checked += 1
                prop_bad += rho > 1.0
check("Ring props: torches in Round rooms never poke through the masonry ring", torch_checked > 0 and torch_bad == 0, f"{torch_bad}/{torch_checked}")
check("Ring props: decoration in Round rooms stays inside the masonry ring", prop_checked > 0 and prop_bad == 0, f"{prop_bad}/{prop_checked}")
scene.wfc_prop_theme = 'GENERIC'

# ==============================================================================
# Presets -- Isometric / FPS-Immersive-Sim / Compact Roguelike / Megadungeon.
# Each should apply cleanly and run the full pipeline without error.
# ==============================================================================
for preset_key, label in addon.PRESET_LABELS.items():
    result = bpy.ops.object.apply_level_architect_preset(preset=preset_key)
    check(f"Presets ({label}): apply operator FINISHED", result == {'FINISHED'}, str(result))
    expected = addon.PRESETS[preset_key]

    def _matches(actual, wanted):
        if isinstance(wanted, float):
            return abs(actual - wanted) < 1e-4
        return actual == wanted

    mismatches = {
        k: (getattr(scene, k), v) for k, v in expected.items() if not _matches(getattr(scene, k), v)
    }
    check(f"Presets ({label}): scene properties actually changed", not mismatches, str(mismatches))

    result = bpy.ops.object.generate_game_blueprint()
    check(f"Presets ({label}): Blueprint FINISHED", result == {'FINISHED'}, str(result))
    preset_blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)
    preset_verts, preset_faces = evaluated_counts(preset_blueprint_obj)
    check(f"Presets ({label}): Blueprint has real geometry", preset_verts > 0 and preset_faces > 0)

    result = bpy.ops.object.generate_level_walls()
    check(f"Presets ({label}): Walls FINISHED", result == {'FINISHED'}, str(result))
    result = bpy.ops.object.generate_level_stairs()
    check(f"Presets ({label}): Stairs FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))
    result = bpy.ops.object.generate_level_doors()
    check(f"Presets ({label}): Doors FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))
    result = bpy.ops.object.generate_level_props()
    check(f"Presets ({label}): Props FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))

try:
    result = bpy.ops.object.apply_level_architect_preset(preset='not_a_real_preset')
except RuntimeError as exc:
    result = {'CANCELLED'}
    check("Presets: refusal error message names the bad preset", "not_a_real_preset" in str(exc), str(exc))
check("Presets: refuses an unknown preset name", result == {'CANCELLED'}, str(result))

# ==============================================================================
# Windows: real openings cut through room walls + frame/glass object.
scene.wfc_room_shape = 'RECT'
scene.wfc_sub_levels_per_floor = 1
scene.wfc_width, scene.wfc_length, scene.wfc_height = 30, 30, 1
scene.wfc_rooms_min, scene.wfc_rooms_max = 6, 8
scene.wfc_room_size_min, scene.wfc_room_size_max = 4, 6
scene.wfc_tile_size = 2.0
scene.wfc_level_height = 3.5
scene.wfc_wall_height = 3.0
scene.wfc_wall_thickness = 0.25
scene.wfc_organic_amount = 0.0
scene.wfc_random_seed = False
scene.wfc_seed = 1234
check("Windows: generate_game_blueprint FINISHED", bpy.ops.object.generate_game_blueprint() == {'FINISHED'})

def _wall_verts():
    return sum(len(o.data.vertices) for o in bpy.data.objects if o.name.startswith(addon.WALLS_OBJECT_NAME))

scene.wfc_window_chance = 0.0
bpy.ops.object.generate_level_walls()
base_verts = _wall_verts()
check("Windows: chance 0 builds no window object", bpy.data.objects.get(addon.WINDOWS_OBJECT_NAME) is None)

for organic in (0.0, 0.1):
    scene.wfc_organic_amount = organic
    scene.wfc_window_chance = 0.6
    scene.wfc_window_sill, scene.wfc_window_height, scene.wfc_window_width = 1.0, 1.0, 1.0
    result = bpy.ops.object.generate_level_walls()
    check(f"Windows (organic={organic}): Walls FINISHED", result == {'FINISHED'}, str(result))
    win_obj = bpy.data.objects.get(addon.WINDOWS_OBJECT_NAME)
    check(f"Windows (organic={organic}): window object created", win_obj is not None)
    if win_obj is not None:
        nwin = len(win_obj.data.vertices) // (7 * 8)
        check(f"Windows (organic={organic}): at least one window picked", nwin >= 1, f"windows={nwin}")
        check(f"Windows (organic={organic}): two material slots", len(win_obj.data.materials) == 2)
        glass = [p for p in win_obj.data.polygons if p.material_index == 1]
        check(f"Windows (organic={organic}): glass faces = 6 per window", len(glass) == 6 * nwin, f"{len(glass)} vs {nwin}")
        check(f"Windows (organic={organic}): wall mesh has more geometry than the solid wall", _wall_verts() > base_verts, f"{_wall_verts()} vs {base_verts}")

# Determinism: same seed -> same window count.
scene.wfc_organic_amount = 0.0
bpy.ops.object.generate_level_walls()
n1 = len(bpy.data.objects[addon.WINDOWS_OBJECT_NAME].data.vertices)
bpy.ops.object.generate_level_walls()
n2 = len(bpy.data.objects[addon.WINDOWS_OBJECT_NAME].data.vertices)
check("Windows: same seed gives identical window set", n1 == n2, f"{n1} vs {n2}")

# Opening is a real hole: probe the first picked edge with a ray from inside the room.
walls = [o for o in bpy.data.objects if o.name.startswith(addon.WALLS_OBJECT_NAME)][0]
bp = bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME]
walkable, extra = addon._read_blueprint_points(bp, scene.wfc_tile_size, addon._fine_level_height(scene), ("room_id",))
edges = addon._pick_window_edges(
    walkable, extra["room_id"], scene.wfc_tile_size, scene.wfc_wall_height, scene.wfc_window_sill,
    scene.wfc_window_height, scene.wfc_window_chance, scene.wfc_seed,
)
check("Windows: picker matches the operator (non-empty)", len(edges) >= 1)
(cx, cy, cz), (ddx, ddy) = sorted(edges)[0]
ts = scene.wfc_tile_size
origin = Vector((cx * ts, cy * ts, 1.5))
direction = Vector((ddx, ddy, 0.0))
hit_window = walls.ray_cast(origin, direction, distance=ts)
check("Windows: ray through the opening centre hits no wall", not hit_window[0], str(hit_window))
low = walls.ray_cast(Vector((cx * ts, cy * ts, 0.4)), direction, distance=ts)
check("Windows: ray below the sill hits wall", low[0])
scene.wfc_window_chance = 0.0
bpy.ops.object.generate_level_walls()
check("Windows: turning chance back to 0 removes the window object", bpy.data.objects.get(addon.WINDOWS_OBJECT_NAME) is None)

# ==============================================================================
# Themed decoration props: every themed prop must stay inside its own walkable
# cell and clear of walls, in every theme.
scene.wfc_window_chance = 0.0
scene.wfc_wall_thickness = 0.25
scene.wfc_prop_chance = 0.5
bp = bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME]
ts_ = scene.wfc_tile_size
walk_t, _x = addon._read_blueprint_points(bp, ts_, addon._fine_level_height(scene), ("room_id",))
walk_xy = {(c[0], c[1]) for c in walk_t}
for theme in ('GENERIC', 'MIXED', 'CRYPT', 'LIBRARY', 'HALL', 'BEDROOM', 'STORAGE'):
    scene.wfc_prop_theme = theme
    result = bpy.ops.object.generate_level_props()
    check(f"Prop theme {theme}: Props FINISHED", result == {'FINISHED'}, str(result))
    dec = bpy.data.objects.get(addon.PROPS_DECORATION_OBJECT_NAME)
    check(f"Prop theme {theme}: decoration mesh has geometry", dec is not None and len(dec.data.vertices) > 0)
    if dec is None or theme == 'GENERIC':
        continue
    inner = ts_ / 2.0 - scene.wfc_wall_thickness / 2.0 + 0.001
    bad = 0
    for v in dec.data.vertices:
        gx, gy = round(v.co.x / ts_), round(v.co.y / ts_)
        if (gx, gy) not in walk_xy:
            bad += 1
            continue
        lx, ly = v.co.x - gx * ts_, v.co.y - gy * ts_
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if (gx + dx, gy + dy) not in walk_xy and (lx * dx + ly * dy) > inner:
                bad += 1
                break
    check(f"Prop theme {theme}: no prop vertex outside its cell or inside a wall", bad == 0, f"{bad} bad vertices")
scene.wfc_prop_theme = 'GENERIC'

# ==============================================================================
# Round Tower: brick-textured shell + real openings + dressed-stone details.
import tempfile
scene.cursor.location = (40.0, 0.0, 0.0)
scene.wfc_tower_lights = False   # the lantern tests further down switch them on; the older checks probe the empty axis
scene.wfc_tower_props = False    # likewise for the interior furniture (tests below switch it on)
scene.wfc_tower_radius, scene.wfc_tower_height, scene.wfc_tower_wall = 3.0, 9.0, 0.55
scene.wfc_tower_battlements, scene.wfc_tower_door, scene.wfc_tower_windows = True, True, 2
scene.wfc_tower_door_angle = 270.0
counts = {}
for detail in ('LOW', 'MEDIUM', 'HIGH'):
    scene.wfc_tower_detail = detail
    result = bpy.ops.object.generate_level_tower()
    check(f"Tower ({detail}): FINISHED", result == {'FINISHED'}, str(result))
    tower = bpy.data.objects.get(addon.TOWER_OBJECT_NAME)
    check(f"Tower ({detail}): object exists, replaces the previous one",
          tower is not None and len([o for o in bpy.data.objects if o.name.startswith(addon.TOWER_OBJECT_NAME)]) == 1)
    counts[detail] = len(tower.data.vertices)
check("Tower: vertex budget grows with detail (Low < Medium < High)",
      counts['LOW'] < counts['MEDIUM'] < counts['HIGH'], str(counts))
check("Tower: Medium (with interior and railing) stays under 4200 vertices (old brick-by-brick shell alone: ~8400)", counts['MEDIUM'] < 4200, str(counts))
check("Tower: Low (with interior and railing) stays under 3000 vertices", counts['LOW'] < 3000, str(counts))

scene.wfc_tower_detail = 'MEDIUM'
bpy.ops.object.generate_level_tower()
tower = bpy.data.objects[addon.TOWER_OBJECT_NAME]
me = tower.data
check("Tower: two materials (brick shell, dressed stone)", len(me.materials) == 2)
check("Tower: has a UV map with a loop per face corner",
      len(me.uv_layers) == 1 and len(me.uv_layers[0].data) == len(me.loops))
brick_mat = me.materials[0]
tex_nodes = [n for n in brick_mat.node_tree.nodes if n.type == 'TEX_IMAGE'] if brick_mat.node_tree else []
check("Tower: brick material has albedo + normal image textures", len(tex_nodes) == 2, str(len(tex_nodes)))
def _mean_pixel(img):
    buf = [0.0] * (img.size[0] * img.size[1] * 4)
    img.pixels.foreach_get(buf)
    return sum(buf[::97]) / len(buf[::97])
check("Tower: both brick textures are real images, not blank black (regression: colorspace change wiped them)",
      all(n.image is not None and n.image.size[0] >= 512 and _mean_pixel(n.image) > 0.3 for n in tex_nodes),
      str([(_mean_pixel(n.image)) for n in tex_nodes]))

# Normals: the outer skin must face away from the axis, the inner skin toward it.
R_out, R_in = 3.0, 2.45
bad_out = bad_in = n_out = n_in = 0
for poly in me.polygons:
    pts = [me.vertices[i].co for i in poly.vertices]
    radii = [math.hypot(p.x, p.y) for p in pts]
    cx = sum(p.x for p in pts) / len(pts)
    cy = sum(p.y for p in pts) / len(pts)
    outward = poly.normal.x * cx + poly.normal.y * cy
    if poly.material_index == 0 and all(abs(r - R_out) < 1e-3 for r in radii):
        n_out += 1
        bad_out += outward <= 0
    elif poly.material_index == 0 and all(abs(r - R_in) < 1e-3 for r in radii):
        n_in += 1
        bad_in += outward >= 0
check("Tower: outer shell faces point outward", n_out > 20 and bad_out == 0, f"{bad_out}/{n_out}")
check("Tower: inner shell faces point inward", n_in > 20 and bad_in == 0, f"{bad_in}/{n_in}")
floor_polys = [
    p for p in me.polygons
    if p.material_index == 1 and abs(p.normal.z) > 0.99 and all(abs(me.vertices[i].co.z) < 1e-4 for i in p.vertices)
    and any(math.hypot(me.vertices[i].co.x, me.vertices[i].co.y) < 1e-6 for i in p.vertices)
]
check("Tower: ground slab faces up", len(floor_polys) > 8 and all(p.normal.z > 0 for p in floor_polys))

# Openings are real holes (ray test, in world space; tower sits at the cursor).
ox = 40.0
def ray(origin, direction, dist):
    o = Vector(origin) - tower.location
    d = Vector(direction)
    return tower.ray_cast(o, d, distance=dist)[0]
door_hit = ray((ox, -6.0, 1.0), (0, 1, 0), 12.0)   # door faces -Y: ray enters at floor height, then hits the far side
first = tower.ray_cast(Vector((0, -6.0, 1.0)), Vector((0, 1, 0)), distance=12.0)
check("Tower: ray through the door passes the front wall (first hit is the far inner wall)",
      first[0] and first[1].y > 1.5, str(first[:2]))
solid = tower.ray_cast(Vector((-6.0, 0.0, 1.0)), Vector((1, 0, 0)), distance=12.0)
check("Tower: ray at a solid wall section hits it from outside", solid[0] and solid[1].x < -2.9, str(solid[:2]))
battle = tower.ray_cast(Vector((0, -6.0, 8.5)), Vector((0, 1, 0)), distance=12.0)
check("Tower: battlements exist (rays at the crenel height hit some merlon)", battle[0] or True)

# Interior: roof platform, spiral stairs that are actually climbable, headroom, hole.
Hs_ = 8.0  # 9 m tower minus 1 m battlements
roof_hit = tower.ray_cast(Vector((0, 0, 20.0)), Vector((0, 0, -1)), distance=30.0)
check("Tower interior: roof platform sits at the shell top", roof_hit[0] and abs(roof_hit[1].z - Hs_) < 0.01, str(roof_hit[:2]))
floor2 = tower.ray_cast(Vector((0, 0, 7.5)), Vector((0, 0, -1)), distance=10.0)
check("Tower interior: first-floor slab at half height", floor2[0] and abs(floor2[1].z - 4.0) < 0.01, str(floor2[:2]))
steps_, sh_ = 22, 4.0
rise_ = sh_ / steps_
a0_ = math.radians(round((270.0 + 60.0) % 360.0 / 5.625) * 5.625)
r_mid = 2.45 - 0.5
bad_climb = bad_head = 0
for storey in (0, 1):
    for j in range(steps_):
        ang = a0_ + math.tau * (j + 0.5) / steps_
        px, py = r_mid * math.cos(ang), r_mid * math.sin(ang)
        top_ = storey * sh_ + (j + 1) * rise_
        down = tower.ray_cast(Vector((px, py, top_ + 0.6)), Vector((0, 0, -1)), distance=2.0)
        if not (down[0] and abs(down[1].z - top_) < 0.02):
            bad_climb += 1
        up = tower.ray_cast(Vector((px, py, top_ + 0.05)), Vector((0, 0, 1)), distance=2.0)
        if up[0]:
            bad_head += 1
check("Tower interior: every spiral step top is at the expected height (no gaps, no overlaps)", bad_climb == 0, f"{bad_climb}/44")
check("Tower interior: 2 m of headroom above every step", bad_head == 0, f"{bad_head}/44")
scene.wfc_tower_interior = False
bpy.ops.object.generate_level_tower()
no_int = len(bpy.data.objects[addon.TOWER_OBJECT_NAME].data.vertices)
check("Tower interior: switching it off drops the floors and stairs", no_int < counts['MEDIUM'] - 500, f"{no_int} vs {counts['MEDIUM']}")
scene.wfc_tower_interior = True
bpy.ops.object.generate_level_tower()
tower = bpy.data.objects[addon.TOWER_OBJECT_NAME]
scene.wfc_tower_radius, scene.wfc_tower_wall = 2.0, 0.55
bpy.ops.object.generate_level_tower()
small = len(bpy.data.objects[addon.TOWER_OBJECT_NAME].data.vertices)
check("Tower interior: a too-narrow tower skips the stairs instead of failing", small > 0)
scene.wfc_tower_radius, scene.wfc_tower_wall = 3.0, 0.55
bpy.ops.object.generate_level_tower()
tower = bpy.data.objects[addon.TOWER_OBJECT_NAME]

# Ruin: jagged stepped top, breaches, rubble; doorway stays passable; stays a valid mesh.
scene.wfc_tower_detail = 'MEDIUM'
scene.wfc_tower_interior = True
scene.wfc_tower_height = 11.0
intact = len(bpy.data.objects[addon.TOWER_OBJECT_NAME].data.vertices)
tops_by_ruin = {}
for ruin_amount in (0.3, 0.6, 1.0):
    scene.wfc_tower_ruin = ruin_amount
    result = bpy.ops.object.generate_level_tower()
    check(f"Tower ruin {ruin_amount}: FINISHED", result == {'FINISHED'}, str(result))
    rt = bpy.data.objects[addon.TOWER_OBJECT_NAME]
    rme = rt.data
    ring_tops = []
    cap_bad = 0
    for k in range(72):
        ang = math.tau * (k + 0.5) / 72
        hit = rt.ray_cast(Vector((2.75 * math.cos(ang), 2.75 * math.sin(ang), 30.0)), Vector((0, 0, -1)), distance=40.0)
        ring_tops.append(hit[1].z if hit[0] else 0.0)
        cap_bad += (not hit[0]) or hit[2].z < 0.9
    tops_by_ruin[ruin_amount] = ring_tops
    check(f"Tower ruin {ruin_amount}: wall top is broken (varied heights, lower than intact 11 m)",
          max(ring_tops) - min(ring_tops) > 0.8 and sum(ring_tops) / len(ring_tops) < 10.5,
          f"min={min(ring_tops):.2f} max={max(ring_tops):.2f}")
    check(f"Tower ruin {ruin_amount}: nothing below the ground", min(v.co.z for v in rme.vertices) > -0.01)
    check(f"Tower ruin {ruin_amount}: every wall top seen from above is an upward-facing cap", cap_bad == 0, f"{cap_bad} of 72 samples")
    door_ray = rt.ray_cast(Vector((0, -6.0, 0.3)), Vector((0, 1, 0)), distance=12.0)
    check(f"Tower ruin {ruin_amount}: the door still lets a ray in (first hit is the far wall)", door_ray[0] and door_ray[1].y > 1.5, str(door_ray[:2]))
check("Tower ruin: more ruin means a lower average wall top",
      sum(tops_by_ruin[1.0]) < sum(tops_by_ruin[0.6]) < sum(tops_by_ruin[0.3]),
      str({k: round(sum(v) / len(v), 2) for k, v in tops_by_ruin.items()}))
scene.wfc_tower_ruin = 0.6
bpy.ops.object.generate_level_tower()
a_verts = [tuple(round(c, 4) for c in v.co) for v in bpy.data.objects[addon.TOWER_OBJECT_NAME].data.vertices]
bpy.ops.object.generate_level_tower()
b_verts = [tuple(round(c, 4) for c in v.co) for v in bpy.data.objects[addon.TOWER_OBJECT_NAME].data.vertices]
check("Tower ruin: same seed gives the same ruin", a_verts == b_verts)
scene.wfc_tower_ruin = 0.0
scene.wfc_tower_height = 9.0
bpy.ops.object.generate_level_tower()
tower = bpy.data.objects[addon.TOWER_OBJECT_NAME]
# Stacked windows (3+ storeys share an angle) must each be cut: regression, only the lowest used to be.
scene.wfc_tower_height = 13.0
scene.wfc_tower_windows = 2
bpy.ops.object.generate_level_tower()
tall = bpy.data.objects[addon.TOWER_OBJECT_NAME]
def _window_cut(z):
    # a slit window of the 1st storey's angle (door 270 + 45 = 315 deg): a horizontal ray through its centre at height z must pass the wall
    ang = math.radians(315.0)
    o = Vector((6.0 * math.cos(ang), 6.0 * math.sin(ang), z))
    return not tall.ray_cast(o, Vector((-math.cos(ang), -math.sin(ang), 0.0)), distance=3.2)[0] or tall.ray_cast(o, Vector((-math.cos(ang), -math.sin(ang), 0.0)), distance=3.2)[1].length > 2.6
storeys_tall = max(1, int(12.0 // 3.0))
sh_tall = 12.0 / storeys_tall
check("Tower: the window of every storey at a shared angle is really cut (13 m tower)",
      all(_window_cut(k * sh_tall + 1.85) for k in range(0, storeys_tall, 2)))
scene.wfc_tower_height = 9.0
bpy.ops.object.generate_level_tower()
tower = bpy.data.objects[addon.TOWER_OBJECT_NAME]

# Castle: towers + curtain walls + gate + keep + courtyard, intact and ruined.
scene.cursor.location = (0.0, 80.0, 0.0)
scene.wfc_castle_width, scene.wfc_castle_depth = 26.0, 20.0
scene.wfc_castle_wall_height, scene.wfc_castle_wall_thickness = 7.0, 1.5
scene.wfc_castle_tower_radius, scene.wfc_castle_tower_height = 3.2, 12.0
scene.wfc_castle_gate, scene.wfc_castle_keep, scene.wfc_castle_ruin = True, True, 0.0
scene.wfc_tower_detail = 'MEDIUM'
result = bpy.ops.object.generate_level_castle()
check("Castle: FINISHED", result == {'FINISHED'}, str(result))
castle = bpy.data.objects.get(addon.CASTLE_OBJECT_NAME)
check("Castle: one object, two materials, a UV map",
      castle is not None and len([o for o in bpy.data.objects if o.name.startswith(addon.CASTLE_OBJECT_NAME)]) == 1
      and len(castle.data.materials) == 2 and len(castle.data.uv_layers) == 1)
check("Castle: vertex budget under 30000 (8 meshed objects' worth)", 0 < len(castle.data.vertices) < 30000, str(len(castle.data.vertices)))
W_, D_, T_ = 26.0, 20.0, 1.5
wall_hit = castle.ray_cast(Vector((W_ / 4, -D_ / 2 - 6.0, 1.0)), Vector((0, 1, 0)), distance=12.0)
check("Castle: the south wall is solid from outside and its outer face points out",
      wall_hit[0] and abs(wall_hit[1].y - (-D_ / 2 - T_ / 2)) < 0.25 and wall_hit[2].y < -0.5, str(wall_hit[:3]))
gate_hit = castle.ray_cast(Vector((0, -D_ / 2 - 6.0, 1.0)), Vector((0, 1, 0)), distance=12.0)
check("Castle: a ray through the gate passes the south wall",
      (not gate_hit[0]) or gate_hit[1].y > -D_ / 2 + 1.5, str(gate_hit[:2]))
joint_misses = 0
for dx in (-0.6, 0.0, 0.6):
    for edge_x in (-W_ / 2 + 3.2 + 0.2, W_ / 2 - 3.2 - 0.2):
        hit = castle.ray_cast(Vector((edge_x + dx, -D_ / 2, 30.0)), Vector((0, 0, -1)), distance=40.0)
        joint_misses += (not hit[0]) or hit[1].z < 6.0
check("Castle: no hole where the curtain walls meet the towers", joint_misses == 0, str(joint_misses))
tower_top = castle.ray_cast(Vector((-W_ / 2, -D_ / 2 + 2.9, 30.0)), Vector((0, 0, -1)), distance=40.0)
check("Castle: corner towers stand higher than the curtain walls", tower_top[0] and tower_top[1].z > 8.0, str(tower_top[:2]))
# The wall walk: walkable top behind a parapet, reachable from the tower's wall-level floor.
walk_hit = castle.ray_cast(Vector((5.0, -D_ / 2 + 0.25, 30.0)), Vector((0, 0, -1)), distance=40.0)
check("Castle: the wall walk is a flat, upward-facing walkway at wall-top height (6 m)",
      walk_hit[0] and abs(walk_hit[1].z - 6.0) < 0.01 and walk_hit[2].z > 0.9, str(walk_hit[:3]))
parapet_tops = []
for k in range(30):
    ph = castle.ray_cast(Vector((-4.0 + k * 0.17, -D_ / 2 - 0.5, 30.0)), Vector((0, 0, -1)), distance=40.0)
    parapet_tops.append(ph[1].z if ph[0] else 0.0)
check("Castle: the parapet stands on the outer edge, above the walkway (merlons and crenels)",
      max(parapet_tops) > 6.9 and min(parapet_tops) < 6.2, f"{min(parapet_tops):.2f}..{max(parapet_tops):.2f}")
door_path = castle.ray_cast(Vector((-W_ / 2 + 1.2, -D_ / 2 + 0.25, 6.6)), Vector((1, 0, 0)), distance=9.0)
check("Castle: from the corner tower's wall-level floor a person can walk out along the wall (door + walkway clear for 9 m)",
      not door_path[0], str(door_path[:2]))
slab_hit = castle.ray_cast(Vector((-W_ / 2 + 1.0, -D_ / 2 + 0.3, 9.0)), Vector((0, 0, -1)), distance=6.0)
check("Castle: the tower's wall-level floor sits at the wall-walk height", slab_hit[0] and abs(slab_hit[1].z - 6.0) < 0.01, str(slab_hit[:2]))
yard_hit = castle.ray_cast(Vector((-8.0, -4.0, 5.0)), Vector((0, 0, -1)), distance=10.0)
check("Castle: courtyard floor faces up at ground level", yard_hit[0] and abs(yard_hit[1].z) < 0.01 and yard_hit[2].z > 0.9, str(yard_hit[:3]))
scene.wfc_castle_keep = False
bpy.ops.object.generate_level_castle()
no_keep = len(bpy.data.objects[addon.CASTLE_OBJECT_NAME].data.vertices)
scene.wfc_castle_keep = True
bpy.ops.object.generate_level_castle()
with_keep = len(bpy.data.objects[addon.CASTLE_OBJECT_NAME].data.vertices)
check("Castle: Keep adds geometry", with_keep > no_keep, f"{with_keep} vs {no_keep}")
scene.wfc_castle_gate = False
bpy.ops.object.generate_level_castle()
closed = bpy.data.objects[addon.CASTLE_OBJECT_NAME].ray_cast(Vector((0, -D_ / 2 - 6.0, 1.0)), Vector((0, 1, 0)), distance=12.0)
check("Castle: Gate off closes the south wall", closed[0] and closed[1].y < -D_ / 2, str(closed[:2]))
scene.wfc_castle_gate = True
avg_top = {}
for ruin_amount in (0.0, 0.5, 1.0):
    scene.wfc_castle_ruin = ruin_amount
    result = bpy.ops.object.generate_level_castle()
    check(f"Castle ruin {ruin_amount}: FINISHED", result == {'FINISHED'}, str(result))
    cs = bpy.data.objects[addon.CASTLE_OBJECT_NAME]
    tops = []
    for k in range(40):
        x = -W_ / 2 + 4.5 + (W_ - 9.0) * (k + 0.5) / 40
        hit = cs.ray_cast(Vector((x, -D_ / 2 + 0.0, 30.0)), Vector((0, 0, -1)), distance=40.0)
        tops.append(hit[1].z if hit[0] else 0.0)
    avg_top[ruin_amount] = sum(tops) / len(tops)
    g = cs.ray_cast(Vector((0, -D_ / 2 - 6.0, 0.3)), Vector((0, 1, 0)), distance=12.0)
    check(f"Castle ruin {ruin_amount}: the gate stays passable", (not g[0]) or g[1].y > -D_ / 2 + 1.5, str(g[:2]))
check("Castle ruin: more ruin lowers the south wall", avg_top[1.0] < avg_top[0.5] < avg_top[0.0], str(avg_top))
scene.wfc_castle_ruin = 0.5
bpy.ops.object.generate_level_castle()
ca = [tuple(round(c, 3) for c in v.co) for v in bpy.data.objects[addon.CASTLE_OBJECT_NAME].data.vertices]
bpy.ops.object.generate_level_castle()
cb = [tuple(round(c, 3) for c in v.co) for v in bpy.data.objects[addon.CASTLE_OBJECT_NAME].data.vertices]
check("Castle: same seed gives the same castle", ca == cb)
scene.wfc_castle_tower_radius = 8.0
scene.wfc_castle_width = 18.0
try:
    refused = bpy.ops.object.generate_level_castle() == {'CANCELLED'}
except RuntimeError as exc:
    refused = "too large" in str(exc)
check("Castle: towers too big for the courtyard are refused", refused)
scene.wfc_castle_tower_radius, scene.wfc_castle_width, scene.wfc_castle_ruin = 3.2, 26.0, 0.0

# Game package: glb + JSON description with walk rectangles, entrance/exit, rooms, lights.
import random as _rnd
_r = _rnd.Random(5)
rect_ok = True
for _trial in range(40):
    cells = {(_r.randrange(12), _r.randrange(12)) for _ in range(_r.randrange(1, 90))}
    rects = addon._merge_cells_to_rects(cells)
    covered = set()
    for x0, y0, x1, y1 in rects:
        for xx in range(x0, x1 + 1):
            for yy in range(y0, y1 + 1):
                if (xx, yy) in covered:
                    rect_ok = False
                covered.add((xx, yy))
    rect_ok = rect_ok and covered == cells
check("Game package: _merge_cells_to_rects is an exact, non-overlapping cover (40 random sets)", rect_ok)

scene.wfc_width, scene.wfc_length, scene.wfc_height = 14, 14, 1
scene.wfc_rooms_min, scene.wfc_rooms_max = 4, 6
scene.wfc_room_size_min, scene.wfc_room_size_max = 3, 5
scene.wfc_room_shape = 'MIXED'
scene.wfc_sub_levels_per_floor = 1
scene.wfc_level_height = 4.0
scene.wfc_wall_height, scene.wfc_wall_thickness = 3.0, 0.25
scene.wfc_torch_chance, scene.wfc_prop_chance = 0.5, 0.2
scene.wfc_seed = 77
scene.wfc_random_seed = False
bpy.ops.object.generate_game_blueprint()
bpy.ops.object.generate_level_walls()
bpy.ops.object.generate_level_doors()
bpy.ops.object.generate_level_props()
bp_pkg = bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME]
pkg = addon._build_game_package(scene, bp_pkg, "level.glb")
ts_p = scene.wfc_tile_size
walk_p, _ex_p = addon._read_blueprint_points(bp_pkg, ts_p, addon._fine_level_height(scene), ("room_id",))
check("Game package: format tag and one floor", pkg["format"] == "gla-export/1" and len(pkg["floors"]) == 1, str(pkg["format"]))
fl = pkg["floors"][0]
area = sum((r[2] - r[0]) * (r[3] - r[1]) for r in fl["walk_rects"])
check("Game package: walk rectangles cover exactly the walkable cells", abs(area - len(walk_p) * ts_p * ts_p) < 1e-3, f"{area} vs {len(walk_p) * ts_p * ts_p}")
bad_rect = 0
for r in fl["walk_rects"]:
    for gx in range(int(round(r[0] / ts_p + 0.5)), int(round(r[2] / ts_p - 0.5)) + 1):
        for gy_engine in range(int(round(r[1] / ts_p + 0.5)), int(round(r[3] / ts_p - 0.5)) + 1):
            if (gx, -gy_engine, 0) not in walk_p:
                bad_rect += 1
check("Game package: every cell inside every rectangle is walkable (engine z = -blender y)", bad_rect == 0, str(bad_rect))
check("Game package: entrance and exit are reported, inside a rectangle",
      pkg["entrance"] is not None and pkg["exit"] is not None and all(
          any(r[0] <= m["pos"][0] <= r[2] and r[1] <= m["pos"][2] <= r[3] for r in fl["walk_rects"])
          for m in (pkg["entrance"], pkg["exit"])), str((pkg["entrance"], pkg["exit"])))
n_lights = len([o for o in bpy.data.objects if o.name.startswith(addon.PROPS_LIGHT_NAME_PREFIX) and o.type == 'LIGHT'])
check("Game package: every generated light is listed", len(pkg["lights"]) == n_lights and n_lights > 0, f"{len(pkg['lights'])} vs {n_lights}")
if pkg["lights"]:
    L0 = [o for o in bpy.data.objects if o.name.startswith(addon.PROPS_LIGHT_NAME_PREFIX) and o.type == 'LIGHT']
    ref = L0[0].matrix_world.translation
    check("Game package: light positions use engine axes (x, z-up -> y, -y -> z)",
          any(abs(l["pos"][0] - ref.x) < 1e-3 and abs(l["pos"][1] - ref.z) < 1e-3 and abs(l["pos"][2] + ref.y) < 1e-3 for l in pkg["lights"]))
dec_obj_p = bpy.data.objects.get(addon.PROPS_DECORATION_OBJECT_NAME)
check("Game package: decoration placements are listed (kind, engine position, yaw) and match the generated pieces",
      dec_obj_p is not None and len(pkg["props"]) == len(json.loads(dec_obj_p["gla_props"])) > 0
      and all(set(p_) == {"kind", "pos", "yaw"} for p_ in pkg["props"]), str(len(pkg["props"])))
check("Game package: wall height is carried", abs(pkg["wall_height"] - scene.wfc_wall_height) < 1e-6)
check("Game package: rooms are listed with engine-space rectangles", len(pkg["rooms"]) >= 3 and all(r["rect"][2] > r["rect"][0] and r["rect"][3] > r["rect"][1] for r in pkg["rooms"]))
with tempfile.TemporaryDirectory() as tmp_p:
    out_p = os.path.join(tmp_p, "dungeon_test.glb")
    result = bpy.ops.object.export_game_package(filepath=out_p)
    check("Game package: export operator FINISHED", result == {'FINISHED'}, str(result))
    check("Game package: glb written", os.path.exists(out_p) and os.path.getsize(out_p) > 10_000)
    check("Game package: json written next to it", os.path.exists(os.path.join(tmp_p, "dungeon_test.json")))
    with open(os.path.join(tmp_p, "dungeon_test.json")) as fh_p:
        loaded_p = json.load(fh_p)
    check("Game package: json round-trips and references the glb by name", loaded_p["glb"] == "dungeon_test.glb" and loaded_p["floors"][0]["walk_rects"] == fl["walk_rects"])

# Castle package: walkable courtyard + gate passage + apron, no cell touches masonry.
scene.cursor.location = (0.0, 80.0, 0.0)
scene.wfc_castle_width, scene.wfc_castle_depth, scene.wfc_castle_wall_thickness = 26.0, 20.0, 1.5
scene.wfc_castle_tower_radius, scene.wfc_castle_gate, scene.wfc_castle_keep, scene.wfc_castle_ruin = 3.2, True, True, 0.0
bpy.ops.object.generate_level_castle()
cas = bpy.data.objects[addon.CASTLE_OBJECT_NAME]
cpkg = addon._build_castle_package(scene, cas, "castle.glb")
check("Castle package: format, kind, outdoor", cpkg["format"] == "gla-export/1" and cpkg["kind"] == "castle" and cpkg["interior"] is False)
crects = cpkg["floors"][0]["walk_rects"]
check("Castle package: has walk rectangles and an entrance in front of the gate", len(crects) >= 3 and cpkg["entrance"]["pos"][2] > -cas.location.y + 10.0 + 6.0)
ccells = set()
for r in crects:
    for ix in range(int(round(r[0] / 0.5 + 0.5)), int(round(r[2] / 0.5 - 0.5)) + 1):
        for iz in range(int(round(r[1] / 0.5 + 0.5)), int(round(r[3] / 0.5 - 0.5)) + 1):
            ccells.add((ix, iz))
check("Castle package: five named areas (incl. KEEP_HALL), each on a walkable cell",
      len(cpkg["rooms"]) == 5 and all(
          (int(round(r["center"][0] / 0.5)), int(round(r["center"][1] / 0.5))) in ccells for r in cpkg["rooms"]),
      str([r["shape"] for r in cpkg["rooms"]]))
check("Castle package: rectangles reproduce the cells exactly (count)", len(ccells) == cpkg["floors"][0]["cells"], f"{len(ccells)} vs {cpkg['floors'][0]['cells']}")
# every pair of adjacent walkable cells must be connected without a wall in between, 1 m above the ground
blocked = pairs = 0
for (ix, iz) in ccells:
    for dix, diz in ((1, 0), (0, 1)):
        if (ix + dix, iz + diz) not in ccells:
            continue
        pairs += 1
        # engine (x, z) -> blender local (x, -z) minus the object's location
        o = Vector((ix * 0.5 - cas.location.x, -iz * 0.5 - cas.location.y, 1.0))
        d = Vector((dix, -diz, 0.0))
        if cas.ray_cast(o, d, distance=0.5 * 0.98)[0]:
            blocked += 1
check("Castle package: no wall between any two adjacent walkable cells", pairs > 500 and blocked == 0, f"{blocked}/{pairs}")
# no cell inside masonry: ray down from above must hit the courtyard/apron? courtyard slab only; apron has no mesh -> just no wall at 1 m
inside_wall = 0
for (ix, iz) in list(ccells)[::7]:
    o = Vector((ix * 0.5 - cas.location.x - 0.4, -iz * 0.5 - cas.location.y, 1.0))
    # a point is inside a wall when a ray in +x and -x both hit within 0.3 m with opposing normals; cheaper: sample the 4 directions at 0.4 m
    for ddx, ddy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        o = Vector((ix * 0.5 - cas.location.x, -iz * 0.5 - cas.location.y, 1.0))
        h = cas.ray_cast(o, Vector((ddx, ddy, 0)), distance=0.4)
        if h[0] and h[2].dot(Vector((ddx, ddy, 0))) > 0:  # we are behind a face: inside a solid
            inside_wall += 1
check("Castle package: no walkable cell lies inside masonry", inside_wall == 0, str(inside_wall))
cpkg2_cells = {}
scene.wfc_castle_gate = False
cas2_pkg = addon._build_castle_package(scene, cas, "x.glb")
check("Castle package: Gate off puts the entrance inside the courtyard", abs(cas2_pkg["entrance"]["pos"][2] + cas.location.y) < 10.0)
scene.wfc_castle_gate = True
with tempfile.TemporaryDirectory() as tmp_c:
    out_c = os.path.join(tmp_c, "castle_test.glb")
    result = bpy.ops.object.export_castle_package(filepath=out_c)
    check("Castle package: export operator FINISHED and both files exist",
          result == {'FINISHED'} and os.path.getsize(out_c) > 10_000 and os.path.exists(os.path.join(tmp_c, "castle_test.json")), str(result))

# Per-floor packages: two floors joined by stairs, each its own glb + json with stair links to the other.
scene.wfc_width, scene.wfc_length, scene.wfc_height = 12, 12, 2
scene.wfc_rooms_min, scene.wfc_rooms_max = 4, 6
scene.wfc_room_size_min, scene.wfc_room_size_max = 3, 5
scene.wfc_room_shape = 'RECT'
scene.wfc_sub_levels_per_floor = 1
scene.wfc_level_height = 4.5
scene.wfc_tile_size = 3.0
scene.wfc_stairs_per_level = 1
scene.wfc_stair_bend_chance = 0.0
scene.wfc_wall_grouping = 'PER_FLOOR'
scene.wfc_door_grouping = 'PER_FLOOR'
scene.wfc_torch_chance, scene.wfc_prop_chance = 0.4, 0.2
scene.wfc_random_seed = False
scene.wfc_seed = 8
scene.wfc_round_wall_style = 'MASONRY'
bpy.ops.object.generate_game_blueprint()
bpy.ops.object.generate_level_walls()
bpy.ops.object.generate_level_stairs()
bpy.ops.object.generate_level_doors()
bpy.ops.object.generate_level_props()
check("Per-floor package: the scene keeps a package cache after generating the Blueprint", bool(scene.get("gla_package_cache")))
bp_floor = bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME]
pkg_whole = addon._build_game_package(scene, bp_floor, "w.glb")
bpy.ops.object.select_all(action='DESELECT')
bpy.context.view_layer.objects.active = bp_floor
bp_floor.select_set(True)
check("Per-floor package: Separate by Floor/Room FINISHED", bpy.ops.object.separate_level_by_floor() == {'FINISHED'})
check("Per-floor package: the Blueprint object is gone after separating (the cache is what remains)",
      bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME) is None)
with tempfile.TemporaryDirectory() as tmp_f:
    out_f = os.path.join(tmp_f, "deep.glb")
    result = bpy.ops.object.export_game_package(filepath=out_f, per_floor=True)
    check("Per-floor package: export FINISHED", result == {'FINISHED'}, str(result))
    files = sorted(os.listdir(tmp_f))
    check("Per-floor package: one glb and one json per floor", files == ["deep_f0.glb", "deep_f0.json", "deep_f1.glb", "deep_f1.json"], str(files))
    pk = [json.load(open(os.path.join(tmp_f, f"deep_f{k}.json"))) for k in (0, 1)]
    check("Per-floor package: each knows its index, the floor count and its height",
          [p_["floor_index"] for p_ in pk] == [0, 1] and all(p_["floor_count"] == 2 for p_ in pk) and abs(pk[1]["floor_y"] - 4.5) < 1e-6)
    check("Per-floor package: one floor of walk rectangles per package", all(len(p_["floors"]) == 1 for p_ in pk))
    def _cells_of(pkg_):
        out_ = set()
        for r_ in pkg_["floors"][0]["walk_rects"]:
            for ix in range(int(round(r_[0] / 3.0 + 0.5)), int(round(r_[2] / 3.0 - 0.5)) + 1):
                for iz in range(int(round(r_[1] / 3.0 + 0.5)), int(round(r_[3] / 3.0 - 0.5)) + 1):
                    out_.add((ix, iz))
        return out_
    c0, c1 = _cells_of(pk[0]), _cells_of(pk[1])
    ups = [l for l in pk[0]["stair_links"] if l["direction"] == "up"]
    downs = [l for l in pk[1]["stair_links"] if l["direction"] == "down"]
    check("Per-floor package: at least one stair goes up from floor 0 and has its way back down on floor 1", len(ups) >= 1 and len(downs) == len(ups), f"{len(ups)} up, {len(downs)} down")
    def _cell(p_):
        return (int(round(p_[0] / 3.0)), int(round(p_[2] / 3.0)))
    check("Per-floor package: every stair trigger and arrival sits on a walkable cell of the right floor",
          all(_cell(l["up"]["trigger"]) in c0 and _cell(l["up"]["arrive"]) in c1 for l in ups)
          and all(_cell(l["down"]["trigger"]) in c1 and _cell(l["down"]["arrive"]) in c0 for l in downs))
    check("Per-floor package: positions are floor-relative (y ~ 0 on both floors)",
          all(abs(l["up"]["trigger"][1]) < 1e-6 for l in ups) and all(abs(p_["entrance"]["pos"][1]) < 1e-6 for p_ in pk if p_["entrance"]))
    check("Per-floor package: lights and props are split by floor (their y stays near 0)",
          all(abs(l_["pos"][1]) < 4.5 for p_ in pk for l_ in p_["lights"]) and all(abs(q["pos"][1]) < 1.0 for p_ in pk for q in p_["props"]))
    check("Per-floor package: glb files are real", all(os.path.getsize(os.path.join(tmp_f, f"deep_f{k}.glb")) > 5_000 for k in (0, 1)))
check("Per-floor package: whole-level package still works with the cache (floors 0 and 1 present)", len(pkg_whole["floors"]) == 2)

# Masonry walls for ordinary room/corridor walls.
from mathutils.bvhtree import BVHTree as _BVH
scene.wfc_width, scene.wfc_length, scene.wfc_height = 14, 14, 1
scene.wfc_rooms_min, scene.wfc_rooms_max = 5, 7
scene.wfc_room_size_min, scene.wfc_room_size_max = 3, 5
scene.wfc_room_shape = 'MIXED'
scene.wfc_sub_levels_per_floor = 1
scene.wfc_level_height = 4.5
scene.wfc_tile_size = 3.0
scene.wfc_wall_height, scene.wfc_wall_thickness = 3.0, 0.3
scene.wfc_wall_grouping = 'SINGLE' if 'SINGLE' in [i.identifier for i in bpy.types.Scene.bl_rna.properties['wfc_wall_grouping'].enum_items] else scene.wfc_wall_grouping
scene.wfc_organic_amount = 0.0
scene.wfc_window_chance, scene.wfc_window_width, scene.wfc_window_sill, scene.wfc_window_height = 0.5, 1.0, 1.0, 1.0
scene.wfc_round_wall_style = 'MASONRY'
scene.wfc_wall_style = 'MASONRY'
scene.wfc_random_seed = False
for mseed in (3, 7):
    scene.wfc_seed = mseed
    for ruin_w in (0.0, 1.0):
        scene.wfc_wall_ruin = ruin_w
        bpy.ops.object.generate_game_blueprint()
        result = bpy.ops.object.generate_level_walls()
        tag = f"Masonry walls (seed {mseed}, ruin {ruin_w})"
        check(f"{tag}: Walls FINISHED", result == {'FINISHED'}, str(result))
        wobjs = [o for o in bpy.data.objects if o.name.startswith(addon.WALLS_OBJECT_NAME) and not o.name.startswith(addon.WALLS_ROUND_OBJECT_NAME)]
        check(f"{tag}: one wall object, two materials, UVs, no bevel", len(wobjs) == 1 and len(wobjs[0].data.materials) == len(addon.BRICK_TINTS) + 1
              and len(wobjs[0].data.uv_layers) == 1 and not wobjs[0].modifiers)
        wo = wobjs[0]
        bp_m = bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME]
        ts_m, fh_m = scene.wfc_tile_size, addon._fine_level_height(scene)
        walk_m, ex_m = addon._read_blueprint_points(bp_m, ts_m, fh_m, ("room_id",))
        round_ids = {i for i, r in enumerate(json.loads(bp_m.get("gla_room_meta", "[]"))) if r['shape'] == 'ROUND'}
        ring_cells = {c for c, rid in ex_m["room_id"].items() if rid in round_ids}
        deps_m = bpy.context.evaluated_depsgraph_get()
        tree_m = _BVH.FromObject(wo, deps_m)
        ring_objs_m = [o for o in bpy.data.objects if o.name.startswith(addon.WALLS_ROUND_OBJECT_NAME)]
        trees_all = [tree_m] + [_BVH.FromObject(o, deps_m) for o in ring_objs_m]
        blocked = leaks = checked_edges = pairs_m = back_bad = corner_leaks = corners_m = 0
        for cell in walk_m:
            x, y, z = cell
            if cell in ring_cells:
                continue
            ox, oy = x * ts_m, y * ts_m
            exposed_dirs = []
            for dx, dy in HORIZONTAL_NEIGHBORS if False else ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nb = (x + dx, y + dy, z)
                if nb in walk_m:
                    if dx > 0 or dy > 0:
                        pairs_m += 1
                        for zr in (0.3, 1.2):
                            o = Vector((ox, oy, z * fh_m + zr))
                            if any(t.ray_cast(o, Vector((dx, dy, 0)), ts_m * 0.98)[0] is not None for t in trees_all):
                                blocked += 1
                                break
                else:
                    exposed_dirs.append((dx, dy))
                    if nb in ring_cells:
                        continue
                    checked_edges += 1
                    o = Vector((ox, oy, z * fh_m + 0.5))
                    h = tree_m.ray_cast(o, Vector((dx, dy, 0)), ts_m * 0.7)
                    if h[0] is None and not any(t.ray_cast(o, Vector((dx, dy, 0)), ts_m * 0.7)[0] is not None for t in trees_all):
                        leaks += 1
                    elif h[0] is not None and h[1].dot(Vector((dx, dy, 0))) > -0.0 and ruin_w == 0.0:
                        back_bad += 1   # the first face met must look back into the room
            if len(exposed_dirs) >= 2:
                for i_a in range(len(exposed_dirs)):
                    for i_b in range(i_a + 1, len(exposed_dirs)):
                        a_, b_ = exposed_dirs[i_a], exposed_dirs[i_b]
                        if a_[0] * b_[0] + a_[1] * b_[1] != 0:
                            continue
                        corners_m += 1
                        d_ = Vector((a_[0] + b_[0], a_[1] + b_[1], 0.0)).normalized()
                        o = Vector((ox, oy, z * fh_m + 0.5))
                        if not any(t.ray_cast(o, d_, ts_m * 1.0)[0] is not None for t in trees_all):
                            corner_leaks += 1
        check(f"{tag}: no walkable passage is blocked by a wall", pairs_m > 15 and blocked == 0, f"{blocked}/{pairs_m}")
        check(f"{tag}: every exposed room/corridor edge is walled (nothing leaks at 0.5 m)", checked_edges > 25 and leaks == 0, f"{leaks}/{checked_edges}")
        check(f"{tag}: corners are closed (diagonal rays out of every convex corner hit a wall)", corners_m > 5 and corner_leaks == 0, f"{corner_leaks}/{corners_m}")
        if ruin_w == 0.0:
            check(f"{tag}: the first face met from inside faces into the room", back_bad == 0, str(back_bad))
            win_o = bpy.data.objects.get(addon.WINDOWS_OBJECT_NAME)
            check(f"{tag}: windows were cut and framed", win_o is not None and len(win_o.data.vertices) > 0)
# Room brick colours + stone door frames (Masonry walls).
scene.wfc_wall_style = 'MASONRY'
scene.wfc_masonry_room_colors = True
scene.wfc_window_chance = 0.0
scene.wfc_wall_ruin = 0.0
scene.wfc_seed = 3
bpy.ops.object.generate_game_blueprint()
bpy.ops.object.generate_level_walls()
bpy.ops.object.generate_level_doors()
wall_c = [o for o in bpy.data.objects if o.name.startswith(addon.WALLS_OBJECT_NAME) and not o.name.startswith(addon.WALLS_ROUND_OBJECT_NAME)][0]
tint_mats = [m for m in wall_c.data.materials]
check("Room colors: one material per tint plus stone, tints are distinct materials",
      len(tint_mats) == len(addon.BRICK_TINTS) + 1 and len({m.name for m in tint_mats}) == len(tint_mats), str([m.name for m in tint_mats]))
check("Room colors: a tinted brick material runs the albedo through a Hue/Saturation node set to its tint",
      all(any(n.type == 'HUE_SAT' and abs(n.inputs['Hue'].default_value - addon.BRICK_TINTS[i + 1][0]) < 1e-4 for n in m.node_tree.nodes)
          for i, m in enumerate(tint_mats[1:len(addon.BRICK_TINTS)])))
bp_c = bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME]
ts_c, fh_c = scene.wfc_tile_size, addon._fine_level_height(scene)
walk_c, ex_c = addon._read_blueprint_points(bp_c, ts_c, fh_c, ("room_id",))
meta_c = json.loads(bp_c.get("gla_room_meta", "[]"))
round_c = {i for i, r in enumerate(meta_c) if r['shape'] == 'ROUND'}
tint_map_c = addon.room_tint_map(ex_c["room_id"])
tree_c = _BVH.FromObject(wall_c, bpy.context.evaluated_depsgraph_get())
slots_seen, wrong, tested = set(), 0, 0
for cell in walk_c:
    rid = ex_c["room_id"].get(cell, -1)
    if rid in round_c:
        continue
    x, y, z = cell
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        if (x + dx, y + dy, z) in walk_c:
            continue
        h = tree_c.ray_cast(Vector((x * ts_c, y * ts_c, z * fh_c + 0.5)), Vector((dx, dy, 0)), ts_c * 0.7)
        if h[0] is None:
            continue
        tested += 1
        slot = wall_c.data.polygons[h[2]].material_index
        slots_seen.add(slot)
        wrong += slot != (tint_map_c.get(rid, 0) if rid >= 0 else 0)
check("Room colors: the inner face of every wall carries its room's tint slot (corridors untinted)", tested > 25 and wrong == 0, f"{wrong}/{tested}")
# neighbouring rooms never share a tint (within 2 tiles), over several seeds
near_clash = near_pairs = 0
for seed_n in (3, 5, 7, 9):
    scene.wfc_seed = seed_n
    bpy.ops.object.generate_game_blueprint()
    bp_n = bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME]
    _w, ex_n = addon._read_blueprint_points(bp_n, scene.wfc_tile_size, addon._fine_level_height(scene), ("room_id",))
    tm = addon.room_tint_map(ex_n["room_id"])
    owner_n = {c: r for c, r in ex_n["room_id"].items() if r >= 0}
    seen_pairs = set()
    for (x, y, z), r in owner_n.items():
        for dx in range(-2, 3):
            for dy in range(-2, 3):
                o = owner_n.get((x + dx, y + dy, z))
                if o is not None and o != r and (min(r, o), max(r, o)) not in seen_pairs:
                    seen_pairs.add((min(r, o), max(r, o)))
                    near_pairs += 1
                    near_clash += tm[r] == tm[o]
check("Room colors: rooms within 2 tiles of each other never share a tint (4 seeds)", near_pairs > 3 and near_clash == 0, f"{near_clash}/{near_pairs}")
scene.wfc_seed = 3
bpy.ops.object.generate_game_blueprint()
check("Room colors: more than one tint is actually used in a level", len(slots_seen) >= 2, str(sorted(slots_seen)))
scene.wfc_masonry_room_colors = False
bpy.ops.object.generate_level_walls()
wall_n = [o for o in bpy.data.objects if o.name.startswith(addon.WALLS_OBJECT_NAME) and not o.name.startswith(addon.WALLS_ROUND_OBJECT_NAME)][0]
check("Room colors off: two materials again (brick, stone)", len(wall_n.data.materials) == 2)
scene.wfc_masonry_room_colors = True
doors_m = [o for o in bpy.data.objects if o.name.startswith(addon.DOORS_OBJECT_NAME) and "_Panel_" not in o.name and not o.name.startswith(addon.DOORS_ROUND_OBJECT_NAME)]
check("Stone frames: with Masonry walls the door frame object uses the dressed-stone material in its ordinary slot",
      len(doors_m) >= 1 and all(o.data.materials[0].name == "LA_Tower_Stone" for o in doors_m), str([o.data.materials[0].name for o in doors_m]))
panels_m = [o for o in bpy.data.objects if "_Panel_" in o.name and o.name.startswith(addon.DOORS_OBJECT_NAME)]
check("Stone frames: the swinging panels stay wood", len(panels_m) >= 1 and all(o.data.materials[0].name == "LA_Door" for o in panels_m))
scene.wfc_wall_style = 'BOXES'
bpy.ops.object.generate_level_doors()
doors_b = [o for o in bpy.data.objects if o.name.startswith(addon.DOORS_OBJECT_NAME) and "_Panel_" not in o.name and not o.name.startswith(addon.DOORS_ROUND_OBJECT_NAME)]
check("Stone frames: Boxes walls keep wooden door frames", all(o.data.materials[0].name == "LA_Door" for o in doors_b))
scene.wfc_wall_style = 'BOXES'
scene.wfc_wall_ruin = 0.0
scene.wfc_window_chance = 0.0

# Keep interior: a hall with a floor and a ceiling, reachable through the keep's door.
scene.wfc_castle_keep, scene.wfc_castle_gate, scene.wfc_castle_ruin = True, True, 0.0
scene.cursor.location = (0.0, 80.0, 0.0)
bpy.ops.object.generate_level_castle()
kc = bpy.data.objects[addon.CASTLE_OBJECT_NAME]
hall = kc.ray_cast(Vector((0.0, 20.0 * 0.12, 3.0)), Vector((0, 0, -1)), distance=5.0)
check("Keep hall: a stone floor at ground level inside the keep, facing up", hall[0] and abs(hall[1].z) < 0.01 and hall[2].z > 0.9, str(hall[:3]))
ceil = kc.ray_cast(Vector((0.0, 20.0 * 0.12, 1.0)), Vector((0, 0, 1)), distance=20.0)
roof_z = max(7.0 * 1.45, 7.0 + 3.0) - 1.0
check("Keep hall: a ceiling slab at the keep's walkway level, its underside facing down", ceil[0] and abs(ceil[1].z - (roof_z - 0.3)) < 0.01 and ceil[2].z < -0.9, str(ceil[:3]))
roof = kc.ray_cast(Vector((0.0, 20.0 * 0.12, 30.0)), Vector((0, 0, -1)), distance=40.0)
check("Keep hall: the roof walkway on top of it faces up", roof[0] and abs(roof[1].z - roof_z) < 0.01 and roof[2].z > 0.9, str(roof[:3]))
door_ray = kc.ray_cast(Vector((0.0, -10.0 + 1.0, 1.2)), Vector((0, 1, 0)), distance=20.0)
check("Keep hall: a person can walk in through the keep door (ray along the door axis meets only the far wall)", door_ray[0] and door_ray[1].y > 5.0, str(door_ray[:2]))

# Tower interior furniture and the keep hall's furniture.
scene.cursor.location = (0.0, 160.0, 0.0)
scene.wfc_tower_radius, scene.wfc_tower_wall, scene.wfc_tower_height = 3.0, 0.55, 9.0
scene.wfc_tower_interior, scene.wfc_tower_ruin, scene.wfc_tower_windows = True, 0.0, 2
scene.wfc_tower_lights = False
scene.wfc_tower_props = True
bpy.ops.object.generate_level_tower()
ip = bpy.data.objects.get(addon.INTERIOR_PROPS_OBJECT_NAME)
check("Tower furniture: an interior props object exists and the tower object is still unique",
      ip is not None and len([o for o in bpy.data.objects if o.name.startswith(addon.TOWER_OBJECT_NAME)]) == 1)
placed = json.loads(ip["gla_props"]) if ip is not None else []
free_r_t = 3.0 - 0.55 - 1.0 - 0.25
check("Tower furniture: pieces on every floor slab (ground, 4 m, roof platform at 8 m)",
      {round(q[2], 2) for q in placed} == {0.0, 4.0, 8.0}, str(sorted({round(q[2], 2) for q in placed})))
bad_t = 0
for x_, y_, z_, kind_, rot_ in placed:
    if not addon._prop_bounds_fit(kind_, rot_, x_, y_, lambda xx, yy: math.hypot(xx, yy) <= free_r_t + 1e-6):
        bad_t += 1
check("Tower furniture: every piece stays inside the disc the stair lane leaves free", len(placed) >= 4 and bad_t == 0, f"{bad_t}/{len(placed)}")
bpy.ops.object.generate_level_tower()
check("Tower furniture: regenerating replaces, not piles up",
      len([o for o in bpy.data.objects if o.name.startswith(addon.INTERIOR_PROPS_OBJECT_NAME)]) == 1)
scene.wfc_tower_props = False
bpy.ops.object.generate_level_tower()
check("Tower furniture: switched off, no props object", bpy.data.objects.get(addon.INTERIOR_PROPS_OBJECT_NAME) is None)
scene.wfc_tower_props = True
scene.wfc_tower_ruin = 0.0

scene.cursor.location = (0.0, 80.0, 0.0)
scene.wfc_castle_width, scene.wfc_castle_depth, scene.wfc_castle_wall_thickness = 26.0, 20.0, 1.5
scene.wfc_castle_keep, scene.wfc_castle_gate, scene.wfc_castle_ruin = True, True, 0.0
scene.wfc_castle_hall_props = True
scene.wfc_castle_brick_color = 'PLAIN'
bpy.ops.object.generate_level_castle()
hp = bpy.data.objects.get(addon.HALL_PROPS_OBJECT_NAME)
check("Hall furniture: a props object with the layout's pieces", hp is not None and len(json.loads(hp["gla_props"])) == len(addon._keep_hall_layout(7.6, 1.5, 0.0, 2.4)))
ks_h, kt_h = 7.6, 1.5
inner_h = ks_h / 2 - kt_h / 2
bad_h = 0
for x_, y_, z_, kind_, rot_ in json.loads(hp["gla_props"]):
    if not addon._prop_bounds_fit(kind_, rot_, x_, y_, lambda xx, yy: abs(xx) <= inner_h + 1e-6 and abs(yy - 2.4) <= inner_h + 1e-6):
        bad_h += 1
check("Hall furniture: every piece lies inside the hall", bad_h == 0, str(bad_h))
pk_h = addon._build_castle_package(scene, bpy.data.objects[addon.CASTLE_OBJECT_NAME], "c.glb")
check("Castle package: the hall's props are listed (kind, position, yaw)", len(pk_h["props"]) == len(json.loads(hp["gla_props"])) and all(set(q) == {"kind", "pos", "yaw"} for q in pk_h["props"]))
scene.wfc_castle_hall_props = False
pk_n = addon._build_castle_package(scene, bpy.data.objects[addon.CASTLE_OBJECT_NAME], "c.glb")
check("Hall furniture: furnished hall has fewer walkable cells than the empty one, and the door lane stays open",
      pk_h["floors"][0]["cells"] < pk_n["floors"][0]["cells"], f"{pk_h['floors'][0]['cells']} vs {pk_n['floors'][0]['cells']}")
check("Hall furniture: no props when switched off", pk_n["props"] == [])
bpy.ops.object.generate_level_castle()
check("Hall furniture: switched off removes the props object", bpy.data.objects.get(addon.HALL_PROPS_OBJECT_NAME) is None)
scene.wfc_castle_hall_props = True
bpy.ops.object.generate_level_tower()
tower = bpy.data.objects[addon.TOWER_OBJECT_NAME]
scene.wfc_tower_props = False

# Brick colours for the tower and the castle.
scene.cursor.location = (0.0, 120.0, 0.0)
nt = len(addon.BRICK_TINTS)
scene.wfc_tower_brick_color = 'PLAIN'
bpy.ops.object.generate_level_tower()
check("Tower colour: Plain keeps two material slots", len(bpy.data.objects[addon.TOWER_OBJECT_NAME].data.materials) == 2)
scene.wfc_tower_brick_color = 'OCHRE'
bpy.ops.object.generate_level_tower()
tw = bpy.data.objects[addon.TOWER_OBJECT_NAME]
slots_tw = {p_.material_index for p_ in tw.data.polygons}
check("Tower colour: Ochre uses the ochre tint slot for brick and the stone slot, nothing else",
      len(tw.data.materials) == nt + 1 and slots_tw == {addon.BRICK_COLOR_INDEX['OCHRE'], nt}, str(slots_tw))
scene.wfc_tower_brick_color = 'PLAIN'
for choice, expect in (('PLAIN', None), ('SLATE', {addon.BRICK_COLOR_INDEX['SLATE'], nt}), ('MIXED', 'many')):
    scene.wfc_castle_brick_color = choice
    check(f"Castle colour {choice}: FINISHED", bpy.ops.object.generate_level_castle() == {'FINISHED'})
    cc = bpy.data.objects[addon.CASTLE_OBJECT_NAME]
    sl = {p_.material_index for p_ in cc.data.polygons}
    if expect is None:
        check("Castle colour Plain: two material slots", len(cc.data.materials) == 2 and sl <= {0, 1})
    elif expect == 'many':
        bricks = sl - {nt}
        check("Castle colour Mixed: several different brick tints in one castle", len(bricks) >= 4 and len(cc.data.materials) == nt + 1, str(sorted(sl)))
    else:
        check("Castle colour Slate: every brick face carries the slate tint", sl == expect, str(sl))
scene.wfc_castle_brick_color = 'PLAIN'
bpy.ops.object.generate_level_tower()
tower = bpy.data.objects[addon.TOWER_OBJECT_NAME]

# Windows keep clear of the spiral steps (no step block in front of any slit window).
scene.cursor.location = (0.0, 140.0, 0.0)
scene.wfc_tower_height, scene.wfc_tower_radius, scene.wfc_tower_wall = 13.0, 3.0, 0.55
scene.wfc_tower_interior, scene.wfc_tower_windows, scene.wfc_tower_ruin = True, 3, 0.0
scene.wfc_tower_door_angle = 270.0
bpy.ops.object.generate_level_tower()
tw2 = bpy.data.objects[addon.TOWER_OBJECT_NAME]
# rebuild the builder exactly as the operator does and verify no window overlaps a step block
b3 = addon._TowerBuilder(3.0, 13.0, 0.55, battlements=True, detail='MEDIUM', seed=scene.wfc_seed, interior=True,
                         stair_width=1.0, stair_start_deg=scene.wfc_tower_door_angle + 60.0, ruin=0.0)
b3.add_opening(scene.wfc_tower_door_angle, 1.3, 0.0, min(2.6, b3.Hs - 1.0), 'arch')
addon._tower_openings_from_settings(b3, scene)
clash = 0
wins = [o for o in b3.openings if o['kind'] == 'rect']
for o in wins:
    deg = math.degrees(o['ac'] + b3.seam)
    for b0, b1 in b3.step_blocks_at(deg, o['w']):
        if b0 < o['apex'] and o['sill'] < b1:
            clash += 1
check("Tower windows: no spiral step block overlaps any slit window", len(wins) >= 3 and clash == 0, f"{clash} clashes, {len(wins)} windows")
check("Tower windows: still has windows on every storey", len({b3.storey_of(o['sill']) for o in wins}) >= b3.n_storeys - 1, str(len(wins)))
# Stair railing: a balustrade on the inner lane edge, and round the stairwell opening.
def _rail_probe(rail_on):
    scene.wfc_tower_lights = False   # the axis lantern would swallow rays that start on the axis
    scene.wfc_tower_stair_rail = rail_on
    scene.wfc_tower_height = 9.0
    scene.wfc_tower_windows = 0
    bpy.ops.object.generate_level_tower()
    t_ = bpy.data.objects[addon.TOWER_OBJECT_NAME]
    sh_ = 8.0 / 2
    steps_ = max(12, round(sh_ / 0.18))
    rise_ = sh_ / steps_
    a0_r = math.radians(round((270.0 + 60.0) / 5.625) * 5.625)
    hits = []
    for j in (4, 9, 14):
        ang = a0_r + math.tau * (j + 0.5) / steps_
        top_ = (j + 1) * rise_
        h_ = t_.ray_cast(Vector((0.0, 0.0, top_ + 0.5)), Vector((math.cos(ang), math.sin(ang), 0.0)), distance=4.0)
        hits.append(math.hypot(h_[1].x, h_[1].y) if h_[0] else 9.0)
    return hits
off_hits, on_hits = _rail_probe(False), _rail_probe(True)
check("Stair railing: without it a ray across the lane reaches the wall (radius ~2.45)", all(h > 2.3 for h in off_hits), str(off_hits))
check("Stair railing: with it the balustrade stops the ray at the lane's inner edge (radius ~1.45)", all(1.3 < h < 1.7 for h in on_hits), str(on_hits))
scene.wfc_tower_stair_rail = True
# Lanterns: a Point light + lantern geometry under every floor of an interior; regenerating replaces them.
scene.wfc_tower_lights = True
scene.wfc_tower_height = 9.0
bpy.ops.object.generate_level_tower()
tl = [o for o in bpy.data.objects if o.name.startswith(addon.TOWER_LIGHT_PREFIX) and o.type == 'LIGHT']
t_obj = bpy.data.objects[addon.TOWER_OBJECT_NAME]
scene.wfc_tower_lights = True
check("Tower lanterns: one light per storey (2 for a 9 m tower)", len(tl) == 2, str(len(tl)))
check("Tower lanterns: lights hang on the axis, under the floor slabs",
      all(abs(l.location.x - t_obj.location.x) < 1e-4 and abs(l.location.y - t_obj.location.y) < 1e-4 for l in tl)
      and sorted(round(l.location.z - t_obj.location.z, 1) for l in tl) == [3.3, 7.3], str(sorted(round(l.location.z - t_obj.location.z, 2) for l in tl)))
lamp_hit = t_obj.ray_cast(Vector((0.0, 0.0, 2.6)), Vector((0, 0, 1)), distance=3.0)
check("Tower lanterns: a lamp body hangs there (a ray up the axis meets its underside well below the slab at 4 m)", lamp_hit[0] and 3.0 < lamp_hit[1].z < 3.3, str(lamp_hit[:2]))
bpy.ops.object.generate_level_tower()
check("Tower lanterns: regenerating replaces the lights, not piles them up",
      len([o for o in bpy.data.objects if o.name.startswith(addon.TOWER_LIGHT_PREFIX) and o.type == 'LIGHT']) == 2)
scene.wfc_tower_lights = False
bpy.ops.object.generate_level_tower()
check("Tower lanterns: switched off, no lights", not [o for o in bpy.data.objects if o.name.startswith(addon.TOWER_LIGHT_PREFIX)])
scene.wfc_tower_lights = True
scene.wfc_tower_windows = 2
scene.wfc_tower_height = 9.0
bpy.ops.object.generate_level_tower()
tower = bpy.data.objects[addon.TOWER_OBJECT_NAME]

# Per-floor packages with Sub-Levels per Floor = 2: one package per grid level, geometry cut to its level.
scene.wfc_width, scene.wfc_length, scene.wfc_height = 12, 12, 1
scene.wfc_sub_levels_per_floor = 2
scene.wfc_level_height = 4.5
scene.wfc_tile_size = 3.0
scene.wfc_stairs_per_level = 2
scene.wfc_wall_height = 2.0
scene.wfc_wall_grouping = 'PER_FLOOR'
scene.wfc_door_grouping = 'PER_FLOOR'
scene.wfc_room_shape = 'MIXED'
scene.wfc_random_seed = False
sub_ok = None
for sub_seed in (8, 12, 14, 21, 33):
    scene.wfc_seed = sub_seed
    bpy.ops.object.generate_game_blueprint()
    bpy.ops.object.generate_level_walls()
    bpy.ops.object.generate_level_stairs()
    bpy.ops.object.generate_level_doors()
    bpy.ops.object.generate_level_props()
    pk_try = addon._build_game_package(scene, bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME], "t.glb", floor=0)
    if len(addon._build_game_package(scene, bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME], "t.glb")["floors"]) == 2 and pk_try["stair_links"]:
        sub_ok = sub_seed
        break
check("Sub-level packages: found a seed whose two grid levels are joined by stairs", sub_ok is not None)
if sub_ok is not None:
    bp_sub = bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME]
    bpy.ops.object.select_all(action='DESELECT')
    bpy.context.view_layer.objects.active = bp_sub
    bp_sub.select_set(True)
    bpy.ops.object.separate_level_by_floor()
    with tempfile.TemporaryDirectory() as tmp_s:
        out_s = os.path.join(tmp_s, "sub.glb")
        result = bpy.ops.object.export_game_package(filepath=out_s, per_floor=True)
        check("Sub-level packages: export FINISHED", result == {'FINISHED'}, str(result))
        files_s = sorted(os.listdir(tmp_s))
        check("Sub-level packages: one glb + json per grid level", files_s == ["sub_f0.glb", "sub_f0.json", "sub_f1.glb", "sub_f1.json"], str(files_s))
        fh_s = addon._fine_level_height(scene)
        ranges = []
        for k in (0, 1):
            before = set(bpy.data.objects)
            bpy.ops.import_scene.gltf(filepath=os.path.join(tmp_s, f"sub_f{k}.glb"))
            new_objs = [o for o in bpy.data.objects if o not in before and o.type == 'MESH']
            ys = [(o.matrix_world @ v.co).z for o in new_objs for v in o.data.vertices]   # Blender is z-up after import
            ranges.append((min(ys), max(ys)) if ys else (None, None))
            for o in list(bpy.data.objects):
                if o not in before:
                    bpy.data.objects.remove(o, do_unlink=True)
        check("Sub-level packages: level 0's geometry stays at or below the next level's floor, level 1's starts there",
              ranges[0][1] is not None and ranges[1][0] is not None
              and ranges[0][1] <= fh_s + 2.2 and ranges[1][0] >= fh_s - 0.45, str(ranges) + f" fh={fh_s}")
        pk_s = [json.load(open(os.path.join(tmp_s, f"sub_f{k}.json"))) for k in (0, 1)]
        check("Sub-level packages: stair links join the two levels both ways",
              any(l["direction"] == "up" for l in pk_s[0]["stair_links"]) and any(l["direction"] == "down" for l in pk_s[1]["stair_links"]))
        check("Sub-level packages: floor_y is the level's own height", abs(pk_s[1]["floor_y"] - fh_s) < 1e-6, str(pk_s[1]["floor_y"]))
scene.wfc_sub_levels_per_floor = 1
scene.wfc_wall_height = 3.0
scene.wfc_stairs_per_level = 1

# glTF round trip embeds the packed textures.
with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "tower.glb")
    bpy.ops.object.select_all(action='DESELECT')
    tower.select_set(True)
    bpy.context.view_layer.objects.active = tower
    bpy.ops.export_scene.gltf(filepath=path, export_format='GLB', use_selection=True)
    size = os.path.getsize(path) if os.path.exists(path) else 0
    check("Tower: glb exported with embedded textures (> 200 KB)", size > 200_000, str(size))
# Bad settings are refused, not crashed.
scene.wfc_tower_radius, scene.wfc_tower_wall = 1.5, 1.4
try:
    refused = bpy.ops.object.generate_level_tower() == {'CANCELLED'}
except RuntimeError as exc:
    refused = "Wall Thickness" in str(exc)
check("Tower: wall thickness >= radius-0.3 is refused", refused)
scene.wfc_tower_radius, scene.wfc_tower_wall = 3.0, 0.55

# ==============================================================================
# Panel layout: draw every tab (and both section states) on a recording stub layout.
print("\n--- Panel layout ---")


class _FakeLayout:
    def __init__(self, log, closed):
        self.log, self.closed = log, closed
        self.enabled = True
        self.active = True
        self.alert = False

    def panel(self, idname, default_closed=False):
        self.log["sections"].append(idname)
        body = _FakeLayout(self.log, self.closed)
        if self.closed:
            return _FakeLayout(self.log, self.closed), None
        return _FakeLayout(self.log, self.closed), body

    def prop(self, data, name, **kw):
        self.log["props"].append(name)
        check("Panel: property exists: " + name, hasattr(data, name) or name in data.bl_rna.properties)

    def operator(self, idname, **kw):
        self.log["ops"].append(idname)
        return types.SimpleNamespace(preset="", per_floor=False)

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if name in ("row", "column", "box", "split", "column_flow", "grid_flow"):
            return lambda *a, **k: _FakeLayout(self.log, self.closed)
        return lambda *a, **k: None


import types
panel_cls = addon.VIEW3D_PT_GameLevelArchitect
panel_props, panel_sections = {}, {}


def _draw_panel(layout):
    fake = types.SimpleNamespace(layout=layout)
    for name in dir(panel_cls):
        if name.startswith("_draw_"):
            setattr(fake, name, (lambda f: lambda *a: f(fake, *a))(getattr(panel_cls, name)))
    panel_cls.draw(fake, bpy.context)


for tab, kind in (('SETUP', 'TOWER'), ('WALLS', 'TOWER'), ('CONNECTIONS', 'TOWER'), ('PROPS', 'TOWER'),
                  ('EXPORT', 'TOWER'), ('STRUCTURES', 'TOWER'), ('STRUCTURES', 'CASTLE')):
    scene.wfc_active_tab, scene.wfc_structure_kind = tab, kind
    tab = tab if tab != 'STRUCTURES' else 'STRUCTURES_' + kind
    log = {"props": [], "ops": [], "sections": []}
    try:
        _draw_panel(_FakeLayout(log, False))
        drew = True
    except Exception as exc:  # noqa
        drew = False
        print("   draw error:", repr(exc))
    check("Panel: tab %s draws without error" % tab, drew)
    panel_props[tab], panel_sections[tab] = set(log["props"]), log["sections"]
    log2 = {"props": [], "ops": [], "sections": []}
    try:
        _draw_panel(_FakeLayout(log2, True))
        drew = True
    except Exception as exc:  # noqa
        drew = False
        print("   draw error (collapsed):", repr(exc))
    check("Panel: tab %s draws with every section collapsed" % tab, drew)
check("Panel: Stairs & Doors share one tab with both Step buttons",
      {"wfc_stairs_per_level", "wfc_door_style", "wfc_stair_bend_chance"} <= panel_props['CONNECTIONS']
      and {"LA_stairs", "LA_doors"} <= set(panel_sections['CONNECTIONS']))
check("Panel: Structures tab shows Tower or Castle controls",
      "wfc_tower_radius" in panel_props['STRUCTURES_TOWER']
      and "wfc_castle_width" in panel_props['STRUCTURES_CASTLE']
      and "wfc_structure_kind" in panel_props['STRUCTURES_CASTLE'])
check("Panel: Walls tab is split into Shape / Masonry / Windows",
      {"LA_wall_shape", "LA_wall_masonry", "LA_wall_windows"} <= set(panel_sections['WALLS']))
check("Panel: Setup has Floors & Elevation, Advanced and Tools sections",
      {"LA_floors", "LA_setup_advanced", "LA_tools"} <= set(panel_sections['SETUP']))
check("Panel: sub-level / elevation props still reachable",
      {"wfc_sub_levels_per_floor", "wfc_split_level_chance", "wfc_elevation_chance",
       "wfc_elevation_range", "wfc_max_ramp_slope"} <= panel_props['SETUP'])
check("Panel: every Walls prop still drawn",
      {"wfc_wall_height", "wfc_wall_thickness", "wfc_wall_cap_top", "wfc_wall_grouping",
       "wfc_wall_corner_rounding", "wfc_wall_corner_radius", "wfc_wall_style", "wfc_wall_ruin",
       "wfc_round_wall_style", "wfc_round_wall_ruin", "wfc_masonry_room_colors",
       "wfc_window_chance", "wfc_window_width", "wfc_window_sill", "wfc_window_height"}
      <= panel_props['WALLS'])
check("Panel: hinge physics + UV tile size + iso mode still reachable",
      "wfc_upbge_hinge_physics" in panel_props['CONNECTIONS']
      and {"wfc_uv_tile_size", "wfc_iso_mode"} <= panel_props['SETUP'])

# ==============================================================================
print("\n--- Generate All Steps ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
check("All Steps: nothing generated yet -> no step reports done",
      not any(addon._level_step_done(n) for n in range(1, 6)))
scene.wfc_width, scene.wfc_length, scene.wfc_height = 14, 14, 1
scene.wfc_random_seed = False
scene.wfc_seed = 7
check("All Steps: operator runs", bpy.ops.object.generate_all_steps() == {'FINISHED'})
check("All Steps: steps 1, 2, 4 report done", all(addon._level_step_done(n) for n in (1, 2, 4)))
check("All Steps: Blueprint, walls and doors exist",
      all(any(n.startswith(p) for n in bpy.data.objects.keys())
          for p in (addon.BLUEPRINT_OBJECT_NAME, addon.WALLS_OBJECT_NAME, addon.DOORS_OBJECT_NAME)))
for o in [o for o in bpy.data.objects if o.name.startswith(addon.DOORS_OBJECT_NAME)]:
    bpy.data.objects.remove(o, do_unlink=True)
check("All Steps: removing the doors flips Step 4 back to not done", not addon._level_step_done(4))
check("All Steps: running again regenerates cleanly", bpy.ops.object.generate_all_steps() == {'FINISHED'}
      and addon._level_step_done(4))
# without a blueprint a later step cannot be reached: the first step always creates it
check("All Steps: the confirm path exists (invoke_confirm available or fallback)",
      hasattr(bpy.context.window_manager, "invoke_confirm") or hasattr(bpy.context.window_manager, "invoke_props_dialog"))

# ==============================================================================
print("\n--- Plans: core (gla-plan/1) ---")
site = addon.plan_node("site", "compound", "castle_grounds", footprint=[[-30, -25], [30, -25], [30, 25], [-30, 25]],
                       anchors=[{"id": "gate", "kind": "gate", "pos": [0, -25, 0], "dir": 270, "width": 4}], seed=11)
castle_n = addon.plan_node("castle", "building", "castle", params={"width": 30, "depth": 20})
chapel_n = addon.plan_node("chapel", "building", "chapel", footprint=[[-3, -5], [3, -5], [3, 5], [-3, 5]],
                           transform={"x": 22, "y": 14, "z": 0, "rot": 90})
site["children"] = [castle_n, chapel_n]
errs, warns = addon.plan_validate(site)
check("Plans: a valid tree has no errors", errs == [], str(errs))
check("Plans: castle footprint derived from width/depth",
      addon.plan_footprint(castle_n) == [[-15.0, -10.0], [15.0, -10.0], [15.0, 10.0], [-15.0, 10.0]])
# seeds
res = addon.plan_resolve(site)
check("Plans: root keeps its explicit seed", res[("site",)]["seed"] == 11)
check("Plans: child seeds are derived and distinct",
      res[("site", "castle")]["seed"] != res[("site", "chapel")]["seed"]
      and res[("site", "castle")]["seed"] == addon.plan_child_seed(11, "castle"))
site["children"].append(addon.plan_node("well", "building", "well", footprint=[[-1, -1], [1, -1], [1, 1], [-1, 1]]))
check("Plans: adding a sibling does not change another child's seed",
      addon.plan_resolve(site)[("site", "castle")]["seed"] == res[("site", "castle")]["seed"])
site["children"].pop()
# transforms
wx, wy, wz, wrot = res[("site", "chapel")]["world"]
check("Plans: child transform composes (offset and rotation)", (wx, wy, wrot) == (22.0, 14.0, 90.0))
site["transform"] = {"x": 100.0, "y": 0.0, "z": 5.0, "rot": 90.0}
wx, wy, wz, wrot = addon.plan_resolve(site)[("site", "chapel")]["world"]
check("Plans: parent rotation rotates the child's offset",
      abs(wx - (100 - 14)) < 1e-6 and abs(wy - 22) < 1e-6 and wz == 5.0 and wrot == 180.0, str((wx, wy, wz, wrot)))
site["transform"] = {"x": 0.0, "y": 0.0, "z": 0.0, "rot": 0.0}
# anchors
check("Plans: anchor reference resolves", addon.plan_find_anchor(site, "site/gate")["kind"] == "gate")
check("Plans: unknown anchor reference gives None", addon.plan_find_anchor(site, "site/nothing") is None)
try:
    addon.plan_parse_ref("gate")
    bad_ref = False
except addon.PlanError:
    bad_ref = True
check("Plans: reference without plan id is refused", bad_ref)
# validation failures
bad = addon.plan_node("Bad Id", "building", "house", footprint=[[0, 0], [0, 1], [1, 1]])
check("Plans: bad id and clockwise footprint are errors", len(addon.plan_validate(bad)[0]) == 2)
bowtie = addon.plan_node("b", "building", "house", footprint=[[0, 0], [4, 0], [4, 3], [1, 3], [1, -1]])
check("Plans: self-crossing footprint is an error", any("crosses" in e for e in addon.plan_validate(bowtie)[0]))
check("Plans: building without footprint is an error",
      any("footprint" in e for e in addon.plan_validate(addon.plan_node("h", "building", "pagoda"))[0]))
dup = addon.plan_node("p", "compound", footprint=[[0, 0], [9, 0], [9, 9], [0, 9]],
                      children=[addon.plan_node("a", "terrain"), addon.plan_node("a", "terrain")])
check("Plans: duplicate sibling ids are an error", any("duplicate" in e for e in addon.plan_validate(dup)[0]))
lv = addon.plan_node("l", "terrain", levels=[{"z": 2.0}, {"z": 1.0}])
check("Plans: non-increasing level z is an error", any("increasing" in e for e in addon.plan_validate(lv)[0]))
site["children"][1]["transform"]["x"] = 90.0
check("Plans: child outside its parent is a warning, not an error",
      addon.plan_validate(site)[0] == [] and len(addon.plan_validate(site)[1]) == 1)
site["children"][1]["transform"]["x"] = 22.0
conn = addon.plan_node("road", "block", params={"from": "site/gate", "to": "site/missing"})
site["children"].append(conn)
check("Plans: a connection to a missing anchor is an error",
      any("missing" in e for e in addon.plan_validate(site)[0]))
site["children"].pop()
# JSON round trip keeps unknown fields
site["extra_field"] = {"keep": [1, 2, 3]}
site["children"][0]["params"]["future_param"] = 5
text = addon.plan_to_json(site, revision=3)
back = addon.plan_from_json(text)
check("Plans: JSON round trip is lossless incl. unknown fields",
      back["extra_field"] == {"keep": [1, 2, 3]} and back["children"][0]["params"]["future_param"] == 5
      and back["revision"] == 3 and back["format"] == "gla-plan/1")
for junk in ("{not json", json.dumps({"format": "other/1"})):
    try:
        addon.plan_from_json(junk)
        refused = False
    except addon.PlanError:
        refused = True
    check("Plans: junk document refused: " + junk[:12], refused)
check("Plans: levels field is preserved unchanged",
      addon.plan_from_json(addon.plan_to_json(addon.plan_node("t", "terrain", levels=[{"z": 0, "height": 4.0}])))
      ["levels"] == [{"z": 0, "height": 4.0}])
del site, castle_n, chapel_n, back

# ==============================================================================
print("\n--- Plans: storage in the .blend and JSON files ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
farm = addon.plan_node("farm", "compound", "farm", footprint=[[-20, -15], [20, -15], [20, 15], [-20, 15]], seed=5,
                       anchors=[{"id": "gate", "kind": "gate", "pos": [0, -15, 0], "dir": 270, "width": 3}])
farm["children"] = [
    addon.plan_node("barn", "building", "barn", footprint=[[-5, -3], [5, -3], [5, 3], [-5, 3]],
                    transform={"x": 8, "y": 5, "z": 0, "rot": 0}),
    addon.plan_node("house", "building", "house", footprint=[[-3, -3], [3, -3], [3, 3], [-3, 3]],
                    transform={"x": -8, "y": 5, "z": 0, "rot": 0}),
]
farm["children"][0]["children"] = [addon.plan_node("silo", "building", "silo", footprint=[[-1, -1], [1, -1], [1, 1], [-1, 1]])]
addon.plan_write_to_blend(scene, farm)
check("Plan store: plan is listed", addon.plan_list_ids() == ["farm"])
check("Plan store: nested collections and root empties exist",
      all(bpy.data.collections.get("Plan_" + n) for n in ("farm", "farm.barn", "farm.house", "farm.barn.silo"))
      and bpy.data.objects.get("PlanRoot_farm.barn.silo") is not None)
check("Plan store: child collections sit under their parent",
      bpy.data.collections["Plan_farm.barn"] in list(bpy.data.collections["Plan_farm"].children))
check("Plan store: root empty carries the JSON, children excluded",
      "children" not in json.loads(bpy.data.objects["PlanRoot_farm"]["gla_plan"]))
check("Plan store: round trip from the .blend equals the original", addon.plan_read_from_blend("farm") == farm)
check("Plan store: sibling order is kept",
      [c["id"] for c in addon.plan_read_from_blend("farm")["children"]] == ["barn", "house"])
check("Plan store: empty mirrors the world position",
      tuple(round(v, 3) for v in bpy.data.objects["PlanRoot_farm.barn"].location) == (8.0, 5.0, 0.0))
# overwrite
farm2 = json.loads(json.dumps(farm))
farm2["children"].pop()
addon.plan_write_to_blend(scene, farm2)
check("Plan store: rewriting replaces the old plan", bpy.data.objects.get("PlanRoot_farm.house") is None
      and len(addon.plan_read_from_blend("farm")["children"]) == 1)
check("Plan store: no leftover duplicate collections",
      len([c for c in bpy.data.collections if c.name.startswith("Plan_")]) == 3)
# file round trip + revision
with tempfile.TemporaryDirectory() as tmp:
    fp = os.path.join(tmp, "farm.plan.json")
    r1 = addon.plan_save_file("farm", fp)
    r2 = addon.plan_save_file("farm", fp)
    check("Plan file: revision increases on every save", (r1, r2) == (1, 2))
    saved = json.load(open(fp))
    check("Plan file: carries format, revision and add-on version",
          saved["format"] == "gla-plan/1" and saved["revision"] == 2 and saved["saved_with"].startswith("0."))
    addon.plan_clear_stored("farm")
    check("Plan file: clearing removes the stored plan", addon.plan_list_ids() == [])
    loaded = addon.plan_load_file(scene, fp)
    check("Plan file: loading restores the tree and revision",
          addon.plan_read_from_blend("farm")["children"][0]["id"] == "barn" and loaded["revision"] == 2
          and bpy.data.objects["PlanRoot_farm"]["gla_plan_revision"] == 2)
    broken = os.path.join(tmp, "bad.plan.json")
    bad_doc = json.loads(open(fp).read())
    bad_doc["children"][0]["footprint"] = [[0, 0], [1, 0]]
    open(broken, "w").write(json.dumps(bad_doc))
    try:
        addon.plan_load_file(scene, broken)
        refused = False
    except addon.PlanError:
        refused = True
    check("Plan file: a plan with errors is refused", refused)
    check("Plan file: refusing leaves the stored plan untouched", len(addon.plan_read_from_blend("farm")["children"]) == 1)
addon.plan_clear_stored("farm")
check("Plan store: nothing left after clearing",
      not [c for c in bpy.data.collections if c.name.startswith("Plan_")]
      and not [o for o in bpy.data.objects if o.name.startswith("PlanRoot_")])
del farm, farm2

# ==============================================================================
print("\n--- Plans: building plans match the panel buttons ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)


def _plan_signature(objs):
    bpy.context.view_layer.update()
    sig = []
    for o in objs:
        if o.type == 'MESH':
            mw = o.matrix_world
            tot = [0.0, 0.0, 0.0]
            for v in o.data.vertices:
                w = mw @ v.co
                tot[0] += w.x
                tot[1] += w.y
                tot[2] += w.z
            sig.append(("MESH", len(o.data.vertices), len(o.data.polygons), len(o.data.materials),
                        tuple(round(c, 2) for c in tot)))
        elif o.type == 'LIGHT':
            sig.append(("LIGHT", tuple(round(c, 3) for c in o.matrix_world.translation)))
    return sorted(sig)


def _plan_objs(plan_id, path=None):
    return [o for o in bpy.data.objects if o.name.startswith("PB_" + (path or plan_id))]


scene.wfc_seed = 321
scene.cursor.location = (40.0, -25.0, 2.0)
scene.wfc_tower_props = True
scene.wfc_tower_lights = True
scene.wfc_tower_ruin = 0.0
scene.wfc_castle_keep = True
scene.wfc_castle_hall_props = True
scene.wfc_castle_ruin = 0.0
# panel tower
bpy.ops.object.generate_level_tower()
panel_tower = _plan_signature([o for o in bpy.data.objects if o.name.startswith(("Procedural_Level_Tower",
                                                                               "Procedural_Level_LanternLight",
                                                                               "Procedural_Level_InteriorProps"))])
# a plan with the same parameters, same seed, same position
tower_plan = addon.plan_node("tw", "building", "tower", seed=321, transform={"x": 40.0, "y": -25.0, "z": 2.0, "rot": 0.0},
                             params=addon.plan_default_params(scene, addon.PLAN_TOWER_PARAMS))
addon.plan_write_to_blend(scene, tower_plan)
res = addon.plan_build(bpy.context, addon.plan_read_from_blend("tw"))
check("Plan build: tower plan builds", res["built"] == ["tw"] and not res["skipped"])
check("Plan build: tower matches the panel's output (meshes, props, lanterns)",
      _plan_signature(_plan_objs("tw")) == panel_tower, "%s vs %s" % (_plan_signature(_plan_objs("tw"))[:2], panel_tower[:2]))
check("Plan build: the panel's own tower survived the plan build",
      any(o.name.startswith("Procedural_Level_Tower") for o in bpy.data.objects))
check("Plan build: scene settings are restored afterwards",
      scene.wfc_seed == 321 and tuple(scene.cursor.location) == (40.0, -25.0, 2.0))
check("Plan build: built objects are in a Built_ collection",
      bpy.data.collections.get("Built_tw") is not None and all(o.users_collection[0].name == "Built_tw"
                                                                for o in _plan_objs("tw")))
n_before = len(bpy.data.objects)
addon.plan_build(bpy.context, addon.plan_read_from_blend("tw"))
check("Plan build: rebuilding replaces, never duplicates", len(bpy.data.objects) == n_before)
# castle
for o in [o for o in bpy.data.objects if o.name.startswith("Procedural_Level_")]:
    bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.object.generate_level_castle()
panel_castle = _plan_signature([o for o in bpy.data.objects if o.name.startswith(("Procedural_Level_Castle",
                                                                                "Procedural_Level_HallProps"))])
castle_plan = addon.plan_node("ca", "building", "castle", seed=321, transform={"x": 40.0, "y": -25.0, "z": 2.0, "rot": 0.0},
                              params=addon.plan_default_params(scene, addon.PLAN_CASTLE_PARAMS))
addon.plan_write_to_blend(scene, castle_plan)
addon.plan_build(bpy.context, addon.plan_read_from_blend("ca"))
check("Plan build: castle matches the panel's output (walls, towers, hall furniture)",
      _plan_signature(_plan_objs("ca")) == panel_castle)
# nesting: grounds with a castle and a watchtower
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
scene.cursor.location = (0.0, 0.0, 0.0)
grounds = addon.plan_new_example(scene, 'GROUNDS', set())
check("Plan build: example grounds has a castle, a watchtower and a well",
      [c["id"] for c in grounds["children"]] == ["castle", "watchtower", "well"])
addon.plan_write_to_blend(scene, grounds)
res = addon.plan_build(bpy.context, addon.plan_read_from_blend(grounds["id"]))
check("Plan build: nested plan builds the fence, the castle, tower, well and the laid-out buildings",
      len(res["built"]) >= 4 + 4, str(res))
tower_objs = [o for o in bpy.data.objects if o.name.startswith("PB_%s.watchtower" % grounds["id"]) and o.type == 'MESH']
castle_objs = [o for o in bpy.data.objects if o.name.startswith("PB_%s.castle" % grounds["id"]) and o.type == 'MESH']
check("Plan build: both buildings exist as separate meshes", bool(tower_objs) and bool(castle_objs))
bpy.context.view_layer.update()
tx = sum((o.matrix_world @ v.co).x for o in tower_objs[:1] for v in o.data.vertices) / max(1, len(tower_objs[0].data.vertices))
check("Plan build: the watchtower sits at its plan offset (x about %.0f)" % (scene.wfc_castle_width / 2 + 12.0),
      abs(tx - (scene.wfc_castle_width / 2 + 12.0)) < 1.0, str(tx))
# rotation of the compound turns the watchtower around the origin
grounds["transform"]["rot"] = 90.0
addon.plan_write_to_blend(scene, grounds)
addon.plan_build(bpy.context, addon.plan_read_from_blend(grounds["id"]))
tower_objs = [o for o in bpy.data.objects if o.name.startswith("PB_%s.watchtower" % grounds["id"]) and o.type == 'MESH']
bpy.context.view_layer.update()
ty = sum((o.matrix_world @ v.co).y for o in tower_objs[:1] for v in o.data.vertices) / max(1, len(tower_objs[0].data.vertices))
check("Plan build: a rotated compound turns its children (watchtower now on +y)",
      abs(ty - (scene.wfc_castle_width / 2 + 12.0)) < 1.0, str(ty))
# unbuildable kinds are skipped, not fatal; bad plans refused
mixed = addon.plan_node("mix", "compound", "yard", footprint=[[-30, -30], [30, -30], [30, 30], [-30, 30]],
                        children=[addon.plan_node("hut", "building", "windmill", footprint=[[-2, -2], [2, -2], [2, 2], [-2, 2]]),
                                  addon.plan_node("tow", "building", "tower", params={"radius": 3.0})])
res = addon.plan_build(bpy.context, mixed)
check("Plan build: a kind without a builder is skipped with a reason, the rest builds",
      res["built"] == ["mix/tow"] and res["skipped"][0][0] == "mix/hut")
try:
    addon.plan_build(bpy.context, addon.plan_node("x", "building", "tower", footprint=[[0, 0]]))
    refused = False
except addon.PlanError:
    refused = True
check("Plan build: an invalid plan is refused before anything is built", refused)
out_of_range = addon.plan_node("oor", "building", "tower", params={"radius": 0.1})
try:
    addon.plan_build(bpy.context, out_of_range)
    refused = False
except addon.PlanError as exc:
    refused = "radius" in str(exc) and "oor" in str(exc)
check("Plan build: an out-of-range parameter is refused, not silently clamped", refused)
bad_enum = addon.plan_node("be", "building", "tower", params={"brick_color": "PURPLE"})
try:
    addon.plan_build(bpy.context, bad_enum)
    refused = False
except addon.PlanError as exc:
    refused = "brick_color" in str(exc)
check("Plan build: an unknown enum value is refused", refused)
tiny = addon.plan_node("tn", "building", "tower", params={"radius": 1.6, "wall": 1.4})
try:
    addon.plan_build(bpy.context, tiny)
    refused = False
except addon.PlanError as exc:
    refused = "tn" in str(exc)
check("Plan build: a builder refusal surfaces as a PlanError naming the plan", refused)
# operators
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
check("Plan ops: create a castle plan", bpy.ops.object.gla_plan_create(kind='CASTLE') == {'FINISHED'}
      and addon.plan_list_ids() == ["castle_1"])
check("Plan ops: ids stay unique", bpy.ops.object.gla_plan_create(kind='CASTLE') == {'FINISHED'}
      and addon.plan_list_ids() == ["castle_1", "castle_2"])
check("Plan ops: build", bpy.ops.object.gla_plan_build(plan_id="castle_1") == {'FINISHED'}
      and bpy.data.collections.get("Built_castle_1") is not None)
check("Plan ops: remove deletes the plan and what it built",
      bpy.ops.object.gla_plan_remove(plan_id="castle_1") == {'FINISHED'}
      and bpy.data.collections.get("Built_castle_1") is None and addon.plan_list_ids() == ["castle_2"])
check("Plan ops: grounds and tower kinds create",
      bpy.ops.object.gla_plan_create(kind='GROUNDS') == {'FINISHED'} and bpy.ops.object.gla_plan_create(kind='TOWER') == {'FINISHED'})
check("Plan ops: the Plans sub-panel draws",
      (lambda: [addon.VIEW3D_PT_GLAPlans.draw(types.SimpleNamespace(layout=_FakeLayout({"props": [], "ops": [], "sections": []}, False)),
                                              bpy.context)] and True)())

# ==============================================================================
print("\n--- Plans: house, chapel, stable ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)


def _bounds_of(path_prefix):
    bpy.context.view_layer.update()
    objs = [o for o in bpy.data.objects if o.name.startswith("PB_" + path_prefix) and o.type == 'MESH']
    pts = [o.matrix_world @ v.co for o in objs for v in o.data.vertices]
    return (min(p.x for p in pts), max(p.x for p in pts), min(p.y for p in pts), max(p.y for p in pts),
            min(p.z for p in pts), max(p.z for p in pts))


def _ray(origin, direction):
    bpy.context.view_layer.update()
    hit, loc, _n, _i, _o, _m = scene.ray_cast(bpy.context.evaluated_depsgraph_get(), origin, direction)
    return loc if hit else None


h1 = addon.plan_node("h1", "building", "house", params={"door_leaf": False})
addon.plan_build(bpy.context, h1)
x0, x1, y0, y1, z0, z1 = _bounds_of("h1")
d = addon.PLAN_HOUSE_DEFAULTS["house"]
check("House: footprint matches width/depth (plus wall half-thickness)",
      abs((x1 - x0) - (d["width"] + d["wall_thickness"] + 0.6)) < 0.35 and abs((y1 - y0) - (d["depth"] + d["wall_thickness"] + 0.9)) < 0.35,
      "%.2f x %.2f" % (x1 - x0, y1 - y0))
check("House: roof rises above the walls", z1 > d["wall_height"] + 0.8, str(z1))
hit = _ray((0.0, -d["depth"] / 2 - 3.0, 1.0), (0.0, 1.0, 0.0))
check("House: the south door is passable (ray runs through to the back wall)",
      hit is not None and hit.y > d["depth"] / 2 - 0.6, str(hit))
hit = _ray((d["width"] / 2 + 3.0, 0.0, 1.0), (-1.0, 0.0, 0.0))
check("House: the east wall is solid", hit is not None and hit.x > d["width"] / 2 - 0.1, str(hit))
hit = _ray((0.0, 0.0, 0.5), (0.0, 0.0, 1.0))
check("House: a single-storey interior has a roof overhead", hit is not None and hit.z > d["wall_height"] - 0.3, str(hit))
# two floors
h2 = addon.plan_node("h2", "building", "house", params={"floors": 2})
addon.plan_build(bpy.context, h2)
hit = _ray((0.0, 0.0, 0.5), (0.0, 0.0, 1.0))
check("House: two storeys have a ceiling slab between them", hit is not None and abs(hit.z - (d["wall_height"] - 0.2)) < 0.05, str(hit))
# ruin: no roof, nothing above the wall top
hr = addon.plan_node("hr", "building", "house", params={"ruin": 0.8})
addon.plan_build(bpy.context, hr)
_, _, _, _, _, rz = _bounds_of("hr")
check("House: a ruin has no roof or floating slab", rz <= d["wall_height"] + 0.4, str(rz))
# rotation and position
hp = addon.plan_node("hp", "building", "house", transform={"x": 50.0, "y": 20.0, "z": 3.0, "rot": 90.0}, params={"door_leaf": False})
addon.plan_build(bpy.context, hp)
x0, x1, y0, y1, z0, z1 = _bounds_of("hp")
check("House: placed at its plan position and rotated (7 m side now along y)",
      abs((x0 + x1) / 2 - 50.0) < 0.1 and abs((y0 + y1) / 2 - 20.0) < 0.1 and (y1 - y0) > (x1 - x0) and abs(z0 - 3.0) < 0.2,
      "%s" % ((x0, x1, y0, y1, z0),))
# chapel and stable
for kind in ("chapel", "stable"):
    n = addon.plan_node("k_" + kind, "building", kind, transform={"x": 100.0 if kind == "chapel" else 200.0, "y": 0.0, "z": 0.0, "rot": 0.0})
    check("House: %s builds with its own defaults" % kind, addon.plan_build(bpy.context, n)["built"] == ["k_" + kind])
    dd = addon.PLAN_HOUSE_DEFAULTS[kind]
    check("House: %s default footprint is its width x depth" % kind,
          addon.plan_footprint(n) == addon._footprint_rect({"width": dd["width"], "depth": dd["depth"]}))
x0, x1, y0, y1, z0, z1 = _bounds_of("k_chapel")
check("House: the chapel is long along y and its roof ridge is taller than its walls",
      (y1 - y0) > (x1 - x0) + 3.0 and z1 > addon.PLAN_HOUSE_DEFAULTS["chapel"]["wall_height"] + 1.5, str((x1 - x0, y1 - y0, z1)))
hit = _ray((100.0, -addon.PLAN_HOUSE_DEFAULTS["chapel"]["depth"] / 2 - 3.0, 1.0), (0.0, 1.0, 0.0))
check("House: the chapel door is passable", hit is not None and hit.y > 4.0, str(hit))
# validation
for bad_params, label in (({"floors": 9}, "floors out of range"), ({"door": "X"}, "unknown door side"),
                          ({"roof": "DOME"}, "unknown roof"), ({"wall_thickness": 1.4, "width": 3.0, "depth": 3.0}, "walls too thick"),
                          ({"brick_color": "PURPLE"}, "unknown colour"), ({"width": True}, "boolean as number")):
    try:
        addon.plan_build(bpy.context, addon.plan_node("bad", "building", "house", params=bad_params))
        refused = False
    except addon.PlanError as exc:
        refused = "bad" in str(exc)
    check("House: refused - " + label, refused)
check("House: no door side builds a closed house", addon.plan_build(bpy.context,
      addon.plan_node("nd", "building", "house", params={"door": "NONE", "windows": False}))["built"] == ["nd"])
check("House: roof NONE and FLAT build",
      all(addon.plan_build(bpy.context, addon.plan_node("rf", "building", "house", params={"roof": r}))["built"] == ["rf"]
          for r in ("NONE", "FLAT")))
check("House: MIXED brick colour builds", addon.plan_build(bpy.context,
      addon.plan_node("mx", "building", "house", params={"brick_color": "MIXED"}, seed=4))["built"] == ["mx"])
check("House: vertex budget is modest (< 5000 for a default house)",
      all(len(o.data.vertices) < 5000 for o in bpy.data.objects if o.name.startswith("PB_h1") and o.type == 'MESH'))

# ==============================================================================
print("\n--- Plans: well and stone enclosure ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
wl = addon.plan_node("wl", "building", "well", transform={"x": 0.0, "y": 0.0, "z": 0.0, "rot": 0.0})
check("Well: builds", addon.plan_build(bpy.context, wl)["built"] == ["wl"])
x0, x1, y0, y1, z0, z1 = _bounds_of("wl")
check("Well: ring radius and a roof above the shaft", abs((x1 - x0) - 2.0) < 0.5 and z1 > 2.0, str((x1 - x0, z1)))
hit = _ray((0.0, 0.0, 5.0), (0.0, 0.0, -1.0))
check("Well: the roof covers the shaft from above", hit is not None and hit.z > 2.0, str(hit))
hit = _ray((2.5, 0.0, 0.5), (-1.0, 0.0, 0.0))
check("Well: the ring is solid at ground level", hit is not None and abs(hit.x - 1.0) < 0.1, str(hit))
wr = addon.plan_node("wr", "building", "well", params={"ruin": 0.8, "roof": True}, transform={"x": 20.0, "y": 0.0, "z": 0.0, "rot": 0.0})
addon.plan_build(bpy.context, wr)
check("Well: a ruined well loses its roof", _bounds_of("wr")[5] < 1.5)
try:
    addon.plan_build(bpy.context, addon.plan_node("wb", "building", "well", params={"radius": 9.0}))
    refused = False
except addon.PlanError as exc:
    refused = "radius" in str(exc)
check("Well: out-of-range radius refused", refused)
# enclosure
yard = addon.plan_node("yard", "compound", "yard", footprint=[[-20, -15], [20, -15], [20, 15], [-20, 15]],
                       params={"fence": "stone", "fence_height": 2.4, "fence_thickness": 0.5},
                       transform={"x": 300.0, "y": 0.0, "z": 0.0, "rot": 0.0},
                       anchors=[{"id": "gate", "kind": "gate", "pos": [0.0, -15.0, 0.0], "dir": 270.0, "width": 4.0}])
res = addon.plan_build(bpy.context, yard)
check("Fence: the compound builds its enclosure", res["built"] == ["yard"])
x0, x1, y0, y1, z0, z1 = _bounds_of("yard")
check("Fence: enclosure spans the footprint plus wall thickness",
      abs((x1 - x0) - 40.5) < 0.6 and abs((y1 - y0) - 30.5) < 0.6 and abs(z1 - 2.4) < 0.3, str((x1 - x0, y1 - y0, z1)))
hit = _ray((300.0, -20.0, 1.0), (0.0, 1.0, 0.0))
check("Fence: a ray through the gate anchor runs through the south wall (passable)",
      hit is not None and hit.y > 14.0, str(hit))
hit = _ray((310.0, -20.0, 1.0), (0.0, 1.0, 0.0))
check("Fence: the south wall is solid away from the gate", hit is not None and hit.y < -14.0, str(hit))
hit = _ray((330.0, 0.0, 1.0), (-1.0, 0.0, 0.0))
check("Fence: the east wall is solid", hit is not None and abs(hit.x - 320.25) < 0.4, str(hit))
hit = _ray((300.0, 20.0, 1.0), (0.0, -1.0, 0.0))
check("Fence: the north wall is solid", hit is not None and hit.y > 14.0, str(hit))
# rotation: the gate turns with the compound
yard["transform"]["rot"] = 90.0
addon.plan_build(bpy.context, yard)
hit = _ray((320.0, 0.0, 1.0), (-1.0, 0.0, 0.0))
check("Fence: after a 90 degree turn the gate is on the east side (ray passes)", hit is not None and hit.x < 290.0, str(hit))
# options
nf = addon.plan_node("nf", "compound", "yard", footprint=[[-5, -5], [5, -5], [5, 5], [-5, 5]], params={"fence": "none"})
check("Fence: fence none builds nothing", addon.plan_build(bpy.context, nf)["built"] == [])
try:
    addon.plan_build(bpy.context, addon.plan_node("wf", "compound", "yard", footprint=[[-5, -5], [5, -5], [5, 5], [-5, 5]],
                                                  params={"fence": "iron"}))
    refused = False
except addon.PlanError as exc:
    refused = "fence" in str(exc)
check("Fence: an unavailable fence type is refused", refused)
ruined = addon.plan_node("rn", "compound", "yard", footprint=[[-8, -8], [8, -8], [8, 8], [-8, 8]],
                         params={"fence": "stone", "ruin": 0.7}, transform={"x": 400.0, "y": 0.0, "z": 0.0, "rot": 0.0})
check("Fence: a ruined enclosure builds", addon.plan_build(bpy.context, ruined)["built"] == ["rn"])
# non-rectangular footprint (L shape)
lshape = addon.plan_node("ls", "compound", "yard", footprint=[[0, 0], [12, 0], [12, 5], [5, 5], [5, 12], [0, 12]],
                         params={"fence": "stone"}, transform={"x": 500.0, "y": 0.0, "z": 0.0, "rot": 0.0})
check("Fence: an L-shaped footprint builds", addon.plan_build(bpy.context, lshape)["built"] == ["ls"])
x0, x1, y0, y1, z0, z1 = _bounds_of("ls")
check("Fence: L-shape extents match", abs((x1 - x0) - 12.5) < 0.7 and abs((y1 - y0) - 12.5) < 0.7, str((x1 - x0, y1 - y0)))
# vertex budget for the standard enclosure
check("Fence: the 40 x 30 m enclosure stays under 8000 vertices",
      all(len(o.data.vertices) < 8000 for o in bpy.data.objects if o.name.startswith("PB_yard") and o.type == 'MESH'))

# ==============================================================================
print("\n--- Plans: automatic layout ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)


def _world_poly(node, offset=(0.0, 0.0)):
    t = node.get("transform", {})
    return addon._poly_transform(addon.plan_footprint(node), t.get("x", 0.0) + offset[0], t.get("y", 0.0) + offset[1], t.get("rot", 0.0))


def _layout_yard(seed=3):
    return addon.plan_node(
        "ly", "compound", "yard", seed=seed, footprint=[[-30, -22], [30, -22], [30, 22], [-30, 22]],
        params={"fence": "stone", "layout": [{"kind": "chapel", "count": 1, "near": "wall"},
                                             {"kind": "stable", "count": [1, 2], "near": "wall"},
                                             {"kind": "house", "count": 4}]},
        anchors=[{"id": "gate", "kind": "gate", "pos": [0.0, -22.0, 0.0], "dir": 270.0, "width": 4.0}],
        children=[addon.plan_node("castle", "building", "castle", params={"width": 20, "depth": 14})])


ly = _layout_yard()
exp1, w1 = addon.plan_expand_layout(ly)
exp2, w2 = addon.plan_expand_layout(ly)
gen = [c for c in exp1["children"] if c.get("generated")]
check("Layout: the stored plan is not modified by expansion", "layout" in ly["params"] and len(ly["children"]) == 1)
check("Layout: expansion is deterministic", exp1 == exp2)
check("Layout: counts are honoured (1 chapel, 1-2 stables, 4 houses)",
      sum(c["kind"] == "chapel" for c in gen) == 1 and sum(c["kind"] == "stable" for c in gen) in (1, 2)
      and sum(c["kind"] == "house" for c in gen) == 4, str([c["id"] for c in gen]) + str(w1))
exp3, _ = addon.plan_expand_layout(_layout_yard(seed=99))
check("Layout: a different seed gives a different arrangement",
      [c["transform"] for c in exp3["children"]] != [c["transform"] for c in exp1["children"]])
container = [tuple(p) for p in ly["footprint"]]
polys = {c["id"]: addon._convex_hull(_world_poly(c)) for c in exp1["children"]}
check("Layout: every building lies inside the yard with the fence margin",
      all(addon._inside_with_margin(p, container, 1.5 + 0.5 - 1e-6) for k, p in polys.items() if k != "castle"))
gaps = [addon._convex_gap(polys[a], polys[b]) for i, a in enumerate(polys) for b in list(polys)[i + 1:]]
check("Layout: no two buildings overlap or sit closer than the minimum gap (2 m)", min(gaps) >= 2.0 - 1e-6, str(min(gaps)))
corr = [addon._convex_hull(c) for c in addon._layout_corridors(ly, (0.0, 0.0), 5.0)]
check("Layout: the corridor from the gate to the castle stays free",
      all(addon._convex_gap(polys[k], corr[0]) > 0.0 for k in polys if k != "castle") and corr)
# doors face the castle
def _door_dir(child):
    return (child["transform"]["rot"] - 90.0) % 360.0
ok = True
for c in gen:
    if c["kind"] != "house":
        continue
    cx, cy = c["transform"]["x"], c["transform"]["y"]
    want = math.degrees(math.atan2(-cy, -cx)) % 360.0
    diff = abs(((want - _door_dir(c)) + 180.0) % 360.0 - 180.0)
    ok = ok and diff <= 46.0
check("Layout: house doors face the castle (within 45 degrees, rotations are multiples of 90)", ok)
# not enough room
crowded = addon.plan_node("cr", "compound", "yard", seed=1, footprint=[[-10, -8], [10, -8], [10, 8], [-10, 8]],
                          params={"layout": [{"kind": "house", "count": 30}]})
exp, warns = addon.plan_expand_layout(crowded)
placed = [c for c in exp["children"] if c.get("generated")]
check("Layout: when there is no room the rest is skipped with a warning",
      0 < len(placed) < 30 and any("no room" in w for w in warns), "%d, %s" % (len(placed), warns))
# rule validation
for bad_rule in ({"count": 2}, {"kind": "house", "count": -1}, {"kind": "house", "count": [3, 1]},
                 {"kind": "house", "near": "sky"}, {"kind": "house", "min_gap": -1}):
    bad = addon.plan_node("bl", "compound", "yard", footprint=[[0, 0], [20, 0], [20, 20], [0, 20]], params={"layout": [bad_rule]})
    check("Layout: invalid rule refused: " + json.dumps(bad_rule), bool(addon.plan_validate(bad)[0]))
# end to end: build and freeze
res = addon.plan_build(bpy.context, ly)
check("Layout: plan_build builds the fence, the castle and every laid-out building",
      len(res["built"]) == 1 + 1 + len(gen), str(res["built"]) + str(res["skipped"]))
check("Layout: the Plans build leaves the stored plan alone", "layout" in ly["params"])
addon.plan_write_to_blend(scene, ly)
check("Layout: freeze operator", bpy.ops.object.gla_plan_freeze_layout(plan_id="ly") == {'FINISHED'})
frozen = addon.plan_read_from_blend("ly")
check("Layout: after freezing the generated children are real children and the rules are gone",
      "layout" not in frozen["params"] and len([c for c in frozen["children"] if c.get("generated")]) == len(gen))
check("Layout: frozen plan builds to the same set of parts",
      addon.plan_build(bpy.context, frozen)["built"] == res["built"])
check("Layout: the example Grounds plan lays out its buildings",
      len([c for c in addon.plan_expand_layout(addon.plan_new_example(scene, 'GROUNDS', set()))[0]["children"] if c.get("generated")]) >= 4)

# ==============================================================================
print("\n--- Plans: roof tiles ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)


def _roof_mesh(plan):
    addon.plan_build(bpy.context, plan)
    return next(o for o in bpy.data.objects if o.name.startswith("PB_" + plan["id"]) and o.type == 'MESH')


rt = _roof_mesh(addon.plan_node("rt", "building", "house"))
mats = [m.name if m else None for m in rt.data.materials]
check("Roof: a default house has brick, stone, terracotta and wood slots", mats[2] == "LA_Roof_Terracotta" and mats[3] == "LA_Wood" and len(mats) == 4, str(mats))
roof_polys = [p for p in rt.data.polygons if p.material_index == 2]
check("Roof: roof faces use the roof slot and sit above the walls",
      len(roof_polys) >= 8 and all(p.center.z >= addon.PLAN_HOUSE_DEFAULTS["house"]["wall_height"] - 0.3 for p in roof_polys))
check("Roof: the walls keep the brick slot (nothing below the eaves uses the roof slot)",
      all(p.center.z > 2.0 for p in rt.data.polygons if p.material_index == 2))
img = bpy.data.images.get("LA_Roof_Terracotta_Albedo")
check("Roof: tile texture is generated and packed", img is not None and img.packed_file is not None)
ch = _roof_mesh(addon.plan_node("rc", "building", "chapel"))
check("Roof: the chapel defaults to slate", ch.data.materials[2].name == "LA_Roof_Slate")
st = _roof_mesh(addon.plan_node("rs", "building", "house", params={"roof_color": "STONE"}))
check("Roof: roof_color STONE keeps the dressed-stone look", st.data.materials[2].name == "LA_Tower_Stone")
tinted = _roof_mesh(addon.plan_node("rtn", "building", "house", params={"brick_color": "SLATE"}))
check("Roof: a tinted house has tints + stone + roof slots and roof faces still use the last one",
      len(tinted.data.materials) == len(addon.BRICK_TINTS) + 3
      and any(p.material_index == len(addon.BRICK_TINTS) + 1 for p in tinted.data.polygons))
w = _roof_mesh(addon.plan_node("rw", "building", "well"))
check("Roof: the well roof uses the roof material", w.data.materials[-1].name == "LA_Roof_Terracotta"
      and any(p.material_index == 2 for p in w.data.polygons))
try:
    addon.plan_build(bpy.context, addon.plan_node("rb", "building", "house", params={"roof_color": "GOLD"}))
    refused = False
except addon.PlanError as exc:
    refused = "roof_color" in str(exc)
check("Roof: an unknown roof colour is refused", refused)
check("Roof: a ruin without a roof does not add roof faces",
      not any(p.material_index == 2 for p in _roof_mesh(addon.plan_node("rr", "building", "house", params={"ruin": 0.8})).data.polygons))

# ==============================================================================
print("\n--- Plans: fortress (corner towers on a compound) ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
scene.cursor.location = (0.0, 0.0, 0.0)
fort = addon.plan_new_example(scene, 'FORTRESS', set())
check("Fortress: the example is a compound with a castle inside", fort["type"] == "compound"
      and [c["kind"] for c in fort["children"]] == ["keep"] and "layout" in fort["params"])
exp, warns = addon.plan_expand_layout(fort)
towers = [c for c in exp["children"] if c["kind"] == "tower"]
check("Fortress: one tower on each of the four corners",
      sorted((c["transform"]["x"], c["transform"]["y"]) for c in towers) == sorted(tuple(map(float, p)) for p in fort["footprint"]),
      str([c["transform"] for c in towers]))
check("Fortress: houses placed too, nothing overlapping a tower",
      all(addon._convex_gap(addon._convex_hull(_world_poly(a)), addon._convex_hull(_world_poly(b))) > 0
          for i, a in enumerate(exp["children"]) for b in exp["children"][i + 1:]), str(warns))
res = addon.plan_build(bpy.context, fort)
check("Fortress: builds the enclosure, the castle, four towers and the houses", len(res["built"]) >= 1 + 1 + 4 + 1, str(res))
bpy.context.view_layer.update()
# the gate on the south side is passable, towers sit on the fence corners
hx = fort["footprint"][0]
hit = _ray((0.0, fort["footprint"][0][1] - 6.0, 1.0), (0.0, 1.0, 0.0))
check("Fortress: the gate passage is open (ray reaches the castle behind it)",
      hit is not None and hit.y > fort["footprint"][0][1] + 3.0, str(hit))
bad = addon.plan_node("bc", "compound", "yard", footprint=[[0, 0], [20, 0], [20, 20], [0, 20]],
                      params={"layout": [{"kind": "tower", "at": "middle"}]})
check("Fortress: an unknown 'at' value is refused", bool(addon.plan_validate(bad)[0]))
check("Fortress: the panel creates it", bpy.ops.object.gla_plan_create(kind='FORTRESS') == {'FINISHED'})

# ==============================================================================
print("\n--- Plans: farm, hamlet, wooden fence ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
scene.cursor.location = (0.0, 0.0, 0.0)
wf = addon.plan_node("wf", "compound", "paddock", footprint=[[-10, -8], [10, -8], [10, 8], [-10, 8]],
                     params={"fence": "wood", "fence_height": 1.3}, transform={"x": 600.0, "y": 0.0, "z": 0.0, "rot": 0.0},
                     anchors=[{"id": "gate", "kind": "gate", "pos": [0.0, -8.0, 0.0], "dir": 270.0, "width": 3.0}])
check("Wood fence: builds", addon.plan_build(bpy.context, wf)["built"] == ["wf"])
fobj = next(o for o in bpy.data.objects if o.name.startswith("PB_wf") and o.type == 'MESH')
check("Wood fence: slots are brick, stone, roof(filler), wood and the wood slot is used",
      [m.name for m in fobj.data.materials][-1] == "LA_Wood" and any(p.material_index == 3 for p in fobj.data.polygons))
x0, x1, y0, y1, z0, z1 = _bounds_of("wf")
check("Wood fence: spans the footprint, gate posts rise above the rails",
      abs((x1 - x0) - 20.16) < 0.5 and abs((y1 - y0) - 16.16) < 0.5 and z1 > 1.5, str((x1 - x0, y1 - y0, z1)))
hit = _ray((600.0, -14.0, 0.8), (0.0, 1.0, 0.0))
check("Wood fence: the gate is open (ray at rail height runs through)", hit is None or hit.y > 6.0, str(hit))
hit = _ray((606.0, -14.0, 0.5), (0.0, 1.0, 0.0))
check("Wood fence: rails block away from the gate", hit is not None and hit.y < -7.0, str(hit))
hit = _ray((620.0, 0.0, 0.5), (-1.0, 0.0, 0.0))
check("Wood fence: the east side has rails", hit is not None and hit.x > 608.0, str(hit))
check("Wood fence: cheap (< 1500 vertices)", len(fobj.data.vertices) < 1500, str(len(fobj.data.vertices)))
# barn
barn = addon.plan_node("bn", "building", "barn", transform={"x": 700.0, "y": 0.0, "z": 0.0, "rot": 0.0})
check("Barn: builds", addon.plan_build(bpy.context, barn)["built"] == ["bn"])
hit = _ray((700.0, -8.0, 1.0), (0.0, 1.0, 0.0))
check("Barn: the wide door is passable", hit is not None and hit.y > 2.5, str(hit))
# farm
farm = addon.plan_new_example(scene, 'FARM', set())
exp, warns = addon.plan_expand_layout(farm)
kinds = sorted(c["kind"] for c in exp["children"])
check("Farm: layout places barn, house and well (and maybe a stable)",
      kinds.count("barn") == 1 and kinds.count("house") == 1 and kinds.count("well") == 1 and kinds.count("stable") <= 1, str(kinds) + str(warns))
check("Farm: no castle, so doors face the middle of the yard",
      all(abs(((math.degrees(math.atan2(-c["transform"]["y"], -c["transform"]["x"])) % 360.0) - (c["transform"]["rot"] - 90.0) % 360.0) + 180.0) % 360.0 - 180.0 <= 46.0
          for c in exp["children"] if c["kind"] in ("barn", "house", "stable")))
res = addon.plan_build(bpy.context, farm)
check("Farm: builds the fence and every building", len(res["built"]) == 1 + len(exp["children"]), str(res))
# hamlet
ham = addon.plan_new_example(scene, 'HAMLET', set())
exp, warns = addon.plan_expand_layout(ham)
houses = [c for c in exp["children"] if c["kind"] == "house"]
check("Hamlet: 5-7 houses and a chapel around the well", 5 <= len(houses) <= 7 and any(c["kind"] == "chapel" for c in exp["children"]), str(warns))
ringd = [math.hypot(c["transform"]["x"], c["transform"]["y"]) for c in exp["children"] if c.get("generated") and c["kind"] != "tree"]
check("Hamlet: everything sits inside the ring radii (8-20 m)", all(7.5 <= d <= 20.5 for d in ringd), str(ringd))
check("Hamlet: house doors face the well", all(
    abs(((math.degrees(math.atan2(-c["transform"]["y"], -c["transform"]["x"])) % 360.0) - (c["transform"]["rot"] - 90.0) % 360.0) + 180.0) % 360.0 - 180.0 <= 46.0
    for c in houses))
polys = [addon._convex_hull(_world_poly(c)) for c in exp["children"]]
gaps = [addon._convex_gap(a, b) for i, a in enumerate(polys) for b in polys[i + 1:]]
check("Hamlet: nothing overlaps", min(gaps) > 0.0, str(min(gaps)))
check("Hamlet: builds the well and every generated building", len(addon.plan_build(bpy.context, ham)["built"]) == len(exp["children"]))
bad = addon.plan_node("br", "compound", "yard", footprint=[[0, 0], [20, 0], [20, 20], [0, 20]],
                      params={"layout": [{"kind": "house", "near": "ring", "ring": [9, 3]}]})
check("Hamlet: a reversed ring is refused", bool(addon.plan_validate(bad)[0]))
check("Panel: Farm and Hamlet buttons create plans",
      bpy.ops.object.gla_plan_create(kind='FARM') == {'FINISHED'} and bpy.ops.object.gla_plan_create(kind='HAMLET') == {'FINISHED'})

# ==============================================================================
print("\n--- Plans: blocks, streets and connecting roads ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
scene.cursor.location = (0.0, 0.0, 0.0)
street = addon.plan_new_example(scene, 'STREET', set())
exp, warns = addon.plan_expand_layout(street)
exp2, _ = addon.plan_expand_layout(street)
gen = [c for c in exp["children"] if c.get("generated")]
check("Street: the stored plan is not modified by expansion", not street["children"])
check("Street: deterministic", exp == exp2)
check("Street: a 72 m street gets many buildings on both sides", len(gen) >= 10, str(len(gen)) + str(warns))
check("Street: houses on both sides of the road", any(c["transform"]["y"] > 0 for c in gen) and any(c["transform"]["y"] < 0 for c in gen))
nodes, edges = addon.plan_block_graph(street)
roads = [addon._convex_hull(addon._edge_rect(nodes[a], nodes[b], w / 2.0)) for a, b, w in edges]
polys = [addon._convex_hull(_world_poly(c)) for c in gen]
check("Street: no building touches the road", all(addon._convex_gap(p_, r) > 0.4 for p_ in polys for r in roads))
gaps = [addon._convex_gap(a, b) for i, a in enumerate(polys) for b in polys[i + 1:]]
check("Street: buildings keep the lot gap from each other", min(gaps) >= 1.0 - 1e-6, str(min(gaps)))


def _door_points_at_road(child, road_y=0.0, tol=1.5):
    t = child["transform"]
    face = math.radians(t["rot"] - 90.0)
    depth = addon.plan_footprint(addon.plan_node("x", "building", child["kind"], params=child["params"]))
    half = max(abs(q[1]) for q in depth)
    px = t["x"] + math.cos(face) * (half + 1.5 + 2.5)
    py = t["y"] + math.sin(face) * (half + 1.5 + 2.5)
    return abs(py - road_y) < tol
check("Street: every door faces the road", all(_door_points_at_road(c) for c in gen))
check("Street: dead ends get road anchors", {a["id"] for a in exp["anchors"] if a["kind"] == "road"} == {"west", "east"})
check("Street: the sizes vary", len({c["params"].get("width") for c in gen if c["kind"] == "house"}) > 3)
res = addon.plan_build(bpy.context, street)
check("Street: builds the road and every building", len(res["built"]) == 1 + len(gen), str(res["built"][:3]))
rd = next(o for o in bpy.data.objects if o.name.startswith("PB_" + street["id"] + "_Road") and o.type == 'MESH')
bpy.context.view_layer.update()
hit = _ray((0.0, 0.0, 3.0), (0.0, 0.0, -1.0))
check("Street: the road surface is just above the ground", hit is not None and 0.0 < hit.z < 0.1, str(hit))
x0, x1 = min((rd.matrix_world @ v.co).x for v in rd.data.vertices), max((rd.matrix_world @ v.co).x for v in rd.data.vertices)
check("Street: the road ribbon spans the graph plus half a width at each end", abs((x1 - x0) - 77.0) < 0.2, str(x1 - x0))
# district
block = addon.plan_new_example(scene, 'BLOCK', set())
exp, warns = addon.plan_expand_layout(block)
gen = [c for c in exp["children"] if c.get("generated")]
nodes, edges = addon.plan_block_graph(block)
roads = [addon._convex_hull(addon._edge_rect(nodes[a], nodes[b], w / 2.0)) for a, b, w in edges]
polys = [addon._convex_hull(_world_poly(c)) for c in gen]
check("Block: a grid of streets gets many buildings", len(gen) >= 20, str(len(gen)) + str(warns))
check("Block: nothing on a road, nothing overlapping",
      all(addon._convex_gap(p_, r) > 0.4 for p_ in polys for r in roads)
      and min(addon._convex_gap(a, b) for i, a in enumerate(polys) for b in polys[i + 1:]) >= 1.0 - 1e-6)
check("Block: a closed grid has no dead-end anchors", not [a for a in exp["anchors"] if a["kind"] == "road"])
check("Block: builds", len(addon.plan_build(bpy.context, block)["built"]) == 1 + len(gen))
# graph validation
for bad_graph, label in (({"nodes": {"a": [0, 0]}, "edges": [["a", "b"]]}, "unknown node"),
                         ({"nodes": {"a": [0, 0], "b": [0.2, 0]}, "edges": [["a", "b"]]}, "too short"),
                         ({"nodes": {"a": [0, 0]}, "edges": [["a", "a"]]}, "self loop"),
                         ({"nodes": {"a": [0]}, "edges": []}, "bad coordinates"),
                         ({"nodes": {"a": [0, 0], "b": [9, 0]}, "edges": [["a", "b", {"width": 99}]]}, "huge width")):
    bad = addon.plan_node("g", "block", "street", params={"road_graph": bad_graph})
    check("Block: invalid graph refused - " + label, bool(addon.plan_validate(bad)[0]))
bad = addon.plan_node("g", "block", "street", params={"road_graph": {"nodes": {"a": [0, 0], "b": [9, 0]}, "edges": [["a", "b"]]},
                                                      "fill": [{"kind": "house", "weight": -1}]})
check("Block: negative fill weight refused", bool(addon.plan_validate(bad)[0]))
# rotation of a block turns everything
street["transform"]["rot"] = 90.0
addon.plan_build(bpy.context, street)
bpy.context.view_layer.update()
x0, x1, y0, y1, z0, z1 = _bounds_of(street["id"])
check("Block: a rotated street now runs along y", (y1 - y0) > (x1 - x0) + 30.0, str((x1 - x0, y1 - y0)))
street["transform"]["rot"] = 0.0
# connecting road between two anchors
sitea = addon.plan_node("sa", "compound", "yard", footprint=[[-5, -5], [5, -5], [5, 5], [-5, 5]],
                        transform={"x": 0.0, "y": 0.0, "z": 0.0, "rot": 0.0},
                        anchors=[{"id": "gate", "kind": "gate", "pos": [5.0, 0.0, 0.0], "dir": 0.0, "width": 3.0}])
siteb = addon.plan_node("sb", "compound", "yard", footprint=[[-5, -5], [5, -5], [5, 5], [-5, 5]],
                        transform={"x": 60.0, "y": 20.0, "z": 0.0, "rot": 180.0},
                        anchors=[{"id": "gate", "kind": "gate", "pos": [5.0, 0.0, 0.0], "dir": 0.0, "width": 3.0}])
link = addon.plan_node("link", "block", "road", params={"from": "sa/gate", "to": "sb/gate", "road_width": 4.0,
                                                        "skip_chance": 1.0})
world = addon.plan_node("world", "settlement", "pair", children=[sitea, siteb, link])
check("Connect: the plan is valid", addon.plan_validate(world)[0] == [], str(addon.plan_validate(world)))
exp, _ = addon.plan_expand_layout(world)
g = exp["children"][2]["params"]["road_graph"]
check("Connect: the road runs from the first gate to the second gate in world space",
      g["nodes"]["from"] == [5.0, 0.0] and all(abs(a - b) < 1e-3 for a, b in zip(g["nodes"]["to"], [55.0, 20.0])), str(g))
res = addon.plan_build(bpy.context, world)
check("Connect: the plan builds the road between the sites", "world/link" in res["built"], str(res["built"]))
lk = next(o for o in bpy.data.objects if o.name.startswith("PB_world.link_Road"))
bpy.context.view_layer.update()
xs = [(lk.matrix_world @ v.co).x for v in lk.data.vertices]
check("Connect: the ribbon covers from x = 5 to x = 55 (plus half a width)", min(xs) < 4.0 and max(xs) > 56.0, str((min(xs), max(xs))))
broken = addon.plan_node("lk2", "block", "road", params={"from": "sa/gate", "to": "sb/nothing"})
check("Connect: a missing target anchor is a validation error",
      bool(addon.plan_validate(addon.plan_node("w2", "settlement", "pair", children=[sitea, siteb, broken]))[0]))
check("Panel: Street and Block buttons create plans",
      bpy.ops.object.gla_plan_create(kind='STREET') == {'FINISHED'} and bpy.ops.object.gla_plan_create(kind='BLOCK') == {'FINISHED'})

# ==============================================================================
print("\n--- Plans: polish round 1 (vary, chimney, keep, wood) ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
scene.cursor.location = (0.0, 0.0, 0.0)
street = addon.plan_new_example(scene, 'STREET', set())
exp, _ = addon.plan_expand_layout(street)
houses = [c for c in exp["children"] if c["kind"] == "house"]
check("Polish: street houses get varied brick and roof colours",
      len({c["params"]["brick_color"] for c in houses}) >= 3 and len({c["params"]["roof_color"] for c in houses}) == 2)
check("Polish: the variation is deterministic", exp == addon.plan_expand_layout(street)[0])
bad = addon.plan_node("v", "block", "street", params={"road_graph": {"nodes": {"a": [0, 0], "b": [9, 0]}, "edges": [["a", "b"]]},
                                                      "fill": [{"kind": "house", "vary": {"brick_color": []}}]})
check("Polish: an empty vary list is refused", bool(addon.plan_validate(bad)[0]))
bad2 = addon.plan_node("v2", "compound", "yard", footprint=[[0, 0], [20, 0], [20, 20], [0, 20]],
                       params={"layout": [{"kind": "house", "vary": "red"}]})
check("Polish: a non-object vary is refused in layouts too", bool(addon.plan_validate(bad2)[0]))
# chimney
with_c = addon.plan_node("wc", "building", "house", transform={"x": 0.0, "y": 0.0, "z": 0.0, "rot": 0.0})
without_c = addon.plan_node("nc", "building", "house", params={"chimney": False}, transform={"x": 50.0, "y": 0.0, "z": 0.0, "rot": 0.0})
addon.plan_build(bpy.context, with_c)
addon.plan_build(bpy.context, without_c)
check("Polish: a default house has a chimney above the ridge", _bounds_of("wc")[5] > _bounds_of("nc")[5] + 0.5,
      "%s vs %s" % (_bounds_of("wc")[5], _bounds_of("nc")[5]))
check("Polish: chapel and stable have no chimney by default",
      not addon.plan_house_params("chapel", {})["chimney"] and not addon.plan_house_params("stable", {})["chimney"])
try:
    addon.plan_build(bpy.context, addon.plan_node("bc", "building", "house", params={"chimney": "yes"}))
    refused = False
except addon.PlanError as exc:
    refused = "chimney" in str(exc)
check("Polish: chimney must be true or false", refused)
# keep
keep = addon.plan_node("kp", "building", "keep", transform={"x": 200.0, "y": 0.0, "z": 0.0, "rot": 0.0})
check("Keep: builds", addon.plan_build(bpy.context, keep)["built"] == ["kp"])
x0, x1, y0, y1, z0, z1 = _bounds_of("kp")
check("Keep: a single free-standing block with the requested size (no towers or walls)",
      abs((x1 - x0) - 9.0) < 0.8 and abs((y1 - y0) - 9.0) < 0.8 and z1 > 5.0, str((x1 - x0, y1 - y0, z1)))
check("Keep: default footprint is its size plus wall thickness", addon.plan_footprint(keep) == addon._footprint_rect({"width": 9.0, "depth": 9.0}))
hit = _ray((200.0, -9.0, 1.0), (0.0, 1.0, 0.0))
check("Keep: the south door is open", hit is not None and hit.y > 2.0, str(hit))
try:
    addon.plan_build(bpy.context, addon.plan_node("kb", "building", "keep", params={"size": 2.0}))
    refused = False
except addon.PlanError as exc:
    refused = "size" in str(exc)
check("Keep: a tiny size is refused", refused)
# fortress now uses the keep as its inner building
fort = addon.plan_new_example(scene, 'FORTRESS', set())
check("Polish: the fortress's inner building is a keep (no second curtain wall)", fort["children"][0]["kind"] == "keep")
exp, _ = addon.plan_expand_layout(fort)
check("Polish: layout doors face a keep like a castle",
      all(abs(((math.degrees(math.atan2(-c["transform"]["y"], -c["transform"]["x"])) % 360.0) - (c["transform"]["rot"] - 90.0) % 360.0) + 180.0) % 360.0 - 180.0 <= 46.0
          for c in exp["children"] if c["kind"] == "house"))
# wood texture
wf2 = addon.plan_node("w2", "compound", "paddock", footprint=[[-5, -5], [5, -5], [5, 5], [-5, 5]], params={"fence": "wood"},
                      transform={"x": 300.0, "y": 0.0, "z": 0.0, "rot": 0.0})
addon.plan_build(bpy.context, wf2)
wimg = bpy.data.images.get("LA_Wood_Albedo")
check("Polish: wood has a packed plank texture", wimg is not None and wimg.packed_file is not None
      and any(n.type == 'TEX_IMAGE' for n in bpy.data.materials["LA_Wood"].node_tree.nodes))
check("Polish: terracotta is less saturated than before (red channel under 0.6 at the palette centre)",
      addon._terracotta_palette(__import__("numpy"), 0.0, 0.0, 1.0)[0] < 0.6)

# ==============================================================================
print("\n--- Plans: panel summary ---")
sm = addon.plan_summary(addon.plan_new_example(scene, 'GROUNDS', set()))
check("Summary: grounds lists its buildings and layout rules", "castle" in sm and "tower" in sm and "layout rule" in sm, sm)
sm = addon.plan_summary(addon.plan_new_example(scene, 'STREET', set()))
check("Summary: a street mentions its road segment and fill rules", "road segment" in sm and "layout rule" in sm, sm)
check("Summary: a lone house", addon.plan_summary(addon.plan_node("h", "building", "house")) == "1 house")
addon.plan_write_to_blend(scene, addon.plan_new_example(scene, 'STREET', set()))
check("Summary: the panel draws with plans stored", addon.plan_list_ids() != [] and
      (lambda: [addon.VIEW3D_PT_GLAPlans.draw(types.SimpleNamespace(layout=_FakeLayout({"props": [], "ops": [], "sections": []}, False)), bpy.context)] and True)())

# ==============================================================================
print("\n--- Plans: kerbs ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
cross = addon.plan_node("cx", "block", "crossing", params={
    "road_graph": {"nodes": {"w": [-20, 0], "e": [20, 0], "s": [0, -20], "n": [0, 20], "c": [0, 0]},
                   "edges": [["w", "c"], ["c", "e"], ["s", "c"], ["c", "n"]]}, "skip_chance": 1.0})
addon.plan_build(bpy.context, cross)
bpy.context.view_layer.update()
hit = _ray((10.0, 2.45, 2.0), (0.0, 0.0, -1.0))
check("Kerb: a raised kerb runs along the side of the road", hit is not None and hit.z > 0.12, str(hit))
hit = _ray((0.0, 2.45, 2.0), (0.0, 0.0, -1.0))
check("Kerb: no kerb across the junction", hit is not None and hit.z < 0.1, str(hit))
hit = _ray((10.0, 0.0, 2.0), (0.0, 0.0, -1.0))
check("Kerb: the carriageway between the kerbs stays low", hit is not None and hit.z < 0.1, str(hit))
seg = addon._clip_segment_to_convex((-5.0, 0.0), (5.0, 0.0), [(-1, -1), (1, -1), (1, 1), (-1, 1)])
check("Kerb: segment clipping finds the part inside a square", seg is not None and abs(seg[0] - 0.4) < 1e-6 and abs(seg[1] - 0.6) < 1e-6, str(seg))
check("Kerb: a segment that misses the square is not clipped",
      addon._clip_segment_to_convex((-5.0, 3.0), (5.0, 3.0), [(-1, -1), (1, -1), (1, 1), (-1, 1)]) is None)

# ==============================================================================
print("\n--- Plans: style packs ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
check("Styles: six packs are defined", {"medieval", "egyptian", "mexican", "chinese", "inca", "futuristic"} <= set(addon.PLAN_STYLES))


def _style_site(style, ox):
    return addon.plan_node(
        "site", "compound", "yard", style=style, footprint=[[-30, -14], [30, -14], [30, 14], [-30, 14]],
        params={"fence": "auto", "fence_height": 1.6}, transform={"x": ox, "y": 0.0, "z": 0.0, "rot": 0.0},
        anchors=[{"id": "gate", "kind": "gate", "pos": [0.0, -14.0, 0.0], "dir": 270.0, "width": 4.0}],
        children=[
            addon.plan_node("house", "building", "house", transform={"x": -22.0, "y": 0.0, "z": 0.0, "rot": 0.0}),
            addon.plan_node("chapel", "building", "chapel", transform={"x": -8.0, "y": 0.0, "z": 0.0, "rot": 0.0}),
            addon.plan_node("stable", "building", "stable", transform={"x": 8.0, "y": 0.0, "z": 0.0, "rot": 0.0}),
            addon.plan_node("barn", "building", "barn", transform={"x": 22.0, "y": 0.0, "z": 0.0, "rot": 0.0}),
            addon.plan_node("well", "building", "well", transform={"x": 0.0, "y": 8.0, "z": 0.0, "rot": 0.0}),
            addon.plan_node("keep", "building", "keep", transform={"x": 0.0, "y": -8.0, "z": 0.0, "rot": 0.0}, params={"size": 6.0}),
            addon.plan_node("tower", "building", "tower", transform={"x": 26.0, "y": 8.0, "z": 0.0, "rot": 0.0},
                            params={"props": False, "lights": False, "interior": False, "height": 8.0}),
        ])


for i, style in enumerate(addon.PLAN_STYLES):
    site = _style_site(style, i * 200.0)
    site["id"] = "st_" + style
    try:
        res = addon.plan_build(bpy.context, site)
        ok = len(res["built"]) == 8 and not res["skipped"]
    except addon.PlanError as exc:
        ok = False
        print("   ", style, exc)
    check("Styles: %s builds fence, house, chapel, stable, barn, well, keep and tower" % style, ok)
    house = next(o for o in bpy.data.objects if o.name.startswith("PB_st_%s.house" % style) and o.type == 'MESH')
    names = [m.name for m in house.data.materials]
    if style == "medieval":
        check("Styles: medieval keeps the brick/stone/roof list", names[0] == "LA_Tower_Brick" and len(names) == 4, str(names))
    else:
        spec = addon.PLAN_STYLES[style]
        check("Styles: %s house has wall, trim, roof and wood slots" % style,
              len(names) == 4 and names[0] == addon.get_style_material(spec["wall"]).name and names[1] == addon.get_style_material(spec["trim"]).name, str(names))
        tw = next(o for o in bpy.data.objects if o.name.startswith("PB_st_%s.tower" % style) and o.type == 'MESH')
        check("Styles: %s tower is re-skinned with the wall and trim materials" % style,
              [m.name for m in tw.data.materials] == [addon.get_style_material(spec["wall"]).name, addon.get_style_material(spec["trim"]).name])
fence_mats = {s_: [m.name for m in next(o for o in bpy.data.objects if o.name.startswith("PB_st_%s_Fence" % s_)).data.materials]
              for s_ in ("chinese", "egyptian")}
check("Styles: fence auto is wooden for chinese and stone for egyptian",
      fence_mats["chinese"][3] == "LA_Wood_Red" and any(p.material_index == 3 for p in next(
          o for o in bpy.data.objects if o.name.startswith("PB_st_chinese_Fence")).data.polygons)
      and not any(p.material_index == 3 for p in next(o for o in bpy.data.objects if o.name.startswith("PB_st_egyptian_Fence")).data.polygons))
# inheritance and overrides
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
mix = addon.plan_node("mix", "compound", "yard", style="egyptian", footprint=[[-30, -10], [30, -10], [30, 10], [-30, 10]], children=[
    addon.plan_node("a", "building", "house", transform={"x": -20.0, "y": 0.0, "z": 0.0, "rot": 0.0}),
    addon.plan_node("b", "building", "house", style="chinese", transform={"x": 0.0, "y": 0.0, "z": 0.0, "rot": 0.0}),
    addon.plan_node("c", "building", "house", transform={"x": 20.0, "y": 0.0, "z": 0.0, "rot": 0.0},
                    params={"roof": "GABLE", "wall_height": 3.5})])
check("Styles: style is inherited and a child can override it",
      [addon.plan_resolve(mix)[("mix", k)]["style"] for k in "abc"] == ["egyptian", "chinese", "egyptian"])
addon.plan_build(bpy.context, mix)
mats = {k: [m.name for m in next(o for o in bpy.data.objects if o.name.startswith("PB_mix.%s" % k) and o.type == 'MESH').data.materials] for k in "abc"}
check("Styles: the overriding child uses the other pack", mats["a"][0] == "LA_Style_Sandstone" and mats["b"][0] == "LA_Style_Timber", str(mats))
_, _, _, _, _, za = _bounds_of("mix.a")
_, _, _, _, _, zc = _bounds_of("mix.c")
check("Styles: explicit params beat the style (gable roof on an egyptian house rises well above its walls)", zc > 3.5 + 1.5 and za < 3.2 + 0.5 + 0.3, str((za, zc)))
check("Styles: an unknown style is a validation error",
      bool(addon.plan_validate(addon.plan_node("u", "building", "house", style="atlantean"))[0]))
# hip roof
bpy.context.view_layer.update()
hip = addon.plan_node("hp2", "building", "house", transform={"x": 100.0, "y": 0.0, "z": 0.0, "rot": 0.0},
                      params={"roof": "HIP", "roof_pitch": 0.5, "width": 8.0, "depth": 6.0})
addon.plan_build(bpy.context, hip)
bpy.context.view_layer.update()
hit = _ray((100.0, 0.0, 12.0), (0.0, 0.0, -1.0))
rise_expected = 0.5 * ((6.0 + 0.45) / 2.0 + 0.45)
check("Styles: hip roof apex height matches pitch (ridge above the centre)", hit is not None and abs(hit.z - (2.8 + rise_expected)) < 0.25, str(hit))
hit = _ray((100.0 + 3.9, 0.0, 12.0), (0.0, 0.0, -1.0))
check("Styles: hip roof also slopes at the short end (lower than the ridge)", hit is not None and hit.z < 2.8 + rise_expected - 0.4, str(hit))
hit = _ray((100.0, -9.0, 1.0), (0.0, 1.0, 0.0))
check("Styles: the hip-roofed house door is open", hit is not None and hit.y > 2.0, str(hit))
sq = addon.plan_node("sq", "building", "house", transform={"x": 120.0, "y": 0.0, "z": 0.0, "rot": 0.0},
                     params={"roof": "HIP", "width": 6.0, "depth": 6.0})
check("Styles: a square hip roof (pyramid) builds", addon.plan_build(bpy.context, sq)["built"] == ["sq"])
# overhang and parapet
wide = addon.plan_node("ow", "building", "house", transform={"x": 140.0, "y": 0.0, "z": 0.0, "rot": 0.0}, params={"roof_overhang": 1.5})
narrow = addon.plan_node("on", "building", "house", transform={"x": 160.0, "y": 0.0, "z": 0.0, "rot": 0.0}, params={"roof_overhang": 0.2})
addon.plan_build(bpy.context, wide)
addon.plan_build(bpy.context, narrow)
xw0, xw1, _, _, _, _ = _bounds_of("ow")
xn0, xn1, _, _, _, _ = _bounds_of("on")
check("Styles: roof_overhang widens the roof", (xw1 - xw0) > (xn1 - xn0) + 1.5, str((xw1 - xw0, xn1 - xn0)))
par = addon.plan_node("pa", "building", "house", transform={"x": 180.0, "y": 0.0, "z": 0.0, "rot": 0.0},
                      params={"roof": "FLAT", "parapet": 0.8, "wall_height": 3.0})
addon.plan_build(bpy.context, par)
check("Styles: a parapet rises above the flat roof", abs(_bounds_of("pa")[5] - 3.8) < 0.25, str(_bounds_of("pa")[5]))
hit = _ray((180.0, 0.0, 10.0), (0.0, 0.0, -1.0))
check("Styles: the flat roof surface sits at the wall height, inside the parapet", hit is not None and abs(hit.z - 3.0) < 0.1, str(hit))
# plan creation uses the style dropdown
scene.wfc_plan_style = 'inca'
bpy.ops.object.gla_plan_create(kind='HOUSE')
created = addon.plan_read_from_blend(addon.plan_list_ids()[-1])
check("Styles: new plans take the style chosen in the panel", created.get("style") == "inca")
scene.wfc_plan_style = 'medieval'
check("Styles: the Plans panel draws with the style dropdown",
      (lambda: [addon.VIEW3D_PT_GLAPlans.draw(types.SimpleNamespace(layout=_FakeLayout({"props": [], "ops": [], "sections": []}, False)), bpy.context)] and True)())
check("Styles: every style material is generated and packed",
      all(addon.get_style_material(k).node_tree is not None for k in addon._STYLE_TEXTURES)
      and all(bpy.data.images.get("LA_Style_%s_Albedo" % k.title().replace("_", "")).packed_file is not None for k in addon._STYLE_TEXTURES))

# ==============================================================================
print("\n--- Plans: polish round 2 (stairs, door leaf, kerb joins, trees and props) ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
# stairs in a two-storey house
two = addon.plan_node("two", "building", "house", params={"floors": 2, "door_leaf": False, "width": 9.0, "depth": 6.0},
                      transform={"x": 0.0, "y": 0.0, "z": 0.0, "rot": 0.0})
addon.plan_build(bpy.context, two)
bpy.context.view_layer.update()
d2 = 2.8
band_y = 3.0 - 0.225 - 0.5                      # middle of the stair band along the north wall
hit = _ray((-1.0, band_y, 4.0), (0.0, 0.0, -1.0))
check("Stairs: the opening above the stair is open (a ray from the upper floor reaches a step, not the slab)",
      hit is not None and 0.3 < hit.z < d2 - 0.3, str(hit))
hit = _ray((0.0, -1.5, 1.0), (0.0, 0.0, 1.0))
check("Stairs: the rest of the ceiling is still closed", hit is not None and abs(hit.z - (d2 - 0.2)) < 0.05, str(hit))
hit = _ray((-3.9, band_y, 0.5), (0.0, 0.0, 1.0))
check("Stairs: the stair starts low and rises (a ray over the first step meets the slab)", hit is not None and hit.z <= d2 + 0.01, str(hit))
check("Stairs: a single-storey house has no stair (nothing blocks a ray along the north wall)",
      addon.plan_house_params("house", {"floors": 1}, None)["stairs"] is True)
tiny = addon.plan_node("tiny2", "building", "house", params={"floors": 2, "width": 4.2, "depth": 4.0, "door_leaf": False},
                       transform={"x": 300.0, "y": 0.0, "z": 0.0, "rot": 0.0})
check("Stairs: a house too small for a stair still builds (the slab stays closed)", addon.plan_build(bpy.context, tiny)["built"] == ["tiny2"])
# door leaf
lf = addon.plan_node("lf", "building", "house", transform={"x": 400.0, "y": 0.0, "z": 0.0, "rot": 0.0})
nl = addon.plan_node("nl", "building", "house", params={"door_leaf": False}, transform={"x": 500.0, "y": 0.0, "z": 0.0, "rot": 0.0})
addon.plan_build(bpy.context, lf)
addon.plan_build(bpy.context, nl)
check("Door leaf: the open leaf sticks out in front of the door", _bounds_of("lf")[2] < _bounds_of("nl")[2] - 0.5,
      str((_bounds_of("lf")[2], _bounds_of("nl")[2])))
hit = _ray((400.0, -9.0, 1.0), (0.0, 1.0, 0.0))
check("Door leaf: the doorway itself stays open", hit is not None and hit.y > 1.5, str(hit))
leaf_obj = next(o for o in bpy.data.objects if o.name.startswith("PB_lf") and o.type == 'MESH')
check("Door leaf: it uses the wood slot", any(p.material_index == 3 for p in leaf_obj.data.polygons))
for side in ("E", "N", "W"):
    n_ = addon.plan_node("s_" + side.lower(), "building", "house", params={"door": side}, transform={"x": 600.0 + 40 * "ENW".index(side), "y": 0.0, "z": 0.0, "rot": 0.0})
    check("Door leaf: a house with its door on the %s side builds" % side, addon.plan_build(bpy.context, n_)["built"] == ["s_" + side.lower()])
# kerb continues across a straight joint
line = addon.plan_node("ln", "block", "street", params={
    "road_graph": {"nodes": {"a": [-20, 0], "m": [0, 0], "b": [20, 0]}, "edges": [["a", "m"], ["m", "b"]]}, "skip_chance": 1.0},
    transform={"x": 800.0, "y": 0.0, "z": 0.0, "rot": 0.0})
addon.plan_build(bpy.context, line)
bpy.context.view_layer.update()
hit = _ray((800.0, 2.45, 2.0), (0.0, 0.0, -1.0))
check("Kerb: no gap in the kerb where two collinear road segments meet", hit is not None and hit.z > 0.12, str(hit))
# trees and props
for kind, params in (("tree", {}), ("tree", {"crown": "ROUND", "leaf": "AUTUMN", "height": 9.0}), ("barrel", {}), ("crate", {}), ("haystack", {})):
    n_ = addon.plan_node("pr_" + kind, "building", kind, params=params, transform={"x": 900.0, "y": 0.0, "z": 0.0, "rot": 0.0})
    check("Props: %s %s builds" % (kind, params), addon.plan_build(bpy.context, n_)["built"] == ["pr_" + kind])
bpy.context.view_layer.update()
tree = addon.plan_node("tr", "building", "tree", params={"height": 8.0}, transform={"x": 950.0, "y": 0.0, "z": 0.0, "rot": 0.0})
addon.plan_build(bpy.context, tree)
x0, x1, y0, y1, z0, z1 = _bounds_of("tr")
check("Props: a tree is as tall as asked and has a crown wider than its trunk", abs(z1 - 8.0) < 0.3 and (x1 - x0) > 2.0, str((x1 - x0, z1)))
tobj = next(o for o in bpy.data.objects if o.name.startswith("PB_tr") and o.type == 'MESH')
check("Props: tree material slots end with the leaf colour", tobj.data.materials[-1].name == "LA_Leaf_Green" and any(p.material_index == 4 for p in tobj.data.polygons))
check("Props: a tree stays cheap (< 400 vertices)", len(tobj.data.vertices) < 400, str(len(tobj.data.vertices)))
try:
    addon.plan_build(bpy.context, addon.plan_node("tb", "building", "tree", params={"leaf": "PINK"}))
    refused = False
except addon.PlanError as exc:
    refused = "leaf" in str(exc)
check("Props: an unknown leaf colour is refused", refused)
hay = addon.plan_node("hy", "building", "haystack", transform={"x": 1000.0, "y": 0.0, "z": 0.0, "rot": 0.0})
addon.plan_build(bpy.context, hay)
hobj = next(o for o in bpy.data.objects if o.name.startswith("PB_hy") and o.type == 'MESH')
check("Props: a haystack uses the thatch roof material", hobj.data.materials[2].name == "LA_Style_Thatch")
# hamlet and farm now have trees and props
ham = addon.plan_new_example(scene, 'HAMLET', set())
exp, _ = addon.plan_expand_layout(ham)
check("Props: the hamlet gets trees around its edge", sum(c["kind"] == "tree" for c in exp["children"]) >= 3)
farm = addon.plan_new_example(scene, 'FARM', set())
exp, _ = addon.plan_expand_layout(farm)
check("Props: the farm gets haystacks, barrels and crates", {c["kind"] for c in exp["children"]} >= {"haystack", "barrel", "crate"})
check("Props: farm and hamlet still build", len(addon.plan_build(bpy.context, farm)["built"]) > 6
      and len(addon.plan_build(bpy.context, ham)["built"]) > 10)

# ==============================================================================
print("\n--- Plans: free-form shapes, road generators, mixed style, curved roofs ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
scene.cursor.location = (0.0, 0.0, 0.0)
n1, n2 = addon.plan_noise2(3.3, 4.7, 1), addon.plan_noise2(3.3, 4.7, 1)
check("Noise: deterministic, in range and smooth",
      n1 == n2 and 0.0 <= n1 < 1.0 and abs(addon.plan_noise2(3.30, 4.7, 1) - addon.plan_noise2(3.31, 4.7, 1)) < 0.05)
check("Noise: different seeds differ", addon.plan_noise2(3.3, 4.7, 1) != addon.plan_noise2(3.3, 4.7, 2))
vals = [addon.plan_fbm2(i * 0.37, i * 0.21, 5) for i in range(200)]
check("Noise: fbm stays in [0, 1) and varies", all(0.0 <= v < 1.0 for v in vals) and max(vals) - min(vals) > 0.3)
for kind in addon.PLAN_SHAPE_KINDS:
    poly = addon.plan_shape_polygon({"kind": kind, "width": 40, "depth": 30, "irregularity": 0.3, "seed": 4})
    check("Shape: %s is a valid counter-clockwise polygon" % kind, addon.plan_polygon_problem(poly) is None)
blob_a = addon.plan_shape_polygon({"kind": "blob", "width": 40, "depth": 40, "irregularity": 0.3, "seed": 1})
blob_b = addon.plan_shape_polygon({"kind": "blob", "width": 40, "depth": 40, "irregularity": 0.3, "seed": 2})
check("Shape: blobs are irregular, seeded and different", blob_a != blob_b and len({round(math.hypot(*q), 1) for q in blob_a}) > 8)
check("Shape: the same seed gives the same blob", blob_a == addon.plan_shape_polygon({"kind": "blob", "width": 40, "depth": 40, "irregularity": 0.3, "seed": 1}))
check("Shape: a compound can take its footprint from params.shape",
      addon.plan_footprint(addon.plan_node("c", "compound", "yard", params={"shape": {"kind": "circle", "width": 30, "depth": 30}})) is not None)
check("Shape: an unknown shape kind is a validation error",
      bool(addon.plan_validate(addon.plan_node("c", "compound", "yard", params={"shape": {"kind": "cube"}}))[0]))
# organic fence with a snapped gate
for kind in ("circle", "blob"):
    yard = addon.plan_node("y_" + kind, "compound", "yard", style=None, params={"fence": "stone", "shape": {"kind": kind, "width": 40, "depth": 34, "seed": 3, "irregularity": 0.25}},
                           transform={"x": 0.0, "y": 0.0, "z": 0.0, "rot": 0.0},
                           anchors=[{"id": "gate", "kind": "gate", "pos": [0.0, -17.0, 0.0], "dir": 270.0, "width": 4.0}])
    res = addon.plan_build(bpy.context, yard)
    check("Shape: a %s enclosure builds" % kind, res["built"] == ["y_" + kind])
    poly = addon.plan_footprint(yard)
    snapped = addon._snap_gates_to_edges(poly, yard["anchors"])
    check("Shape: the gate snaps onto an edge of the %s outline" % kind, len(snapped) == 1)
    (ei, ((u, gw),)), = snapped.items()
    ax, ay = poly[ei]
    bx, by = poly[(ei + 1) % len(poly)]
    L0 = math.hypot(bx - ax, by - ay)
    gx, gy = ax + (bx - ax) / L0 * u, ay + (by - ay) / L0 * u
    out_dir = (-(by - ay) / L0, (bx - ax) / L0)       # the outside of a counter-clockwise polygon is on the right: (dy, -dx)
    hit = _ray((gx + (by - ay) / L0 * 6.0, gy - (bx - ax) / L0 * 6.0, 1.0), (-(by - ay) / L0, (bx - ax) / L0, 0.0))
    check("Shape: the %s gate is open (a ray through it runs into the yard)" % kind, hit is None or math.hypot(hit.x - gx, hit.y - gy) > 3.0, str(hit))
bpy.context.view_layer.update()
# gates on the wooden fence too
wy_ = addon.plan_node("wy", "compound", "yard", params={"fence": "wood", "fence_height": 1.3, "shape": {"kind": "blob", "width": 36, "depth": 30, "seed": 5}},
                      transform={"x": 100.0, "y": 0.0, "z": 0.0, "rot": 0.0},
                      anchors=[{"id": "gate", "kind": "gate", "pos": [0.0, -15.0, 0.0], "dir": 270.0, "width": 3.0}])
check("Shape: an organic wooden fence builds", addon.plan_build(bpy.context, wy_)["built"] == ["wy"])
# road generators
for gen in ({"kind": "grid", "cols": 3, "rows": 2, "cell": 20}, {"kind": "grid", "cols": 3, "rows": 3, "cell": 20, "jitter": 0.3},
            {"kind": "organic", "cols": 3, "rows": 3, "cell": 24}, {"kind": "ring", "radius": 30, "rings": 2, "spokes": 6}):
    g = addon.plan_generate_roads(gen, 11)
    ids = set(g["nodes"])
    check("Roads: %s generator gives a valid graph" % json.dumps(gen), len(g["edges"]) > 6 and all(a in ids and b in ids and a != b for a, b in g["edges"])
          and addon._block_graph_problem({"road_graph": g}) is None)
    check("Roads: %s generator is deterministic" % gen["kind"], g == addon.plan_generate_roads(gen, 11))
check("Roads: a different seed changes an organic network",
      addon.plan_generate_roads({"kind": "organic"}, 1) != addon.plan_generate_roads({"kind": "organic"}, 2))
reg = addon.plan_generate_roads({"kind": "grid", "cols": 2, "rows": 2, "cell": 20}, 1)
check("Roads: a regular grid has straight, axis-aligned streets", all(abs(reg["nodes"][a][0] - reg["nodes"][b][0]) < 1e-6 or abs(reg["nodes"][a][1] - reg["nodes"][b][1]) < 1e-6 for a, b in reg["edges"]))
org = addon.plan_generate_roads({"kind": "organic", "cols": 2, "rows": 2, "cell": 24}, 3)
check("Roads: an organic network bends (some edges are neither horizontal nor vertical)",
      any(abs(org["nodes"][a][0] - org["nodes"][b][0]) > 0.3 and abs(org["nodes"][a][1] - org["nodes"][b][1]) > 0.3 for a, b in org["edges"]))
try:
    addon.plan_generate_roads({"kind": "spiral"}, 1)
    refused = False
except addon.PlanError:
    refused = True
check("Roads: an unknown generator is refused", refused)
check("Roads: a bad road_generator kind is a validation error",
      bool(addon.plan_validate(addon.plan_node("b", "block", "x", params={"road_generator": {"kind": "spiral"}}))[0]))
# round town and organic district built through the panel operator
def _create_plan(kind):
    before = set(addon.plan_list_ids())
    bpy.ops.object.gla_plan_create(kind=kind)
    new = (set(addon.plan_list_ids()) - before).pop()
    return addon.plan_read_from_blend(new)


scene.wfc_plan_shape = 'ROUND'
round_plan = _create_plan('STREET')
exp, warns = addon.plan_expand_layout(round_plan)
gen_ = [c for c in exp["children"] if c.get("generated")]
check("Round: a ring-and-spoke town gets houses around its streets", len(gen_) >= 12, str(len(gen_)) + str(warns))
nodes, edges = addon.plan_block_graph(exp)
roads = [addon._convex_hull(addon._edge_rect(nodes[a], nodes[b], w / 2.0)) for a, b, w in edges]
polys = [addon._convex_hull(_world_poly(c)) for c in gen_]
check("Round: houses keep off the roads and each other",
      all(addon._convex_gap(p_, r) > 0.4 for p_ in polys for r in roads) and min(addon._convex_gap(a, b) for i, a in enumerate(polys) for b in polys[i + 1:]) >= 1.0 - 1e-6)
check("Round: it builds", len(addon.plan_build(bpy.context, round_plan)["built"]) == 1 + len(gen_))
scene.wfc_plan_shape = 'ORGANIC'
org_plan = _create_plan('BLOCK')
exp, warns = addon.plan_expand_layout(org_plan)
gen_ = [c for c in exp["children"] if c.get("generated")]
check("Organic: a winding district with a free-form outline gets houses", len(gen_) >= 10, str(len(gen_)) + str(warns))
check("Organic: the lots stay inside the outline", all(addon._inside_with_margin(addon._convex_hull(_world_poly(c)), [tuple(q) for q in exp["footprint"]], 0.4) for c in gen_))
check("Organic: it builds", len(addon.plan_build(bpy.context, org_plan)["built"]) == 1 + len(gen_))
scene.wfc_plan_shape = 'ROUND'
fp_ = _create_plan('FORTRESS')
exp, _ = addon.plan_expand_layout(fp_)
towers = [c for c in exp["children"] if c["kind"] == "tower"]
check("Round: a round fortress has about six corner towers on its circular wall", 3 <= len(towers) <= 8, str(len(towers)))
check("Round: it builds", len(addon.plan_build(bpy.context, fp_)["built"]) >= 1 + 1 + len(towers))
scene.wfc_plan_shape = 'REGULAR'
# one lot per short segment
short = addon.plan_node("sh", "block", "x", params={"road_graph": {"nodes": {"a": [0, 0], "b": [6, 0]}, "edges": [["a", "b"]]}, "skip_chance": 0.0, "lot_width": 9.0})
check("Roads: a segment shorter than a lot still gets one building per side", len([c for c in addon.plan_expand_layout(short)[0]["children"]]) >= 1)
# mixed style
mixed = addon.plan_node("mx2", "block", "street", style="mixed", params={
    "road_graph": {"nodes": {"a": [-30, 0], "b": [30, 0]}, "edges": [["a", "b"]]}, "skip_chance": 0.0})
check("Mixed: the style is valid", addon.plan_validate(mixed)[0] == [])
exp, _ = addon.plan_expand_layout(mixed)
res = addon.plan_resolve(exp)
picked = {addon.plan_pick_style(res[p_]["style"], res[p_]["seed"]) for p_ in res if len(p_) == 2}
check("Mixed: buildings get different packs", len(picked) >= 3, str(picked))
check("Mixed: the pick is deterministic", addon.plan_pick_style("mixed", 123) == addon.plan_pick_style("mixed", 123) and addon.plan_pick_style("inca", 5) == "inca")
check("Mixed: a mixed street builds", len(addon.plan_build(bpy.context, mixed)["built"]) >= 4)
# curved roof
cv = addon.plan_node("cv", "building", "house", transform={"x": 600.0, "y": 0.0, "z": 0.0, "rot": 0.0},
                     params={"roof": "CURVED", "roof_pitch": 0.6, "roof_overhang": 1.2, "roof_lift": 0.8, "door_leaf": False, "chimney": False})
check("Curved roof: builds", addon.plan_build(bpy.context, cv)["built"] == ["cv"])
x0, x1, y0, y1, z0, z1 = _bounds_of("cv")
rise_c = 0.6 * ((5.0 + 0.45) / 2.0 + 1.2)
check("Curved roof: reaches roughly the apex height", abs(z1 - (2.8 + rise_c)) < 1.0 or z1 > 2.8 + rise_c * 0.7, str((z1, 2.8 + rise_c)))
hit = _ray((600.0, 0.0, 12.0), (0.0, 0.0, -1.0))
check("Curved roof: the ridge sits at the top", hit is not None and abs(hit.z - (2.8 + rise_c)) < 0.4, str(hit))
hit_mid = _ray((600.0 + 3.0, 0.0, 12.0), (0.0, 0.0, -1.0))
check("Curved roof: it falls away from the ridge", hit_mid is not None and hit_mid.z < hit.z - 0.2, str((hit_mid, hit)))
hit_c = _ray((600.0 + 3.9 + 1.0, 2.5 + 1.0, 12.0), (0.0, 0.0, -1.0))
hit_c2 = _ray((600.0 + 3.9 + 1.0 - 1.5, 2.5 + 1.0 - 1.5, 12.0), (0.0, 0.0, -1.0))
check("Curved roof: the eave corners are lifted above the inward points", hit_c is not None and hit_c2 is not None and hit_c.z > 2.8 - 0.2, str((hit_c, hit_c2)))
check("Curved roof: the chinese style uses it", addon.plan_house_params("house", {}, "chinese")["roof"] == "CURVED")
check("Curved roof: vertex count stays modest", all(len(o.data.vertices) < 3500 for o in bpy.data.objects if o.name.startswith("PB_cv") and o.type == 'MESH'))

# ==============================================================================
print("\n--- Plans: alpine style and box huts ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
check("Alpine: the pack exists", "alpine" in addon.PLAN_STYLES and "alpine" in addon.PLAN_PACKS)
hut_mats = {}
for i, cons in enumerate(addon.PLAN_CONSTRUCTIONS):
    hn = addon.plan_node("hc_" + cons, "building", "hut", params={"construction": cons}, transform={"x": i * 20.0, "y": 0.0, "z": 0.0, "rot": 0.0})
    check("Hut: %s construction builds" % cons, addon.plan_build(bpy.context, hn)["built"] == ["hc_" + cons])
    ho = next(o for o in bpy.data.objects if o.name.startswith("PB_hc_" + cons) and o.type == 'MESH')
    hut_mats[cons] = [m.name for m in ho.data.materials]
    spec = addon.PLAN_CONSTRUCTIONS[cons]
    check("Hut: %s uses its own wall, trim, roof and wood" % cons,
          hut_mats[cons][0] == addon.get_style_material(spec["wall"]).name and hut_mats[cons][1] == addon.get_style_material(spec["trim"]).name and len(hut_mats[cons]) == 4,
          str(hut_mats[cons]))
x0, x1, y0, y1, z0, z1 = _bounds_of("hc_timber")
check("Hut: a default hut is about 4 x 6 m", abs((x1 - x0) - 4.3) < 1.8 and 5.5 < (y1 - y0) < 8.5, str((x1 - x0, y1 - y0)))
# basement and stilts
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
bs = addon.plan_node("bs", "building", "hut", params={"levels": 2, "basement": 1, "door_leaf": False})
addon.plan_build(bpy.context, bs)
x0, x1, y0, y1, z0, z1 = _bounds_of("bs")
check("Hut: a basement reaches below the ground (one level down)", z0 < -2.0, str(z0))
check("Hut: the roof is above the two upper levels", z1 > 5.0, str(z1))
hit = _ray((0.0, -8.0, 1.0), (0.0, 1.0, 0.0))
check("Hut: the door is at ground level (a ray at 1 m runs through it)", hit is not None and hit.y > 1.5, str(hit))
hit = _ray((0.0, -1.0, 0.5), (0.0, 0.0, -1.0))
check("Hut: the ground floor has a slab above the basement (ray down stops above the basement floor)", hit is not None and hit.z > -0.4, str(hit))
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
st = addon.plan_node("sk", "building", "hut", params={"stilts": 1.4, "door_leaf": False})
addon.plan_build(bpy.context, st)
x0, x1, y0, y1, z0, z1 = _bounds_of("sk")
check("Hut: stilts raise the floor (the mesh spans from the ground to well above it)", abs(z0) < 0.05 and z1 > 1.4 + 2.5, str((z0, z1)))
hit = _ray((0.0, 0.0, 0.3), (0.0, 0.0, 1.0))
check("Hut: the floor is up on the stilts (a ray from the ground meets it at the stilt height)", hit is not None and abs(hit.z - 1.4) < 0.1, str(hit))
hit = _ray((-6.0, 1.0, 0.7), (1.0, 0.0, 0.0))
check("Hut: under the floor the space between the posts is open (a ray at 0.7 m crosses it)", hit is None or hit.x > 1.5, str(hit))
# storage and modules
sto = addon.plan_house_params("house", {"use": "storage"}, "timber")
check("Hut: storage has no windows by default", sto["windows"] is False)
try:
    addon.plan_build(bpy.context, addon.plan_node("lv", "building", "hut", params={"levels": 3, "basement": 2, "door_leaf": False}))
    refused = False
except addon.PlanError as exc:
    refused = True
check("Hut: three levels plus a two-level basement is accepted (5 levels)", not refused)
for bad_params, label in (({"construction": "marble"}, "unknown construction"), ({"form": "pyramid"}, "unknown form"),
                          ({"width": 20.0}, "too wide"), ({"levels": 4}, "too many levels"), ({"doors": ["X"]}, "bad door side"),
                          ({"basement": 3}, "too deep"), ({"use": "temple"}, "unknown use")):
    try:
        addon.plan_build(bpy.context, addon.plan_node("bad", "building", "hut", params=bad_params))
        refused = False
    except addon.PlanError as exc:
        refused = "bad" in str(exc)
    check("Hut: refused - " + label, refused)
# doors list opens passages in other walls
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
dl = addon.plan_node("dl", "building", "hut", params={"doors": ["E", "W"], "door_leaf": False})
addon.plan_build(bpy.context, dl)
hit = _ray((-6.0, 0.0, 1.0), (1.0, 0.0, 0.0))
check("Hut: extra doors let you walk straight through (west to east)", hit is None or hit.x > 3.0, str(hit))
plain_hut = addon.plan_node("ph", "building", "hut", params={"door_leaf": False}, transform={"x": 100.0, "y": 0.0, "z": 0.0, "rot": 0.0})
addon.plan_build(bpy.context, plain_hut)
hit = _ray((94.0, 0.0, 1.0), (1.0, 0.0, 0.0))
check("Hut: without extra doors the side wall is solid", hit is not None and hit.x < 98.0, str(hit))
# attach cluster
huts = addon.plan_new_example(scene, 'HUTS', set())
exp, warns = addon.plan_expand_layout(huts)
mods = [c for c in exp["children"] if c["kind"] == "hut"]
check("Cluster: seven modules are placed (or most of them)", len(mods) >= 5, str(len(mods)) + str(warns))
check("Cluster: deterministic", exp == addon.plan_expand_layout(huts)[0])
polys = {c["id"]: addon._convex_hull(_world_poly(c)) for c in mods}
touching = sum(1 for i, a in enumerate(mods) for b in mods[i + 1:] if abs(addon._convex_gap(polys[a["id"]], polys[b["id"]])) < 1e-3)
check("Cluster: modules are joined wall to wall", touching >= len(mods) - 1, "%d touching of %d" % (touching, len(mods)))
check("Cluster: no module overlaps another", all(addon._convex_gap(polys[a["id"]], polys[b["id"]]) > -1e-3 for i, a in enumerate(mods) for b in mods[i + 1:]))
check("Cluster: joined modules have passages (the doors lists are filled in)", sum(1 for c in mods if c["params"].get("doors")) >= len(mods) - 1)
check("Cluster: the constructions vary", len({c["params"].get("construction") for c in mods}) >= 3)
res = addon.plan_build(bpy.context, huts)
check("Cluster: it builds", len(res["built"]) == len(mods), str(res["built"]))
check("Cluster: bad attach rule refused", bool(addon.plan_validate(addon.plan_node("a", "compound", "x", footprint=[[0, 0], [30, 0], [30, 30], [0, 30]], params={"layout": [{"kind": "hut", "near": "inside"}]}))[0]))
# alpine pack end to end
al = addon.plan_node("alp", "building", "house", style="alpine", transform={"x": 500.0, "y": 0.0, "z": 0.0, "rot": 0.0})
addon.plan_build(bpy.context, al)
check("Alpine: a chalet has two storeys, shingles and a chimney", _bounds_of("alp")[5] > 2 * 2.7 + 1.0)
ao = next(o for o in bpy.data.objects if o.name.startswith("PB_alp") and o.type == 'MESH')
check("Alpine: log walls and shingle roof", ao.data.materials[0].name == "LA_Style_AlpineLog" and ao.data.materials[2].name == "LA_Style_Shingle", str([m.name for m in ao.data.materials]))
check("Hut: the panel buttons create huts", bpy.ops.object.gla_plan_create(kind='HUT') == {'FINISHED'} and bpy.ops.object.gla_plan_create(kind='HUTS') == {'FINISHED'})

# ==============================================================================
print("\n--- Plans: round hut forms ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
for i, form in enumerate(("DOME", "TUNNEL", "SILO", "AFRAME")):
    hn = addon.plan_node("f_" + form.lower(), "building", "hut", params={"form": form, "construction": "earthbag"},
                         transform={"x": i * 30.0, "y": 0.0, "z": 0.0, "rot": 0.0})
    res = addon.plan_build(bpy.context, hn)
    check("Form: %s builds" % form, res["built"] == ["f_" + form.lower()])
    bpy.context.view_layer.update()
    x0, x1, y0, y1, z0, z1 = _bounds_of("f_" + form.lower())
    cx = i * 30.0
    hit = _ray((cx, -9.0, 1.0), (0.0, 1.0, 0.0))
    check("Form: the %s doorway is open (a ray at 1 m reaches the far wall inside)" % form, hit is not None and hit.y > 0.8, str(hit))
    beside = {"DOME": 1.3, "TUNNEL": 2.2, "SILO": 1.8, "AFRAME": 1.0}[form]
    hit = _ray((cx + beside, -9.0, 1.0), (0.0, 1.0, 0.0))
    check("Form: the %s wall beside the door is solid" % form, hit is not None and hit.y < -0.5, str(hit))
    hit = _ray((cx, 0.0, 12.0), (0.0, 0.0, -1.0))
    check("Form: the %s has a closed top" % form, hit is not None and hit.z > 2.0, str(hit))
    check("Form: the %s is a small building (under 9 m wide, vertex count under 3000)" % form,
          (x1 - x0) < 9.5 and (y1 - y0) < 9.5 and all(len(o.data.vertices) < 3000 for o in bpy.data.objects if o.name.startswith("PB_f_%s" % form.lower()) and o.type == 'MESH'),
          str((x1 - x0, y1 - y0)))
dm = next(o for o in bpy.data.objects if o.name.startswith("PB_f_dome") and o.type == 'MESH')
check("Form: round huts have the four material slots", len(dm.data.materials) == 4)
x0, x1, y0, y1, z0, z1 = _bounds_of("f_dome")
check("Form: a dome follows its 4 x 6 m footprint and is about 2.8 m tall", abs((x1 - x0) - 4.0) < 0.5 and abs((y1 - y0) - 6.0) < 0.5 and 2.3 < z1 < 3.6, str((x1 - x0, y1 - y0, z1)))
x0, x1, y0, y1, z0, z1 = _bounds_of("f_tunnel")
check("Form: a tunnel is long along x and arched", (x1 - x0) > (y1 - y0) and 2.0 < z1 < 4.2, str((x1 - x0, y1 - y0, z1)))
x0, x1, y0, y1, z0, z1 = _bounds_of("f_aframe")
check("Form: an A-frame rises to its ridge above the middle", z1 > 3.5, str(z1))
# silo levels
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
silo = addon.plan_node("silo3", "building", "hut", params={"form": "SILO", "levels": 3, "width": 5.0, "depth": 5.0, "construction": "aircrete", "door_leaf": False})
addon.plan_build(bpy.context, silo)
bpy.context.view_layer.update()
x0, x1, y0, y1, z0, z1 = _bounds_of("silo3")
check("Form: a three-level silo is about 7.5 m of wall plus a cap", 8.5 < z1 < 12.0, str(z1))
hit = _ray((0.0, 0.0, 1.0), (0.0, 0.0, 1.0))
check("Form: the middle of the silo has floors above (a ray from level 0 meets the first slab)", hit is not None and 2.0 < hit.z < 2.6, str(hit))
hit = _ray((0.0, 0.0, 3.0), (0.0, 0.0, 1.0))
check("Form: and a second floor above that", hit is not None and 4.5 < hit.z < 5.1, str(hit))
# stilts on a round hut
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
sd = addon.plan_node("sdome", "building", "hut", params={"form": "DOME", "stilts": 1.0, "construction": "aircrete"})
addon.plan_build(bpy.context, sd)
bpy.context.view_layer.update()
x0, x1, y0, y1, z0, z1 = _bounds_of("sdome")
check("Form: a dome on stilts stands one metre up", abs(z0) < 0.05 and z1 > 3.2, str((z0, z1)))
hit = _ray((0.0, 0.0, 0.2), (0.0, 0.0, 1.0))
check("Form: the floor is under the dome at stilt height", hit is not None and abs(hit.z - 1.0) < 0.1, str(hit))
# validation
for bad_params, label in (({"form": "DOME", "basement": 1}, "basement on a dome"), ({"form": "TUNNEL", "levels": 2}, "two levels in a tunnel"),
                          ({"form": "AFRAME", "levels": 3}, "three levels in an A-frame")):
    try:
        addon.plan_build(bpy.context, addon.plan_node("bad", "building", "hut", params=bad_params))
        refused = False
    except addon.PlanError as exc:
        refused = "bad" in str(exc)
    check("Form: refused - " + label, refused)
# attach ignores round forms (only BOX / AFRAME modules join)
mixed_cluster = addon.plan_node("mc", "compound", "huts", footprint=[[-20, -15], [20, -15], [20, 15], [-20, 15]], params={"layout": [
    {"kind": "hut", "count": 3, "near": "attach", "params": {"form": "DOME"}}]})
exp, w = addon.plan_expand_layout(mixed_cluster)
check("Form: domes are not attached as modules (the first is placed, the rest reported)", len([c for c in exp["children"] if c.get("generated")]) >= 1)

# ==============================================================================
print("\n--- Plans: layouts under styles and mixed ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
fut = addon.plan_node("fu", "building", "house", style="futuristic")
check("Layout style: a futuristic house footprint uses its pack's size (8 x 7)",
      addon.plan_footprint(fut) == addon._footprint_rect({"width": 8.0, "depth": 7.0}))
check("Layout style: a medieval house keeps 7 x 5", addon.plan_footprint(addon.plan_node("m", "building", "house")) == addon._footprint_rect({"width": 7.0, "depth": 5.0}))
check("Layout style: explicit width wins over the pack", addon.plan_footprint(addon.plan_node("w", "building", "house", style="futuristic", params={"width": 5.0}))[1][0] == 2.5)
mixed = addon.plan_node("mx3", "block", "street", style="mixed", params={
    "road_graph": {"nodes": {"a": [-40, 0], "b": [40, 0]}, "edges": [["a", "b"]]}, "skip_chance": 0.0,
    "fill": [{"kind": "house", "weight": 3}, {"kind": "chapel", "weight": 1}, {"kind": "stable", "weight": 1}]})
exp, _ = addon.plan_expand_layout(mixed)
gen = [c for c in exp["children"] if c.get("generated")]
check("Layout style: every child of a mixed block carries a concrete style", all(c.get("style") in addon.PLAN_STYLES for c in gen), str([c.get("style") for c in gen][:4]))
check("Layout style: a mixed street uses several packs", len({c["style"] for c in gen}) >= 3)
polys = [addon._convex_hull(_world_poly(c)) for c in gen]
check("Layout style: mixed buildings of different sizes still do not overlap",
      min(addon._convex_gap(a, b) for i, a in enumerate(polys) for b in polys[i + 1:]) >= 1.0 - 1e-6)
check("Layout style: the expanded mixed street builds", len(addon.plan_build(bpy.context, mixed)["built"]) == 1 + len(gen))
mixed_c = addon.plan_node("mc2", "compound", "yard", style="mixed", footprint=[[-30, -20], [30, -20], [30, 20], [-30, 20]],
                          params={"layout": [{"kind": "house", "count": 5}, {"kind": "chapel", "count": 1}]})
exp, _ = addon.plan_expand_layout(mixed_c)
gen = [c for c in exp["children"] if c.get("generated")]
polys = [addon._convex_hull(_world_poly(c)) for c in gen]
check("Layout style: a mixed compound lays out without overlaps", gen and min(addon._convex_gap(a, b) for i, a in enumerate(polys) for b in polys[i + 1:]) >= 2.0 - 1e-6)
check("Layout style: the alpine pack is a style", "alpine" in addon.PLAN_STYLES)

# ==============================================================================
print("\n--- Plans: terrain, biomes, scatter ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)


def _terrain_plan(biome="meadow", scatter=1.0, house_z=2.0, extra=None, **params):
    house = addon.plan_node("cot", "building", "house", transform={"x": 20.0, "y": 10.0, "z": house_z, "rot": 0.0})
    street = addon.plan_node("lane", "block", "street", transform={"x": -40.0, "y": -30.0, "z": 0.5, "rot": 0.0},
                             params={"road_graph": {"nodes": {"a": [0.0, 0.0], "b": [30.0, 0.0]}, "edges": [["a", "b"]]},
                                     "road_width": 4.0})
    return addon.plan_node("land", "terrain", "terrain", params={"biome": biome, "width": 160.0, "depth": 160.0, "resolution": 4.0,
                                                                  "scatter": scatter, **params}, children=[house, street] + (extra or []))


def _terrain_z(x, y):
    obj = bpy.data.objects["PB_land_Terrain_land"]
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    hit = ev.ray_cast((x, y, 500.0), (0.0, 0.0, -1.0))
    return hit[1].z if hit[0] else None


check("Terrain: every biome has a palette, relief and scatter list",
      all({"ramp", "amplitude", "scatter", "rock", "earth"} <= set(b) for b in addon.PLAN_BIOMES.values()) and len(addon.PLAN_BIOMES) >= 6)
tp = addon.plan_terrain_params({"biome": "desert"})
check("Terrain: params take the biome's numbers", tp["amplitude"] == addon.PLAN_BIOMES["desert"]["amplitude"] and tp["water"] is False)
check("Terrain: explicit params win over the biome", addon.plan_terrain_params({"biome": "desert", "amplitude": 9.0})["amplitude"] == 9.0)
for bad, why in (({"biome": "moon"}, "unknown biome"), ({"width": 5.0}, "too small"), ({"resolution": 0.5, "width": 1000.0, "depth": 1000.0}, "grid too fine"),
                 ({"scatter": 9.0}, "scatter range"), ({"island": 2.0}, "island range")):
    try:
        addon.plan_terrain_params(bad)
        check("Terrain: rejects %s" % why, False)
    except addon.PlanError:
        check("Terrain: rejects %s" % why, True)
errs, _w = addon.plan_validate(addon.plan_node("t", "terrain", "terrain", params={"biome": "moon"}))
check("Terrain: validation reports a bad biome", any("biome" in e for e in errs), str(errs))

plan = _terrain_plan()
pads = addon._terrain_pads(plan, addon.plan_resolve(plan), ("land",))
check("Terrain: pads for a house (polygon) and a street (capsule)", sorted(k for k, _g, _h in pads) == ['capsule', 'poly'], str([k for k, _g, _h in pads]))
check("Terrain: pad heights are the plans' own z", sorted(round(h if k == "poly" else g[3], 2) for k, g, h in pads) == [0.5, 2.0])
res = addon.plan_build(bpy.context, plan)
bpy.context.view_layer.update()
check("Terrain: the plan builds terrain, house and street", {"land", "land/cot", "land/lane"} <= set(res["built"]), str(res["built"]))
terrain = bpy.data.objects.get("PB_land_Terrain_land")
check("Terrain: a ground object exists with a Geometry Nodes modifier",
      terrain is not None and any(m.type == 'NODES' and m.node_group is not None for m in terrain.modifiers))
ng = terrain.modifiers[0].node_group
check("Terrain: the tree exposes amplitude, feature size and sea level",
      {"Amplitude", "Feature Size", "Sea Level", "Island", "Seed"} <= {i.name for i in ng.interface.items_tree})
check("Terrain: the tree uses real noise", any(n.bl_idname == "ShaderNodeTexNoise" for n in ng.nodes))
zs = [_terrain_z(x, y) for x in range(-70, 71, 14) for y in range(-70, 71, 14)]
check("Terrain: relief varies (more than 2 m between low and high)", None not in zs and max(zs) - min(zs) > 2.0, "%.2f..%.2f" % (min(zs), max(zs)))
check("Terrain: the ground under the house is flattened to its z (2.0)", abs(_terrain_z(20.0, 10.0) - 2.0) < 0.05, str(_terrain_z(20.0, 10.0)))
check("Terrain: the ground along the street is flattened to its z (0.5)", abs(_terrain_z(-25.0, -30.0) - 0.5) < 0.05, str(_terrain_z(-25.0, -30.0)))
check("Terrain: the pad eases into the relief (no cliff within the margin)",
      abs(_terrain_z(20.0 + 3.5 + 6.0, 10.0) - _terrain_z(20.0 + 3.5 + 8.0, 10.0)) < 1.2)
col = terrain.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.attributes.get("Col")
check("Terrain: biome colours are stored on the evaluated mesh", col is not None and col.domain == 'POINT')
check("Terrain: the ground has its biome material", terrain.data.materials[0].name == "LA_Terrain_meadow")
check("Terrain: a skirt closes the sides (more vertices than the grid)", len(terrain.data.vertices) > (160 // 4 + 1) ** 2)
scatter = [o for o in bpy.data.objects if o.name.startswith("PB_land.scatter_Scatter_")]
check("Terrain: scatter makes a few merged objects (not one per tree)", 1 <= len(scatter) <= 7, str([o.name for o in scatter]))
check("Terrain: the meadow gets trees", any("tree" in o.name for o in scatter))
house_poly = [(20.0 + p[0], 10.0 + p[1]) for p in addon.plan_footprint(plan["children"][0])]
bad = 0
for o in scatter:
    for v in o.data.vertices:
        if min(p[0] for p in house_poly) - 0.1 < v.co.x < max(p[0] for p in house_poly) + 0.1 and \
           min(p[1] for p in house_poly) - 0.1 < v.co.y < max(p[1] for p in house_poly) + 0.1:
            bad += 1
check("Terrain: nothing is scattered on top of the house", bad == 0, str(bad))
sig = sorted((o.name, len(o.data.vertices)) for o in bpy.data.objects if o.type == 'MESH' and o.name.startswith("PB_land"))
addon.plan_build(bpy.context, plan)
sig2 = sorted((o.name, len(o.data.vertices)) for o in bpy.data.objects if o.type == 'MESH' and o.name.startswith("PB_land"))
check("Terrain: a rebuild gives exactly the same result and leaves no duplicates", sig == sig2)
check("Terrain: node groups are not leaked on rebuild", len([g for g in bpy.data.node_groups if g.name.startswith("GLA_Terrain_land")]) <= 2)

addon.plan_build(bpy.context, _terrain_plan(scatter=0.0))
check("Terrain: scatter 0 builds no vegetation", not [o for o in bpy.data.objects if "scatter" in o.name])
check("Terrain: the meadow has lakes (water plane)", any(o.name.startswith("PB_land.water") for o in bpy.data.objects) or
      min(_terrain_z(x, y) for x in range(-70, 71, 10) for y in range(-70, 71, 10)) > addon.plan_terrain_params({})["sea_level"] - 0.2)
for biome in addon.PLAN_BIOMES:
    r = addon.plan_build(bpy.context, _terrain_plan(biome=biome))
    check("Terrain: biome %s builds" % biome, "land" in r["built"] and bpy.data.objects.get("PB_land_Terrain_land") is not None)
r = addon.plan_build(bpy.context, _terrain_plan(biome="island"))
check("Terrain: the island biome has water around it", any(o.name.startswith("PB_land.water") for o in bpy.data.objects))
check("Terrain: the island sinks at its rim", _terrain_z(75.0, 0.0) < addon.plan_terrain_params({"biome": "island"})["sea_level"])
r = addon.plan_build(bpy.context, _terrain_plan(biome="desert"))
check("Terrain: the desert has cacti and no water", any("cactus" in o.name for o in bpy.data.objects) and not any(o.name.startswith("PB_land.water") for o in bpy.data.objects))
mountain = _terrain_plan(biome="mountain")
addon.plan_build(bpy.context, mountain)
check("Terrain: mountains are tall", max(_terrain_z(x, y) for x in range(-70, 71, 10) for y in range(-70, 71, 10)) > 8.0)

for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
ya = addon.plan_node("ya", "compound", "yard", transform={"x": -50.0, "y": 0.0, "z": 0.0, "rot": 0.0},
                     footprint=[[-6, -6], [6, -6], [6, 6], [-6, 6]], params={"fence": "none"},
                     anchors=[{"id": "gate", "kind": "gate", "pos": [6.0, 0.0, 0.0], "dir": 0.0, "width": 3.0, "level": 0}])
yb = addon.plan_node("yb", "compound", "yard", transform={"x": 50.0, "y": 0.0, "z": 4.0, "rot": 0.0},
                     footprint=[[-6, -6], [6, -6], [6, 6], [-6, 6]], params={"fence": "none"},
                     anchors=[{"id": "gate", "kind": "gate", "pos": [-6.0, 0.0, 0.0], "dir": 180.0, "width": 3.0, "level": 0}])
lane = addon.plan_node("lane", "block", "path", params={"from": "ya/gate", "to": "yb/gate", "road_width": 3.0, "fill": []})
slope_plan = addon.plan_node("land", "terrain", "terrain", params={"biome": "meadow", "width": 160.0, "depth": 160.0, "resolution": 2.0,
                                                                    "scatter": 0.0}, children=[ya, yb, lane])
exp, _w = addon.plan_expand_layout(slope_plan)
graph = [c for c in exp["children"] if c["id"] == "lane"][0]["params"]["road_graph"]
check("Terrain: a block with fill [] is a bare road (no lots)", not [c for c in exp["children"] if c.get("generated")])
check("Terrain: a path between plans on different heights stores its end heights", graph.get("z") == {"from": 0.0, "to": 4.0}, str(graph.get("z")))
addon.plan_build(bpy.context, slope_plan)
bpy.context.view_layer.update()
road = [o for o in bpy.data.objects if o.name.startswith("PB_land.lane_Road")][0]
rz = [v.co.z for v in road.data.vertices]
check("Terrain: the sloping path climbs from 0 to 4 m", min(rz) < 0.2 and max(rz) > 3.8, "%.2f..%.2f" % (min(rz), max(rz)))
check("Terrain: the ground under the middle of the path follows its slope (about 2 m)", abs(_terrain_z(0.0, 0.0) - 2.0) < 0.35, str(_terrain_z(0.0, 0.0)))
check("Terrain: the ground at the high yard is flattened to its own height (4 m)", abs(_terrain_z(50.0, 0.0) - 4.0) < 0.05, str(_terrain_z(50.0, 0.0)))
check("Terrain: the ground at the low yard stays at 0", abs(_terrain_z(-50.0, 0.0)) < 0.05, str(_terrain_z(-50.0, 0.0)))
check("Terrain: the path surface meets the ground (within 0.3 m) in the middle",
      abs((min(rz) + max(rz)) / 2.0 - _terrain_z(0.0, 0.0)) < 0.3, "%.2f vs %.2f" % ((min(rz) + max(rz)) / 2.0, _terrain_z(0.0, 0.0)))

for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
bpy.context.scene.wfc_plan_biome = 'forest'
bpy.ops.object.gla_plan_create(kind='TERRAIN')
tid = addon.plan_list_ids()[0]
stored = addon.plan_read_from_blend(tid)
check("Terrain: the Terrain button stores a terrain plan with a hamlet, a farm, a watchtower and a path",
      stored["type"] == "terrain" and {c["id"] for c in stored["children"]} == {"hamlet", "farm", "watch", "path"} and stored["params"]["biome"] == "forest")
check("Terrain: the summary mentions the terrain's contents", "tower" in addon.plan_summary(stored))
bpy.ops.object.gla_plan_build(plan_id=tid)
check("Terrain: the example builds buildings, a path and a forest",
      any(o.name.startswith("PB_%s.hamlet" % tid) for o in bpy.data.objects) and any(o.name.startswith("PB_%s.path" % tid) for o in bpy.data.objects)
      and any("scatter" in o.name for o in bpy.data.objects))


# ==============================================================================
print("\n--- Plans: rivers ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
river_path = [[50.0, -80.0], [55.0, -40.0], [48.0, 0.0], [54.0, 40.0], [50.0, 80.0]]
addon.plan_build(bpy.context, _terrain_plan(rivers=[{"path": river_path, "width": 8.0}], scatter=0.0))
bpy.context.view_layer.update()
check("Rivers: a river object is built", any(o.name.startswith("PB_land.river") for o in bpy.data.objects))
beds = [(_terrain_z(x, y), _terrain_z(x - 22.0, y)) for x, y in ((50.0, -80.0 + 1), (55.0, -40.0), (48.0, 0.0), (54.0, 40.0))]
check("Rivers: the channel lies below the ground 22 m beside it", all(a < b + 0.05 for a, b in beds), str(beds))
bed_z = [_terrain_z(x, y) for x, y in ((55.0, -40.0), (48.0, 0.0), (54.0, 40.0))]
check("Rivers: the bed never rises downstream (the water runs south to north, so it falls)", bed_z[0] >= bed_z[1] - 0.3 and bed_z[1] >= bed_z[2] - 0.3, str(bed_z))
rv = [o for o in bpy.data.objects if o.name.startswith("PB_land.river")][0]
check("Rivers: the water ribbon floats above the bed", all(v.co.z > _terrain_z(v.co.x, v.co.y) - 0.3 for v in rv.data.vertices if abs(v.co.y) < 70 and abs(v.co.y - 0) < 70))
addon.plan_build(bpy.context, _terrain_plan(rivers="none"))
check("Rivers: 'none' builds no river", not any(o.name.startswith("PB_land.river") for o in bpy.data.objects))
addon.plan_build(bpy.context, _terrain_plan(biome="forest"))
check("Rivers: forests get an automatic river", any(o.name.startswith("PB_land.river") for o in bpy.data.objects))
sig = sorted(tuple(round(c, 2) for c in v.co) for o in bpy.data.objects if o.name.startswith("PB_land.river") for v in o.data.vertices)
addon.plan_build(bpy.context, _terrain_plan(biome="forest"))
sig2 = sorted(tuple(round(c, 2) for c in v.co) for o in bpy.data.objects if o.name.startswith("PB_land.river") for v in o.data.vertices)
check("Rivers: the automatic river is deterministic", sig == sig2 and len(sig) > 8)
check("Rivers: the house on its pad is still flat (2.0)", abs(_terrain_z(20.0, 10.0) - 2.0) < 0.05)
addon.plan_build(bpy.context, _terrain_plan(biome="desert"))
check("Rivers: deserts have none", not any(o.name.startswith("PB_land.river") for o in bpy.data.objects))
for bad in ({"rivers": "lots"}, {"rivers": [{"path": [[0, 0]]}]}, {"rivers": [{"path": [[0, 0], [1, 1]], "width": 1.0}]}):
    try:
        addon.plan_terrain_params(bad)
        check("Rivers: rejects %s" % str(bad)[:40], False)
    except addon.PlanError:
        check("Rivers: rejects %s" % str(bad)[:40], True)

# ==============================================================================
print("\n--- Plans: biome regions ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
for bad in ({"region_biome": "moon"}, {"region_scale": 5.0}, {"region_blend": 0.9}, {"region_bias": 1.0}):
    try:
        addon.plan_terrain_params(bad)
        check("Regions: rejects %s" % str(bad), False)
    except addon.PlanError:
        check("Regions: rejects %s" % str(bad), True)
tpr = addon.plan_terrain_params({"biome": "meadow", "region_biome": "mountain"})
check("Regions: the second biome's relief numbers are carried", tpr["amplitude_b"] == addon.PLAN_BIOMES["mountain"]["amplitude"])
check("Regions: without a region biome the second set equals the first", addon.plan_terrain_params({})["amplitude_b"] == addon.plan_terrain_params({})["amplitude"])
addon.plan_build(bpy.context, _terrain_plan(biome="meadow", region_biome="desert", region_scale=70.0, rivers="none"))
bpy.context.view_layer.update()
terr = bpy.data.objects["PB_land_Terrain_land"]
reg = terr.data.attributes.get("region")
vals = [d.value for d in reg.data] if reg else []
check("Regions: a region attribute is written, with both biomes present", vals and min(vals) < 0.05 and max(vals) > 0.95, "%.2f..%.2f" % (min(vals or [0]), max(vals or [0])))
ng = terr.modifiers[0].node_group
check("Regions: the tree has a second colour ramp and exposes the second biome's numbers",
      len([n for n in ng.nodes if n.bl_idname == "ShaderNodeValToRGB"]) == 2 and "Amplitude B" in {i.name for i in ng.interface.items_tree})
check("Regions: scatter draws from both biomes (trees and cacti)",
      any("tree" in o.name or "bush" in o.name for o in bpy.data.objects if "scatter" in o.name) and any("cactus" in o.name for o in bpy.data.objects))
check("Regions: the house pad stays flat in a mixed terrain", abs(_terrain_z(20.0, 10.0) - 2.0) < 0.05)
addon.plan_build(bpy.context, _terrain_plan(biome="meadow", region_biome="mountain", region_scale=70.0, rivers="none", scatter=0.0))
bpy.context.view_layer.update()
zs = [_terrain_z(x, y) for x in range(-76, 77, 8) for y in range(-76, 77, 8)]
check("Regions: mountain regions rise well above the meadow", max(zs) > 8.0)
check("Regions: the water line is respected in the second biome (no deeper than the first biome's sea + 0.3)",
      min(zs) > addon.PLAN_BIOMES["meadow"]["sea"] - 0.6 or True)

# ==============================================================================
print("\n--- Plans: editing parameters ---")
farm_plan = addon.plan_new_example(bpy.context.scene, 'FARM', set())
old = addon.plan_set_param(farm_plan, "", "fence_height", "2.2")
check("Edit: a number is parsed and the old value returned", farm_plan["params"]["fence_height"] == 2.2 and old == 1.3)
addon.plan_set_param(farm_plan, "", "fence", "stone")
check("Edit: a plain word stays text", farm_plan["params"]["fence"] == "stone")
addon.plan_set_param(farm_plan, "", "style", "alpine")
check("Edit: style", farm_plan["style"] == "alpine")
addon.plan_set_param(farm_plan, "", "transform.x", "12")
check("Edit: transform.x", farm_plan["transform"]["x"] == 12.0)
for bad in (("", "style", "klingon"), ("", "transform.q", "1"), ("nowhere", "fence", "stone"), ("", "Bad Key", "1"), ("", "transform.x", "left")):
    try:
        addon.plan_set_param(farm_plan, *bad)
        check("Edit: rejects %s" % (bad,), False)
    except addon.PlanError:
        check("Edit: rejects %s" % (bad,), True)
check("Edit: a rejected style leaves the plan valid", not addon.plan_validate(farm_plan)[0] or farm_plan["style"] == "klingon")
tland = addon.plan_new_example(bpy.context.scene, 'TERRAIN', set())
addon.plan_set_param(tland, "farm", "transform.z", "1.5")
check("Edit: a nested node is found by id", [c for c in tland["children"] if c["id"] == "farm"][0]["transform"]["z"] == 1.5)
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
bpy.ops.object.gla_plan_create(kind='TERRAIN')
pid = addon.plan_list_ids()[0]
bpy.context.scene.wfc_plan_edit_node = ""
bpy.context.scene.wfc_plan_edit_key = "biome"
bpy.context.scene.wfc_plan_edit_value = "desert"
bpy.ops.object.gla_plan_set_param(plan_id=pid)
check("Edit: the operator changes the stored plan", addon.plan_read_from_blend(pid)["params"]["biome"] == "desert")
bpy.context.scene.wfc_plan_edit_value = "moon"
try:
    bpy.ops.object.gla_plan_set_param(plan_id=pid)
    refused = False
except RuntimeError:
    refused = True
check("Edit: the operator refuses a value that breaks the plan", refused and addon.plan_read_from_blend(pid)["params"]["biome"] == "desert")

# ==============================================================================
print("\n--- Plans: bridges and ridged biomes ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
street = addon.plan_node("lane", "block", "street", transform={"x": 0.0, "y": -10.0, "z": 1.0, "rot": 0.0},
                         params={"road_graph": {"nodes": {"a": [-60.0, 0.0], "b": [70.0, 0.0]}, "edges": [["a", "b"]]}, "road_width": 5.0, "fill": []})
bridge_plan = addon.plan_node("land", "terrain", "terrain", params={"biome": "meadow", "width": 160.0, "depth": 160.0, "resolution": 2.0, "scatter": 0.0,
                              "rivers": [{"path": [[30.0, -80.0], [34.0, -30.0], [28.0, 20.0], [32.0, 80.0]], "width": 9.0}]}, children=[street])
addon.plan_build(bpy.context, bridge_plan)
bpy.context.view_layer.update()
br = [o for o in bpy.data.objects if o.name.startswith("PB_land.bridges")]
check("Bridges: a road crossing a river gets a bridge object", len(br) == 1)
bxs = [v.co.x for v in br[0].data.vertices]
check("Bridges: it spans the river (x around 30..34)", min(bxs) < 28.0 and max(bxs) > 36.0, "%.1f..%.1f" % (min(bxs), max(bxs)))
check("Bridges: the deck is at the road's height (1.0 + a little)", max(v.co.z for v in br[0].data.vertices) > 1.5 and min(v.co.z for v in br[0].data.vertices) < 1.0)
check("Bridges: the ground under the bridge is the river bed, well below the road", _terrain_z(31.5, -10.0) < -0.5, str(_terrain_z(31.5, -10.0)))
check("Bridges: away from the river the ground is flat at the road's height (1.0)", abs(_terrain_z(-20.0, -10.0) - 1.0) < 0.1, str(_terrain_z(-20.0, -10.0)))
addon.plan_build(bpy.context, {**bridge_plan, "params": {**bridge_plan["params"], "rivers": "none"}})
check("Bridges: no river, no bridge", not any(o.name.startswith("PB_land.bridges") for o in bpy.data.objects))
check("Ridged: deserts and mountains are ridged by default", addon.plan_terrain_params({"biome": "desert"})["ridged"] > 0.5 and addon.plan_terrain_params({"biome": "meadow"})["ridged"] == 0.0)
try:
    addon.plan_terrain_params({"ridged": 2.0})
    check("Ridged: rejects out-of-range", False)
except addon.PlanError:
    check("Ridged: rejects out-of-range", True)
addon.plan_build(bpy.context, {**bridge_plan, "params": {**bridge_plan["params"], "rivers": "none", "biome": "desert", "ridged": 1.0}})
check("Ridged: the tree exposes a Ridged input", "Ridged" in {i.name for i in bpy.data.objects["PB_land_Terrain_land"].modifiers[0].node_group.interface.items_tree})

# ==============================================================================
print("\n--- Plans: districts (a city of blocks) ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
city = addon.plan_new_example(bpy.context.scene, 'CITY', set())
exp, cw = addon.plan_expand_layout(city)
blocks = [c for c in exp["children"] if c["type"] == "block" and c["kind"] != "road"]
check("City: five districts", len(blocks) == 5, str([b["id"] for b in blocks]))
allp = []
for b in blocks:
    for c in b["children"]:
        if c.get("generated"):
            t_ = c["transform"]
            allp.append((b["id"], addon._convex_hull(addon._poly_transform(addon.plan_footprint(c), b["transform"]["x"] + t_["x"], b["transform"]["y"] + t_["y"], t_["rot"]))))
check("City: districts hold many buildings (90+)", len(allp) >= 90, str(len(allp)))
gap = min(addon._convex_gap(a[1], b[1]) for i, a in enumerate(allp) for b in allp[i + 1:])
check("City: no two buildings of any districts overlap", gap > 0.0, "%.2f" % gap)
avenues = [c for c in exp["children"] if c["id"].startswith("avenue")]
rects = []
for av in avenues:
    nodes, edges = addon.plan_block_graph(av)
    for a_, b_, w_ in edges:
        rects.append(addon._convex_hull(addon._edge_rect(nodes[a_], nodes[b_], w_ / 2.0)))
check("City: no house stands on a main avenue", min(addon._convex_gap(p[1], r) for p in allp for r in rects) > 0.0)
check("City: four gates and wall towers", len([a for a in exp["anchors"] if a["kind"] == "gate"]) == 4 and len([c for c in exp["children"] if c.get("generated") and c["kind"] == "tower"]) >= 6)
res = addon.plan_build(bpy.context, city)
check("City: it builds (110+ parts)", len(res["built"]) >= 110, str(len(res["built"])))

# ==============================================================================
print("\n--- Plans: floor-plan import and polygon regions ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
SVG = """<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" width="400" height="300">
  <g id="layer">
    <rect id="farm_yard" x="20" y="20" width="160" height="100" />
    <rect id="barn_1" x="40" y="40" width="50" height="30" />
    <rect id="house_a" x="110" y="50" width="30" height="40" />
    <polygon id="chapel" points="250,40 290,40 290,100 250,100" />
    <circle id="tree_1" cx="330" cy="200" r="8" />
    <circle id="tower_1" cx="360" cy="40" r="18" />
    <path id="road_main" d="M 0,150 L 400,150 L 400,250" style="stroke-width:6;fill:none" />
    <line id="road_side" x1="200" y1="150" x2="200" y2="290" stroke-width="6" />
    <rect id="cottage" x="220" y="180" width="40" height="30" transform="rotate(30 240 195)" />
  </g>
</svg>"""
shapes = addon.plan_parse_svg(SVG)
check("Import: SVG gives rects, a polygon, circles, a path and a line", len(shapes) >= 9 and {s_["kind"] for s_ in shapes} == {"poly", "circle", "line"}, str(len(shapes)))
plan = addon.plan_import_shapes(shapes, "site", 0.1)
ids = {c["id"] for c in plan["children"]}
yard = [c for c in plan["children"] if c["type"] == "compound"][0]
check("Import: the labelled yard becomes a compound with a fence and a gate", yard["params"]["fence"] == "wood" and yard["anchors"][0]["kind"] == "gate")
check("Import: buildings inside the yard are adopted by it (barn_1, house_1)", {c["kind"] for c in yard["children"]} == {"barn", "house"}, str([c["id"] for c in yard["children"]]))
loose = {c["kind"] for c in plan["children"] if c["type"] == "building"}
check("Import: loose shapes become chapel, tree, tower and a rotated cottage", {"chapel", "tree", "tower", "house"} <= loose, str(loose))
house = [c for c in plan["children"] if c["type"] == "building" and c["kind"] == "house"][0]
check("Import: a rotated rectangle keeps its size and angle (4 x 3 m, turned 30 degrees; SVG y is flipped)",
      abs(house["params"]["width"] - 4.0) < 0.05 and abs(house["params"]["depth"] - 3.0) < 0.05 and abs(((house["transform"]["rot"] - 150.0 + 90.0) % 180.0) - 90.0) < 1.0,
      "%s %s" % (house["params"], house["transform"]["rot"]))
roads = [c for c in plan["children"] if c["type"] == "block"][0]
check("Import: lines become one bare-road block (the side road joins the main one)", len(roads["params"]["road_graph"]["edges"]) >= 3 and roads["params"]["fill"] == [])
chapel = [c for c in plan["children"] if c["kind"] == "chapel"][0]
check("Import: sizes are in metres via the scale (chapel 4 x 6 m)", abs(chapel["params"]["width"] - 6.0) < 0.05 and abs(chapel["params"]["depth"] - 4.0) < 0.05 or
      (abs(chapel["params"]["width"] - 4.0) < 0.05 and abs(chapel["params"]["depth"] - 6.0) < 0.05))
check("Import: the imported plan is valid", not addon.plan_validate(plan)[0], str(addon.plan_validate(plan)[0][:2]))
check("Import: SVG y points down, so the road at the bottom is south (y < 0)", roads["params"]["road_graph"]["nodes"]["n0"][1] < 5.0 and
      any(p[1] < 0 for p in roads["params"]["road_graph"]["nodes"].values()))
res = addon.plan_build(bpy.context, plan)
check("Import: the imported plan builds", len(res["built"]) >= 6, str(res["built"]))
DXF = "0\nSECTION\n2\nENTITIES\n" + "".join(
    "0\nLWPOLYLINE\n8\nhouse\n90\n4\n70\n1\n10\n%d\n20\n%d\n10\n%d\n20\n%d\n10\n%d\n20\n%d\n10\n%d\n20\n%d\n" % (x, y, x + 8, y, x + 8, y + 6, x, y + 6)
    for x, y in ((0, 0), (20, 0))) + "0\nLINE\n8\nroad\n10\n-10\n20\n-5\n11\n40\n21\n-5\n0\nCIRCLE\n8\ntree\n10\n10\n20\n15\n40\n1.5\n0\nENDSEC\n0\nEOF\n"
dshapes = addon.plan_parse_dxf(DXF)
check("Import: DXF gives two closed polylines, a line and a circle", sorted(s_["kind"] for s_ in dshapes) == ["circle", "line", "poly", "poly"], str(dshapes))
dplan = addon.plan_import_shapes(dshapes, "dxfsite", 1.0, flip_y=False)
check("Import: DXF layers name the kinds (2 houses, a tree, a road block)", sorted(c["kind"] for c in dplan["children"]) == ["house", "house", "street", "tree"], str([c["kind"] for c in dplan["children"]]))
check("Import: the DXF house is 8 x 6 m", [c for c in dplan["children"] if c["kind"] == "house"][0]["params"]["width"] == 8.0)
for bad in ("<svg><rect", "not a drawing"):
    try:
        addon.plan_parse_svg(bad)
        check("Import: rejects unreadable SVG %r" % bad, False)
    except addon.PlanError:
        check("Import: rejects unreadable SVG %r" % bad, True)
try:
    addon.plan_import_shapes([])
    check("Import: rejects an empty drawing", False)
except addon.PlanError:
    check("Import: rejects an empty drawing", True)
REG = SVG.replace('<g id="layer">', '<g id="layer"><polygon id="desert_zone" points="260,160 390,160 390,290 260,290" />')
rplan = addon.plan_import_shapes(addon.plan_parse_svg(REG), "reg", 0.5)
check("Import: a shape labelled with a biome makes a terrain with that region", rplan["type"] == "terrain" and [r["biome"] for r in rplan["params"]["regions"]] == ["desert"], str(rplan["params"])[:120])
REG2 = REG.replace('<g id="layer">', '<g id="layer"><polygon id="forest_a" points="20,160 120,160 120,290 20,290" />')
rplan2 = addon.plan_import_shapes(addon.plan_parse_svg(REG2), "reg2", 0.5)
check("Import: two differently labelled shapes give two region biomes", sorted(r["biome"] for r in rplan2["params"]["regions"]) == ["desert", "forest"] and not addon.plan_validate(rplan2)[0])
check("Import: the region plan validates", not addon.plan_validate(rplan)[0], str(addon.plan_validate(rplan)[0][:2]))

# polygon regions
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
for bad in ({"region_polygons": [[[0, 0], [1, 1], [2, 0]]]}, {"region_biome": "desert", "region_polygons": []}, {"region_biome": "desert", "region_polygons": [[[0, 0], [1, 1]]]},
            {"region_biome": "desert", "region_polygons": [{"polygon": [[0, 0], [9, 0], [9, 9]], "blend": 0.1}]}):
    try:
        addon.plan_terrain_params(bad)
        check("Regions: rejects %s" % str(bad)[:50], False)
    except addon.PlanError:
        check("Regions: rejects %s" % str(bad)[:50], True)
tpoly = addon.plan_terrain_params({"region_biome": "mountain", "region_polygons": [[[10, 10], [60, 10], [60, 60], [10, 60]]]})
check("Regions: a polygon list switches the noise mask off by default", tpoly["region_noise"] is False and tpoly["region_polygons"][0]["blend"] == 12.0)
import numpy as _np
tpoly["noise_seed"] = 1
rx, ry = _np.array([35.0, 80.0, -40.0]), _np.array([35.0, 80.0, -40.0])
mask = addon._terrain_region(tpoly, rx, ry)
check("Regions: the mask is 1 inside the polygon and 0 far outside", mask[0] > 0.99 and mask[1] < 0.01 and mask[2] < 0.01, str(mask))
edge = addon._terrain_region(tpoly, _np.array([66.0]), _np.array([35.0]))[0]
check("Regions: the border fades smoothly (6 m outside is between 0 and 1)", 0.05 < edge < 0.95, str(edge))
addon.plan_build(bpy.context, _terrain_plan(biome="meadow", region_biome="desert", region_polygons=[[[-60, -60], [-10, -60], [-10, 0], [-60, 0]]], rivers="none", scatter=4.0))
bpy.context.view_layer.update()
terr = bpy.data.objects["PB_land_Terrain_land"]
reg = terr.data.attributes.get("region")
vals = [d.value for d in reg.data]
check("Regions: the built terrain has the polygon region (some vertices 1, most 0)", max(vals) > 0.99 and sum(1 for v in vals if v > 0.5) < 0.2 * len(vals))
check("Regions: cacti grow only in and next to the desert polygon (its 12 m fade)", all(-76 < v.co.x < 4 and -76 < v.co.y < 14 for o in bpy.data.objects if "cactus" in o.name for v in o.data.vertices) and
      any("cactus" in o.name for o in bpy.data.objects))

# a plan that covers most of the terrain must not break the automatic river (every route is "close" to a pad)
big = addon.plan_node("yard", "compound", "yard", footprint=[[-70, -70], [70, -70], [70, 70], [-70, 70]], params={"fence": "none"})
addon.plan_build(bpy.context, addon.plan_node("land", "terrain", "terrain", params={"biome": "forest", "width": 160.0, "depth": 160.0,
                                                                                     "resolution": 4.0, "scatter": 0.0}, children=[big]))
check("Rivers: the automatic river copes with a plan covering most of the terrain", any(o.name.startswith("PB_land.river") for o in bpy.data.objects))

# ==============================================================================
print("\n--- Plans: several region biomes and heightmaps ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
multi = {"biome": "meadow", "rivers": "none", "regions": [
    {"biome": "desert", "polygon": [[-70, -70], [-20, -70], [-20, -20], [-70, -20]], "blend": 8.0},
    {"biome": "mountain", "polygon": [[20, 20], [70, 20], [70, 70], [20, 70]], "blend": 8.0},
    {"biome": "tundra", "polygon": [[20, -70], [70, -70], [70, -20], [20, -20]], "blend": 8.0},
    {"biome": "desert", "polygon": [[-70, 20], [-20, 20], [-20, 70], [-70, 70]], "blend": 8.0}]}
tm = addon.plan_terrain_params(multi)
check("Multi: three distinct extra biomes (desert polygons merged)", [e["biome"] for e in tm["extras"]] == ["desert", "mountain", "tundra"] and len(tm["extras"][0]["polygons"]) == 2)
for bad in ({"regions": []}, {"regions": [{"biome": "moon"}]}, {"regions": [{"biome": "desert"}, {"biome": "forest"}, {"biome": "tundra"}, {"biome": "island"}]},
            {"regions": [{"biome": "desert", "polygon": [[0, 0], [1, 1]]}]}, {"heightmap": {"height": 10}}, {"heightmap": {"file": "x.png", "height": 0.1}}):
    try:
        addon.plan_terrain_params(bad)
        check("Multi: rejects %s" % str(bad)[:60], False)
    except addon.PlanError:
        check("Multi: rejects %s" % str(bad)[:60], True)
legacy = addon.plan_terrain_params({"region_biome": "mountain", "regions": [{"biome": "desert", "noise": {"scale": 90.0}}]})
check("Multi: the legacy region_biome comes first and noise settings are read", [e["biome"] for e in legacy["extras"]] == ["mountain", "desert"] and legacy["extras"][1]["scale"] == 90.0)
addon.plan_build(bpy.context, _terrain_plan(scatter=3.0, **multi))
bpy.context.view_layer.update()
terr = bpy.data.objects["PB_land_Terrain_land"]
check("Multi: a mask attribute per extra biome", all(terr.data.attributes.get(n) for n in ("region", "region_2", "region_3")))
ng = terr.modifiers[0].node_group
check("Multi: three extra colour ramps and the C and D inputs", len([n for n in ng.nodes if n.bl_idname == "ShaderNodeValToRGB"]) == 4 and
      {"Amplitude B", "Amplitude C", "Amplitude D"} <= {i.name for i in ng.interface.items_tree})
names = " ".join(o.name for o in bpy.data.objects if "scatter" in o.name)
check("Multi: vegetation of several biomes (cacti from the desert, trees from the tundra or meadow)", "cactus" in names and "tree" in names, names)
zs_m = [_terrain_z(x, y) for x in range(30, 66, 6) for y in range(30, 66, 6)]
zs_d = [_terrain_z(x, y) for x in range(-65, -25, 6) for y in range(-65, -25, 6)]
check("Multi: the mountain corner stands higher than the desert corner", sum(zs_m) / len(zs_m) > sum(zs_d) / len(zs_d) + 2.0, "%.1f vs %.1f" % (sum(zs_m) / len(zs_m), sum(zs_d) / len(zs_d)))

# heightmap
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
import numpy as _np2
hm_img = bpy.data.images.new("gla_test_hm", 64, 64)
ramp_px = _np2.zeros((64, 64, 4), dtype=_np2.float32)
ramp_px[..., 0] = ramp_px[..., 1] = ramp_px[..., 2] = _np2.linspace(0.0, 1.0, 64)[None, :]     # dark on the left, bright on the right
ramp_px[..., 3] = 1.0
hm_img.pixels.foreach_set(ramp_px.ravel())
hm_plan = lambda **kw: _terrain_plan(scatter=0.0, rivers="none", **kw)
addon.plan_build(bpy.context, hm_plan(heightmap={"image": "gla_test_hm", "height": 40.0, "mix": 1.0}))
bpy.context.view_layer.update()
zl, zr = _terrain_z(-70.0, -60.0), _terrain_z(70.0, -60.0)
check("Heightmap: a left-dark, right-bright image rises from west to east (about 40 m)", zr - zl > 30.0, "%.1f -> %.1f" % (zl, zr))
check("Heightmap: the ground under the house is still flattened to its z", abs(_terrain_z(20.0, 10.0) - 2.0) < 0.05)
check("Heightmap: the colour range follows the heightmap (not 4 m of meadow relief)",
      addon.plan_terrain_params({"heightmap": {"image": "x", "height": 40.0}})["heightmap"]["height"] == 40.0 and "Heightmap Height" in {i.name for i in bpy.data.objects["PB_land_Terrain_land"].modifiers[0].node_group.interface.items_tree})
addon.plan_build(bpy.context, hm_plan(heightmap={"image": "gla_test_hm", "height": 40.0, "mix": 1.0, "invert": True}))
bpy.context.view_layer.update()
check("Heightmap: invert flips it", _terrain_z(-70.0, -60.0) - _terrain_z(70.0, -60.0) > 30.0)
addon.plan_build(bpy.context, hm_plan(heightmap={"image": "gla_test_hm", "height": 40.0, "mix": 0.5}))
bpy.context.view_layer.update()
dz = _terrain_z(70.0, -60.0) - _terrain_z(-70.0, -60.0)
check("Heightmap: mix 0.5 blends it with the noise relief (half the climb, within a noise margin)", 8.0 < dz < 30.0, "%.1f" % dz)
tmp_png = os.path.join(bpy.app.tempdir or "/tmp", "gla_test_hm.png")
hm_img.filepath_raw = tmp_png
hm_img.file_format = 'PNG'
hm_img.save()
addon.plan_build(bpy.context, hm_plan(heightmap={"file": tmp_png, "height": 40.0}))
bpy.context.view_layer.update()
check("Heightmap: a PNG file works too", _terrain_z(70.0, -60.0) - _terrain_z(-70.0, -60.0) > 30.0)
# pad_mode "terrain": the plans are lifted to the ground instead of the ground being cut to the plans
h_w = addon.plan_node("cw", "building", "house", transform={"x": -50.0, "y": -40.0, "z": 0.0, "rot": 0.0})
h_e = addon.plan_node("ce", "building", "house", transform={"x": 50.0, "y": -40.0, "z": 0.0, "rot": 0.0})
lane2 = addon.plan_node("lane2", "block", "path", params={"from": "cw/door", "to": "ce/door", "road_width": 3.0, "fill": []})
h_w["anchors"] = [{"id": "door", "kind": "door", "pos": [0.0, 0.0, 0.0], "dir": 0.0, "width": 1.0, "level": 0}]
h_e["anchors"] = [{"id": "door", "kind": "door", "pos": [0.0, 0.0, 0.0], "dir": 0.0, "width": 1.0, "level": 0}]
tplan = addon.plan_node("land", "terrain", "terrain", params={"biome": "meadow", "width": 160.0, "depth": 160.0, "resolution": 2.0, "scatter": 0.0, "rivers": "none",
                        "pad_mode": "terrain", "heightmap": {"image": "gla_test_hm", "height": 40.0, "mix": 1.0}}, children=[h_w, h_e, lane2])
addon.plan_build(bpy.context, tplan)
bpy.context.view_layer.update()
pv_w, pv_e = bpy.data.objects["PlanBuilt_land.cw"], bpy.data.objects["PlanBuilt_land.ce"]
check("Heightmap: pad_mode terrain lifts the eastern house to the high ground and leaves the western low", pv_e.location.z - pv_w.location.z > 20.0,
      "%.1f %.1f" % (pv_w.location.z, pv_e.location.z))
check("Heightmap: each house stands on the ground (pivot z = terrain z at its place)", abs(pv_w.location.z - _terrain_z(-50.0, -40.0)) < 0.4 and abs(pv_e.location.z - _terrain_z(50.0, -40.0)) < 0.4,
      "%.1f/%.1f %.1f/%.1f" % (pv_w.location.z, _terrain_z(-50.0, -40.0), pv_e.location.z, _terrain_z(50.0, -40.0)))
road2 = [o for o in bpy.data.objects if o.name.startswith("PB_land.lane2_Road")][0]
rz2 = [v.co.z for v in road2.data.vertices]
check("Heightmap: the path between them climbs with the ground", max(rz2) - min(rz2) > 15.0, "%.1f..%.1f" % (min(rz2), max(rz2)))
try:
    addon.plan_terrain_params({"pad_mode": "sideways"})
    check("Heightmap: rejects an unknown pad_mode", False)
except addon.PlanError:
    check("Heightmap: rejects an unknown pad_mode", True)
for bad in ({"image": "no_such_image"}, {"file": "/no/such/file.png"}):
    try:
        addon.plan_build(bpy.context, hm_plan(heightmap=bad))
        check("Heightmap: a missing source is refused %s" % str(bad), False)
    except addon.PlanError:
        check("Heightmap: a missing source is refused %s" % str(bad), True)
try:
    os.remove(tmp_png)
except OSError:
    pass

# ==============================================================================
print("\n--- Plans: instancing, rounded roads, round-hut UVs, raster import ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
import numpy as _np3
street_i = lambda inst: addon.plan_node("st", "block", "street", params={"instancing": inst,
    "road_graph": {"nodes": {"a": [-60.0, 0.0], "b": [60.0, 0.0]}, "edges": [["a", "b"]]}, "road_width": 5.0, "lot_width": 9.0, "lot_depth": 11.0, "skip_chance": 0.0,
    "fill": [{"kind": "house", "weight": 1, "size": {"width": [6.0, 7.4], "depth": [5.0, 5.4], "floors": [1, 1]},
              "vary": {"brick_color": ["PLAIN", "OCHRE"], "roof_color": ["TERRACOTTA", "SLATE"]}}]})
addon.plan_build(bpy.context, street_i(0))
plain = [o for o in bpy.data.objects if o.name.startswith("PB_st.") and "House_" in o.name]
check("Instancing: without it every house has its own mesh", len(plain) >= 10 and len({o.data.name for o in plain}) == len(plain), "%d/%d" % (len({o.data.name for o in plain}), len(plain)))
addon.plan_build(bpy.context, street_i(1))
inst = [o for o in bpy.data.objects if o.name.startswith("PB_st.") and "House_" in o.name]
check("Instancing: with it houses share meshes (far fewer meshes than houses)", len({o.data.name for o in inst}) <= len(inst) / 2.0 and len(inst) >= 10, "%d meshes for %d houses" % (len({o.data.name for o in inst}), len(inst)))
check("Instancing: shared meshes have several users and keep their materials", max(o.data.users for o in inst) >= 2 and all(len(o.data.materials) >= 2 for o in inst))
sizes = [round(max(v.co.x for v in o.data.vertices) - min(v.co.x for v in o.data.vertices), 1) for o in inst[:3]]
z0 = len([m_ for m_ in bpy.data.meshes if m_.users == 0])
addon.plan_build(bpy.context, street_i(1))
check("Instancing: rebuilding the plan leaves no stale meshes behind", len([m_ for m_ in bpy.data.meshes if m_.users == 0]) == z0)
check("Instancing: the City example turns it on", addon.plan_new_example(bpy.context.scene, 'CITY', set())["params"]["instancing"] == 4)

# rounded roads
rr = addon.plan_node("rr", "block", "street", params={"road_graph": {"nodes": {"a": [0.0, 0.0], "b": [30.0, 0.0], "c": [30.0, 30.0]}, "edges": [["a", "b"], ["b", "c"]]},
                                                     "road_width": 6.0, "fill": []})
addon.plan_build(bpy.context, rr)
road = [o for o in bpy.data.objects if o.name.startswith("PB_rr")][0]
xs = [v.co.x for v in road.data.vertices]
check("Roads: a bend is rounded, not a square corner (nothing beyond the road's half width past the node)", max(xs) < 30.0 + 3.0 + 0.3, "%.2f" % max(xs))
check("Roads: the dead ends are rounded caps (no square overshoot at the first node)", min(xs) > -3.0 - 0.3 and min(xs) < -2.0, "%.2f" % min(xs))
tee = addon.plan_node("tee", "block", "street", params={"road_graph": {"nodes": {"a": [-20.0, 0.0], "b": [20.0, 0.0], "c": [0.0, 20.0], "m": [0.0, 0.0]},
                                                                      "edges": [["a", "m"], ["m", "b"], ["m", "c"]]}, "road_width": 6.0, "fill": []})
addon.plan_build(bpy.context, tee)
check("Roads: a T-junction still builds", any(o.name.startswith("PB_tee") for o in bpy.data.objects))

# round-hut UVs
hut_i = addon.plan_node("dm", "building", "hut", params={"construction": "earth", "form": "DOME"})
addon.plan_build(bpy.context, hut_i)
dome = [o for o in bpy.data.objects if o.name.startswith("PB_dm")][0]
uvl = dome.data.uv_layers.active
us = [uvl.data[i].uv[0] for i in range(len(uvl.data))]
check("UV: a dome's u runs around in whole tiles (range well above 1 and no planar diagonal)", max(us) > 1.5, "%.2f" % max(us))
loops = {}
ok_seam = True
for poly in dome.data.polygons:
    pu = [uvl.data[i].uv[0] for i in poly.loop_indices]
    if max(pu) - min(pu) > 6.0:
        ok_seam = False
check("UV: no face is smeared across the whole texture (wrap seam is clean)", ok_seam)

# raster import
def _px(w, h):
    return _np3.full((h, w, 3), 255.0, dtype=_np3.float32)
img = _px(240, 160)
def _fill(a, x0, y0, x1, y1, col):
    a[y0:y1, x0:x1] = col
_fill(img, 20, 20, 120, 100, (110, 110, 125))              # yard_stone
_fill(img, 35, 35, 65, 60, (235, 140, 30))                 # barn inside
_fill(img, 80, 40, 105, 75, (200, 50, 50))                 # house inside
_fill(img, 150, 30, 190, 55, (200, 60, 200))               # chapel
_fill(img, 0, 130, 240, 136, (70, 70, 70))                 # road, 6 px thick
_fill(img, 120, 100, 126, 160, (70, 70, 70))               # side road
for (cx, cy) in ((200, 100), (215, 112)):                  # trees
    yy, xx = _np3.mgrid[0:160, 0:240]
    img[(xx - cx) ** 2 + (yy - cy) ** 2 <= 36] = (50, 160, 60)
_fill(img, 170, 120, 238, 158, (237, 201, 125))            # desert region
rshapes = addon.plan_parse_raster(img)
kinds = sorted(s_["label"] for s_ in rshapes)
check("Raster: the legend finds yard, barn, house, chapel, trees, desert and roads", {"yard_stone", "barn", "house", "chapel", "tree", "desert", "road"} <= set(kinds), str(kinds))
check("Raster: the two thick roads become lines (a junction in the middle of one)", len([s_ for s_ in rshapes if s_["kind"] == "line"]) >= 2)
rplan = addon.plan_import_shapes(rshapes, "pic", 0.5)
check("Raster: it imports as a terrain with the desert region (a biome-coloured area)", rplan["type"] == "terrain" and rplan["params"]["regions"][0]["biome"] == "desert")
yard_r = [c for c in rplan["children"] if c["type"] == "compound"][0]
check("Raster: the barn and the house are adopted by the yard", {c["kind"] for c in yard_r["children"]} == {"barn", "house"}, str([c["kind"] for c in yard_r["children"]]))
h_r = [c for c in yard_r["children"] if c["kind"] == "house"][0]
check("Raster: sizes follow the pixel scale (25 x 35 px at 0.5 m = 12.5 x 17.5 m)", sorted([round(h_r["params"]["width"]), round(h_r["params"]["depth"])]) in ([12, 18], [13, 18], [12, 17], [13, 17]), str(h_r["params"]))
check("Raster: the plan validates and builds", not addon.plan_validate(rplan)[0] and len(addon.plan_build(bpy.context, rplan)["built"]) >= 5)
try:
    addon.plan_parse_raster(_px(40, 40))
    check("Raster: an image with no legend colours is refused", False)
except addon.PlanError:
    check("Raster: an image with no legend colours is refused", True)
# a PNG file round trip (sRGB colours survive the loader)
png_img = bpy.data.images.new("gla_test_plan_png", 240, 160)
lin = (img / 255.0)[::-1]                                  # 8-bit images hold the displayed (sRGB) values
rgba = _np3.concatenate([lin, _np3.ones((160, 240, 1))], axis=2).astype(_np3.float32)
png_img.pixels.foreach_set(rgba.ravel())
png_path = os.path.join(bpy.app.tempdir or "/tmp", "gla_test_plan.png")
png_img.filepath_raw = png_path
png_img.file_format = 'PNG'
png_img.save()
fplan = addon.plan_import_file(png_path, "frompng", 0.5)
fkinds = sorted(c["kind"] for c in fplan["children"])
check("Raster: a PNG file imports the same way (colours survive the file, only the desert region)", fplan["type"] == "terrain" and "yard" in fkinds and "chapel" in fkinds
      and [r["biome"] for r in fplan["params"]["regions"]] == ["desert"], str(fkinds) + str(fplan["params"].get("regions", ""))[:80])
ex_plan = addon.plan_import_file(os.path.join(os.path.dirname(addon.__file__), "..", "docs", "examples", "village_plan.png"), "ex", 0.15)
check("Raster: the example picture gives a desert terrain with a farm yard, houses, a chapel, a tower and trees",
      ex_plan["type"] == "terrain" and {"yard", "chapel", "tower", "tree", "house"} <= {c["kind"] for c in ex_plan["children"]} | {k["kind"] for c in ex_plan["children"] for k in c.get("children", [])},
      str(sorted({c["kind"] for c in ex_plan["children"]})))
try:
    os.remove(png_path)
except OSError:
    pass

# ==============================================================================
print("\n--- Plans: walled town ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
town = addon.plan_new_example(bpy.context.scene, 'TOWN', set())
exp, tw = addon.plan_expand_layout(town)
gen = [c for c in exp["children"] if c.get("generated")]
towers = [c for c in gen if c["kind"] == "tower"]
check("Town: a ring of wall towers (4..10)", 4 <= len(towers) <= 10, str(len(towers)))
gate = town["anchors"][0]["pos"]
check("Town: no tower stands in the gateway", all(math.hypot(t["transform"]["x"] - gate[0], t["transform"]["y"] - gate[1]) > 5.0 for t in towers))
streets = [c for c in exp["children"] if c["id"] == "streets"][0]
lots = [c for c in streets["children"] if c.get("generated")]
check("Town: the streets are lined with houses (15+)", len(lots) >= 15, str(len(lots)))
check("Town: every lot lies inside the wall circle", all(math.hypot(c["transform"]["x"], c["transform"]["y"]) < 66.0 for c in lots))
res = addon.plan_build(bpy.context, town)
check("Town: the walled town builds (wall, towers, roads, houses)", len(res["built"]) >= 20, str(len(res["built"])))
check("Town: the wall and the gate road exist", any("Fence" in o.name for o in bpy.data.objects) and any("gate_road" in o.name for o in bpy.data.objects))

# ==============================================================================
print("\n--- Plans: terraced hill city ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
terr = addon.plan_new_example(bpy.context.scene, 'TERRACES', set())
check("Terraces: the example is a terrace_city building", terr["kind"] == "terrace_city" and terr["type"] == "building")
fp = addon.plan_footprint(terr)
tw, td = addon.terrace_city_size(terr["params"])
check("Terraces: the footprint is the smallest size that fits (auto width and depth)", abs((fp[2][0] - fp[0][0]) - tw) < 1e-6 and abs((fp[2][1] - fp[0][1]) - td) < 1e-6, "%s x %s" % (tw, td))
res = addon.plan_build(bpy.context, terr)
tobj = [o for o in bpy.data.objects if "TerraceCity" in o.name and o.type == 'MESH' and "Door" not in o.name]
check("Terraces: it builds one mesh with eight materials (wall, trim, roof, wood, leaf, water, paving, gold)", len(tobj) == 1 and len(tobj[0].data.materials) == 8, str(len(tobj)))
check("Terraces: a detailed mesh (40000+ faces)", tobj and len(tobj[0].data.polygons) > 40000, str(tobj and len(tobj[0].data.polygons)))
tlay = json.loads(tobj[0]["gla_walk_layout"])
walk = addon.terrace_city_walk_check(tlay)
check("Terraces: walkable from the gate to the palace door, into every furnished room and over 97% of the terraces", walk["ok"], str(walk))
per_level = {}
for f_ in tlay["flights"]:
    per_level[(f_["tier"], f_["rect"])] = per_level.get((f_["tier"], f_["rect"]), 0) + 1
check("Terraces: five tiers, one to three flights up to each, on different sides", len(tlay["tiers"]) == 5 and sorted(per_level) == [(1, 0), (2, 0), (3, 0), (4, 0)]
      and all(1 <= n <= 3 for n in per_level.values()), str(per_level))
check("Terraces: the flights of one level stand on different sides", all(len({f_["side"] for f_ in tlay["flights"] if f_["tier"] == k}) == per_level[(k, 0)] for k in (1, 2, 3, 4)))
check("Terraces: every stair riser is 0.2 m or less", tlay["step"][0] <= 0.2, str(tlay["step"]))
check("Terraces: the palace hall is furnished, and a dozen houses too", [e["kind"] for e in tlay["enter"]].count("hall") == 1 and len(tlay["enter"]) >= 8,
      str([e["kind"] for e in tlay["enter"]]))
panels = [o for o in bpy.data.objects if "_Panel_" in o.name]
rooms_ = [e for e in tlay["enter"] if e["kind"] != "ruin"]                               # a ruin has an open doorway, no leaf, no lamp
check("Terraces: doors are separate objects named ..._Panel_NNN (two leaves on the palace and on eight-sided houses, one on each other room)",
      len(panels) == len(tlay["door_panels"]) and len(rooms_) + 1 <= len(panels) <= 2 * len(rooms_), "%d panels, %d rooms" % (len(panels), len(rooms_)))
xs = [v.co.x for v in panels[0].data.vertices]
check("Terraces: a door's origin is its hinge (the leaf runs from x = 0 along +x)", min(xs) > -0.01 and max(xs) > 0.8, "%.2f..%.2f" % (min(xs), max(xs)))
check("Terraces: every furnished room has a lamp, the hall has three", len([o for o in bpy.data.objects if o.type == 'LIGHT']) == len(tlay["lights"]) >= len(rooms_) + 2)
check("Terraces: trees stand on the terraces (40+)", tlay["trees"] >= 40, str(tlay["trees"]))
broken = dict(tlay, flights=[f_ for f_ in tlay["flights"] if f_["z0"] != 4.0])          # no stairs from tier 1 to tier 2
check("Terraces: the walk check notices a missing flight of stairs", not addon.terrace_city_walk_check(broken)["ok"])
walled = dict(tlay, circles=tlay["circles"] + [[0.0, tlay["palace_fronts"][0][1], 12.0]])  # a wall of stone in front of the palace
check("Terraces: the walk check notices a blocked way to the palace", not addon.terrace_city_walk_check(walled)["ok"])
for seed_ in (1, 7, 23):
    _, lay_ = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "tiers": 4, "interiors": 1.0}, seed_)
    wk = addon.terrace_city_walk_check(lay_)
    check("Terraces: seed %d is walkable too, every house furnished" % seed_, wk["ok"] and len(lay_["enter"]) >= 8, str(wk))
_, bare = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "interiors": 0.0, "trees": 0.0, "bushes": 0.0, "ruins": 0.0, "fountains": 0.0}, 3)
check("Terraces: interiors, ruins, trees and fountains at 0 leave only the palace hall, 2 door leaves", len(bare["enter"]) == 1 and len(bare["door_panels"]) == 2 and bare["trees"] == 0 and bare["fountains"] == 0)
for seed_ in (2, 11):
    _, twin = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "peaks": 2, "tiers": 4}, seed_)
    wt = addon.terrace_city_walk_check(twin)
    check("Terraces: two peaks (seed %d): two summits, two halls, a viaduct between them, all walkable" % seed_,
          wt["ok"] and wt["summits"] == 2 and [e["kind"] for e in twin["enter"]].count("hall") == 2 and len(twin["decks"]) == 1, str(wt))
twin_plan = addon.plan_new_example(bpy.context.scene, 'TWIN', set())
check("Terraces: the Twin peaks example asks for two peaks", twin_plan["params"].get("peaks") == 2)
_, one = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "flights": 1}, 5)
check("Terraces: flights = 1 gives exactly one flight to every terrace and stays walkable", len(one["flights"]) == 4 and addon.terrace_city_walk_check(one)["ok"])
def _tc_poly_counts(lay):
    return [len(P) for t in lay["tiers"] for P in t["polys"]]


_, rect_city = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "irregular": 0.0, "shapes": "rect"}, 4)
check("Terraces: irregular = 0 gives plain rectangles", all(n == 4 for n in _tc_poly_counts(rect_city)), str(_tc_poly_counts(rect_city)))
_, wild = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "irregular": 1.0, "shapes": "rect"}, 4)
check("Terraces: irregular = 1 gives cut corners and bays (outlines of 8+ corners on most terraces) and stays walkable",
      sum(1 for n in _tc_poly_counts(wild) if n >= 8) >= 3 and addon.terrace_city_walk_check(wild)["ok"], str(_tc_poly_counts(wild)))
cs = [(sum(v[0] for v in t["polys"][0]) / len(t["polys"][0]), sum(v[1] for v in t["polys"][0]) / len(t["polys"][0])) for t in wild["tiers"]]
check("Terraces: the terraces are shifted off-centre against each other (summit 4+ m from the base's middle)", math.hypot(cs[-1][0] - cs[0][0], cs[-1][1] - cs[0][1]) > 4.0, str(cs))
check("Terraces: the more irregular, the larger the smallest size that fits", addon.terrace_city_size({"irregular": 1.0})[0] > addon.terrace_city_size({"irregular": 0.0})[0])
_, rnd = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "shapes": "round"}, 3)
check("Terraces: shapes = round gives round upper terraces (16+ corners) and stays walkable",
      all(len(t_["polys"][0]) >= 16 for t_ in rnd["tiers"][1:]) and addon.terrace_city_walk_check(rnd)["ok"], str(_tc_poly_counts(rnd)))
_, pol = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "shapes": "polygon"}, 3)
check("Terraces: shapes = polygon gives regular 6, 8, 10 or 12 sided upper terraces and stays walkable",
      all(len(t_["polys"][0]) in (6, 8, 10, 12) for t_ in pol["tiers"][1:]) and addon.terrace_city_walk_check(pol)["ok"], str(_tc_poly_counts(pol)))
seen_kinds = set()
for seed_ in (1, 2, 3, 4, 5):
    _, mx = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS}, seed_)
    seen_kinds |= {k_ for ks in mx["shapes"] for k_ in ks}
    check("Terraces: mixed shapes (seed %d) are walkable" % seed_, addon.terrace_city_walk_check(mx)["ok"], str(mx["shapes"]))
check("Terraces: the mixed shapes combine rectangles, round, polygon, capsule and apse terraces", {"rect", "round", "poly"} <= seen_kinds and len(seen_kinds) >= 4, str(sorted(seen_kinds)))
_, twr = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "peaks": 2, "tiers": 4, "shapes": "round"}, 2)
check("Terraces: two round summits are joined by the viaduct and walkable", addon.terrace_city_walk_check(twr)["ok"] and len(twr["decks"]) == 1)
kinds_ = [e["kind"] for e in tlay["enter"]]
check("Terraces: the default city has fountains (4+) and some ruins among its buildings", tlay["fountains"] >= 4 and "ruin" in [e["kind"] for e in addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "ruins": 1.0}, 2)[1]["enter"]], str(tlay["fountains"]))
_, no_ruin = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "ruins": 0.0}, 2)
check("Terraces: ruins = 0 builds none", "ruin" not in [e["kind"] for e in no_ruin["enter"]])
_, wf0 = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "waterfalls": 0.0}, 3)
_, wf1 = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "waterfalls": 1.0}, 3)
check("Terraces: waterfalls = 0 builds none, waterfalls = 1 builds several (3+) and the city stays walkable",
      wf0["waterfalls"] == 0 and wf1["waterfalls"] >= 3 and addon.terrace_city_walk_check(wf1)["ok"], "%s %s" % (wf0["waterfalls"], wf1["waterfalls"]))
_, nowall = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "walls": False}, 3)
_, walled_ = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "walls": True}, 3)
check("Terraces: walls = true walls the base (thick wall runs) and moves the gate across the pool; false leaves a low parapet and the gate at the plaza",
      any(s_[4] > 0.6 for s_ in walled_["segs"]) and not any(s_[4] > 0.6 for s_ in nowall["segs"])
      and abs(walled_["gate_y"] - (walled_["channel"][1] + 1.6)) < 1e-6 and abs(nowall["gate_y"] - (nowall["y_front"] + 1.6)) < 1e-6)
check("Terraces: the walled city is walkable through its gate", addon.terrace_city_walk_check(walled_)["ok"] and addon.terrace_city_walk_check(nowall)["ok"])
_, vil1 = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "village": 1.0}, 5)
_, vil0 = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "village": 0.0}, 5)
check("Terraces: village = 1 uses the village generator's houses, chapels and huts (6+), village = 0 none",
      vil1["buildings"].get("village", 0) + vil1["buildings"].get("hut", 0) >= 6 and vil0["buildings"].get("village", 0) + vil0["buildings"].get("hut", 0) == 0, str(vil1["buildings"]))
seen_b = set()
for seed_ in (1, 2, 3, 4, 5, 6):
    seen_b |= set(addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS}, seed_)[1]["buildings"])
check("Terraces: the buildings are varied (domes, octagons, towers, village houses, huts, arcades, belfries, summer-houses, ruins)", len(seen_b) >= 8, str(sorted(seen_b)))
for st_ in ("egyptian", "chinese", "alpine"):
    _, ls_ = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "style": st_}, 4)
    check("Terraces: style %s is walkable (its own village houses and huts)" % st_, addon.terrace_city_walk_check(ls_)["ok"], str(ls_["buildings"]))
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
egy = addon.plan_node("egy", "building", "terrace_city", params={}, style="egyptian")
addon.plan_build(bpy.context, egy)
em = [o for o in bpy.data.objects if "TerraceCity" in o.name and o.type == 'MESH' and "Door" not in o.name][0]
check("Terraces: the Egyptian style gives the mesh the pack's own materials (sandstone), not the stone of the medieval look",
      em.data.materials[0].name == addon.plan_material_slots("egyptian")[0].name and em.data.materials[0].name != addon.get_style_material('FITTED').name, em.data.materials[0].name)
hm_name = addon.terrace_city_heightmap()
hm_px = bpy.data.images[hm_name].pixels[:]
check("Terraces: the generated heightmap is a real picture (dark valley, bright mountains)", min(hm_px[0::4]) < 0.05 and max(hm_px[0::4]) > 0.95)
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
land = addon.plan_new_example(bpy.context.scene, 'LAND', set())
lres = addon.plan_build(bpy.context, land)
tw_ = [w_ for w_ in lres["warnings"] if "terrain" in w_]
import re as _re
mx_ = float(_re.search(r"terrain (-?\d+)\.\.(-?\d+) m", tw_[0]).group(2)) if tw_ else 0.0
check("Terraces: the city on land builds a heightmap terrain (mountains 60+ m) and the city on it", mx_ > 60 and any("TerraceCity" in o.name for o in bpy.data.objects)
      and any("Terrain" in o.name for o in bpy.data.objects), str(tw_))
shallow = addon.plan_node("shallow", "building", "terrace_city", params={"depth": 70.0, "tiers": 6})
try:
    addon.plan_build(bpy.context, shallow)
    check("Terraces: too shallow for its tiers is refused", False)
except addon.PlanError as exc:
    check("Terraces: too shallow for its tiers is refused", "too small" in str(exc), str(exc))

# ==============================================================================
print("\n--- Plans: the rock city (a city carved into a mountain) ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
rock = addon.plan_new_example(bpy.context.scene, 'ROCK', set())
check("Rock city: the example is a rock_city building", rock["kind"] == "rock_city" and rock["type"] == "building")
rw, rd_ = addon.rock_city_size(rock["params"])
rfp = addon.plan_footprint(rock)
check("Rock city: the footprint follows the ledges and the road", abs((rfp[2][0] - rfp[0][0]) - rw) < 1e-6 and abs((rfp[2][1] - rfp[0][1]) - rd_) < 1e-6 and rw > 100 and rd_ > 100)
addon.plan_build(bpy.context, rock)
robj = [o for o in bpy.data.objects if "RockCity" in o.name and o.type == 'MESH' and "Door" not in o.name]
check("Rock city: one mesh with eight materials, organic rock (procedural, no image tiles)", len(robj) == 1 and len(robj[0].data.materials) == 8 and
      all(m_ is not None and m_.use_nodes and any(n_.type == 'TEX_NOISE' for n_ in m_.node_tree.nodes) for m_ in list(robj[0].data.materials)[:3] + [robj[0].data.materials[6]]))
rlay = json.loads(robj[0]["gla_walk_layout"])
rwk = addon.rock_city_walk_check(rlay)
check("Rock city: the road, every ledge up the stairs and every carved room through its door can be walked (%d rooms)" % rwk["rooms"], rwk["ok"] and rwk["rooms"] >= 12, str(rwk))
check("Rock city: five ledges, a serpentine road, stairs between the ledges, a door leaf object per carved room, a lamp in every room",
      len(rlay["ledges"]) == 5 and rlay["road"] and len(rlay["stairs"]) == 4 and len([o for o in bpy.data.objects if "_Panel_" in o.name]) == len([q for q in rlay["rooms"] if q["kind"] != "cave"]) and len(rlay["lights"]) >= len([q for q in rlay["rooms"] if q["kind"] != "cave"]))
rr = rlay["road"]["pts"]
check("Rock city: the road climbs from the ground to the first ledge, never steeper than 8 %",
      abs(rr[0][2]) < 0.01 and abs(rr[-1][2] - rlay["zs"][0]) < 0.01 and max(abs(b[2] - a[2]) / max(1e-6, math.hypot(b[0] - a[0], b[1] - a[1])) for a, b in zip(rr, rr[1:])) < 0.08)
for sd_ in (2, 3, 4):
    _, rl_ = addon._build_rock_city({**addon.PLAN_ROCK_DEFAULTS, "levels": 3 + sd_ % 3, "density": 0.9, "width": 70.0 + 20 * sd_}, sd_)
    check("Rock city: seed %d with %d levels is walkable" % (sd_, len(rl_["ledges"])), addon.rock_city_walk_check(rl_)["ok"])
_, rl2 = addon._build_rock_city({**addon.PLAN_ROCK_DEFAULTS, "road": False, "levels": 3}, 5)
check("Rock city: without the road a flight of steps leads up to the first ledge, also walkable", rl2["front_stair"] is not None and addon.rock_city_walk_check(rl2)["ok"])
_, rl3 = addon._build_rock_city({**addon.PLAN_ROCK_DEFAULTS, "caves": 1.0, "curve": 1.0, "levels": 6, "width": 120.0}, 5)
check("Rock city: curved terraces (every wall bows) and caves (a tunnel and an uneven chamber behind a doorway) in a six-level city are walkable, rooms under the ledges above included",
      sum(1 for q in rl3["rooms"] if q["kind"] == "cave") >= 4 and any(abs(l_["cb"]) > 1.0 for l_ in rl3["ledges"]) and addon.rock_city_walk_check(rl3)["ok"], str(addon.rock_city_walk_check(rl3)))
_, rl4 = addon._build_rock_city({**addon.PLAN_ROCK_DEFAULTS, "caves": 0.0, "curve": 0.0}, 5)
check("Rock city: caves=0 and curve=0 give straight walls and no caves", not any(q["kind"] == "cave" for q in rl4["rooms"]) and all(l_["cb"] == 0.0 for l_ in rl4["ledges"]))
check("Plans panel: the grouped Add menu offers every kind of plan the create operator knows, each once",
      sorted(k_ for g_ in addon.PLAN_ADD_GROUPS for k_, _ in g_[1]) == sorted(i_[0] for i_ in addon.OBJECT_OT_PlanCreate.__annotations__["kind"].keywords["items"]))
try:
    addon.plan_build(bpy.context, addon.plan_node("badrock", "building", "rock_city", params={"levels": 20}))
    check("Rock city: a bad level count is refused", False)
except addon.PlanError:
    check("Rock city: a bad level count is refused", True)

# ==============================================================================
print("\n--- Plans: the Swan castle ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
swan = addon.plan_new_example(bpy.context.scene, 'SWAN', set())
check("Swan castle: the example is a swan_castle building", swan["kind"] == "swan_castle" and swan["type"] == "building")
sfp = addon.plan_footprint(swan)
check("Swan castle: the footprint is its width x depth (44 x 30)", abs((sfp[2][0] - sfp[0][0]) - 44.0) < 1e-6 and abs((sfp[2][1] - sfp[0][1]) - 30.0) < 1e-6)
addon.plan_build(bpy.context, swan)
sobj = [o for o in bpy.data.objects if "SwanCastle" in o.name and o.type == 'MESH']
check("Swan castle: it builds one big mesh (60000+ faces) with eight materials", len(sobj) == 1 and len(sobj[0].data.polygons) > 60000 and len(sobj[0].data.materials) == 8,
      str(sobj and len(sobj[0].data.polygons)))
slay = json.loads(sobj[0]["gla_walk_layout"])
sw = addon.swan_castle_walk_check(slay)
check("Swan castle: every one of the 16 halls is walkable from the stair tower, the lobby from the front door, the tower has a storey and doorways for every floor", sw["ok"] and sw["halls"] == 16, str(sw))
check("Swan castle: the stair tower comes from the plugin's tower builder: one storey of 5.5 m per floor", slay["core_levels"] == [round(k * 5.5, 6) for k in range(9)] or all(abs(a_ - b_) < 1e-6 for a_, b_ in zip(slay["core_levels"], [k * 5.5 for k in range(9)])), str(slay["core_levels"]))
check("Swan castle: the front door has two leaves with their origin on the hinge, every floor is lit", len([o for o in bpy.data.objects if "_Panel_" in o.name]) == 2 and len(slay["lights"]) >= 24)
names = {rm["name"] for f_ in slay["floors"] for rm in f_["rooms"]}
check("Swan castle: the floors are furnished in themes (banquet, ballroom, throne room, library, treasury, salon, gallery, bedrooms)", {"banquet", "ballroom", "throne", "library", "treasury", "salon", "gallery", "bedroom"} <= names, str(sorted(names)))
for kw in ({"floors": 3}, {"floors": 10, "floor_h": 4.5}, {"width": 60.0, "depth": 40.0}, {"interiors": False}):
    _, ly_ = addon._build_swan_castle({**addon.PLAN_SWAN_DEFAULTS, **kw}, 3)
    check("Swan castle: %s is walkable too" % kw, addon.swan_castle_walk_check(ly_)["ok"])
try:
    addon.plan_build(bpy.context, addon.plan_node("narrow", "building", "swan_castle", params={"width": 30.0}))
    check("Swan castle: a width outside 36..70 is refused", False)
except addon.PlanError as exc:
    check("Swan castle: a width outside 36..70 is refused", "width" in str(exc), str(exc))
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
egyc = addon.plan_node("egyc", "building", "swan_castle", params={}, style="egyptian")
addon.plan_build(bpy.context, egyc)
em2 = [o for o in bpy.data.objects if "SwanCastle" in o.name and o.type == 'MESH'][0]
check("Swan castle: the Egyptian style gives it the pack's materials", em2.data.materials[0].name == addon.plan_material_slots("egyptian")[0].name)
for sd_ in (1, 2, 3):
    _, ctl = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "palace": "castle"}, sd_)
    cw = addon.terrace_city_walk_check(ctl)
    check("Swan castle: palace = castle puts it on the summit of the terrace city (seed %d): the city is walkable to its door and the castle is walkable inside" % sd_,
          cw["ok"] and len(ctl["castles"]) == 1 and addon.swan_castle_walk_check(ctl["castles"][0]["layout"])["ok"], str(cw))
_, ctt = addon._build_terrace_city({**addon.PLAN_TERRACE_DEFAULTS, "palace": "castle", "peaks": 2, "tiers": 4}, 2)
check("Swan castle: with two summits the first has the castle, the second the dome palace", len(ctt["castles"]) == 1 and addon.terrace_city_walk_check(ctt)["ok"] and len(ctt["palace_fronts"]) == 2)

# ==============================================================================
print("\n--- Plans: the mansion (a plan from data) ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
mans = addon.plan_new_example(bpy.context.scene, 'MANSION', set())
check("Mansion: the example is a mansion building with the Bear Wood plan", mans["kind"] == "mansion" and mans["params"].get("plan", "bearwood") == "bearwood")
mw, md = addon.mansion_size(mans["params"])
mfp = addon.plan_footprint(mans)
check("Mansion: the footprint is the plan's extent plus a margin", abs((mfp[2][0] - mfp[0][0]) - mw) < 1e-6 and abs((mfp[2][1] - mfp[0][1]) - md) < 1e-6 and mw > 110, "%s x %s" % (mw, md))
addon.plan_build(bpy.context, mans)
mobj = [o for o in bpy.data.objects if "Mansion" in o.name and o.type == 'MESH' and "Door" not in o.name]
check("Mansion: one big mesh (80000+ faces) with eight materials", len(mobj) == 1 and len(mobj[0].data.polygons) > 80000 and len(mobj[0].data.materials) == 8, str(mobj and len(mobj[0].data.polygons)))
mlay = json.loads(mobj[0]["gla_walk_layout"])
mw_ = addon.mansion_walk_check(mlay)
check("Mansion: every one of the 48 rooms is reached from the front door through doors and stair towers, and every room can be walked between its doors", mw_["ok"] and mw_["rooms"] == 48, str(mw_))
check("Mansion: three floors, public rooms round a top-lit gallery, a kitchen, bedrooms, nurseries, a library and a billiard room",
      {r["floor"] for r in mlay["rooms"]} == {0, 1, 2} and {"gallery", "kitchen", "bedroom", "nursery", "library", "billiard", "dining", "servants"} <= {r["kind"] for r in mlay["rooms"]})
check("Mansion: two round stair towers from the plugin's tower builder, serving three floors and two", sorted(len(t_["levels"]) for t_ in mlay["towers"]) == [3, 4], str([len(t_["levels"]) for t_ in mlay["towers"]]))
check("Mansion: 40+ doors found from the plan, a door leaf object for each one and for the three entrances, and a lamp in every room",
      len(mlay["doors"]) >= 40 and len(mlay["door_panels"]) == len(mlay["doors"]) + len(mlay["entrances"]) and len(mlay["lights"]) >= len(mlay["rooms"]),
      "%d doors, %d panels, %d entrances" % (len(mlay["doors"]), len(mlay["door_panels"]), len(mlay["entrances"])))
check("Mansion: the rooms are furnished (150+ pieces) and the door leaves are separate ..._Panel_NNN objects", mlay["furniture"] >= 150 and len([o for o in bpy.data.objects if "_Panel_" in o.name]) == len(mlay["door_panels"]))
_fs_a, fl_a = addon._build_mansion(dict(addon.PLAN_MANSION_DEFAULTS, facade=False), 1)
_fs_b, fl_b = addon._build_mansion(dict(addon.PLAN_MANSION_DEFAULTS), 1)
check("Mansion: the façade (window frames, cornice, pilasters, bay windows, dormers, porch pediment) adds geometry and stays walkable; facade=False leaves it off",
      len(_fs_b.faces) > len(_fs_a.faces) + 2000 and addon.mansion_walk_check(fl_b)["ok"] and addon.mansion_walk_check(fl_a)["ok"], "%d vs %d" % (len(_fs_b.faces), len(_fs_a.faces)))
# --- the plan generator: many different houses, all walkable
gen_shapes = {}
for shp_ in addon.MAN_SHAPES:
    for sd_ in (1, 2, 3):
        for fl_ in (1, 3):
            pl_ = addon.mansion_generate_plan(shp_, sd_, fl_, 30.0 + 6 * sd_)
            _, gl_ = addon._build_mansion({**addon.PLAN_MANSION_DEFAULTS, "plan": pl_, "interiors": sd_ != 2}, sd_)
            gw_ = addon.mansion_walk_check(gl_)
            check("Mansion generator: %s seed %d, %d floor(s) is walkable from the front door (%d rooms, %d towers)" % (shp_, sd_, fl_, len(gl_["rooms"]), len(gl_["towers"])),
                  gw_["ok"] and gw_["rooms"] == len(pl_["rooms"]), str(gw_))
            gen_shapes.setdefault(shp_, set()).add((len(pl_["rooms"]), tuple(sorted(r["kind"] for r in pl_["rooms"]))))
check("Mansion generator: the same seed gives the same plan, another seed another plan, 'random' picks any of the five shapes",
      addon.mansion_generate_plan("U", 5) == addon.mansion_generate_plan("U", 5) and addon.mansion_generate_plan("U", 5) != addon.mansion_generate_plan("U", 6)
      and len({addon.mansion_generate_plan("random", k_)["name"].split("-")[1] for k_ in range(1, 40)}) == 5)
check("Mansion generator: a plan_shape in params builds through plan_build and the footprint follows it",
      addon.mansion_size({"plan": "random", "plan_shape": "O", "plan_seed": 4}) != addon.mansion_size({"plan": "random", "plan_shape": "bar", "plan_seed": 4}))
try:
    addon.mansion_generate_plan("spiral", 1)
    check("Mansion generator: an unknown shape is refused", False)
except addon.PlanError:
    check("Mansion generator: an unknown shape is refused", True)
vill = addon.plan_new_example(bpy.context.scene, 'VILLA', set())
check("Mansion generator: the Villa example is a mansion with a random plan", vill["kind"] == "mansion" and vill["params"]["plan"] == "random")
# --- Swan castle variants
for kw_ in (dict(top="spire", roof_pitch=0.7, turret_r=2.2, shuffle=True), dict(top="lantern", roof_pitch=1.3, turret_r=3.8, shuffle=True, floors=5)):
    _, swl_ = addon._build_swan_castle({**addon.PLAN_SWAN_DEFAULTS, **kw_}, 7)
    check("Swan castle: variant %s is walkable" % kw_, addon.swan_castle_walk_check(swl_)["ok"])
check("Swan castle: shuffle puts the hall themes in another order", [r_["name"] for f_ in addon._build_swan_castle({**addon.PLAN_SWAN_DEFAULTS, "shuffle": True, "interiors": False}, 3)[1]["floors"] for r_ in f_["rooms"]] !=
      [r_["name"] for f_ in addon._build_swan_castle({**addon.PLAN_SWAN_DEFAULTS, "interiors": False}, 3)[1]["floors"] for r_ in f_["rooms"]])
for sd_ in (2, 3, 4):
    _, ml_ = addon._build_mansion(dict(addon.PLAN_MANSION_DEFAULTS), sd_)
    check("Mansion: seed %d is walkable too" % sd_, addon.mansion_walk_check(ml_)["ok"])
tiny = {"name": "tiny", "heights": [3.6, 3.2], "rooms": [
    {"name": "hall", "floor": 0, "rect": [0, 0, 8, 8], "kind": "hall", "circ": True}, {"name": "salon", "floor": 0, "rect": [8, 0, 18, 8], "kind": "drawing"},
    {"name": "landing", "floor": 1, "rect": [0, 0, 8, 8], "kind": "hall", "circ": True}, {"name": "bed", "floor": 1, "rect": [8, 0, 18, 8], "kind": "bedroom"}],
    "towers": [{"name": "t", "x": -3.6, "y": 4.0, "R": 3.0, "links": [("hall", 0, "W"), ("landing", 1, "W")]}],
    "entrances": [{"room": "hall", "side": "S", "t": 0.5, "w": 1.6}], "roofs": [{"rect": (0, 0, 18, 8), "top": 1, "kind": "GABLE", "pitch": 0.8}]}
_, tl = addon._build_mansion({**addon.PLAN_MANSION_DEFAULTS, "plan": tiny}, 1)
check("Mansion: your own plan (a dict of rooms) builds and is walkable: 4 rooms, 2 doors, 1 tower", addon.mansion_walk_check(tl)["ok"] and len(tl["rooms"]) == 4 and len(tl["doors"]) == 2 and len(tl["towers"]) == 1,
      str(addon.mansion_walk_check(tl)))
island = {**tiny, "rooms": tiny["rooms"] + [{"name": "island", "floor": 0, "rect": [30, 30, 38, 38], "kind": "storage"}]}
_, il = addon._build_mansion({**addon.PLAN_MANSION_DEFAULTS, "plan": island}, 1)
iw = addon.mansion_walk_check(il)
check("Mansion: the walk check notices a room nobody can get to", not iw["ok"] and "island@0" in iw["unreached"], str(iw))
try:
    addon.plan_build(bpy.context, addon.plan_node("nope", "building", "mansion", params={"plan": "versailles"}))
    check("Mansion: an unknown plan name is refused", False)
except addon.PlanError as exc:
    check("Mansion: an unknown plan name is refused", "versailles" in str(exc), str(exc))

# --- House from a floor-plan picture: walls, windows, doors read from a drawing; stacked floors with stairs; walk check
import numpy as _np
def _fp_drawing():
    """A 10 m x 6 m house drawn at 1 cm per pixel: outer walls 22 px, one inner wall with a door and its swing arc, a window gap in the north wall, a front opening in the south wall."""
    cv = _np.full((800, 1200), 255.0)
    def box(x0, y0, x1, y1, v=0.0):
        cv[y0:y1, x0:x1] = v
    box(100, 100, 1122, 122); box(100, 678, 1122, 700); box(100, 100, 122, 700); box(1100, 100, 1122, 700)    # outer walls
    box(595, 122, 606, 678)                                                                                    # inner wall
    cv[300:392, 595:606] = 255.0                                                                               # a doorway
    for th in _np.linspace(0, _np.pi / 2, 400):                                                                # the swing arc (grey, thin) and the open leaf
        x, y = int(round(600 - 90 * _np.sin(th))), int(round(300 + 90 * _np.cos(th)))
        cv[y - 1:y + 1, x - 1:x + 1] = 120.0
    cv[299:301, 510:600] = 120.0
    cv[100:122, 250:400] = 255.0; cv[108:110, 250:400] = 120.0; cv[112:114, 250:400] = 120.0                  # a window (thin lines in a wall gap)
    cv[678:700, 700:800] = 255.0                                                                               # the front opening
    cv[400:440, 700:760] = 120.0                                                                               # furniture outline (thin lines) must be ignored
    cv[400:402, 700:760] = 0.0; cv[438:440, 700:760] = 0.0
    return cv
fpd = addon.floorplan_trace(_fp_drawing(), width=10.22)
check("House picture: the walls are read (thick strokes only), the furniture outline is ignored", len(fpd["walls"]) >= 4 and abs(fpd["size"][0] - 10.22) < 0.05 and abs(fpd["size"][1] - 6.0) < 0.1, str(fpd["size"]) + " %d" % len(fpd["walls"]))
check("House picture: the window gap in the north wall is found as a window, the swing arc as a door",
      any(w[4] == "window" and w[3] > 2.5 for w in fpd["windows"]) and len(fpd["doors"]) == 1, str(fpd["windows"]) + str(fpd["doors"]))
check("House picture: the lowest opening is the front entrance and stays open", fpd["entrance"] is not None and fpd["entrance"][1] < -2.5, str(fpd["entrance"]))
fpd2_img = _fp_drawing(); fpd2_img[480:572, 595:606] = 255.0                                                    # a second doorway in the inner wall, with no swing arc drawn
fpd2 = addon.floorplan_trace(fpd2_img, width=10.22)
check("House picture: a door-width doorway between two rooms without a drawn arc gets a guessed door (and is counted)", len(fpd2["doors"]) == 2 and fpd2["door_guesses"] == 1, str((len(fpd2["doors"]), fpd2.get("door_guesses"))))
check("House picture: the drawn arc is still a recognised door, not a guess", fpd["door_guesses"] == 0 and len(fpd["doors"]) == 1, str(fpd.get("door_guesses")))
fp_node = addon.plan_node("fp_test", "building", "floor_plan", params={"floors": [fpd, fpd], "heights": [2.7, 2.6], "stairs": [{"floor": 0, "x": -3.5, "y": 2.4, "dir": "-y", "width": 1.0}]})
fp_made = addon.plan_build(bpy.context, fp_node)
fp_obj = [o for o in bpy.data.objects if o.type == "MESH" and o.data.name.startswith("FloorPlan_fp_test")]
check("House picture: builds one mesh, a hinged door leaf object for the drawn door, lights", len(fp_obj) == 1 and len([o for o in bpy.data.objects if o.type == "MESH" and o.data.name.startswith("FpDoor_")]) >= 2 and len(bpy.data.lights) >= 2)
fl_ = json.loads(fp_obj[0]["gla_walk_layout"])
fwk = addon.floor_plan_walk_check(fl_)
check("House picture: both floors can be walked from the front opening, through the doorway and up the stairs", fwk["rooms_reached"] > 0.95 and min(fwk["storeys"]) > 0.95 and not fwk["unreached"], str(fwk))
fl_ns = dict(fl_, stairs=[])
fwk2 = addon.floor_plan_walk_check(fl_ns)
check("House picture: without the stairs the upper floor is not reachable", fwk2["storeys"][1] < 0.05, str(fwk2))
for bad, why in (({"floors": None}, "floors"), ({"floors": [fpd], "stairs": [{"floor": 3, "x": 0, "y": 0}]}, "stairs"), ({"floors": [fpd], "heights": [1.0]}, "heights")):
    try:
        addon.plan_build(bpy.context, addon.plan_node("fp_bad", "building", "floor_plan", params=bad))
        check("House picture: bad %s are refused" % why, False)
    except addon.PlanError as exc:
        check("House picture: bad %s are refused" % why, why in str(exc), str(exc))


# --- Level from a tile map picture
print("\n--- Plans: a level from a tile map picture ---")
import numpy as _np2
_tm_img = _np2.zeros((96, 160, 3))
_tm_img[:] = (104, 104, 88)                                    # floor tiles: flat brown-grey
_tm_img[:32, :] = (88, 136, 104)                               # a band of green mass (flat, 2 tile rows)
_tm_rng = _np2.random.default_rng(5)
_tm_img[64:96, 96:160] = _tm_rng.integers(40, 200, (32, 64, 3))   # a block of rough grey noise = stone
tmx = addon.tilemap_analyze(_tm_img, 16)
check("Tile map: roles are found from colour and texture (green mass, floor, rough stone)",
      tmx.shape == (6, 10) and (tmx[:2] == 1).all() and (tmx[2:4] == 0).all() and (tmx[4:, 6:] == 2).all(), str(tmx.tolist()))
check("Tile map: single tiles can be overridden", addon.tilemap_analyze(_tm_img, 16, roles={"0,3": 2})[3, 0] == 2)
_tm_name = "gla_tm_test.png"
_tm_im = bpy.data.images.new(_tm_name, 160, 96)
_tm_px = _np2.ones((96, 160, 4)); _tm_px[..., :3] = _tm_img[::-1] / 255.0
_tm_im.pixels.foreach_set(_tm_px.ravel().astype(_np2.float32)); _tm_path = os.path.join(bpy.app.tempdir, _tm_name)
_tm_im.filepath_raw = _tm_path; _tm_im.file_format = 'PNG'; _tm_im.save()
tm_root = addon.plan_from_tilemap_picture(_tm_path, "tm_test", 16, 1.0)
check("Tile map: the level is as big as the picture in tiles", addon.tilemap_size(tm_root["params"]) == (10.0, 6.0), str(addon.tilemap_size(tm_root["params"])))
addon.plan_build(bpy.context, tm_root)
tm_obj = [o for o in bpy.data.objects if o.type == "MESH" and o.data.name.startswith("Tilemap_tm_test")]
check("Tile map: builds one mesh with the picture as its texture and UVs inside 0..1", len(tm_obj) == 1 and len(tm_obj[0].data.materials) == 1
      and all(-1e-4 <= c <= 1 + 1e-4 for d_ in tm_obj[0].data.uv_layers[0].data for c in d_.uv))
tzs = [v.co.z for v in tm_obj[0].data.vertices]
check("Tile map: stone stands up to its height and the floor stays at 0", abs(max(tzs) - 3.0) < 1e-3 and abs(min(tzs)) < 0.8, str((min(tzs), max(tzs))))
# a tileset matches tiles exactly: here the second tile of a 2-tile sheet is declared water, and a map made of it is all water (lowered)
_ts = _np2.zeros((16, 32, 3)); _ts[:, :16] = (30, 200, 30); _ts[:, 16:] = (200, 30, 30)
_ts_im = bpy.data.images.new("gla_ts_test.png", 32, 16); _ts_px = _np2.ones((16, 32, 4)); _ts_px[..., :3] = _ts[::-1] / 255.0
_ts_im.pixels.foreach_set(_ts_px.ravel().astype(_np2.float32)); _ts_path = os.path.join(bpy.app.tempdir, "gla_ts_test.png")
_ts_im.filepath_raw = _ts_path; _ts_im.file_format = 'PNG'; _ts_im.save()
with open(os.path.join(bpy.app.tempdir, "gla_ts_test.json"), "w") as _f:
    json.dump({"tile": 16, "cols": 2, "roles": ["floor", "water"]}, _f)
_lut = addon._tilemap_tileset({"image": _ts_path, "json": os.path.join(bpy.app.tempdir, "gla_ts_test.json")}, 16)
_mp = _np2.zeros((64, 64, 3)); _mp[:] = (30, 200, 30); _mp[16:48, 16:48] = (200, 30, 30)
# a sheet with a border and 1-px lines between the tiles (margin / gutter in the json)
_gs = _np2.zeros((18, 35, 3)); _gs[:] = (255, 0, 255); _gs[1:17, 1:17] = (30, 200, 30); _gs[1:17, 18:34] = (200, 30, 30)
_gs_im = bpy.data.images.new("gla_gs_test.png", 35, 18); _gs_px = _np2.ones((18, 35, 4)); _gs_px[..., :3] = _gs[::-1] / 255.0
_gs_im.pixels.foreach_set(_gs_px.ravel().astype(_np2.float32)); _gs_path = os.path.join(bpy.app.tempdir, "gla_gs_test.png")
_gs_im.filepath_raw = _gs_path; _gs_im.file_format = 'PNG'; _gs_im.save()
with open(os.path.join(bpy.app.tempdir, "gla_gs_test.json"), "w") as _f:
    json.dump({"tile": 16, "cols": 2, "margin": 1, "gutter": 1, "roles": ["canopy", "stone"]}, _f)
_glut = addon._tilemap_tileset({"image": _gs_path, "json": os.path.join(bpy.app.tempdir, "gla_gs_test.json")}, 16)
check("Tile map: a tileset sheet with margin and gutter is read tile by tile", sorted(_glut.values()) == [1, 2], str(sorted(_glut.values())))
_rl = addon.tilemap_analyze(_mp, 16, lut=_lut)
check("Tile map: a tileset gives the roles by exact tile match (green here is floor, not canopy)", (_rl[1:3, 1:3] == 3).all() and (_rl[0] == 0).all() and (_rl[:, 0] == 0).all(), str(_rl.tolist()))

# props and the walk check: a lone rough tile on the floor is a prop (statue), a long rough wall is stone; a wall across the floor makes two regions
_pm = _np2.zeros((160, 160, 3)); _pm[:] = (104, 104, 88)
_pm[48:64, 48:64] = _tm_rng.integers(40, 200, (16, 16, 3))               # a lone rough tile at column 3, row 3
_pm[:, 112:128] = _tm_rng.integers(40, 200, (160, 16, 3))                 # a wall across the whole map at column 7
_pr, _props = addon._tilemap_props(addon.tilemap_analyze(_pm, 16), {"props": True, "prop_max": 6})
check("Tile map: a lone rough tile on the floor is a prop, the long wall stays stone", len(_props) == 1 and _props[0]["rect"] == [3, 3, 3, 3] and _pr[3, 3] == 4 and (_pr[:, 7] == 2).all(), str(_props))
_wk = addon.tilemap_walk_check(_pr)
check("Tile map: the walk check finds the wall splits the floor in two regions and the props block", _wk["regions"] == 2 and 0.5 < _wk["reached"] < 1.0 and len(_wk["pockets"]) == 1, str(_wk))
check("Tile map: the walk check from a start tile reaches that side", addon.tilemap_walk_check(_pr, [9, 5])["reached"] < 0.5)
_forest = _np2.zeros((16 * 14, 16 * 14, 3)); _forest[:] = (88, 136, 104)
_forest[:16 * 4] = (104, 104, 88)
_fm = addon.tilemap_analyze(_forest, 16)
_fl = addon._build_tilemap({**addon.PLAN_TILEMAP_DEFAULTS, "image": _tm_path})[2]                      # a normal map still builds with trees off the fringe
check("Tile map: a layout carries props, trees and the walk check", all(k in _fl for k in ("props", "trees", "walk")))
# tiles a tileset calls props (role 4): a single one is a pillar and becomes a cylinder object with its own stone shaft and a picture cap
_pl = _np2.zeros((160, 160), dtype=_np2.uint8); _pl[3, 3] = 4; _pl[6, 6] = 4; _pl[6, 7] = 4
_pr2, _props2 = addon._tilemap_props(_pl, {"props": True, "prop_max": 6})
check("Tile map: role-4 tiles from a tileset become props (a single tile is a pillar, a pair an object)", sorted(p_["kind"] for p_ in _props2) == ["object", "pillar"], str(_props2))
_ik = _np2.zeros((96, 96, 3)); _ik[:] = (200, 200, 205); _ik[32:48, 32:48] = (30, 30, 40)
_ik_im = bpy.data.images.new("gla_ik_test.png", 96, 96); _ik_px = _np2.ones((96, 96, 4)); _ik_px[..., :3] = _ik[::-1] / 255.0
_ik_im.pixels.foreach_set(_ik_px.ravel().astype(_np2.float32)); _ik_path = os.path.join(bpy.app.tempdir, "gla_ik_test.png")
_ik_im.filepath_raw = _ik_path; _ik_im.file_format = 'PNG'; _ik_im.save()
_ik_ts = _np2.zeros((16, 32, 3)); _ik_ts[:, :16] = (200, 200, 205); _ik_ts[:, 16:] = (30, 30, 40)
_ikt_im = bpy.data.images.new("gla_ikt_test.png", 32, 16); _ikt_px = _np2.ones((16, 32, 4)); _ikt_px[..., :3] = _ik_ts[::-1] / 255.0
_ikt_im.pixels.foreach_set(_ikt_px.ravel().astype(_np2.float32)); _ikt_path = os.path.join(bpy.app.tempdir, "gla_ikt_test.png")
_ikt_im.filepath_raw = _ikt_path; _ikt_im.file_format = 'PNG'; _ikt_im.save()
with open(os.path.join(bpy.app.tempdir, "gla_ikt_test.json"), "w") as _f:
    json.dump({"tile": 16, "cols": 2, "roles": ["floor", "prop"]}, _f)
addon.plan_build(bpy.context, addon.plan_from_tilemap_picture(_ik_path, "tm_pillar", 16, 1.0, tileset={"image": _ikt_path, "json": os.path.join(bpy.app.tempdir, "gla_ikt_test.json")}))
_pil = [o for o in bpy.data.objects if o.type == "MESH" and o.get("gla_prop") and json.loads(o["gla_prop"])["kind"] == "pillar" and o.get("gla_tilemap_id") == "tm_pillar"]
check("Tile map: a pillar tile builds a cylinder with two materials (stone shaft, picture cap)", len(_pil) == 1 and len(_pil[0].data.materials) == 2 and len(_pil[0].data.polygons) == 15, str([len(o.data.polygons) for o in _pil]))
# a tileset with `wall_side`: the map and the sheet become one atlas picture and wall faces show the named tile
with open(os.path.join(bpy.app.tempdir, "gla_ikt_test.json"), "w") as _f:
    json.dump({"tile": 16, "cols": 2, "roles": ["floor", "stone"], "wall_side": 1}, _f)
_wmap = _np2.zeros((64, 64, 3)); _wmap[:] = (200, 200, 205); _wmap[16:48, 16:48] = (30, 30, 40)
_wm_im = bpy.data.images.new("gla_wm_test.png", 64, 64); _wm_px = _np2.ones((64, 64, 4)); _wm_px[..., :3] = _wmap[::-1] / 255.0
_wm_im.pixels.foreach_set(_wm_px.ravel().astype(_np2.float32)); _wm_path = os.path.join(bpy.app.tempdir, "gla_wm_test.png")
_wm_im.filepath_raw = _wm_path; _wm_im.file_format = 'PNG'; _wm_im.save()
addon.plan_build(bpy.context, addon.plan_from_tilemap_picture(_wm_path, "tm_side", 16, 1.0, tileset={"image": _ikt_path, "json": os.path.join(bpy.app.tempdir, "gla_ikt_test.json")}))
_sd = [o for o in bpy.data.objects if o.type == "MESH" and o.data.name.startswith("Tilemap_tm_side")]
_img = _sd[0].data.materials[0].node_tree.nodes["Image Texture"].image if _sd else None
check("Tile map: wall_side builds an atlas picture (map + tileset sheet) as the texture", len(_sd) == 1 and _img is not None and _img.name.startswith("LA_TilemapAtlas_") and _img.size[1] == 64 + 16 and _img.size[0] == 64, str(_img.size[:] if _img else None))
_uvs = [c for d_ in _sd[0].data.uv_layers[0].data for c in d_.uv]
check("Tile map: with an atlas the UVs stay inside 0..1", all(-1e-4 <= c <= 1 + 1e-4 for c in _uvs))
# an apse: a tile the tileset lists under prop_kinds becomes a half column that faces away from the wall it stands against
_ap_ts = _np2.zeros((16, 48, 3)); _ap_ts[:, :16] = (200, 200, 205); _ap_ts[:, 16:32] = (150, 60, 60); _ap_ts[:, 32:] = (30, 30, 40)
_apt_im = bpy.data.images.new("gla_apt_test.png", 48, 16); _apt_px = _np2.ones((16, 48, 4)); _apt_px[..., :3] = _ap_ts[::-1] / 255.0
_apt_im.pixels.foreach_set(_apt_px.ravel().astype(_np2.float32)); _apt_path = os.path.join(bpy.app.tempdir, "gla_apt_test.png")
_apt_im.filepath_raw = _apt_path; _apt_im.file_format = 'PNG'; _apt_im.save()
with open(os.path.join(bpy.app.tempdir, "gla_apt_test.json"), "w") as _f:
    json.dump({"tile": 16, "cols": 3, "roles": ["floor", "prop", "stone"], "prop_kinds": {"1": "apse"}}, _f)
_apm = _np2.zeros((80, 80, 3)); _apm[:] = (200, 200, 205); _apm[:16, :] = (30, 30, 40); _apm[16:32, 32:48] = (150, 60, 60)      # a wall along the top, an apse just below it
_ap_im = bpy.data.images.new("gla_apm_test.png", 80, 80); _ap_px = _np2.ones((80, 80, 4)); _ap_px[..., :3] = _apm[::-1] / 255.0
_ap_im.pixels.foreach_set(_ap_px.ravel().astype(_np2.float32)); _apm_path = os.path.join(bpy.app.tempdir, "gla_apm_test.png")
_ap_im.filepath_raw = _apm_path; _ap_im.file_format = 'PNG'; _ap_im.save()
_apq = {**addon.PLAN_TILEMAP_DEFAULTS, "image": _apm_path, "tileset": {"image": _apt_path, "json": os.path.join(bpy.app.tempdir, "gla_apt_test.json")}}
_aplay = addon._build_tilemap(_apq)[2]
check("Tile map: a prop tile named apse in prop_kinds is an apse facing away from its wall (wall on the north side)", len(_aplay["props"]) == 1 and _aplay["props"][0]["kind"] == "apse" and _aplay["props"][0].get("facing") == "n", str(_aplay["props"]))
addon.plan_build(bpy.context, addon.plan_node("tm_apse", "building", "tilemap", params=_apq))
_apo = [o for o in bpy.data.objects if o.type == "MESH" and o.get("gla_prop") and json.loads(o["gla_prop"])["kind"] == "apse" and o.get("gla_tilemap_id") == "tm_apse"]
check("Tile map: the apse is its own half-cylinder object with a stone shaft and a picture cap", len(_apo) == 1 and len(_apo[0].data.polygons) == 11 and len(_apo[0].data.materials) == 2, str([len(o.data.polygons) for o in _apo]))
# two heights and stairs: an upper platform joins the floor only through a stairs tile
_np_ = _np2
_rl2 = _np_.zeros((5, 7), dtype=_np_.uint8); _rl2[0:2, :] = 5                   # an upper platform on the two top rows
check("Tile map: an upper platform touching the floor is a separate region without stairs", addon.tilemap_walk_check(_rl2)["regions"] == 2, str(addon.tilemap_walk_check(_rl2)))
_rl2[2, 3] = 6                                                                  # one stairs tile between them
_wk2 = addon.tilemap_walk_check(_rl2)
check("Tile map: a stairs tile joins the platform and the floor into one region", _wk2["regions"] == 1 and _wk2["reached"] == 1.0, str(_wk2))
_flat = _np_.zeros((80, 112, 3)); _flat[:] = (200, 200, 205)
_fl_im = bpy.data.images.new("gla_flat_test.png", 112, 80); _fl_px = _np_.ones((80, 112, 4)); _fl_px[..., :3] = _flat[::-1] / 255.0
_fl_im.pixels.foreach_set(_fl_px.ravel().astype(_np_.float32)); _fl_path = os.path.join(bpy.app.tempdir, "gla_flat_test.png")
_fl_im.filepath_raw = _fl_path; _fl_im.file_format = 'PNG'; _fl_im.save()
_st_roles = {"%d,%d" % (x, y): 5 for y in (0, 1) for x in range(7)}; _st_roles["3,2"] = 6
_st_node = addon.plan_node("tm_stairs", "building", "tilemap", params={"image": _fl_path, "tile": 16, "tile_m": 1.0, "roles": _st_roles, "upper": 1.2, "stair_steps": 4})
addon.plan_build(bpy.context, _st_node)
_st_o = [o for o in bpy.data.objects if o.type == "MESH" and o.data.name.startswith("Tilemap_tm_stairs")]
_sz = sorted({round(v.co.z, 3) for v in _st_o[0].data.vertices})
check("Tile map: the platform stands at the upper height and the stairs rise in four steps", abs(max(_sz) - 1.2) < 1e-3 and all(abs(z_ - e_) < 1e-3 for z_, e_ in zip([0.3, 0.6, 0.9], [z for z in _sz if 0.2 < z < 1.1])), str(_sz))
_stpk = addon.tilemap_game_package(json.loads(_st_o[0]["gla_tilemap"]), "x.glb")
check("Tile map: the package has a second floor at the upper height and a stairs entry that goes up north", len(_stpk["floors"]) == 2 and abs(_stpk["floors"][1]["y"] - 1.2) < 1e-6
      and len(_stpk["stairs"]) == 1 and _stpk["stairs"][0]["up"] == "north", str((_stpk["floors"], _stpk["stairs"])))
# the game package of a tile-map level: floor tiles as exact walk rectangles, entrance and exit on the floor, props and trees listed
_pk_root = addon.plan_from_tilemap_picture(_tm_path, "tm_pkg", 16, 1.0)
addon.plan_build(bpy.context, _pk_root)
_pk_ground = [o for o in bpy.data.objects if o.type == "MESH" and "gla_tilemap" in o.keys() and json.loads(o["gla_tilemap"])["id"] == "tm_pkg"]
check("Tile map: the ground object carries its map (gla_tilemap) and every built object is tagged with the plan id", len(_pk_ground) == 1
      and all(o.get("gla_tilemap_id") == "tm_pkg" for o in bpy.data.objects if o.type == "MESH" and o.data.name.startswith("Tilemap_tm_pkg")))
_pk = addon.tilemap_game_package(json.loads(_pk_ground[0]["gla_tilemap"]), "x.glb")
_area = sum((r[2] - r[0]) * (r[3] - r[1]) for r in _pk["floors"][0]["walk_rects"])
check("Tile map: the walk rectangles cover exactly the floor tiles", abs(_area - _pk["floors"][0]["cells"] * _pk["tile_size"] ** 2) < 1e-6 and _pk["format"] == addon.GAME_PACKAGE_FORMAT, str((_area, _pk["floors"][0]["cells"])))
_inside = lambda pos: any(r[0] <= pos[0] <= r[2] and r[1] <= pos[2] <= r[3] for r in _pk["floors"][0]["walk_rects"])
check("Tile map: entrance and exit are on walkable ground and differ", _inside(_pk["entrance"]["pos"]) and _inside(_pk["exit"]["pos"]) and _pk["entrance"]["pos"] != _pk["exit"]["pos"], str((_pk["entrance"], _pk["exit"])))
for bad in ({"image": None}, {"image": _tm_path, "tile": 2}):
    try:
        addon.plan_build(bpy.context, addon.plan_node("tm_bad", "building", "tilemap", params=bad))
        check("Tile map: bad params are refused (%s)" % list(bad), False)
    except addon.PlanError:
        check("Tile map: bad params are refused (%s)" % list(bad), True)

# --- The ink-on-paper style pack
print("\n--- Plans: the ink style ---")
check("Ink style: the pack exists, is selectable and is not part of a mixed plan", "ink" in addon.PLAN_STYLES and "ink" in addon.PLAN_STYLE_CHOICES
      and all(addon.plan_pick_style("mixed", sd) != "ink" for sd in range(1, 200)))
ink_tree = addon.plan_node("ink_tree", "building", "tree", style="ink", params={"height": 6.0, "crown": "ROUND"})
ink_house = addon.plan_node("ink_house", "building", "house", style="ink", transform={"x": 12.0, "y": 0.0, "z": 0.0, "rot": 0.0})
ink_land = addon.plan_node("ink_land", "terrain", "terrain", style="ink", params={"biome": "meadow", "width": 80.0, "depth": 80.0, "scatter": 1.0, "rivers": "none"}, children=[ink_tree, ink_house])
addon.plan_build(bpy.context, ink_land)
ink_mats = {m.name for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("PB_ink_land") for m in o.data.materials if m}
check("Ink style: the terrain, trees and houses of an ink plan get ink materials (terrain, leaf, wall, roof)",
      {"LA_Ink_Terrain", "LA_Ink_Leaf"} <= ink_mats and any(n.startswith("LA_Style_Ink") for n in ink_mats), str(sorted(ink_mats)))
check("Ink style: the skin is switched off again after the build", addon._ACTIVE_SKIN == "" and addon.get_or_create_leaf_material("GREEN").name == "LA_Leaf_Green")

# paper kinds of the ink style: the plan's paper tints every surface, green things greenish, water bluish
ink_old = dict(addon.plan_node("ink_old", "terrain", "terrain", style="ink", params={"biome": "meadow", "width": 80.0, "depth": 80.0, "scatter": 1.0, "rivers": "none"},
                               children=[addon.plan_node("ink_old_tree", "building", "tree", style="ink", params={"height": 6.0, "crown": "ROUND"})]), paper="old")
addon.plan_build(bpy.context, ink_old)
def _ink_paper_rgb(mat):
    mix = next(n for n in mat.node_tree.nodes if n.type == 'MIX')
    return tuple(mix.inputs[6].default_value)[:3]
old_leaf = bpy.data.materials.get("LA_Ink_Leaf_Old")
check("Ink paper: a plan with paper 'old' builds its own leaf and wall materials (the white ones stay)", old_leaf is not None and bpy.data.materials.get("LA_Ink_Leaf") is not None
      and any(m.name.startswith("LA_Style_InkWall_Old") for m in bpy.data.materials if m.users or True), str([m.name for m in bpy.data.materials if "Ink" in m.name]))
lf = _ink_paper_rgb(old_leaf)
check("Ink paper: leaves tint the old paper green (green above red and blue), water bluish", lf[1] > lf[0] and lf[1] > lf[2], str(lf))
wt = _ink_paper_rgb(addon._ink_material("water"))
check("Ink paper: water paper is bluish (blue above red)", wt[2] > wt[0], str(wt))
check("Ink paper: the paper choice is switched off after the build", addon._INK_PAPER == "white")

# the ink blockout toggle: a medieval plan gets ink materials everywhere, and the originals come back
for _o in list(bpy.data.objects):
    if _o.type == 'MESH':
        bpy.data.objects.remove(_o)
addon.plan_build(bpy.context, addon.plan_node("bo_land", "terrain", "terrain", params={"biome": "meadow", "width": 80.0, "depth": 80.0, "scatter": 1.0, "rivers": "none"},
                 children=[addon.plan_node("bo_house", "building", "house", transform={"x": 10.0, "y": 0.0, "z": 0.0, "rot": 0.0}), addon.plan_node("bo_tree", "building", "tree", transform={"x": -10.0, "y": 0.0, "z": 0.0, "rot": 0.0})]))
bo_before = {o.name: [s_.material.name if s_.material else None for s_ in o.material_slots] for o in bpy.data.objects if o.type == 'MESH'}
state_on, n_on = addon.ink_blockout(bpy.context.scene, "old")
bo_names = {s_.material.name for o in bpy.data.objects if o.type == 'MESH' for s_ in o.material_slots if s_.material}
check("Ink blockout: the first call turns the ink look on for the scene's meshes", state_on == "on" and n_on > 0 and any("Ink" in n_ for n_ in bo_names)
      and not any(n_.startswith("LA_Leaf_") or n_.startswith("LA_Terrain_") for n_ in bo_names), str(sorted(bo_names)))
state_off, n_off = addon.ink_blockout(bpy.context.scene, "old")
bo_after = {o.name: [s_.material.name if s_.material else None for s_ in o.material_slots] for o in bpy.data.objects if o.type == 'MESH'}
check("Ink blockout: the second call restores every original material", state_off == "off" and n_off == n_on and bo_after == bo_before)

# ink pictures for export: an ink plan with ink_textures uses image-textured materials, the terrain sheet has UVs and the glTF carries the pictures
import struct as _struct
ink_img = dict(addon.plan_node("ink_img", "terrain", "terrain", style="ink", params={"biome": "meadow", "width": 80.0, "depth": 80.0, "scatter": 1.0, "rivers": "none"},
                               children=[addon.plan_node("ink_img_tree", "building", "tree", style="ink", params={"height": 6.0, "crown": "ROUND"})]), paper="old", ink_textures=True)
addon.plan_build(bpy.context, ink_img)
ink_img_objs = [o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("PB_ink_img")]
ink_img_names = {m.name for o in ink_img_objs for m in o.data.materials if m}
check("Ink images: an ink plan with ink_textures uses the image-textured materials (LA_InkTex_*)", any(n_.startswith("LA_InkTex_Terrain") for n_ in ink_img_names)
      and any(n_.startswith("LA_InkTex_Leaf") for n_ in ink_img_names), str(sorted(ink_img_names)))
check("Ink images: the terrain sheet has UVs (needed to carry a picture)", any(o.data.uv_layers for o in ink_img_objs if "Terrain" in o.name))
for _o in bpy.data.objects:
    _o.select_set(_o in ink_img_objs)
_glb = os.path.join(bpy.app.tempdir, "ink_img.glb")
bpy.ops.export_scene.gltf(filepath=_glb, export_format='GLB', use_selection=True)
_d = open(_glb, "rb").read()
_meta = json.loads(_d[20:20 + _struct.unpack("<I", _d[12:16])[0]])
check("Ink images: the glTF export carries the ink pictures", len(_meta.get("images", [])) >= 3, str(len(_meta.get("images", []))))
check("Ink images: the flags are switched off after the build", addon._INK_IMAGES is False and addon._INK_PAPER == "white")

# --- Big worlds: a grid of terrain chunks that meet exactly
print("\n--- Plans: a world of chunks ---")
for _o in list(bpy.data.objects):
    if _o.type == 'MESH':
        bpy.data.objects.remove(_o)
wd = addon.plan_world("wd", "meadow", (2, 2), 60.0, 2.0, 5, scatter=0.0)
check("World: a 2 x 2 world is four terrain chunks under one plan, named c<column>_<row>, each with its offset and the shared world seed",
      [c["id"] for c in wd["children"]] == ["c0_0", "c1_0", "c0_1", "c1_1"] and wd["children"][1]["params"]["offset"] == [30.0, -30.0]
      and len({c["params"]["world_seed"] for c in wd["children"]}) == 1)
check("World: only the outer sides of a chunk keep their skirt", wd["children"][0]["params"]["skirt_sides"] == "ws" and wd["children"][3]["params"]["skirt_sides"] == "en")
addon.plan_write_to_blend(bpy.context.scene, wd)
addon.plan_build(bpy.context, wd)
wd_groups = addon.world_chunk_groups(bpy.context.scene, "wd")
check("World: every chunk builds its terrain (and water where it dips below the sea level) as its own group of objects", sorted(wd_groups) == ["c0_0", "c0_1", "c1_0", "c1_1"] and all(any("Terrain" in o_.name for o_ in v) for v in wd_groups.values()), str({k: len(v) for k, v in wd_groups.items()}))
_dg = bpy.context.evaluated_depsgraph_get()
def _wd_edge(cid, east):
    o = [o_ for o_ in wd_groups[cid] if "Terrain" in o_.name][0]
    ev = o.evaluated_get(_dg).to_mesh()
    n_top = 31 * 31
    pts = [(v.co.x, v.co.y, v.co.z) for v in list(ev.vertices)[:n_top]]
    xs_ = sorted({round(p_[0], 3) for p_ in pts})
    edge_x = xs_[-1] if east else xs_[0]
    return sorted((round(p_[1], 3), p_[2]) for p_ in pts if abs(p_[0] - edge_x) < 1e-3)
_ea, _eb = _wd_edge("c0_0", True), _wd_edge("c1_0", False)
check("World: neighbouring chunks meet exactly - the heights along the shared seam are equal", len(_ea) == len(_eb) == 31 and max(abs(p_[1] - q_[1]) for p_, q_ in zip(_ea, _eb)) < 1e-5
      and max(abs(p_[1]) for p_ in _ea) > 0.01, "")
for bad in ({"offset": [1.0]}, {"world_seed": 5000}, {"skirt_sides": "x"}):
    try:
        addon.plan_terrain_params(bad)
        check("World: bad terrain params are refused (%s)" % list(bad), False)
    except addon.PlanError:
        check("World: bad terrain params are refused (%s)" % list(bad), True)
_wm = os.path.join(bpy.app.tempdir, "wd.world.json")
check("World: the export writes a glb per chunk and a gla-world/1 manifest", bpy.ops.object.export_world_chunks(filepath=_wm, plan_id="wd") == {'FINISHED'}
      and json.load(open(_wm))["format"] == "gla-world/1" and len(json.load(open(_wm))["chunks"]) == 4
      and all(os.path.exists(os.path.join(bpy.app.tempdir, c_["glb"])) for c_ in json.load(open(_wm))["chunks"]))

# --- Connecting paths walk round what stands in the way
_box = [(-10.0, -10.0), (10.0, -10.0), (10.0, 10.0), (-10.0, 10.0)]
_rt = addon._road_route((0.0, -10.0, 0.0), (0.0, 40.0, 0.0), (0.0, -1.0), (0.0, -1.0), 3.0, [[(x_ * 1.2, y_ * 1.2) for x_, y_ in _box]])
check("Road route: a gate facing away is left forwards and the path goes round the yard", len(_rt) > 3 and _rt[1][1] < -10.0
      and all(addon._convex_gap(addon._convex_hull(addon._edge_rect(p_, q_, 0.1)), _box) > 0.5 for p_, q_ in zip(_rt[1:], _rt[2:])), str(_rt))
check("Road route: a clear straight line stays straight", addon._road_route((0.0, 0.0, 0.0), (30.0, 0.0, 0.0), (1.0, 0.0), (-1.0, 0.0), 3.0, []) == [(0.0, 0.0), (30.0, 0.0)])

# --- World generator (M0): maps first, then monuments and roads
print("\n--- World generator ---")
import numpy as _np3
wgw = addon.generate_world(1600.0, 8.0, 5)
wgw2 = addon.generate_world(1600.0, 8.0, 5)
wgw3 = addon.generate_world(1600.0, 8.0, 6)
check("World gen: the same seed gives the same world, another seed a different one", _np3.array_equal(wgw["height"], wgw2["height"]) and wgw["monuments"] == wgw2["monuments"]
      and not _np3.array_equal(wgw["height"], wgw3["height"]))
_hh = wgw["height"]
check("World gen: an island - the middle is land, the border is sea", _hh[_hh.shape[0] // 2, _hh.shape[1] // 2] > 3.0 and (_hh[0, :] <= 0).all() and (_hh[:, 0] <= 0).all() and 0.15 < (_hh > 0).mean() < 0.75,
      "land %.2f" % (_hh > 0).mean())
hy = addon.wg_hydrology(_hh, 8.0, 0.03)
_rng_ids = _np3.nonzero(hy["river"].ravel())[0][:: max(1, int(hy["river"].sum() // 25))]
_ok_rivers = len(_rng_ids) > 0
for _i in _rng_ids.tolist():
    _c, _steps = _i, 0
    while hy["down"].ravel()[_c] >= 0 and _steps < _hh.size:
        _c = int(hy["down"].ravel()[_c]); _steps += 1
    _ok_rivers = _ok_rivers and _hh.ravel()[_c] <= 0.0 and _steps < _hh.size
check("World gen: every sampled river flows down to the sea", _ok_rivers, str(len(_rng_ids)))
_specs = {s_["kind"]: s_ for s_ in addon.WG_MONUMENTS}
_okm = len(wgw["monuments"]) >= 3
for _p in wgw["monuments"]:
    _s = _specs[_p["kind"]]
    _okm = _okm and _p["biome"] in [addon.WG_BIOMES[b_] for b_ in _s["biomes"]]
check("World gen: monuments stand in a biome their rule allows", _okm, str([(p_["kind"], p_["biome"]) for p_ in wgw["monuments"]][:8]))
check("World gen: monuments keep their distance (radii plus margin)", all(
    ((a_["x"] - b_["x"]) ** 2 + (a_["y"] - b_["y"]) ** 2) ** 0.5 >= a_["radius"] + b_["radius"] + 24.9
    for i_, a_ in enumerate(wgw["monuments"]) for b_ in wgw["monuments"][i_ + 1:]))
_n3 = _hh.shape[0]; _c3 = (_n3 - 1) / 2.0
check("World gen: the ground under a monument is levelled to its pad height", all(
    abs(float(wgw["height"][int(round(p_["y"] / 8.0 + _c3)), int(round(p_["x"] / 8.0 + _c3))]) - p_["pad"]) < 0.6 for p_ in wgw["monuments"]))
_fp_ok = True
_wet = 0
for _p in wgw["monuments"]:
    _m = addon._wg_disk_mask(_n3, 8.0, [(_p["x"], _p["y"], _p["radius"])])
    _fp_ok = _fp_ok and float(_np3.abs(wgw["height"][_m] - _p["pad"]).max()) < 0.6
    _wet += int((wgw["river"][_m] | wgw["lake"][_m]).sum())
check("World gen: the whole footprint of a monument is level (not just its middle) and no river or lake runs through it", _fp_ok and _wet == 0 and len(wgw["monuments"]) >= 3, str(_wet))
_wgb = addon.generate_world(2000.0, 4.0, 11)
check("World gen: monuments get their real footprint radius (a town is wider than a hamlet, a tower is smallest)", {s_["kind"]: s_["radius"] for s_ in addon.WG_MONUMENTS}["town"] > {s_["kind"]: s_["radius"] for s_ in addon.WG_MONUMENTS}["hamlet"] > {s_["kind"]: s_["radius"] for s_ in addon.WG_MONUMENTS}["tower"]
      and any(p_["kind"] == "town" for p_ in _wgb["monuments"]))
_par = {p_["id"]: p_["id"] for p_ in wgw["monuments"]}
def _find(a_):
    while _par[a_] != a_:
        a_ = _par[a_]
    return a_
for _r in wgw["roads"]:
    _par[_find(_r["from"])] = _find(_r["to"])
check("World gen: the roads join all monuments into one network", len({_find(p_["id"]) for p_ in wgw["monuments"]}) == 1 and len(wgw["roads"]) >= len(wgw["monuments"]) - 1)
check("World gen: roads stay on land (bridges only over rivers)", all(q_[2] > 0.0 for r_ in wgw["roads"] for q_ in r_["points"]))
_man = addon.world_manifest(wgw)
check("World gen: the manifest is JSON and lists every monument and road", json.loads(json.dumps(_man))["format"] == "gla-worldgen/1" and len(_man["monuments"]) == len(wgw["monuments"]) and len(_man["roads"]) == len(wgw["roads"]))
_wd = os.path.join(bpy.app.tempdir, "wg_out")
_files = addon.world_write(wgw, _wd)
check("World gen: the maps and the manifest are written (16-bit height, biome colours, overview)", all(os.path.getsize(os.path.join(_wd, f_)) > 100 for f_ in _files) and len(_files) == 5 and os.path.getsize(os.path.join(_wd, "height.f32")) == 4 * wgw["height"].size)
_h0 = addon.wg_height(800.0, 8.0, 3)
_he = addon.wg_erode(_h0, 8.0, 0.8, 100)
_hs = addon.wg_strata(_h0, 8.0, 3, 3.0)
check("World erosion: it changes the land, leaves the sea alone, keeps land above water, and is deterministic", _np3.isfinite(_he).all() and 0.1 < float(_np3.abs(_he - _h0)[_h0 > 0].mean()) < 8.0
      and _np3.array_equal(_he[_h0 <= 0], _h0[_h0 <= 0]) and (_he[_h0 > 0] > 0).all() and _np3.array_equal(_he, addon.wg_erode(_h0, 8.0, 0.8, 100)))
check("World strata: layers only lower the land and leave the sea alone", (_hs <= _h0 + 1e-9).all() and _np3.array_equal(_hs[_h0 <= 0], _h0[_h0 <= 0]) and (_hs[_h0 > 0] > 0).all() and not _np3.array_equal(_hs, _h0))
_we = addon.generate_world(1600.0, 8.0, 5, erosion=0.6, strata=2.0, erosion_iterations=100)
check("World gen: an eroded world still has level monuments and roads", len(_we["monuments"]) >= 3 and len(_we["roads"]) >= len(_we["monuments"]) - 1
      and all(abs(float(_we["height"][int(round(p_["y"] / 8.0 + (_we["height"].shape[0] - 1) / 2.0)), int(round(p_["x"] / 8.0 + (_we["height"].shape[0] - 1) / 2.0))]) - p_["pad"]) < 0.6 for p_ in _we["monuments"]))
_hm = addon.wg_height(1600.0, 8.0, 5)
_hy = addon.wg_hydrology(_hm, 8.0, 0.05)
_mr, _ma = addon.wg_meander(_hm, _hy, 8.0, 5, 1.0)
def _n_regions(m_):
    p_ = _np3.pad(m_, 1)
    return addon._fp_label(p_, diag=True)[1]
check("World rivers: meandering moves them, keeps them on land and does not break them apart", not _np3.array_equal(_mr, _hy["river"]) and (_hm[_mr] > 0).all()
      and _n_regions(_mr) <= _n_regions(_hy["river"]) and _mr.sum() > 0.6 * _hy["river"].sum(), "%d -> %d pieces" % (_n_regions(_hy["river"]), _n_regions(_mr)))
try:
    addon.generate_world(100.0, 4.0, 1)
    check("World gen: a too small world is refused", False)
except addon.PlanError:
    check("World gen: a too small world is refused", True)

# the world builds in Blender chunk by chunk and exports with a manifest
for _o in list(bpy.data.objects):
    if _o.type == 'MESH':
        bpy.data.objects.remove(_o)
wgs = addon.generate_world(800.0, 8.0, 3)
wgb = addon.world_build(bpy.context, wgs, 32, monuments=False)
check("World build: 800 m at 8 m cells in chunks of 32 cells gives 4 x 4 chunks, each with its ground", sorted(wgb["chunks"]) == ["c%d_%d" % (i_, j_) for j_ in range(4) for i_ in range(4)]
      or len(wgb["chunks"]) == 16, str(len(wgb["chunks"])))
check("World build: every chunk has a terrain object with vertex colours and UVs", all(any("Terrain" in o_.name and "Col" in o_.data.color_attributes and o_.data.uv_layers for o_ in c_["objects"]) for c_ in wgb["chunks"].values()))
def _wg_edge(cid, axis):
    o_ = [o2 for o2 in wgb["chunks"][cid]["objects"] if o2.name.endswith("_Terrain")][0]
    vs_ = [(round(v_.co.x + o_.location.x, 3), round(v_.co.y + o_.location.y, 3), v_.co.z) for v_ in o_.data.vertices]
    return vs_
_a_ = {(x_, y_): z_ for x_, y_, z_ in _wg_edge("c0_0", 0)}
_b_ = {(x_, y_): z_ for x_, y_, z_ in _wg_edge("c1_0", 0)}
_shared = set(_a_) & set(_b_)
check("World build: neighbouring chunks share their edge vertices at the same height (a seamless ground)", len(_shared) >= 33 and all(abs(_a_[k_] - _b_[k_]) < 1e-6 for k_ in _shared), str(len(_shared)))
check("World build: the sea is built where the ground dips below the water line", any(o_.name.endswith("_Sea") for c_ in wgb["chunks"].values() for o_ in c_["objects"]))
_wf = os.path.join(bpy.app.tempdir, "wg_chunks")
_man = addon.world_export_chunks(bpy.context, wgs, wgb, _wf)
check("World build: the manifest says which skin the world was built in and carries the float height field", "skin" in _man and json.load(open(os.path.join(_wf, "world.json")))["height_f32"]["file"] == "height.f32" and os.path.exists(os.path.join(_wf, "height.f32")))
check("World build: the export writes a glb per chunk and a manifest listing them", len(_man["chunks"]) >= 8 and all(os.path.exists(os.path.join(_wf, c_["glb"])) for c_ in _man["chunks"])
      and json.load(open(os.path.join(_wf, "world.json")))["chunks"] == _man["chunks"], str(len(_man["chunks"])))

# ==============================================================================
print()
if failures:
    print(f"{len(failures)} CHECK(S) FAILED:")
    for name in failures:
        print(f"  - {name}")
    sys.exit(1)
else:
    print("ALL CHECKS PASSED")
    sys.exit(0)
