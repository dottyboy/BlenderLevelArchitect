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
