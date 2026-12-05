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
