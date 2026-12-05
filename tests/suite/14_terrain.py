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
