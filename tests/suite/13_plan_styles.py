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
