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
