"""Blueprint, separate, freeze and glTF export operators."""

import json
import os
import random

import bpy
from bpy.props import StringProperty
from bpy_extras.io_utils import ExportHelper

from .common import (
    BLUEPRINT_OBJECT_NAME, BLUEPRINT_SPLIT_COLLECTION_NAME, CASTLE_OBJECT_NAME, DOORS_OBJECT_NAME,
    DOORS_ROUND_OBJECT_NAME, FROZEN_COLLECTION_PREFIX, HALL_PROPS_OBJECT_NAME,
    INTERIOR_PROPS_OBJECT_NAME, PROPS_DECORATION_OBJECT_NAME, PROPS_LIGHT_NAME_PREFIX,
    PROPS_TORCH_OBJECT_NAME, ROUND_FLOOR_OBJECT_NAME, STAIRS_OBJECT_NAME, TILE_AIR,
    TOWER_LIGHT_PREFIX, TOWER_OBJECT_NAME, WALLS_OBJECT_NAME, WALLS_ROUND_OBJECT_NAME,
    _fine_level_height,
)
from .solver import WFC_Level_Solver
from .geonodes import create_geometry_nodes_modifier
from .materials import (
    create_simple_room_materials, get_or_create_entrance_material, get_or_create_exit_material,
    get_or_create_floor_level_materials, get_or_create_style_entrance_material,
    get_or_create_style_exit_material, get_or_create_style_floor_level_materials,
    get_or_create_style_room_materials,
)
from .scene import (
    _get_or_create_collection, _objects_matching_prefix, _read_blueprint_points,
    _style_for_logical_floor,
)
from .meshes import (
    _add_viewport_color_attribute, _build_round_room_floor_mesh, _update_debug_snapshot,
)


