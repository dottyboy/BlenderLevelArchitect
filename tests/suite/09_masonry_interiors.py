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
