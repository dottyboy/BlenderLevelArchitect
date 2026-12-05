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