# ==============================================================================
# 4. BLENDER OPERATOR & USER INTERFACE
# ==============================================================================
class OBJECT_OT_GenerateGameBlueprint(bpy.types.Operator):
    bl_idname = "object.generate_game_blueprint"
    bl_label = "Generate Game Blueprint"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene

        # Seed every random call this generation makes (room count, scatter
        # placement, MIXED room shape choice, stair sampling) so the whole
        # layout is reproducible. Random Seed on picks a fresh seed and
        # writes it back to the scene, so turning it off afterward always
        # reproduces whatever was just generated.
        if scene.wfc_random_seed:
            scene.wfc_seed = random.randint(0, 999_999)
        random.seed(scene.wfc_seed)

        rooms_min = min(scene.wfc_rooms_min, scene.wfc_rooms_max)
        rooms_max = max(scene.wfc_rooms_min, scene.wfc_rooms_max)
        room_count = random.randint(rooms_min, rooms_max)

        size_min = min(scene.wfc_room_size_min, scene.wfc_room_size_max)
        size_max = max(scene.wfc_room_size_min, scene.wfc_room_size_max)

        # Per-floor override breakpoints (see WFC_FloorProfile) -- built
        # once here from the scene's CollectionProperty into plain dicts,
        # the shape both WFC_Level_Solver (room size/shape) and the
        # material-style resolution below (_style_for_logical_floor) take.
        # Empty list when the user hasn't added any, which both consumers
        # already treat as "fall back to the flat scene values everywhere".
        floor_profiles = [
            {
                'floor_index': fp.floor_index,
                'room_size_min': min(fp.room_size_min, fp.room_size_max),
                'room_size_max': max(fp.room_size_min, fp.room_size_max),
                'room_shape': fp.room_shape,
                'style': fp.style,
            }
            for fp in scene.wfc_floor_profiles
        ]

        # Computed before the solver, not after: a bent stairwell's landing
        # needs the real meters-per-FINE-slice value (not scene.wfc_
        # level_height, the height of one whole LOGICAL floor) to bake its
        # own proportional mid-climb world-Z, since every solver fine-Z
        # step (z to z+1, whether a split-level step within one floor or a
        # jump to the next floor) always spans exactly one fine slice --
        # see _fine_level_height's own docstring.
        fine_level_height = _fine_level_height(scene)

        solver = WFC_Level_Solver(
            width=scene.wfc_width,
            length=scene.wfc_length,
            height=scene.wfc_height,
            room_count=room_count,
            room_size_min=size_min,
            room_size_max=size_max,
            stairs_per_level=scene.wfc_stairs_per_level,
            tile_size=scene.wfc_tile_size,
            level_height=fine_level_height,
            room_shape=scene.wfc_room_shape,
            stair_room_width=scene.wfc_stair_room_width,
            stair_room_length=scene.wfc_stair_room_length,
            corridor_stairs=scene.wfc_corridor_stairs,
            sub_levels_per_floor=scene.wfc_sub_levels_per_floor,
            split_level_chance=scene.wfc_split_level_chance,
            elevation_chance=scene.wfc_elevation_chance,
            elevation_range=scene.wfc_elevation_range,
            max_ramp_slope_deg=scene.wfc_max_ramp_slope,
            floor_profiles=floor_profiles,
            stair_bend_chance=scene.wfc_stair_bend_chance,
            stair_bend_style=scene.wfc_stair_bend_style,
        )
        solver.solve()

        mesh_name = BLUEPRINT_OBJECT_NAME
        if mesh_name in bpy.data.objects:
            old_mesh = bpy.data.objects[mesh_name].data
            bpy.data.objects.remove(bpy.data.objects[mesh_name], do_unlink=True)
            if old_mesh and old_mesh.users == 0:
                bpy.data.meshes.remove(old_mesh)

        vertices = []
        tile_ids = []
        tile_rots = []
        zone_types = []
        room_ids = []
        floor_openings = []
        stair_run_ids = []
        stair_segment_indices = []
        level_zs = []
        logical_floors = []
        z_offsets = []
        ceiling_openings = []

        scale_factor = scene.wfc_tile_size
        style_int = int(scene.wfc_style)
        for x in range(solver.w):
            for y in range(solver.l):
                for z in range(solver.h):
                    tid = solver.grid[x][y][z]
                    if tid != TILE_AIR:
                        z_offset = solver.cell_z_offset[x][y][z]
                        vertices.append((x * scale_factor, y * scale_factor, z * fine_level_height + z_offset))
                        tile_ids.append(tid)
                        tile_rots.append(solver.rotations[x][y][z])
                        zone_types.append(style_int)
                        room_ids.append(solver.room_id[x][y][z])
                        floor_openings.append((x, y, z) in solver.floor_openings)
                        stair_run_ids.append(solver.stair_run_id[x][y][z])
                        stair_segment_indices.append(solver.stair_segment_index[x][y][z])
                        level_zs.append(z)
                        # Baked in now (using THIS generation's actual
                        # solver.sub_levels), rather than re-derived later
                        # from the live scene property -- which could have
                        # drifted if the user changes Sub-Levels per Floor
                        # after generating but before separating.
                        logical_floors.append(z // solver.sub_levels)
                        # World-Z offset already folded into this point's Z
                        # above -- kept as its own attribute too so
                        # Walls/Doors (which build geometry, like wall
                        # boxes, that a raw vertex position alone can't
                        # describe) can read the exact continuous value
                        # directly instead of re-deriving it.
                        z_offsets.append(z_offset)
                        # True when the point directly above this one
                        # (z+1) is itself a floor_opening -- Add Ceiling
                        # skips instancing a ceiling here too, so a
                        # stairwell hole stays open looking both up and
                        # down instead of getting sealed shut from above.
                        ceiling_openings.append((x, y, z + 1) in solver.floor_openings)

        mesh_data = bpy.data.meshes.new(mesh_name + "_Mesh")
        mesh_data.from_pydata(vertices, [], [])
        mesh_data.update()

        level_obj = bpy.data.objects.new(mesh_name, mesh_data)
        context.collection.objects.link(level_obj)
        context.view_layer.objects.active = level_obj
        level_obj.select_set(True)

        mesh_data.attributes.new(name="tile_id", type="INT", domain="POINT")
        mesh_data.attributes["tile_id"].data.foreach_set("value", tile_ids)
        mesh_data.attributes.new(name="tile_rotation", type="FLOAT", domain="POINT")
        mesh_data.attributes["tile_rotation"].data.foreach_set("value", tile_rots)
        mesh_data.attributes.new(name="zone_type", type="INT", domain="POINT")
        mesh_data.attributes["zone_type"].data.foreach_set("value", zone_types)
        mesh_data.attributes.new(name="room_id", type="INT", domain="POINT")
        mesh_data.attributes["room_id"].data.foreach_set("value", room_ids)
        mesh_data.attributes.new(name="floor_opening", type="BOOLEAN", domain="POINT")
        mesh_data.attributes["floor_opening"].data.foreach_set("value", floor_openings)
        mesh_data.attributes.new(name="stair_run_id", type="INT", domain="POINT")
        mesh_data.attributes["stair_run_id"].data.foreach_set("value", stair_run_ids)
        mesh_data.attributes.new(name="stair_segment_index", type="INT", domain="POINT")
        mesh_data.attributes["stair_segment_index"].data.foreach_set("value", stair_segment_indices)
        mesh_data.attributes.new(name="level_z", type="INT", domain="POINT")
        mesh_data.attributes["level_z"].data.foreach_set("value", level_zs)
        mesh_data.attributes.new(name="logical_floor", type="INT", domain="POINT")
        mesh_data.attributes["logical_floor"].data.foreach_set("value", logical_floors)
        mesh_data.attributes.new(name="z_offset", type="FLOAT", domain="POINT")
        mesh_data.attributes["z_offset"].data.foreach_set("value", z_offsets)
        mesh_data.attributes.new(name="no_floor", type="BOOLEAN", domain="POINT")      # Round rooms get their floor from RoundFloors
        _rid_attr = mesh_data.attributes["room_id"].data
        mesh_data.attributes["no_floor"].data.foreach_set("value", [_rid_attr[i].value in solver.ported_rooms for i in range(len(_rid_attr))])
        mesh_data.attributes.new(name="ceiling_opening", type="BOOLEAN", domain="POINT")
        mesh_data.attributes["ceiling_opening"].data.foreach_set("value", ceiling_openings)

        if scene.wfc_simple_materials:
            floor_level_materials = get_or_create_floor_level_materials()
            room_materials = create_simple_room_materials(len(solver.rooms))
            entrance_material = get_or_create_entrance_material()
            exit_material = get_or_create_exit_material()
            all_materials = floor_level_materials + room_materials + [entrance_material, exit_material]
            floor_level_count = len(floor_level_materials)
            entrance_material_index = len(floor_level_materials) + len(room_materials)
            exit_material_index = entrance_material_index + 1
        else:
            # Per-Floor Overrides' style breakpoints (see
            # _style_for_logical_floor): floor-level slots resolve by slot
            # index directly (== logical floor when Sub-Levels per Floor is
            # 1), rooms resolve by their own actual logical floor. Entrance/
            # Exit stay on the single global scene.wfc_style regardless --
            # those two are level-wide landmarks, not tied to one floor.
            style_for_slot = lambda i: _style_for_logical_floor(floor_profiles, i, scene.wfc_style)
            style_for_room = lambda i: _style_for_logical_floor(
                floor_profiles, solver.rooms[i]['z'] // solver.sub_levels, scene.wfc_style
            )
            floor_level_materials = get_or_create_style_floor_level_materials(style_for_slot)
            room_materials = get_or_create_style_room_materials(style_for_room, len(solver.rooms))
            entrance_material = get_or_create_style_entrance_material(scene.wfc_style)
            exit_material = get_or_create_style_exit_material(scene.wfc_style)
            all_materials = floor_level_materials + room_materials + [entrance_material, exit_material]
            floor_level_count = len(floor_level_materials)
            entrance_material_index = len(floor_level_materials) + len(room_materials)
            exit_material_index = entrance_material_index + 1

        create_geometry_nodes_modifier(
            level_obj, scene.wfc_iso_mode, all_materials,
            tile_size=scene.wfc_tile_size, level_height=fine_level_height,
            color_rooms_default=scene.wfc_color_rooms, floor_thickness_default=scene.wfc_floor_thickness,
            add_ceiling_default=scene.wfc_add_ceiling, ceiling_thickness_default=scene.wfc_ceiling_thickness,
            floor_level_count=floor_level_count,
            entrance_material_index=entrance_material_index, exit_material_index=exit_material_index,
        )

        # Round rooms get a real merged n-gon floor disc, drawn as a
        # separate cosmetic overlay that fully covers the Blueprint's own
        # (unmodified) per-tile floor cubes rather than touching that point
        # cloud/GN graph at all -- see _build_round_room_floor_mesh's own
        # docstring for why. room_materials is the SAME per-room material
        # list the Blueprint's own GN material slots above just used --
        # reused directly rather than calling create_simple_room_materials/
        # get_or_create_style_room_materials a second time, which would
        # consume a fresh random.shuffle and desync Simple mode's room
        # colors from what the Blueprint itself already committed to.
        if ROUND_FLOOR_OBJECT_NAME in bpy.data.objects:
            old_round_obj = bpy.data.objects[ROUND_FLOOR_OBJECT_NAME]
            old_round_mesh = old_round_obj.data
            bpy.data.objects.remove(old_round_obj, do_unlink=True)
            if old_round_mesh and old_round_mesh.users == 0:
                bpy.data.meshes.remove(old_round_mesh)

        round_verts, round_faces, round_mat_indices, round_room_ids = _build_round_room_floor_mesh(
            solver, scene.wfc_tile_size, fine_level_height, scene.wfc_room_shape_sides,
            thickness=scene.wfc_floor_thickness,
        )
        if round_faces:
            round_mesh = bpy.data.meshes.new(ROUND_FLOOR_OBJECT_NAME + "_Mesh")
            round_mesh.from_pydata(round_verts, [], round_faces)
            round_mesh.update()
            for rid in round_room_ids:
                round_mesh.materials.append(room_materials[rid])
            for poly, mat_idx in zip(round_mesh.polygons, round_mat_indices):
                poly.material_index = mat_idx
            round_obj = bpy.data.objects.new(ROUND_FLOOR_OBJECT_NAME, round_mesh)
            context.collection.objects.link(round_obj)

        # Room bounding-box + shape metadata for later steps (Walls) that
        # deliberately don't re-run the solver -- see
        # OBJECT_OT_GenerateLevelWalls, which reads this back to build a
        # real perimeter ring for Round rooms instead of blocky per-cell
        # boxes. Same "stash generation metadata as a string ID property"
        # precedent wfc_debug_params already uses.
        level_obj["gla_room_meta"] = json.dumps([
            {
                'x': room['x'], 'y': room['y'], 'w': room['w'], 'l': room['l'], 'z': room['z'],
                'shape': solver.room_shapes.get(i, 'RECT'), 'ports': i in solver.ported_rooms,
            }
            for i, room in enumerate(solver.rooms)
        ])

        # a copy of what the game package needs, kept on the scene because "Separate by Floor/Room" consumes this object
        _walk_c, _ex_c = _read_blueprint_points(
            level_obj, scene.wfc_tile_size, _fine_level_height(scene), ("tile_id", "tile_rotation", "room_id", "z_offset", "floor_opening"))
        scene["gla_package_cache"] = json.dumps({
            "cells": [[c[0], c[1], c[2], _ex_c["tile_id"].get(c, 0), round(_ex_c["tile_rotation"].get(c, 0.0), 4),
                       _ex_c["room_id"].get(c, -1), round(_ex_c["z_offset"].get(c, 0.0), 4)] for c in sorted(_walk_c)],
            "rooms": level_obj["gla_room_meta"],
            "holes": sorted(list(c) for c, is_hole in _ex_c.get("floor_opening", {}).items() if is_hole),
        })

        self.report(
            {'INFO'},
            f"Blueprint generated: {len(vertices)} tiles across {room_count} rooms. Seed {scene.wfc_seed}."
        )
        _update_debug_snapshot(context, "Step 1: Generate Blueprint")
        return {'FINISHED'}


def _read_polygon_values(mesh_data, attr_name):
    """Returns one value per polygon/face for a point- or face-domain
    attribute. Geometry Nodes' Instance on Points -> Realize Instances can
    land a point attribute on either domain depending on Blender
    version/graph shape, so this reads whichever is actually present
    rather than assuming one -- returns None if the attribute doesn't
    exist at all."""
    layer = mesh_data.attributes.get(attr_name)
    if layer is None:
        return None
    if layer.domain == 'FACE':
        return [item.value for item in layer.data]
    return [layer.data[poly.vertices[0]].value for poly in mesh_data.polygons]


def _mesh_from_faces(mesh_data, face_indices, name):
    """Builds a standalone mesh from a subset of an existing mesh's faces
    (dedup-ing shared vertices into a fresh, densely-indexed vertex list),
    copying only the source materials this subset's faces actually use (in
    a freshly compacted slot list, each face's material_index remapped to
    match), and the source UV map (if any). Shared by every per-floor/
    per-room/per-corridor split below.

    Deliberately NOT copying the full source material list (every earlier
    version of this function did): a Room object only ever uses one room
    material, but inherited the WHOLE blueprint's slot list regardless --
    every floor-level color, every OTHER room's color, entrance, exit, all
    30-50+ of them for a real level. The faces still rendered with the
    right color (their material_index pointed at the right slot in that
    oversized list), but Blender's Properties > Material tab always shows
    the OBJECT's ACTIVE slot (index 0 by default, never touched by this
    code) as "the material" regardless of which slot a face actually
    uses -- with the full list copied, slot 0 was always LA_Floor_Level_0,
    so a Room object's Material field showed a floor-level color instead of
    its own, even though the viewport rendered it correctly. Found from
    user feedback: "we get Procedural_Level_Blueprint_Floor2_Room04 but
    material field is empty on this object, material should be
    LA_Room_0004." A compacted list makes the object's own single (or few)
    real material(s) the ones in slot 0+, so the default active slot is
    always one this object actually uses."""
    verts = []
    vert_remap = {}
    faces = []
    material_indices = []
    for pi in face_indices:
        poly = mesh_data.polygons[pi]
        face = []
        for vi in poly.vertices:
            if vi not in vert_remap:
                vert_remap[vi] = len(verts)
                verts.append(mesh_data.vertices[vi].co[:])
            face.append(vert_remap[vi])
        faces.append(tuple(face))
        material_indices.append(poly.material_index)

    new_mesh = bpy.data.meshes.new(name + "_Mesh")
    new_mesh.from_pydata(verts, [], faces)
    new_mesh.update()
    used_global_indices = sorted(set(material_indices))
    local_index_by_global = {g: i for i, g in enumerate(used_global_indices)}
    for g in used_global_indices:
        new_mesh.materials.append(mesh_data.materials[g] if 0 <= g < len(mesh_data.materials) else None)
    for new_poly, mat_idx in zip(new_mesh.polygons, material_indices):
        new_poly.material_index = local_index_by_global[mat_idx]

    # Without this, a split object has no UV map at all (from_pydata never
    # carries one over), and Solid Shading's "Texture" color mode -- a
    # separate, simpler display path from "Material" that actually needs a
    # real UV map, unlike EEVEE's node-tree evaluation -- shows nothing
    # useful on it. Deliberately NOT `.active` -- a UV attribute baked by
    # Geometry Nodes (GeometryNodeStoreNamedAttribute) never gets Blender's
    # "active UV map" flag set automatically, so `.active` reads None even
    # though the layer is right there; the first (and here, only) entry is
    # what we actually want regardless of that flag.
    source_uv = mesh_data.uv_layers[0] if len(mesh_data.uv_layers) > 0 else None
    if source_uv is not None:
        new_uv = new_mesh.uv_layers.new(name=source_uv.name)
        for pi, new_poly in zip(face_indices, new_mesh.polygons):
            for src_loop, new_loop in zip(mesh_data.polygons[pi].loop_indices, new_poly.loop_indices):
                new_uv.data[new_loop].uv = source_uv.data[src_loop].uv

    _add_viewport_color_attribute(new_mesh)

    return new_mesh


def _face_connected_components(mesh_data, face_indices):
    """Groups the given polygon indices into topologically-connected pieces
    based on shared vertices in the mesh. A room's floor tiles are normally
    all one component; a room-based stairwell's landing pair is a real
    exception -- the buffer tile before the first step and the one after
    the last step share the same room_id, but the stair itself (a separate
    tile_id, generated separately in Step 3) runs between them, so the two
    landings share no vertex with each other. Used to detect that case so
    it can be routed into the floor's shared Corridors object instead of
    becoming its own visibly-fragmented Room object."""
    vert_to_faces = {}
    for pi in face_indices:
        for vi in mesh_data.polygons[pi].vertices:
            vert_to_faces.setdefault(vi, []).append(pi)

    seen = set()
    components = []
    for start in face_indices:
        if start in seen:
            continue
        seen.add(start)
        stack = [start]
        component = []
        while stack:
            pi = stack.pop()
            component.append(pi)
            for vi in mesh_data.polygons[pi].vertices:
                for neighbor in vert_to_faces[vi]:
                    if neighbor not in seen:
                        seen.add(neighbor)
                        stack.append(neighbor)
        components.append(component)
    return components
    return new_mesh


class OBJECT_OT_SeparateLevelByFloor(bpy.types.Operator):
    """Splits the active object's mesh into one object per room (plus one
    combined corridor object) on each logical floor, using the
    "logical_floor" and "room_id" data baked in at generation time. Works
    directly on the Procedural Level Blueprint WITH its Geometry Nodes
    modifier still live -- evaluates it internally rather than requiring the
    user to apply it first.

    That used to be a documented precondition ("Object > Apply > Visual
    Geometry to Mesh" first), but Blender's own Apply/Convert-to-Mesh path
    (bpy.ops.object.convert / modifier_apply) replaces the object's mesh
    datablock with the evaluated geometry, which does NOT carry the
    original per-room material SLOT LIST with it -- confirmed directly:
    every face's material_index survives a real "Convert to Mesh" bit for
    bit, but the slot list itself collapses from (floor levels + rooms +
    entrance/exit) down to 1, so every index beyond 0 silently has nothing
    to resolve to and every room reads as one flat color. `Set Material
    Index` in the GN graph only ever wrote a numeric index; it never
    attached real material references to the geometry itself, so any code
    path that bakes the modifier's output into a fresh mesh has to
    re-attach the ORIGINAL object's material list by hand afterward. Doing
    that evaluation and re-attachment here, instead of requiring a manual
    pre-apply step that silently breaks it, fixes the bug at its actual
    source and removes an error-prone manual step at the same time.

    This exists because Blender's own Select Linked only understands
    vertex connectivity, not "which floor/room is this." Once Sub-Levels
    per Floor > 1, a floor's split-level room isn't even vertex-connected
    to the rest of its own floor (different height, no shared geometry),
    and two rooms joined only by a corridor share no verts either -- this
    reads the floor/room each face was generated on directly, so grouping
    is always correct regardless of vertex adjacency.

    Results land in a collection tree (Blueprint (Split) > Floor N > Rooms /
    Corridors / Ceilings) instead of loose objects, so a floor or a single
    room can be hidden/isolated/exported independently. Corridor tiles for a
    floor (room_id == -1, including entrance/exit) stay one combined object
    -- they're one connected network by construction, not discrete rooms.

    If Add Ceiling is on, every room's ceiling patch shares that room's
    room_id but sits a full level_height above its floor patch with no
    shared geometry -- left alone, that would make EVERY room read as
    "fragmented" the same way a stairwell landing pair does (see below),
    not just the rare genuine case, defeating the point of splitting by
    room at all. Ceiling faces (room_id >= 0 only -- a corridor's own
    ceiling stays bundled into its floor's single Corridors object, which
    was never meant to be one visually-cohesive shape anyway) are detected
    by local Z within their level band and pulled into their own per-floor
    Ceilings bucket before the room/corridor split below ever runs, so
    Rooms only ever contains actual floor tiles."""
    bl_idname = "object.separate_level_by_floor"
    bl_label = "Separate by Floor/Room"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        obj = context.active_object
        if obj is None or obj.type != 'MESH':
            self.report({'ERROR'}, "Select a mesh object first (the Procedural Level Blueprint).")
            return {'CANCELLED'}

        original_materials = list(obj.data.materials)
        original_mesh_data = obj.data
        original_node_group = None
        for m in obj.modifiers:
            if m.type == 'NODES':
                original_node_group = m.node_group
                break

        # This operator evaluates the GN modifier live and re-attaches the
        # ORIGINAL object's full material list itself -- see the class
        # docstring above for why a manual "Apply Modifier" first used to be
        # required and silently broke per-room materials (Blender's own
        # Apply/Convert-to-Mesh collapses the slot list down to 1). If the
        # modifier is already gone, that protection can't run: `obj.data`
        # is already the collapsed, applied mesh, `original_materials` here
        # would already only have whatever few slots survived the apply,
        # and every split object downstream would inherit that same
        # collapsed list -- a room whose real material_index isn't in that
        # tiny list gets an empty (None) material slot instead of its real
        # color. Refuse up front instead of silently producing that.
        if original_node_group is None:
            self.report(
                {'ERROR'},
                "This object's Geometry Nodes modifier (GN_Game_Renderer) isn't present -- "
                "already applied, or removed. Separate by Floor/Room evaluates it live and "
                "needs it there; applying it manually first discards the per-room material "
                "list Blender doesn't preserve across Apply Modifier. Regenerate the Blueprint "
                "(Step 1) and run Separate by Floor/Room directly on it, without applying the "
                "modifier first."
            )
            return {'CANCELLED'}

        depsgraph = context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(depsgraph)
        mesh = eval_obj.to_mesh()
        if mesh is not None:
            # to_mesh() on evaluated GN output starts with its own (empty
            # or single default) material slot list -- Set Material Index
            # only ever wrote a numeric index into whatever list the object
            # already had, it never attached real materials to the geometry
            # itself, so that has to be rebuilt from the source object here.
            #
            # `mesh.materials.clear()` has a real, undocumented side effect:
            # it silently resets every polygon's material_index to 0 as it
            # empties the slot list -- re-appending the same materials
            # afterward does NOT restore them, that per-face data is already
            # gone. Confirmed directly: right after clear()+re-append, EVERY
            # polygon on the whole mesh read material_index 0, including
            # ones that correctly read a real room-pool index (8+) the
            # instant before. Every split object downstream then pointed at
            # slot 0 (a floor-level color) instead of its own room's color --
            # "Material"/"Texture" viewport color modes showed every room
            # identically, and only "Random" (which colors by object
            # identity, not material) showed any difference between rooms.
            # Fixed by saving each polygon's material_index BEFORE touching
            # the slot list at all, and restoring it after.
            material_indices_before_clear = [p.material_index for p in mesh.polygons]
            mesh.materials.clear()
            for m in original_materials:
                mesh.materials.append(m)
            for poly, mat_idx in zip(mesh.polygons, material_indices_before_clear):
                poly.material_index = mat_idx

        if mesh is None or not mesh.polygons:
            if mesh is not None:
                eval_obj.to_mesh_clear()
            self.report(
                {'ERROR'},
                "This object has no geometry to separate -- generate the Blueprint (Step 1) first."
            )
            return {'CANCELLED'}

        floor_values = _read_polygon_values(mesh, "logical_floor")
        room_values = _read_polygon_values(mesh, "room_id") if floor_values is not None else None
        if floor_values is None or room_values is None:
            eval_obj.to_mesh_clear()
            missing = "logical_floor" if floor_values is None else "room_id"
            self.report(
                {'ERROR'},
                f"This mesh has no '{missing}' data -- only works on the Procedural Level Blueprint."
            )
            return {'CANCELLED'}

        # Add Ceiling (if on) instances a second cube per point, flush with
        # the floor of the point directly above -- a room's own ceiling
        # patch shares its room_id but sits a full level_height above its
        # floor patch, with no shared geometry between them at all. Left
        # alone, that makes EVERY room "fragmented" whenever Add Ceiling is
        # on, not just the genuine stairwell-landing case below -- so
        # ceiling faces are pulled out into their own per-floor bucket
        # first, using the same Z-band idea Isometric Mode's own culling
        # already uses (a point's own floor sits near local Z 0 within its
        # level; its ceiling sits near local Z = level_height). Only
        # meaningful for room_id >= 0 (actual rooms) -- a corridor's
        # ceiling patch is left bundled into that floor's single combined
        # Corridors object, since Corridors was never meant to read as one
        # visually-cohesive shape the way a Room is.
        level_z_values = _read_polygon_values(mesh, "level_z")
        fine_level_height = context.scene.wfc_level_height / max(context.scene.wfc_sub_levels_per_floor, 1)
        ceiling_z_threshold = context.scene.wfc_level_height * 0.5

        def is_ceiling_face(pi):
            if level_z_values is None:
                return False
            poly = mesh.polygons[pi]
            face_mean_z = sum(mesh.vertices[vi].co.z for vi in poly.vertices) / len(poly.vertices)
            local_z = face_mean_z - level_z_values[pi] * fine_level_height
            return local_z > ceiling_z_threshold

        # floor_idx -> room_id (-1 for the floor's combined corridor bucket) -> [poly indices]
        faces_by_floor_room = {}
        # floor_idx -> [poly indices], only ever populated for room_id >= 0
        ceiling_faces_by_floor = {}
        for pi, (floor_idx, room_id) in enumerate(zip(floor_values, room_values)):
            if room_id >= 0 and is_ceiling_face(pi):
                ceiling_faces_by_floor.setdefault(floor_idx, []).append(pi)
            else:
                faces_by_floor_room.setdefault(floor_idx, {}).setdefault(room_id, []).append(pi)

        # A room's faces are normally all one topologically-connected blob.
        # The one real exception is a room-based stairwell's landing pair:
        # the buffer tile before the first step and the one after the last
        # share the same room_id, but the stair itself sits between them as
        # a separate tile_id (built separately in Step 3) -- so the two
        # landings share no vertex with each other and would otherwise
        # become one visibly-fragmented "Room" object (two disconnected
        # single tiles). Reroute any such room's faces into that floor's
        # shared Corridors bucket instead -- a landing pair reads much more
        # like a corridor than a room a player would recognize as one.
        for room_buckets in faces_by_floor_room.values():
            fragmented_room_ids = [
                room_id for room_id, face_indices in room_buckets.items()
                if room_id >= 0 and len(_face_connected_components(mesh, face_indices)) > 1
            ]
            for room_id in fragmented_room_ids:
                room_buckets.setdefault(-1, []).extend(room_buckets.pop(room_id))

        total_buckets = (
            sum(len(rooms) for rooms in faces_by_floor_room.values())
            + sum(1 for faces in ceiling_faces_by_floor.values() if faces)
        )
        if total_buckets <= 1:
            eval_obj.to_mesh_clear()
            self.report({'WARNING'}, "Only one piece of geometry found -- nothing to separate.")
            return {'CANCELLED'}

        top_collection = _get_or_create_collection(BLUEPRINT_SPLIT_COLLECTION_NAME, context.collection)

        created = []
        all_floor_indices = set(faces_by_floor_room) | set(ceiling_faces_by_floor)
        for floor_idx in sorted(all_floor_indices):
            floor_collection_name = f"{BLUEPRINT_SPLIT_COLLECTION_NAME} - Floor {floor_idx}"
            floor_collection = _get_or_create_collection(floor_collection_name, top_collection)
            rooms_collection = None
            corridors_collection = None

            room_buckets = faces_by_floor_room.get(floor_idx, {})
            for room_id in sorted(room_buckets):
                face_indices = room_buckets[room_id]
                if room_id < 0:
                    if corridors_collection is None:
                        corridors_collection = _get_or_create_collection(
                            f"{floor_collection_name} - Corridors", floor_collection
                        )
                    name = f"{obj.name}_Floor{floor_idx}_Corridors"
                    target_collection = corridors_collection
                else:
                    if rooms_collection is None:
                        rooms_collection = _get_or_create_collection(
                            f"{floor_collection_name} - Rooms", floor_collection
                        )
                    name = f"{obj.name}_Floor{floor_idx}_Room{room_id:02d}"
                    target_collection = rooms_collection

                new_mesh = _mesh_from_faces(mesh, face_indices, name)
                new_obj = bpy.data.objects.new(name, new_mesh)
                new_obj.matrix_world = obj.matrix_world.copy()
                target_collection.objects.link(new_obj)
                created.append(new_obj)

            ceiling_faces = ceiling_faces_by_floor.get(floor_idx)
            if ceiling_faces:
                ceilings_collection = _get_or_create_collection(
                    f"{floor_collection_name} - Ceilings", floor_collection
                )
                name = f"{obj.name}_Floor{floor_idx}_Ceilings"
                new_mesh = _mesh_from_faces(mesh, ceiling_faces, name)
                new_obj = bpy.data.objects.new(name, new_mesh)
                new_obj.matrix_world = obj.matrix_world.copy()
                ceilings_collection.objects.link(new_obj)
                created.append(new_obj)

        # The original combined object is now fully redundant -- every one
        # of its faces has been copied into a per-room/per-corridor object
        # above, so leaving it behind would just be a confusing duplicate.
        # Undoable like any other operator here (bl_options REGISTER/UNDO).
        # `mesh` is a temporary evaluated-mesh datablock from to_mesh() --
        # freed via to_mesh_clear() (the documented API for it), not
        # bpy.data.meshes.remove(). obj's own real data (the sparse source
        # point cloud) and its GN modifier's node group are separate
        # datablocks that only become orphaned once obj itself is removed.
        eval_obj.to_mesh_clear()
        bpy.data.objects.remove(obj, do_unlink=True)
        if original_mesh_data.users == 0:
            bpy.data.meshes.remove(original_mesh_data)
        if original_node_group is not None and original_node_group.users == 0:
            bpy.data.node_groups.remove(original_node_group)

        for o in created:
            o.select_set(True)
        context.view_layer.objects.active = created[-1]

        self.report(
            {'INFO'},
            f"Separated into {len(created)} objects across {len(all_floor_indices)} floor(s) "
            f"(rooms + one combined corridor object per floor, plus one combined ceiling "
            f"object per floor wherever Add Ceiling added any)."
        )
        return {'FINISHED'}


class OBJECT_OT_FreezeForTextureWork(bpy.types.Operator):
    """Renames every currently-generated object (Blueprint, Walls, Stairs,
    Doors, Torches, Decoration, Lights) out of the fixed-name pattern
    every Step operator's own _remove_objects_by_prefix matches against,
    and moves them into a dedicated new collection -- so the next
    Generate click (any step) builds a fresh set under the normal names
    with zero risk of touching this frozen one, leaving it safe for
    hand-applied materials/textures to survive across regenerations.

    Deliberately a rename, not a duplicate: no new mesh/material
    datablocks are created, so freezing a large level costs nothing
    beyond a handful of string renames and one new collection. A future
    generation's independence from the frozen set falls out of the rename
    alone -- every Step operator only ever looks up/deletes objects by
    matching a FIXED name (BLUEPRINT_OBJECT_NAME etc.) via
    _objects_matching_prefix's startswith(base_name + "_") check, which
    only ever looks at the FRONT of an object's name. The frozen tag below
    is therefore PREPENDED, never appended: a Per Floor/Per Stair grouped
    object already has a name like "Procedural_Level_Stairs_Floor2_02",
    and appending anything at the end can never stop a name that already
    started with a tracked base_name from matching again on the next
    regeneration -- silently deleting the "frozen" object right along with
    a fresh batch, exactly the failure this operator exists to prevent.
    Only prepending changes what the name STARTS WITH, removing it from
    every base_name's prefix match at once, for every grouping mode.
    This also makes the operator itself trivially safe to run twice:
    with nothing left to find under the fixed names after a freeze,
    running it again immediately (with nothing regenerated in between)
    just reports "nothing to freeze" rather than double-processing or
    erroring.

    The exact seed + every wfc_* setting behind this generation (already
    tracked in scene.wfc_debug_params by every Step operator, see
    _update_debug_snapshot) is copied onto the new collection as a custom
    property -- scene.wfc_debug_params itself gets overwritten by the
    NEXT generation, so without this copy a frozen set's own provenance
    (exactly what settings produced it) would be lost the moment you
    generate again."""
    bl_idname = "object.freeze_level_for_texture_work"
    bl_label = "Freeze for Texture Work"
    bl_description = (
        "Rename the current Blueprint/Walls/Stairs/Doors/Props out of the way so the next "
        "Generate click can't touch them -- safe to hand-apply materials/textures afterward"
    )
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene

        base_names = (
            BLUEPRINT_OBJECT_NAME, ROUND_FLOOR_OBJECT_NAME, WALLS_OBJECT_NAME, WALLS_ROUND_OBJECT_NAME,
            STAIRS_OBJECT_NAME, DOORS_OBJECT_NAME, DOORS_ROUND_OBJECT_NAME, PROPS_TORCH_OBJECT_NAME,
            PROPS_DECORATION_OBJECT_NAME, PROPS_LIGHT_NAME_PREFIX,
        )
        targets = []
        for base_name in base_names:
            targets.extend(_objects_matching_prefix(base_name))

        if not targets:
            self.report(
                {'ERROR'},
                "Nothing to freeze -- no Blueprint/Walls/Stairs/Doors/Props objects found under "
                "their normal names (already frozen, or nothing generated yet)."
            )
            return {'CANCELLED'}

        # One consistent label for this whole freeze -- disambiguated
        # against a PREVIOUS freeze at the same seed (e.g. regenerating at
        # an unchanged seed to try different downstream settings, then
        # freezing again) by bumping a trailing counter until the
        # collection name is free, rather than letting Blender's own
        # automatic ".001" collision suffix land on individual objects
        # inconsistently.
        label = f"Seed{scene.wfc_seed}"
        attempt = 1
        collection_name = f"{FROZEN_COLLECTION_PREFIX} - {label}"
        while bpy.data.collections.get(collection_name) is not None:
            attempt += 1
            collection_name = f"{FROZEN_COLLECTION_PREFIX} - {label} ({attempt})"
        tag = f"Frozen_{label}_" if attempt == 1 else f"Frozen_{label}_{attempt}_"

        frozen_collection = bpy.data.collections.new(collection_name)
        context.collection.children.link(frozen_collection)
        if scene.wfc_debug_params:
            frozen_collection["debug_params"] = scene.wfc_debug_params

        for obj in targets:
            # PREPENDED, never appended: an object using Per Floor/Per
            # Stair grouping already has a name like
            # "Procedural_Level_Stairs_Floor2_02" -- _objects_matching_
            # prefix matches on startswith(base_name + "_"), which only
            # looks at the FRONT of the string, so appending anything at
            # the end can never stop a name that already started with a
            # tracked base_name from matching again. Only changing what
            # the name STARTS WITH actually removes it from every future
            # base_name's prefix match, for every grouping mode at once.
            obj.name = tag + obj.name
            # Mesh/Light DATA keeps its own separate name -- renaming only
            # the object (above) would leave a frozen object's underlying
            # data-block still sitting on the exact name the next
            # regeneration tries to create a fresh one under, silently
            # bumping the new one to a numeric ".001" suffix instead.
            # Confirmed directly: every object type this operator touches
            # (Blueprint/Walls/Stairs/Doors/Door Panels/Round variants)
            # drifted this way after a single freeze+regenerate cycle, and
            # it compounds with every additional freeze. Guarded against
            # double-tagging in case two frozen objects ever share one
            # data-block (not currently possible given how every mesh here
            # is built fresh per-object, but cheap insurance).
            if obj.data is not None and not obj.data.name.startswith(tag):
                obj.data.name = tag + obj.data.name
            for coll in list(obj.users_collection):
                coll.objects.unlink(obj)
            frozen_collection.objects.link(obj)

        self.report(
            {'INFO'},
            f"Froze {len(targets)} object(s) into collection '{collection_name}' -- safe to "
            f"apply materials/textures now; the next Generate click won't touch them."
        )
        return {'FINISHED'}


def _gltf_export_targets(base_names, include_lights):
    """Every object a glTF export should include for the given set of
    base names, plus Lights when include_lights -- via the same
    _objects_matching_prefix helper OBJECT_OT_FreezeForTextureWork
    already uses, so every caller's notion of "which objects" can never
    drift apart, regardless of Per Floor/Per Stair grouping mode.
    Shared by both Export Level and Export Collision Mesh."""
    targets = []
    for base_name in base_names:
        targets.extend(_objects_matching_prefix(base_name))
    if include_lights:
        targets.extend(_objects_matching_prefix(PROPS_LIGHT_NAME_PREFIX))
        targets.extend(_objects_matching_prefix(TOWER_LIGHT_PREFIX))
    return targets


def _run_gltf_export(context, filepath, targets, include_lights):
    """Shared plumbing for both export operators: fixes filepath's
    extension to match Binary (.glb) vs separate .gltf, selects exactly
    `targets`, and calls Blender's own export_scene.gltf with
    use_selection + export_apply so live modifiers (the Blueprint's GN
    graph, Walls' optional Round Corners Bevel) bake into real exported
    geometry instead of their un-evaluated base mesh. Returns the
    (possibly extension-corrected) filepath actually written."""
    scene = context.scene
    export_format = 'GLB' if scene.wfc_export_binary else 'GLTF_SEPARATE'
    desired_ext = '.glb' if export_format == 'GLB' else '.gltf'
    stem, ext = os.path.splitext(filepath)
    if ext.lower() != desired_ext:
        filepath = stem + desired_ext

    bpy.ops.object.select_all(action='DESELECT')
    for obj in targets:
        obj.select_set(True)
    context.view_layer.objects.active = targets[0]

    bpy.ops.export_scene.gltf(
        filepath=filepath,
        export_format=export_format,
        use_selection=True,
        export_apply=True,
        export_lights=include_lights,
    )
    return filepath


class OBJECT_OT_ExportLevelGLTF(bpy.types.Operator, ExportHelper):
    """Selects every currently-generated object (Blueprint, Walls, Stairs,
    Doors, Torches, Decoration, and optionally Lights) and hands them to
    Blender's own bpy.ops.export_scene.gltf -- see _gltf_export_targets/
    _run_gltf_export. glTF's own exporter handles the Blender-Z-up ->
    glTF-Y-up axis conversion and Principled BSDF -> PBR material mapping
    itself -- no addon-side geometry or material translation needed here
    at all."""
    bl_idname = "object.export_level_gltf"
    bl_label = "Export Level (glTF/GLB)"
    bl_description = "Export every generated Blueprint/Walls/Stairs/Doors/Props object to glTF/GLB"
    bl_options = {'REGISTER'}

    filename_ext = ".glb"
    filter_glob: StringProperty(default="*.glb;*.gltf", options={'HIDDEN'})

    def execute(self, context):
        scene = context.scene
        base_names = (
            BLUEPRINT_OBJECT_NAME, ROUND_FLOOR_OBJECT_NAME, WALLS_OBJECT_NAME, WALLS_ROUND_OBJECT_NAME,
            STAIRS_OBJECT_NAME, DOORS_OBJECT_NAME, DOORS_ROUND_OBJECT_NAME, PROPS_TORCH_OBJECT_NAME,
            PROPS_DECORATION_OBJECT_NAME, TOWER_OBJECT_NAME, CASTLE_OBJECT_NAME, INTERIOR_PROPS_OBJECT_NAME,
            HALL_PROPS_OBJECT_NAME,
        )
        targets = _gltf_export_targets(base_names, scene.wfc_export_include_lights)

        if not targets:
            self.report(
                {'ERROR'},
                "Nothing to export -- no Blueprint/Walls/Stairs/Doors/Props objects found under "
                "their normal names. Generate a level first (Step 1)."
            )
            return {'CANCELLED'}

        if not hasattr(bpy.ops.export_scene, "gltf"):
            self.report(
                {'ERROR'},
                "glTF exporter isn't available -- enable Import-Export: glTF 2.0 in "
                "Preferences > Add-ons."
            )
            return {'CANCELLED'}

        filepath = _run_gltf_export(context, self.filepath, targets, scene.wfc_export_include_lights)

        light_count = len(_objects_matching_prefix(PROPS_LIGHT_NAME_PREFIX)) if scene.wfc_export_include_lights else 0
        self.report(
            {'INFO'},
            f"Exported {len(targets)} object(s) ({light_count} light(s)) to '{filepath}'."
        )
        return {'FINISHED'}


class OBJECT_OT_ExportLevelCollisionGLTF(bpy.types.Operator, ExportHelper):
    """Exports a filtered subset of the SAME already-built, already-
    verified objects OBJECT_OT_ExportLevelGLTF exports -- just Blueprint
    (floor) + Walls + Stairs, deliberately excluding Doors, Torches,
    Decoration, and Lights, so the result is suitable to assign as a
    level's collision geometry in an engine: Doors are a walk-through
    frame overlaid on an already-open gap (see _build_wall_mesh's
    is_exposed, which never places a wall box between two walkable
    cells), so leaving them out doesn't reopen anything -- it just avoids
    the door posts themselves becoming a minor physical snag at every
    doorway, matching the doorway's own "walk-through by design" intent.
    Torches/Decoration are cosmetic and shouldn't block movement; Lights
    obviously don't belong in a collision mesh.

    Deliberately NOT a freshly-built simplified/merged mesh -- there's no
    existing floor-region box-merging code in this file (a materially
    harder 2D problem than _build_wall_mesh's own 1D per-line wall run-
    merge), and re-exporting the already-verified visual meshes carries
    zero new geometry-correctness risk for what is, for static level
    architecture, already completely standard engine practice (Unity
    MeshCollider / Godot ConcavePolygonShape3D / Unreal per-poly static
    collision all commonly use the real level mesh directly)."""
    bl_idname = "object.export_level_collision_gltf"
    bl_label = "Export Collision Mesh (glTF/GLB)"
    bl_description = (
        "Export Floor + Walls + Stairs only (no Doors/Torches/Decoration/Lights) -- suitable to "
        "assign as a level's collision geometry in a game engine"
    )
    bl_options = {'REGISTER'}

    filename_ext = ".glb"
    filter_glob: StringProperty(default="*.glb;*.gltf", options={'HIDDEN'})

    def invoke(self, context, event):
        # Suggest a distinct default filename from the main Export Level
        # button -- without this, both buttons would default to
        # suggesting the exact same name (ExportHelper's own default is
        # just the current .blend's name + filename_ext), a real
        # accidental-overwrite footgun since a user is likely to click
        # both in the same session.
        if not self.filepath:
            blend_filepath = context.blend_data.filepath
            stem = os.path.splitext(blend_filepath)[0] if blend_filepath else "untitled"
            self.filepath = stem + "_collision" + self.filename_ext
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        base_names = (
            BLUEPRINT_OBJECT_NAME, WALLS_OBJECT_NAME, WALLS_ROUND_OBJECT_NAME, STAIRS_OBJECT_NAME,
        )
        targets = _gltf_export_targets(base_names, include_lights=False)

        if not targets:
            self.report(
                {'ERROR'},
                "Nothing to export -- no Blueprint/Walls/Stairs objects found under their normal "
                "names. Generate a level first (Step 1)."
            )
            return {'CANCELLED'}

        if not hasattr(bpy.ops.export_scene, "gltf"):
            self.report(
                {'ERROR'},
                "glTF exporter isn't available -- enable Import-Export: glTF 2.0 in "
                "Preferences > Add-ons."
            )
            return {'CANCELLED'}

        filepath = _run_gltf_export(context, self.filepath, targets, include_lights=False)

        self.report(
            {'INFO'},
            f"Exported {len(targets)} collision object(s) (Floor + Walls + Stairs only) to "
            f"'{filepath}'."
        )
        return {'FINISHED'}
