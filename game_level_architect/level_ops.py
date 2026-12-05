"""Walls, stairs, doors and props operators."""

import json
import math
import random

import bpy

from .common import (
    BLUEPRINT_OBJECT_NAME, DOORS_OBJECT_NAME, DOORS_ROUND_OBJECT_NAME, DOOR_PANELS_COLLECTION_NAME,
    HORIZONTAL_NEIGHBORS, PROPS_COLLECTION_NAME, PROPS_DECORATION_COLLECTION_NAME,
    PROPS_DECORATION_OBJECT_NAME, PROPS_LIGHT_COLLECTION_NAME, PROPS_LIGHT_NAME_PREFIX,
    PROPS_TORCH_COLLECTION_NAME, PROPS_TORCH_OBJECT_NAME, STAIRS_OBJECT_NAME, TILE_ENTRANCE,
    TILE_EXIT, TILE_STAIR, TOWER_TILE_W, WALLS_OBJECT_NAME, WALLS_ROUND_OBJECT_NAME,
    WINDOWS_OBJECT_NAME, _direction_for_rotation, _fine_level_height,
)
from .materials import (
    get_or_create_door_material, get_or_create_entrance_material, get_or_create_exit_material,
    get_or_create_prop_material, get_or_create_simple_stair_material,
    get_or_create_simple_wall_material, get_or_create_style_material,
    get_or_create_torch_flame_material, get_or_create_torch_material,
)
from .styles import get_or_create_tower_stone_material, masonry_material_list, room_tint_map
from .scene import (
    PROP_THEMES, _build_decoration_mesh, _build_torch_mesh, _get_or_create_collection, _prop_fits,
    _prop_local_bounds, _read_blueprint_points, _remove_objects_by_prefix,
)
from .meshes import (
    _add_corner_rounding_modifier, _add_viewport_color_attribute, _build_door_mesh,
    _build_door_panels, _build_masonry_wall_mesh, _build_ramp_mesh, _build_round_room_doors_mesh,
    _build_round_room_masonry_mesh, _build_round_room_walls_mesh, _build_stair_mesh,
    _build_wall_mesh, _build_window_mesh, _find_ordinary_doorways, _pick_window_edges,
    _prop_inside_ring, _read_stair_runs, _ring_torch_mount, _round_ring_inner_ellipse,
    _round_room_opening_ranges, _try_setup_hinge_physics, _update_debug_snapshot,
    get_or_create_window_frame_material, get_or_create_window_glass_material,
)


