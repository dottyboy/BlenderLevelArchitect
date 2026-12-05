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