class OBJECT_OT_GenerateLevelWalls(bpy.types.Operator):
    """Builds the wall silhouette object(s) from the already-generated
    blueprint's tile_id data -- run "Generate Game Blueprint" first.
    Single Object (default) or one object per logical floor, per the Wall
    Grouping setting -- lets you isolate/hide/select a whole floor's walls
    directly instead of relying on Select Linked, which can't tell a
    floor's split-level room from an unrelated island once Sub-Levels per
    Floor > 1 breaks vertex adjacency between a floor's own sub-heights."""
    bl_idname = "object.generate_level_walls"
    bl_label = "Generate Level Walls"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene

        blueprint_obj = bpy.data.objects.get(BLUEPRINT_OBJECT_NAME)
        if blueprint_obj is None or blueprint_obj.type != 'MESH':
            self.report({'ERROR'}, "Generate a Game Blueprint first.")
            return {'CANCELLED'}

        if blueprint_obj.data.attributes.get("tile_id") is None:
            self.report({'ERROR'}, "Blueprint has no tile_id data -- regenerate it.")
            return {'CANCELLED'}

        tile_size = scene.wfc_tile_size
        level_height = _fine_level_height(scene)

        walkable_cells, extra = _read_blueprint_points(
            blueprint_obj, tile_size, level_height, ("z_offset", "tile_id", "tile_rotation", "room_id")
        )
        z_offsets = extra["z_offset"]
        room_id_grid = extra["room_id"]

        if not walkable_cells:
            self.report({'WARNING'}, "No walkable tiles found in the blueprint.")
            return {'CANCELLED'}

        # Round rooms get a real perimeter ring (see
        # _build_round_room_walls_mesh) instead of the blocky per-cell
        # wall _build_wall_mesh would otherwise still build for them --
        # room shape/bounding-box metadata was baked onto the Blueprint at
        # Step 1 time (see OBJECT_OT_GenerateGameBlueprint), since this
        # step deliberately never re-runs the solver.
        room_meta = json.loads(blueprint_obj.get("gla_room_meta", "[]"))
        round_room_ids = {i for i, r in enumerate(room_meta) if r['shape'] == 'ROUND'}
        skip_cells = {cell for cell, rid in room_id_grid.items() if rid in round_room_ids}

        # Corridor Stairs (see WFC_Level_Solver._corridor_stair_fits) has no
        # side walkway by design -- a walkable neighbor directly beside a
        # tread/landing is only ever checked for at THAT stairwell's own
        # placement time, so a corridor pathfound afterward can still end
        # up running alongside one (residual ~7-10% of stair cells, known
        # issue). Fixed here, at wall-generation time, rather than by
        # further tightening solver placement: every TILE_STAIR cell's two
        # PERPENDICULAR sides (derived from its baked travel rotation) are
        # forced to wall regardless of neighbor walkability. Room-based
        # stairs are untouched -- that same neighbor cell there is the
        # room's own intended walkway, not a placement gap, so this only
        # ever runs when Corridor Stairs is on.
        forced_wall_edges = None
        if scene.wfc_corridor_stairs:
            tile_ids = extra["tile_id"]
            tile_rotations = extra["tile_rotation"]
            forced_wall_edges = set()
            for cell in walkable_cells:
                if tile_ids.get(cell) == TILE_STAIR:
                    dx, dy = _direction_for_rotation(tile_rotations.get(cell, 0.0))
                    forced_wall_edges.add((cell, (-dy, dx)))
                    forced_wall_edges.add((cell, (dy, -dx)))

        ported = {i: r for i, r in enumerate(room_meta) if r.get('ports')}
        if ported:
            forced_wall_edges = set(forced_wall_edges or ())
            for cell in walkable_cells:
                if room_id_grid.get(cell) in ported:
                    continue
                for dx, dy in HORIZONTAL_NEIGHBORS:
                    nb = (cell[0] + dx, cell[1] + dy, cell[2])
                    r = ported.get(room_id_grid.get(nb)) if nb in walkable_cells else None
                    if r and not ((dy == 0 and nb[1] == r['y'] + r['l'] // 2) or (dx == 0 and nb[0] == r['x'] + r['w'] // 2)):
                        forced_wall_edges.add((cell, (dx, dy)))

        _remove_objects_by_prefix(WALLS_OBJECT_NAME)
        _remove_objects_by_prefix(WALLS_ROUND_OBJECT_NAME)
        _remove_objects_by_prefix(WINDOWS_OBJECT_NAME)

        window_edges = _pick_window_edges(
            walkable_cells, room_id_grid, tile_size, scene.wfc_wall_height, scene.wfc_window_sill,
            scene.wfc_window_height, scene.wfc_window_chance, scene.wfc_seed,
            skip_cells=skip_cells, forced_wall_edges=forced_wall_edges,
        )
        window_kwargs = dict(
            window_edges=window_edges, window_width=scene.wfc_window_width,
            window_sill=scene.wfc_window_sill, window_height=scene.wfc_window_height,
        )
        masonry_walls = scene.wfc_wall_style == 'MASONRY'
        tint_map = room_tint_map(room_id_grid)   # neighbouring rooms get different brick tints
        accepted_windows = set()

        def _walls_mesh(cells, mesh_name, organic):
            if masonry_walls:
                mesh, ok = _build_masonry_wall_mesh(
                    cells, tile_size, level_height, scene.wfc_wall_height, scene.wfc_wall_thickness,
                    z_offsets=z_offsets, forced_wall_edges=forced_wall_edges, skip_cells=skip_cells,
                    ruin=scene.wfc_wall_ruin, seed=scene.wfc_seed, name=mesh_name,
                    room_ids=room_id_grid, room_colors=scene.wfc_masonry_room_colors, tint_map=tint_map, **window_kwargs,
                )
                accepted_windows.update(ok)
                return mesh
            return _build_wall_mesh(
                cells, tile_size, level_height, scene.wfc_wall_height, scene.wfc_wall_thickness,
                scene.wfc_wall_cap_top, mesh_name, organic_amount=organic, z_offsets=z_offsets,
                forced_wall_edges=forced_wall_edges, uv_tile_size=scene.wfc_uv_tile_size,
                skip_cells=skip_cells, **window_kwargs,
            )

        def _wall_materials(mesh_data):
            if masonry_walls:
                for mat_ in masonry_material_list(scene.wfc_masonry_room_colors):
                    mesh_data.materials.append(mat_)
            else:
                mesh_data.materials.append(wall_material)

        if scene.wfc_simple_materials:
            wall_material = get_or_create_simple_wall_material()
        else:
            wall_material = get_or_create_style_material(scene.wfc_style)

        # Organic Irregularity jitter is randomized, so seed it the same
        # way blueprint generation does -- reusing the level's own seed is
        # fine (it's just a different consumer of the same reproducible
        # value), and means re-running this step with the same seed always
        # gives the same jitter pattern.
        random.seed(scene.wfc_seed)
        organic_amount = scene.wfc_organic_amount

        # A wall's exposed-edge check only ever looks at same-Z neighbors
        # (see _build_wall_mesh), so splitting walkable_cells by floor
        # before building produces byte-identical geometry to one combined
        # call -- just as separate objects instead of separate faces.
        sub_levels = max(1, scene.wfc_sub_levels_per_floor)
        per_floor = scene.wfc_wall_grouping == 'PER_FLOOR'

        masonry_rings = scene.wfc_round_wall_style == 'MASONRY'

        def _add_round_ring(name, meta_for_floor):
            if masonry_rings:
                ring_mesh_data = _build_round_room_masonry_mesh(
                    meta_for_floor, room_id_grid, walkable_cells, tile_size, level_height,
                    scene.wfc_wall_height, scene.wfc_wall_thickness, z_offsets,
                    scene.wfc_door_style, scene.wfc_door_height, scene.wfc_wall_cap_top,
                    scene.wfc_seed, name, ruin=scene.wfc_round_wall_ruin, room_colors=scene.wfc_masonry_room_colors,
                    tint_map=tint_map,
                )
            else:
                ring_mesh_data = _build_round_room_walls_mesh(
                    meta_for_floor, room_id_grid, walkable_cells, tile_size, level_height,
                    scene.wfc_wall_height, scene.wfc_wall_thickness, scene.wfc_room_shape_sides,
                    z_offsets, name,
                )
            if not ring_mesh_data.vertices:
                bpy.data.meshes.remove(ring_mesh_data)
                return None
            ring_obj = bpy.data.objects.new(name, ring_mesh_data)
            context.collection.objects.link(ring_obj)
            if masonry_rings:
                for mat_ in masonry_material_list(scene.wfc_masonry_room_colors):
                    ring_mesh_data.materials.append(mat_)
                ring_obj["gla_masonry_ring"] = True
            else:
                ring_mesh_data.materials.append(wall_material)
            _add_viewport_color_attribute(ring_mesh_data)
            return ring_obj

        created = []
        if per_floor:
            cells_by_floor = {}
            for cell in walkable_cells:
                cells_by_floor.setdefault(cell[2] // sub_levels, set()).add(cell)
            for floor_idx in sorted(cells_by_floor):
                name = f"{WALLS_OBJECT_NAME}_Floor{floor_idx}"
                wall_mesh_data = _walls_mesh(cells_by_floor[floor_idx], name, organic_amount)
                if not wall_mesh_data.vertices:
                    bpy.data.meshes.remove(wall_mesh_data)
                else:
                    obj = bpy.data.objects.new(name, wall_mesh_data)
                    context.collection.objects.link(obj)
                    _wall_materials(wall_mesh_data)
                    _add_viewport_color_attribute(wall_mesh_data)
                    if masonry_walls:
                        obj["gla_masonry_ring"] = True
                    created.append(obj)

                meta_for_floor = [r for r in room_meta if r['z'] // sub_levels == floor_idx]
                ring_obj = _add_round_ring(f"{WALLS_ROUND_OBJECT_NAME}_Floor{floor_idx}", meta_for_floor)
                if ring_obj is not None:
                    created.append(ring_obj)
        else:
            wall_mesh_data = _walls_mesh(walkable_cells, WALLS_OBJECT_NAME, organic_amount)
            obj = bpy.data.objects.new(WALLS_OBJECT_NAME, wall_mesh_data)
            context.collection.objects.link(obj)
            _wall_materials(wall_mesh_data)
            _add_viewport_color_attribute(wall_mesh_data)
            if masonry_walls:
                obj["gla_masonry_ring"] = True
            created.append(obj)

            ring_obj = _add_round_ring(WALLS_ROUND_OBJECT_NAME, room_meta)
            if ring_obj is not None:
                created.append(ring_obj)

        if scene.wfc_wall_corner_rounding:
            for obj in created:
                if obj.get("gla_masonry_ring"):
                    continue  # smooth textured ring: a Bevel would only soften its stone details
                _add_corner_rounding_modifier(obj, scene.wfc_wall_corner_radius)

        # Rounding is applied before the window object is added on purpose:
        # frames/glass are separate geometry and must stay crisp.
        if masonry_walls:
            window_edges = accepted_windows  # only the openings the masonry builder could actually cut
        if window_edges:
            win_mesh = _build_window_mesh(
                window_edges, tile_size, level_height, scene.wfc_wall_thickness,
                scene.wfc_window_width, scene.wfc_window_sill, scene.wfc_window_height,
                scene.wfc_wall_height, z_offsets, WINDOWS_OBJECT_NAME,
                uv_tile_size=scene.wfc_uv_tile_size,
            )
            win_obj = bpy.data.objects.new(WINDOWS_OBJECT_NAME, win_mesh)
            context.collection.objects.link(win_obj)
            win_mesh.materials.append(get_or_create_window_frame_material())
            win_mesh.materials.append(get_or_create_window_glass_material())
            _add_viewport_color_attribute(win_mesh)
            created.append(win_obj)

        for obj in created:
            obj.select_set(True)
        if created:
            context.view_layer.objects.active = created[-1]

        self.report(
            {'INFO'},
            f"Walls generated from {len(walkable_cells)} exposed edges, in {len(created)} object(s)"
            f"{f', {len(window_edges)} windows' if window_edges else ''}."
        )
        _update_debug_snapshot(context, "Step 2: Generate Walls")
        return {'FINISHED'}


class OBJECT_OT_GenerateLevelStairs(bpy.types.Operator):
    """Builds stair object(s) from the already-generated blueprint's
    tile_id/tile_rotation data -- run "Generate Game Blueprint" first.
    Grouped into one object per floor or one object per individual
    stairwell, per the Grouping setting, rather than a single object
    combining every stair on the map -- easier to isolate, hide, or
    regenerate a specific floor or stair without touching the rest."""
    bl_idname = "object.generate_level_stairs"
    bl_label = "Generate Level Stairs"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene

        blueprint_obj = bpy.data.objects.get(BLUEPRINT_OBJECT_NAME)
        if blueprint_obj is None or blueprint_obj.type != 'MESH':
            self.report({'ERROR'}, "Generate a Game Blueprint first.")
            return {'CANCELLED'}

        tile_size = scene.wfc_tile_size
        level_height = _fine_level_height(scene)

        stair_runs = _read_stair_runs(blueprint_obj, tile_size, level_height)
        if stair_runs is None:
            self.report({'ERROR'}, "Blueprint has no stair data -- regenerate it.")
            return {'CANCELLED'}
        if not stair_runs:
            self.report({'WARNING'}, "No stair tiles found in the blueprint.")
            return {'CANCELLED'}

        _remove_objects_by_prefix(STAIRS_OBJECT_NAME)

        if scene.wfc_simple_materials:
            stair_material = get_or_create_simple_stair_material()
        else:
            stair_material = get_or_create_style_material(scene.wfc_style)

        # Same reasoning as the walls operator: reuse the level's seed so
        # Organic Irregularity jitter is reproducible across re-runs.
        random.seed(scene.wfc_seed)
        organic_amount = scene.wfc_organic_amount

        # Group by LOGICAL floor (run[2] // sub_levels), not the raw fine
        # Z-slice -- with Sub-Levels per Floor > 1, a floor's split-level
        # room and its base-height rooms sit at different fine slices but
        # are still meant to read as one floor. Grouping by fine Z instead
        # would produce more stair objects than the map actually has
        # floors, and "Per Floor" wouldn't select a whole floor's worth of
        # stairs at once.
        sub_levels = max(1, scene.wfc_sub_levels_per_floor)
        runs_by_floor = {}
        for run in stair_runs:
            runs_by_floor.setdefault(run['z'] // sub_levels, []).append(run)

        per_stair = scene.wfc_stair_grouping == 'PER_STAIR'
        created = []
        for floor_idx in sorted(runs_by_floor):
            runs_here = runs_by_floor[floor_idx]
            groups = [[run] for run in runs_here] if per_stair else [runs_here]
            for idx, group in enumerate(groups):
                name = (
                    f"{STAIRS_OBJECT_NAME}_Floor{floor_idx}_{idx + 1:02d}" if per_stair
                    else f"{STAIRS_OBJECT_NAME}_Floor{floor_idx}"
                )
                if scene.wfc_stair_mesh_style == 'RAMP':
                    mesh_data = _build_ramp_mesh(
                        group, tile_size, level_height, name,
                        organic_amount=organic_amount, uv_tile_size=scene.wfc_uv_tile_size,
                    )
                else:
                    mesh_data = _build_stair_mesh(
                        group, tile_size, level_height, scene.wfc_stair_steps, name,
                        organic_amount=organic_amount, uv_tile_size=scene.wfc_uv_tile_size,
                    )
                obj = bpy.data.objects.new(name, mesh_data)
                context.collection.objects.link(obj)
                mesh_data.materials.append(stair_material)
                _add_viewport_color_attribute(mesh_data)
                created.append(obj)

        for obj in created:
            obj.select_set(True)
        if created:
            context.view_layer.objects.active = created[-1]

        total_tiles = sum(seg[3] for run in stair_runs for seg in run['segments'])
        self.report(
            {'INFO'},
            f"Stairs generated: {len(stair_runs)} runs across {total_tiles} tiles, in {len(created)} object(s)."
        )
        _update_debug_snapshot(context, "Step 3: Generate Stairs")
        return {'FINISHED'}


class OBJECT_OT_GenerateLevelDoors(bpy.types.Operator):
    """Builds walk-through door frame object(s) from the already-generated
    blueprint's tile_id/room_id data -- run "Generate Game Blueprint"
    first. A frame (two posts + a top) is placed at every point a corridor
    enters a room or two rooms directly meet -- exactly wherever the wall
    silhouette already leaves a gap, so this never conflicts with or
    duplicates wall geometry. Door Style (Flat/Round/Pointed) controls
    every ordinary doorway's top; Entrance and Exit always get their own
    fixed, larger, always-arched "Gate" instead, so the two are visually
    distinct from ordinary doors regardless of Door Style -- see
    _build_door_mesh's own docstring for why that's a separate pass rather
    than an extension of the ordinary-doorway logic.

    Generate Door Panels (on by default) additionally builds one real,
    separate swinging panel Object per ordinary doorway (never for
    Entrance/Exit gates, which stay open set pieces) -- see
    _build_door_panels. On UPBGE, each panel also gets a best-effort HINGE
    rigid body constraint (see _try_setup_hinge_physics); on stock
    Blender, that step is a silent no-op and only the panel geometry
    appears."""
    bl_idname = "object.generate_level_doors"
    bl_label = "Generate Level Doors"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene

        blueprint_obj = bpy.data.objects.get(BLUEPRINT_OBJECT_NAME)
        if blueprint_obj is None or blueprint_obj.type != 'MESH':
            self.report({'ERROR'}, "Generate a Game Blueprint first.")
            return {'CANCELLED'}

        if blueprint_obj.data.attributes.get("tile_id") is None or blueprint_obj.data.attributes.get("room_id") is None:
            self.report({'ERROR'}, "Blueprint has no tile_id/room_id data -- regenerate it.")
            return {'CANCELLED'}

        tile_size = scene.wfc_tile_size
        level_height = _fine_level_height(scene)

        walkable_cells, extra = _read_blueprint_points(
            blueprint_obj, tile_size, level_height, ("room_id", "z_offset", "tile_id")
        )
        room_ids = extra["room_id"]
        z_offsets = extra["z_offset"]
        stair_cells = {cell for cell, tid in extra["tile_id"].items() if tid == TILE_STAIR}
        entrance_cells = {cell for cell, tid in extra["tile_id"].items() if tid == TILE_ENTRANCE}
        exit_cells = {cell for cell, tid in extra["tile_id"].items() if tid == TILE_EXIT}

        if not walkable_cells:
            self.report({'WARNING'}, "No walkable tiles found in the blueprint.")
            return {'CANCELLED'}

        # Round rooms get a real angled frame (see
        # _build_round_room_doors_mesh) instead of the straight-axis frame
        # _build_door_mesh would otherwise still build for them -- room
        # shape/bounding-box metadata was baked onto the Blueprint at
        # Step 1 time (see OBJECT_OT_GenerateGameBlueprint), since this
        # step deliberately never re-runs the solver.
        room_meta = json.loads(blueprint_obj.get("gla_room_meta", "[]"))
        round_room_ids = {i for i, r in enumerate(room_meta) if r['shape'] == 'ROUND'}

        _remove_objects_by_prefix(DOORS_OBJECT_NAME)
        _remove_objects_by_prefix(DOORS_ROUND_OBJECT_NAME)

        # Order matters -- _build_door_mesh bakes material_index 0/1/2 for
        # ordinary/Entrance/Exit respectively, matching this exact order.
        # With Masonry walls the door FRAMES are dressed stone (the swinging panels stay wood); the frame UVs
        # use the masonry tile size so the stone blocks come out at the same scale as the walls'.
        masonry_frames = scene.wfc_wall_style == 'MASONRY'
        panel_material = get_or_create_door_material()
        door_materials = [get_or_create_tower_stone_material() if masonry_frames else panel_material,
                          get_or_create_entrance_material(), get_or_create_exit_material()]
        door_uv = TOWER_TILE_W if masonry_frames else scene.wfc_uv_tile_size

        panel_warnings = []

        def _add_door_panels_for(cells_for_panels, room_ids_for_panels, name_prefix):
            # Reuses the exact doorway set _build_door_mesh itself just
            # found for these same cells (see _find_ordinary_doorways),
            # so panels can never drift out of sync with frames.
            if not scene.wfc_generate_door_panels:
                return []
            doorway_records = _find_ordinary_doorways(
                cells_for_panels, room_ids_for_panels, tile_size, level_height,
                merge_distance=scene.wfc_door_merge_distance, z_offsets=z_offsets,
                stair_cells=stair_cells, skip_room_ids=round_room_ids,
            )
            panels = _build_door_panels(
                doorway_records, scene.wfc_door_height, scene.wfc_door_frame_thickness,
                panel_material, name_prefix, uv_tile_size=scene.wfc_uv_tile_size,
            )
            if panels:
                panels_collection = _get_or_create_collection(DOOR_PANELS_COLLECTION_NAME, context.collection)
                for panel_obj in panels:
                    panels_collection.objects.link(panel_obj)
                    if scene.wfc_upbge_hinge_physics:
                        warning = _try_setup_hinge_physics(context, panel_obj)
                        if warning:
                            panel_warnings.append(warning)
            return panels

        def _add_round_doors(name, meta_for_floor):
            if scene.wfc_round_wall_style == 'MASONRY':
                return None  # the masonry ring carries its own arched/flat stone frames
            round_mesh_data = _build_round_room_doors_mesh(
                meta_for_floor, room_ids, walkable_cells, tile_size, level_height,
                scene.wfc_door_height, scene.wfc_door_frame_thickness, scene.wfc_room_shape_sides,
                z_offsets, scene.wfc_door_style, scene.wfc_door_arch_height, name,
                uv_tile_size=door_uv,
            )
            if not round_mesh_data.vertices:
                bpy.data.meshes.remove(round_mesh_data)
                return None
            round_obj = bpy.data.objects.new(name, round_mesh_data)
            context.collection.objects.link(round_obj)
            round_mesh_data.materials.append(door_materials[0])
            _add_viewport_color_attribute(round_mesh_data)
            return round_obj

        sub_levels = max(1, scene.wfc_sub_levels_per_floor)
        per_floor = scene.wfc_door_grouping == 'PER_FLOOR'

        created = []
        if per_floor:
            cells_by_floor = {}
            for cell in walkable_cells:
                cells_by_floor.setdefault(cell[2] // sub_levels, set()).add(cell)
            for floor_idx in sorted(cells_by_floor):
                name = f"{DOORS_OBJECT_NAME}_Floor{floor_idx}"
                floor_cells = cells_by_floor[floor_idx]
                floor_room_ids = {c: room_ids[c] for c in floor_cells}
                door_mesh_data = _build_door_mesh(
                    floor_cells, floor_room_ids, tile_size, level_height,
                    scene.wfc_door_height, scene.wfc_door_frame_thickness, name,
                    merge_distance=scene.wfc_door_merge_distance, z_offsets=z_offsets,
                    stair_cells=stair_cells, uv_tile_size=door_uv,
                    door_style=scene.wfc_door_style, arch_height=scene.wfc_door_arch_height,
                    entrance_cells=entrance_cells, exit_cells=exit_cells, skip_room_ids=round_room_ids,
                )
                if not door_mesh_data.vertices:
                    bpy.data.meshes.remove(door_mesh_data)
                else:
                    obj = bpy.data.objects.new(name, door_mesh_data)
                    context.collection.objects.link(obj)
                    for mat in door_materials:
                        door_mesh_data.materials.append(mat)
                    _add_viewport_color_attribute(door_mesh_data)
                    created.append(obj)

                created.extend(_add_door_panels_for(floor_cells, floor_room_ids, f"{DOORS_OBJECT_NAME}_Floor{floor_idx}_Panel"))

                meta_for_floor = [r for r in room_meta if r['z'] // sub_levels == floor_idx]
                round_obj = _add_round_doors(f"{DOORS_ROUND_OBJECT_NAME}_Floor{floor_idx}", meta_for_floor)
                if round_obj is not None:
                    created.append(round_obj)
        else:
            door_mesh_data = _build_door_mesh(
                walkable_cells, room_ids, tile_size, level_height,
                scene.wfc_door_height, scene.wfc_door_frame_thickness, DOORS_OBJECT_NAME,
                merge_distance=scene.wfc_door_merge_distance, z_offsets=z_offsets,
                stair_cells=stair_cells, uv_tile_size=door_uv,
                door_style=scene.wfc_door_style, arch_height=scene.wfc_door_arch_height,
                entrance_cells=entrance_cells, exit_cells=exit_cells, skip_room_ids=round_room_ids,
            )
            if door_mesh_data.vertices:
                obj = bpy.data.objects.new(DOORS_OBJECT_NAME, door_mesh_data)
                context.collection.objects.link(obj)
                for mat in door_materials:
                    door_mesh_data.materials.append(mat)
                _add_viewport_color_attribute(door_mesh_data)
                created.append(obj)
            else:
                bpy.data.meshes.remove(door_mesh_data)

            created.extend(_add_door_panels_for(walkable_cells, room_ids, f"{DOORS_OBJECT_NAME}_Panel"))

            round_obj = _add_round_doors(DOORS_ROUND_OBJECT_NAME, room_meta)
            if round_obj is not None:
                created.append(round_obj)

        if not created:
            self.report({'WARNING'}, "No doorways found -- every walkable boundary shares a room_id.")
            return {'CANCELLED'}

        for obj in created:
            obj.select_set(True)
        context.view_layer.objects.active = created[-1]

        if panel_warnings:
            print(f"Generate Level Doors: hinge physics setup failed for {len(panel_warnings)} panel(s):")
            for warning in panel_warnings:
                print(f"  - {warning}")
            self.report(
                {'WARNING'},
                f"Doors generated, in {len(created)} object(s). Panel geometry is fine, but hinge "
                f"physics setup failed for {len(panel_warnings)} panel(s) -- see the console for detail.",
            )
        else:
            self.report({'INFO'}, f"Doors generated, in {len(created)} object(s).")
        _update_debug_snapshot(context, "Step 4: Generate Doors")
        return {'FINISHED'}


class OBJECT_OT_GenerateLevelProps(bpy.types.Operator):
    """Scatters placeholder props from the already-generated blueprint's
    tile_id/room_id data -- run "Generate Game Blueprint" first. Two
    kinds: wall-mounted torches (a baked-mesh bracket + a real Point
    light, so they actually illuminate the level, not just look like
    they would) and floor decoration (crates/barrels/cone props,
    scattered per room). Everything lands in a
    "Procedural Level Props" collection tree (Torches / Lights /
    Decoration sub-collections) so it can be hidden, isolated, or bulk-
    deleted independently of the structural geometry."""
    bl_idname = "object.generate_level_props"
    bl_label = "Generate Level Props"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene

        blueprint_obj = bpy.data.objects.get(BLUEPRINT_OBJECT_NAME)
        if blueprint_obj is None or blueprint_obj.type != 'MESH':
            self.report({'ERROR'}, "Generate a Game Blueprint first.")
            return {'CANCELLED'}

        if blueprint_obj.data.attributes.get("tile_id") is None or blueprint_obj.data.attributes.get("room_id") is None:
            self.report({'ERROR'}, "Blueprint has no tile_id/room_id data -- regenerate it.")
            return {'CANCELLED'}

        tile_size = scene.wfc_tile_size
        level_height = _fine_level_height(scene)

        walkable_cells, extra = _read_blueprint_points(
            blueprint_obj, tile_size, level_height, ("room_id", "z_offset", "tile_id", "floor_opening")
        )
        room_ids = extra["room_id"]
        z_offsets = extra["z_offset"]
        # a stair cell and the hole above it have no floor for decoration to stand on
        stair_cells = {c for c, tile in extra.get("tile_id", {}).items() if tile == TILE_STAIR}
        no_decoration = stair_cells | {c for c, is_hole in extra.get("floor_opening", {}).items() if is_hole}

        if not walkable_cells:
            self.report({'WARNING'}, "No walkable tiles found in the blueprint.")
            return {'CANCELLED'}

        _remove_objects_by_prefix(PROPS_TORCH_OBJECT_NAME)
        _remove_objects_by_prefix(PROPS_DECORATION_OBJECT_NAME)
        _remove_objects_by_prefix(PROPS_LIGHT_NAME_PREFIX)

        # Reuses the level's own seed, same reasoning as every other
        # cosmetic-randomization consumer in this file (Organic
        # Irregularity, continuous elevation): re-running this step with
        # the same seed always scatters the same props in the same spots.
        random.seed(scene.wfc_seed)

        props_collection = _get_or_create_collection(PROPS_COLLECTION_NAME, context.collection)
        torch_collection = _get_or_create_collection(PROPS_TORCH_COLLECTION_NAME, props_collection)
        light_collection = _get_or_create_collection(PROPS_LIGHT_COLLECTION_NAME, props_collection)
        decoration_collection = _get_or_create_collection(PROPS_DECORATION_COLLECTION_NAME, props_collection)

        def cell_z0(cell):
            return cell[2] * level_height + z_offsets.get(cell, 0.0)

        # -- Torches: every wall-adjacent walkable cell is a candidate --
        wall_adjacent = {}  # cell -> [(dx, dy), ...] directions with a wall
        for cell in walkable_cells:
            x, y, z = cell
            options = [
                (dx, dy) for dx, dy in HORIZONTAL_NEIGHBORS
                if (x + dx, y + dy, z) not in walkable_cells
            ]
            if options:
                wall_adjacent[cell] = options

        # Torch mesh density and actual (real, runtime-costly) light count
        # are deliberately decoupled: `torches` controls how many torch
        # MESHES get placed (cheap, purely visual, driven by Torch
        # Chance), separately from which of them get a real Point light
        # (driven by Torch Light Chance, capped at Max Lights). "Rooms
        # need lights" is re-applied at the LIGHT stage below, not just
        # the mesh stage -- a room whose only torch loses its Torch Light
        # Chance roll would otherwise go dark despite having a torch mesh.
        torches = []  # (x, y, z0, dx, dy) or, mounted on a Round room's masonry ring, (x, y, z0, dx, dy, wall_x, wall_y)
        torch_room_id = []  # parallel: this torch's room_id, -1 for corridor
        rooms_with_mesh = set()

        # Round rooms with Masonry walls: the ring is a curve well inside/outside the cells' square
        # edges, so a torch hung on a cell edge would float in the room. Mount those on the ring.
        ring_geo = {}     # room_id -> inner ellipse (props keep inside it)
        ring_ranges = {}  # room_id -> doorway parameter ranges (torches keep out of them)
        if scene.wfc_round_wall_style == 'MASONRY':
            meta_for_ring = json.loads(blueprint_obj.get("gla_room_meta", "[]"))
            walk_for_ring = set(walkable_cells)
            for rid_r, room_r in enumerate(meta_for_ring):
                if room_r['shape'] == 'ROUND':
                    ring_geo[rid_r] = _round_ring_inner_ellipse(room_r, tile_size, scene.wfc_wall_thickness)
                    ring_ranges[rid_r] = _round_room_opening_ranges(room_r, rid_r, room_ids, walk_for_ring, tile_size)
        ring_torches_ok = scene.wfc_round_wall_ruin <= 0.0  # a broken wall has nowhere to hang a torch

        def make_torch(cell, options):
            x, y, z = cell
            rid = room_ids.get(cell, -1)
            if rid in ring_geo:
                if not ring_torches_ok:
                    return None
                mount = _ring_torch_mount(cell, ring_geo[rid], ring_ranges[rid], tile_size)
                if mount is None:
                    return None
                return (x, y, cell_z0(cell), mount[2], mount[3], mount[0], mount[1])
            dx, dy = random.choice(options)
            return (x, y, cell_z0(cell), dx, dy)

        for cell, options in wall_adjacent.items():
            if random.random() >= scene.wfc_torch_chance:
                continue
            rid = room_ids.get(cell, -1)
            torch = make_torch(cell, options)
            if torch is None:
                continue
            torches.append(torch)
            torch_room_id.append(rid)
            if rid >= 0:
                rooms_with_mesh.add(rid)

        # Guarantee every room that HAS a wall to mount one on gets at
        # least one torch MESH, regardless of how the random pass rolled.
        cells_by_room = {}
        for cell in wall_adjacent:
            rid = room_ids.get(cell, -1)
            if rid >= 0:
                cells_by_room.setdefault(rid, []).append(cell)
        for rid, cells in cells_by_room.items():
            if rid in rooms_with_mesh:
                continue
            candidates_t = list(cells)
            random.shuffle(candidates_t)
            for cell in candidates_t:
                torch = make_torch(cell, wall_adjacent[cell])
                if torch is not None:
                    torches.append(torch)
                    torch_room_id.append(rid)
                    rooms_with_mesh.add(rid)
                    break

        # Lights: one guaranteed-lit torch per room (any of that room's
        # torches -- the mesh guarantee above already ensures every room
        # has at least one to pick from), then Torch Light Chance decides
        # every other torch independently, then Max Lights trims the
        # optional ones if the total still runs too high (the one
        # guaranteed pick per room is never trimmed by the cap).
        torches_by_room = {}
        for i, rid in enumerate(torch_room_id):
            if rid >= 0:
                torches_by_room.setdefault(rid, []).append(i)

        must_light = {random.choice(indices) for indices in torches_by_room.values()}
        lit_indices = set(must_light)
        for i in range(len(torches)):
            if i in lit_indices:
                continue
            if random.random() < scene.wfc_torch_light_chance:
                lit_indices.add(i)

        if len(lit_indices) > scene.wfc_max_lights:
            optional = list(lit_indices - must_light)
            budget = max(0, scene.wfc_max_lights - len(must_light))
            lit_indices = must_light | set(random.sample(optional, min(budget, len(optional))))
        lit_indices = sorted(lit_indices)
        rooms_with_torch = {torch_room_id[i] for i in lit_indices if torch_room_id[i] >= 0}

        # -- Decoration: scatter crates/barrels/cones per room, away from
        # doorways so nothing blocks a passage --
        cells_by_room_all = {}
        for cell in walkable_cells:
            rid = room_ids.get(cell, -1)
            if rid >= 0:
                cells_by_room_all.setdefault(rid, []).append(cell)

        decorations = []  # (cx, cy, z0, kind, rot)
        prop_kinds = ('CRATE', 'BARREL', 'CONE')
        theme_setting = scene.wfc_prop_theme
        theme_rng = random.Random(scene.wfc_seed * 104729 + 17)
        theme_names = sorted(PROP_THEMES)
        for rid, cells in cells_by_room_all.items():
            thresholds = set()
            for xi, yi, zi in cells:
                for dx, dy in HORIZONTAL_NEIGHBORS:
                    nb = (xi + dx, yi + dy, zi)
                    if nb in walkable_cells and room_ids.get(nb, -1) != rid:
                        thresholds.add((xi, yi, zi))
                        break
            candidates = [c for c in cells if c not in thresholds and c not in no_decoration]
            if not candidates:
                continue
            prop_count = min(len(candidates), round(len(candidates) * scene.wfc_prop_chance))
            geo_here = ring_geo.get(rid)
            if theme_setting == 'GENERIC':
                for cell in random.sample(candidates, prop_count):
                    x, y, z = cell
                    kind = random.choice(prop_kinds)
                    rot = random.uniform(0.0, 2.0 * math.pi)
                    if geo_here is not None and not _prop_inside_ring(kind, rot, x * tile_size, y * tile_size, geo_here, tile_size):
                        continue
                    decorations.append((x * tile_size, y * tile_size, cell_z0(cell), kind, rot))
                continue

            theme = theme_rng.choice(theme_names) if theme_setting == 'MIXED' else theme_setting
            floor_kinds, wall_kinds = PROP_THEMES[theme]
            half_room = tile_size / 2.0 - scene.wfc_wall_thickness / 2.0 - 0.03  # cell centre -> wall's inner face
            # Wall-adjacent cells mostly take wall kinds pushed back against the wall;
            # every other placement is a quarter-turn that provably fits the cell's walls.
            for cell in theme_rng.sample(candidates, prop_count):
                x, y, z = cell
                wall_dirs = [
                    (dx, dy) for dx, dy in HORIZONTAL_NEIGHBORS if (x + dx, y + dy, z) not in walkable_cells
                ]
                if geo_here is not None:
                    wall_dirs = []  # the curved ring is the wall; square-cell wall props would float or clip
                if wall_dirs and theme_rng.random() < 0.7:
                    dx, dy = theme_rng.choice(wall_dirs)
                    kind = theme_rng.choice(wall_kinds)
                    xmin, xmax, ymin, ymax = _prop_local_bounds(kind, tile_size)
                    rot = math.atan2(-dy, -dx)  # local +X (front) faces into the room
                    off = half_room - (-xmin)  # back (-X side) touches the wall's inner face
                    cx, cy = x * tile_size + dx * off, y * tile_size + dy * off
                    # lateral fit along the wall: a prop wider than the tile just doesn't go here
                    if max(-ymin, ymax) > tile_size / 2.0:
                        continue
                    # if another wall is also close (a corner), make sure it still fits
                    if not _prop_fits(kind, rot, cx - x * tile_size, cy - y * tile_size, wall_dirs, half_room, tile_size):
                        continue
                else:
                    kind = theme_rng.choice(floor_kinds)
                    turns = [0, 1, 2, 3]
                    theme_rng.shuffle(turns)
                    rot = None
                    for t in turns:
                        if _prop_fits(kind, t * math.pi / 2.0, 0.0, 0.0, wall_dirs, half_room, tile_size):
                            rot = t * math.pi / 2.0
                            break
                    if rot is None:
                        continue
                    cx, cy = x * tile_size, y * tile_size
                if geo_here is not None and not _prop_inside_ring(kind, rot, cx, cy, geo_here, tile_size):
                    continue
                decorations.append((cx, cy, cell_z0(cell), kind, rot))

        created = []

        if torches:
            torch_mesh = _build_torch_mesh(
                torches, tile_size, scene.wfc_torch_height, PROPS_TORCH_OBJECT_NAME,
                uv_tile_size=scene.wfc_uv_tile_size,
            )
            torch_obj = bpy.data.objects.new(PROPS_TORCH_OBJECT_NAME, torch_mesh)
            torch_collection.objects.link(torch_obj)
            torch_mesh.materials.append(get_or_create_torch_material())
            torch_mesh.materials.append(get_or_create_torch_flame_material())
            _add_viewport_color_attribute(torch_mesh)
            created.append(torch_obj)

            flame_color = tuple(scene.wfc_torch_light_color)
            for idx in lit_indices:
                x, y, z0, dx, dy = torches[idx][:5]
                top_z = z0 + scene.wfc_torch_height
                if len(torches[idx]) == 7:
                    flame_x = torches[idx][5] - dx * 0.3
                    flame_y = torches[idx][6] - dy * 0.3
                elif dx != 0:
                    wall_x = (x + 0.5 * dx) * tile_size
                    flame_x = wall_x - dx * 0.3
                    flame_y = y * tile_size
                else:
                    wall_y = (y + 0.5 * dy) * tile_size
                    flame_x = x * tile_size
                    flame_y = wall_y - dy * 0.3
                light_data = bpy.data.lights.new(name=f"{PROPS_LIGHT_NAME_PREFIX}_Data", type='POINT')
                light_data.energy = scene.wfc_torch_light_energy
                light_data.color = flame_color
                light_data.shadow_soft_size = scene.wfc_torch_light_radius
                light_obj = bpy.data.objects.new(f"{PROPS_LIGHT_NAME_PREFIX}_{idx:04d}", light_data)
                light_obj.location = (flame_x, flame_y, top_z)
                light_collection.objects.link(light_obj)
                created.append(light_obj)

        if decorations:
            decoration_mesh = _build_decoration_mesh(
                decorations, tile_size, PROPS_DECORATION_OBJECT_NAME, uv_tile_size=scene.wfc_uv_tile_size,
            )
            decoration_obj = bpy.data.objects.new(PROPS_DECORATION_OBJECT_NAME, decoration_mesh)
            # the placement list itself, so an engine can swap in its own models (see _build_game_package)
            decoration_obj["gla_props"] = json.dumps([[round(c, 4) for c in d[:3]] + [d[3], round(d[4], 4)] for d in decorations])
            decoration_collection.objects.link(decoration_obj)
            decoration_mesh.materials.append(get_or_create_prop_material())
            _add_viewport_color_attribute(decoration_mesh)
            created.append(decoration_obj)

        if not created:
            self.report({'WARNING'}, "No props placed -- check Torch/Prop Chance settings.")
            return {'CANCELLED'}

        for obj in created:
            obj.select_set(True)
        context.view_layer.objects.active = created[-1]

        self.report(
            {'INFO'},
            f"Props generated: {len(torches)} torch meshes, {len(lit_indices)} real lights "
            f"({len(rooms_with_torch)} rooms lit), {len(decorations)} decoration pieces."
        )
        _update_debug_snapshot(context, "Step 5: Generate Props")
        return {'FINISHED'}
