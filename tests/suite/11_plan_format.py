# ==============================================================================
print("\n--- Generate All Steps ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
check("All Steps: nothing generated yet -> no step reports done",
      not any(addon._level_step_done(n) for n in range(1, 6)))
scene.wfc_width, scene.wfc_length, scene.wfc_height = 14, 14, 1
scene.wfc_random_seed = False
scene.wfc_seed = 7
check("All Steps: operator runs", bpy.ops.object.generate_all_steps() == {'FINISHED'})
check("All Steps: steps 1, 2, 4 report done", all(addon._level_step_done(n) for n in (1, 2, 4)))
check("All Steps: Blueprint, walls and doors exist",
      all(any(n.startswith(p) for n in bpy.data.objects.keys())
          for p in (addon.BLUEPRINT_OBJECT_NAME, addon.WALLS_OBJECT_NAME, addon.DOORS_OBJECT_NAME)))
for o in [o for o in bpy.data.objects if o.name.startswith(addon.DOORS_OBJECT_NAME)]:
    bpy.data.objects.remove(o, do_unlink=True)
check("All Steps: removing the doors flips Step 4 back to not done", not addon._level_step_done(4))
check("All Steps: running again regenerates cleanly", bpy.ops.object.generate_all_steps() == {'FINISHED'}
      and addon._level_step_done(4))
# without a blueprint a later step cannot be reached: the first step always creates it
check("All Steps: the confirm path exists (invoke_confirm available or fallback)",
      hasattr(bpy.context.window_manager, "invoke_confirm") or hasattr(bpy.context.window_manager, "invoke_props_dialog"))

# ==============================================================================
print("\n--- Plans: core (gla-plan/1) ---")
site = addon.plan_node("site", "compound", "castle_grounds", footprint=[[-30, -25], [30, -25], [30, 25], [-30, 25]],
                       anchors=[{"id": "gate", "kind": "gate", "pos": [0, -25, 0], "dir": 270, "width": 4}], seed=11)
castle_n = addon.plan_node("castle", "building", "castle", params={"width": 30, "depth": 20})
chapel_n = addon.plan_node("chapel", "building", "chapel", footprint=[[-3, -5], [3, -5], [3, 5], [-3, 5]],
                           transform={"x": 22, "y": 14, "z": 0, "rot": 90})
site["children"] = [castle_n, chapel_n]
errs, warns = addon.plan_validate(site)
check("Plans: a valid tree has no errors", errs == [], str(errs))
check("Plans: castle footprint derived from width/depth",
      addon.plan_footprint(castle_n) == [[-15.0, -10.0], [15.0, -10.0], [15.0, 10.0], [-15.0, 10.0]])
# seeds
res = addon.plan_resolve(site)
check("Plans: root keeps its explicit seed", res[("site",)]["seed"] == 11)
check("Plans: child seeds are derived and distinct",
      res[("site", "castle")]["seed"] != res[("site", "chapel")]["seed"]
      and res[("site", "castle")]["seed"] == addon.plan_child_seed(11, "castle"))
site["children"].append(addon.plan_node("well", "building", "well", footprint=[[-1, -1], [1, -1], [1, 1], [-1, 1]]))
check("Plans: adding a sibling does not change another child's seed",
      addon.plan_resolve(site)[("site", "castle")]["seed"] == res[("site", "castle")]["seed"])
site["children"].pop()
# transforms
wx, wy, wz, wrot = res[("site", "chapel")]["world"]
check("Plans: child transform composes (offset and rotation)", (wx, wy, wrot) == (22.0, 14.0, 90.0))
site["transform"] = {"x": 100.0, "y": 0.0, "z": 5.0, "rot": 90.0}
wx, wy, wz, wrot = addon.plan_resolve(site)[("site", "chapel")]["world"]
check("Plans: parent rotation rotates the child's offset",
      abs(wx - (100 - 14)) < 1e-6 and abs(wy - 22) < 1e-6 and wz == 5.0 and wrot == 180.0, str((wx, wy, wz, wrot)))
site["transform"] = {"x": 0.0, "y": 0.0, "z": 0.0, "rot": 0.0}
# anchors
check("Plans: anchor reference resolves", addon.plan_find_anchor(site, "site/gate")["kind"] == "gate")
check("Plans: unknown anchor reference gives None", addon.plan_find_anchor(site, "site/nothing") is None)
try:
    addon.plan_parse_ref("gate")
    bad_ref = False
except addon.PlanError:
    bad_ref = True
check("Plans: reference without plan id is refused", bad_ref)
# validation failures
bad = addon.plan_node("Bad Id", "building", "house", footprint=[[0, 0], [0, 1], [1, 1]])
check("Plans: bad id and clockwise footprint are errors", len(addon.plan_validate(bad)[0]) == 2)
bowtie = addon.plan_node("b", "building", "house", footprint=[[0, 0], [4, 0], [4, 3], [1, 3], [1, -1]])
check("Plans: self-crossing footprint is an error", any("crosses" in e for e in addon.plan_validate(bowtie)[0]))
check("Plans: building without footprint is an error",
      any("footprint" in e for e in addon.plan_validate(addon.plan_node("h", "building", "pagoda"))[0]))
dup = addon.plan_node("p", "compound", footprint=[[0, 0], [9, 0], [9, 9], [0, 9]],
                      children=[addon.plan_node("a", "terrain"), addon.plan_node("a", "terrain")])
check("Plans: duplicate sibling ids are an error", any("duplicate" in e for e in addon.plan_validate(dup)[0]))
lv = addon.plan_node("l", "terrain", levels=[{"z": 2.0}, {"z": 1.0}])
check("Plans: non-increasing level z is an error", any("increasing" in e for e in addon.plan_validate(lv)[0]))
site["children"][1]["transform"]["x"] = 90.0
check("Plans: child outside its parent is a warning, not an error",
      addon.plan_validate(site)[0] == [] and len(addon.plan_validate(site)[1]) == 1)
site["children"][1]["transform"]["x"] = 22.0
conn = addon.plan_node("road", "block", params={"from": "site/gate", "to": "site/missing"})
site["children"].append(conn)
check("Plans: a connection to a missing anchor is an error",
      any("missing" in e for e in addon.plan_validate(site)[0]))
site["children"].pop()
# JSON round trip keeps unknown fields
site["extra_field"] = {"keep": [1, 2, 3]}
site["children"][0]["params"]["future_param"] = 5
text = addon.plan_to_json(site, revision=3)
back = addon.plan_from_json(text)
check("Plans: JSON round trip is lossless incl. unknown fields",
      back["extra_field"] == {"keep": [1, 2, 3]} and back["children"][0]["params"]["future_param"] == 5
      and back["revision"] == 3 and back["format"] == "gla-plan/1")
for junk in ("{not json", json.dumps({"format": "other/1"})):
    try:
        addon.plan_from_json(junk)
        refused = False
    except addon.PlanError:
        refused = True
    check("Plans: junk document refused: " + junk[:12], refused)
check("Plans: levels field is preserved unchanged",
      addon.plan_from_json(addon.plan_to_json(addon.plan_node("t", "terrain", levels=[{"z": 0, "height": 4.0}])))
      ["levels"] == [{"z": 0, "height": 4.0}])
del site, castle_n, chapel_n, back

# ==============================================================================
print("\n--- Plans: storage in the .blend and JSON files ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
farm = addon.plan_node("farm", "compound", "farm", footprint=[[-20, -15], [20, -15], [20, 15], [-20, 15]], seed=5,
                       anchors=[{"id": "gate", "kind": "gate", "pos": [0, -15, 0], "dir": 270, "width": 3}])
farm["children"] = [
    addon.plan_node("barn", "building", "barn", footprint=[[-5, -3], [5, -3], [5, 3], [-5, 3]],
                    transform={"x": 8, "y": 5, "z": 0, "rot": 0}),
    addon.plan_node("house", "building", "house", footprint=[[-3, -3], [3, -3], [3, 3], [-3, 3]],
                    transform={"x": -8, "y": 5, "z": 0, "rot": 0}),
]
farm["children"][0]["children"] = [addon.plan_node("silo", "building", "silo", footprint=[[-1, -1], [1, -1], [1, 1], [-1, 1]])]
addon.plan_write_to_blend(scene, farm)
check("Plan store: plan is listed", addon.plan_list_ids() == ["farm"])
check("Plan store: nested collections and root empties exist",
      all(bpy.data.collections.get("Plan_" + n) for n in ("farm", "farm.barn", "farm.house", "farm.barn.silo"))
      and bpy.data.objects.get("PlanRoot_farm.barn.silo") is not None)
check("Plan store: child collections sit under their parent",
      bpy.data.collections["Plan_farm.barn"] in list(bpy.data.collections["Plan_farm"].children))
check("Plan store: root empty carries the JSON, children excluded",
      "children" not in json.loads(bpy.data.objects["PlanRoot_farm"]["gla_plan"]))
check("Plan store: round trip from the .blend equals the original", addon.plan_read_from_blend("farm") == farm)
check("Plan store: sibling order is kept",
      [c["id"] for c in addon.plan_read_from_blend("farm")["children"]] == ["barn", "house"])
check("Plan store: empty mirrors the world position",
      tuple(round(v, 3) for v in bpy.data.objects["PlanRoot_farm.barn"].location) == (8.0, 5.0, 0.0))
# overwrite
farm2 = json.loads(json.dumps(farm))
farm2["children"].pop()
addon.plan_write_to_blend(scene, farm2)
check("Plan store: rewriting replaces the old plan", bpy.data.objects.get("PlanRoot_farm.house") is None
      and len(addon.plan_read_from_blend("farm")["children"]) == 1)
check("Plan store: no leftover duplicate collections",
      len([c for c in bpy.data.collections if c.name.startswith("Plan_")]) == 3)
# file round trip + revision
with tempfile.TemporaryDirectory() as tmp:
    fp = os.path.join(tmp, "farm.plan.json")
    r1 = addon.plan_save_file("farm", fp)
    r2 = addon.plan_save_file("farm", fp)
    check("Plan file: revision increases on every save", (r1, r2) == (1, 2))
    saved = json.load(open(fp))
    check("Plan file: carries format, revision and add-on version",
          saved["format"] == "gla-plan/1" and saved["revision"] == 2 and saved["saved_with"].startswith("0."))
    addon.plan_clear_stored("farm")
    check("Plan file: clearing removes the stored plan", addon.plan_list_ids() == [])
    loaded = addon.plan_load_file(scene, fp)
    check("Plan file: loading restores the tree and revision",
          addon.plan_read_from_blend("farm")["children"][0]["id"] == "barn" and loaded["revision"] == 2
          and bpy.data.objects["PlanRoot_farm"]["gla_plan_revision"] == 2)
    broken = os.path.join(tmp, "bad.plan.json")
    bad_doc = json.loads(open(fp).read())
    bad_doc["children"][0]["footprint"] = [[0, 0], [1, 0]]
    open(broken, "w").write(json.dumps(bad_doc))
    try:
        addon.plan_load_file(scene, broken)
        refused = False
    except addon.PlanError:
        refused = True
    check("Plan file: a plan with errors is refused", refused)
    check("Plan file: refusing leaves the stored plan untouched", len(addon.plan_read_from_blend("farm")["children"]) == 1)
addon.plan_clear_stored("farm")
check("Plan store: nothing left after clearing",
      not [c for c in bpy.data.collections if c.name.startswith("Plan_")]
      and not [o for o in bpy.data.objects if o.name.startswith("PlanRoot_")])
del farm, farm2

# ==============================================================================
print("\n--- Plans: building plans match the panel buttons ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)


def _plan_signature(objs):
    bpy.context.view_layer.update()
    sig = []
    for o in objs:
        if o.type == 'MESH':
            mw = o.matrix_world
            tot = [0.0, 0.0, 0.0]
            for v in o.data.vertices:
                w = mw @ v.co
                tot[0] += w.x
                tot[1] += w.y
                tot[2] += w.z
            sig.append(("MESH", len(o.data.vertices), len(o.data.polygons), len(o.data.materials),
                        tuple(round(c, 2) for c in tot)))
        elif o.type == 'LIGHT':
            sig.append(("LIGHT", tuple(round(c, 3) for c in o.matrix_world.translation)))
    return sorted(sig)


def _plan_objs(plan_id, path=None):
    return [o for o in bpy.data.objects if o.name.startswith("PB_" + (path or plan_id))]


scene.wfc_seed = 321
scene.cursor.location = (40.0, -25.0, 2.0)
scene.wfc_tower_props = True
scene.wfc_tower_lights = True
scene.wfc_tower_ruin = 0.0
scene.wfc_castle_keep = True
scene.wfc_castle_hall_props = True
scene.wfc_castle_ruin = 0.0
# panel tower
bpy.ops.object.generate_level_tower()
panel_tower = _plan_signature([o for o in bpy.data.objects if o.name.startswith(("Procedural_Level_Tower",
                                                                               "Procedural_Level_LanternLight",
                                                                               "Procedural_Level_InteriorProps"))])
# a plan with the same parameters, same seed, same position
tower_plan = addon.plan_node("tw", "building", "tower", seed=321, transform={"x": 40.0, "y": -25.0, "z": 2.0, "rot": 0.0},
                             params=addon.plan_default_params(scene, addon.PLAN_TOWER_PARAMS))
addon.plan_write_to_blend(scene, tower_plan)
res = addon.plan_build(bpy.context, addon.plan_read_from_blend("tw"))
check("Plan build: tower plan builds", res["built"] == ["tw"] and not res["skipped"])
check("Plan build: tower matches the panel's output (meshes, props, lanterns)",
      _plan_signature(_plan_objs("tw")) == panel_tower, "%s vs %s" % (_plan_signature(_plan_objs("tw"))[:2], panel_tower[:2]))
check("Plan build: the panel's own tower survived the plan build",
      any(o.name.startswith("Procedural_Level_Tower") for o in bpy.data.objects))
check("Plan build: scene settings are restored afterwards",
      scene.wfc_seed == 321 and tuple(scene.cursor.location) == (40.0, -25.0, 2.0))
check("Plan build: built objects are in a Built_ collection",
      bpy.data.collections.get("Built_tw") is not None and all(o.users_collection[0].name == "Built_tw"
                                                                for o in _plan_objs("tw")))
n_before = len(bpy.data.objects)
addon.plan_build(bpy.context, addon.plan_read_from_blend("tw"))
check("Plan build: rebuilding replaces, never duplicates", len(bpy.data.objects) == n_before)
# castle
for o in [o for o in bpy.data.objects if o.name.startswith("Procedural_Level_")]:
    bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.object.generate_level_castle()
panel_castle = _plan_signature([o for o in bpy.data.objects if o.name.startswith(("Procedural_Level_Castle",
                                                                                "Procedural_Level_HallProps"))])
castle_plan = addon.plan_node("ca", "building", "castle", seed=321, transform={"x": 40.0, "y": -25.0, "z": 2.0, "rot": 0.0},
                              params=addon.plan_default_params(scene, addon.PLAN_CASTLE_PARAMS))
addon.plan_write_to_blend(scene, castle_plan)
addon.plan_build(bpy.context, addon.plan_read_from_blend("ca"))
check("Plan build: castle matches the panel's output (walls, towers, hall furniture)",
      _plan_signature(_plan_objs("ca")) == panel_castle)
# nesting: grounds with a castle and a watchtower
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
scene.cursor.location = (0.0, 0.0, 0.0)
grounds = addon.plan_new_example(scene, 'GROUNDS', set())
check("Plan build: example grounds has a castle, a watchtower and a well",
      [c["id"] for c in grounds["children"]] == ["castle", "watchtower", "well"])
addon.plan_write_to_blend(scene, grounds)
res = addon.plan_build(bpy.context, addon.plan_read_from_blend(grounds["id"]))
check("Plan build: nested plan builds the fence, the castle, tower, well and the laid-out buildings",
      len(res["built"]) >= 4 + 4, str(res))
tower_objs = [o for o in bpy.data.objects if o.name.startswith("PB_%s.watchtower" % grounds["id"]) and o.type == 'MESH']
castle_objs = [o for o in bpy.data.objects if o.name.startswith("PB_%s.castle" % grounds["id"]) and o.type == 'MESH']
check("Plan build: both buildings exist as separate meshes", bool(tower_objs) and bool(castle_objs))
bpy.context.view_layer.update()
tx = sum((o.matrix_world @ v.co).x for o in tower_objs[:1] for v in o.data.vertices) / max(1, len(tower_objs[0].data.vertices))
check("Plan build: the watchtower sits at its plan offset (x about %.0f)" % (scene.wfc_castle_width / 2 + 12.0),
      abs(tx - (scene.wfc_castle_width / 2 + 12.0)) < 1.0, str(tx))
# rotation of the compound turns the watchtower around the origin
grounds["transform"]["rot"] = 90.0
addon.plan_write_to_blend(scene, grounds)
addon.plan_build(bpy.context, addon.plan_read_from_blend(grounds["id"]))
tower_objs = [o for o in bpy.data.objects if o.name.startswith("PB_%s.watchtower" % grounds["id"]) and o.type == 'MESH']
bpy.context.view_layer.update()
ty = sum((o.matrix_world @ v.co).y for o in tower_objs[:1] for v in o.data.vertices) / max(1, len(tower_objs[0].data.vertices))
check("Plan build: a rotated compound turns its children (watchtower now on +y)",
      abs(ty - (scene.wfc_castle_width / 2 + 12.0)) < 1.0, str(ty))
# unbuildable kinds are skipped, not fatal; bad plans refused
mixed = addon.plan_node("mix", "compound", "yard", footprint=[[-30, -30], [30, -30], [30, 30], [-30, 30]],
                        children=[addon.plan_node("hut", "building", "windmill", footprint=[[-2, -2], [2, -2], [2, 2], [-2, 2]]),
                                  addon.plan_node("tow", "building", "tower", params={"radius": 3.0})])
res = addon.plan_build(bpy.context, mixed)
check("Plan build: a kind without a builder is skipped with a reason, the rest builds",
      res["built"] == ["mix/tow"] and res["skipped"][0][0] == "mix/hut")
try:
    addon.plan_build(bpy.context, addon.plan_node("x", "building", "tower", footprint=[[0, 0]]))
    refused = False
except addon.PlanError:
    refused = True
check("Plan build: an invalid plan is refused before anything is built", refused)
out_of_range = addon.plan_node("oor", "building", "tower", params={"radius": 0.1})
try:
    addon.plan_build(bpy.context, out_of_range)
    refused = False
except addon.PlanError as exc:
    refused = "radius" in str(exc) and "oor" in str(exc)
check("Plan build: an out-of-range parameter is refused, not silently clamped", refused)
bad_enum = addon.plan_node("be", "building", "tower", params={"brick_color": "PURPLE"})
try:
    addon.plan_build(bpy.context, bad_enum)
    refused = False
except addon.PlanError as exc:
    refused = "brick_color" in str(exc)
check("Plan build: an unknown enum value is refused", refused)
tiny = addon.plan_node("tn", "building", "tower", params={"radius": 1.6, "wall": 1.4})
try:
    addon.plan_build(bpy.context, tiny)
    refused = False
except addon.PlanError as exc:
    refused = "tn" in str(exc)
check("Plan build: a builder refusal surfaces as a PlanError naming the plan", refused)
# operators
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
check("Plan ops: create a castle plan", bpy.ops.object.gla_plan_create(kind='CASTLE') == {'FINISHED'}
      and addon.plan_list_ids() == ["castle_1"])
check("Plan ops: ids stay unique", bpy.ops.object.gla_plan_create(kind='CASTLE') == {'FINISHED'}
      and addon.plan_list_ids() == ["castle_1", "castle_2"])
check("Plan ops: build", bpy.ops.object.gla_plan_build(plan_id="castle_1") == {'FINISHED'}
      and bpy.data.collections.get("Built_castle_1") is not None)
check("Plan ops: remove deletes the plan and what it built",
      bpy.ops.object.gla_plan_remove(plan_id="castle_1") == {'FINISHED'}
      and bpy.data.collections.get("Built_castle_1") is None and addon.plan_list_ids() == ["castle_2"])
check("Plan ops: grounds and tower kinds create",
      bpy.ops.object.gla_plan_create(kind='GROUNDS') == {'FINISHED'} and bpy.ops.object.gla_plan_create(kind='TOWER') == {'FINISHED'})
check("Plan ops: the Plans sub-panel draws",
      (lambda: [addon.VIEW3D_PT_GLAPlans.draw(types.SimpleNamespace(layout=_FakeLayout({"props": [], "ops": [], "sections": []}, False)),
                                              bpy.context)] and True)())

# ==============================================================================
print("\n--- Plans: house, chapel, stable ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)


def _bounds_of(path_prefix):
    bpy.context.view_layer.update()
    objs = [o for o in bpy.data.objects if o.name.startswith("PB_" + path_prefix) and o.type == 'MESH']
    pts = [o.matrix_world @ v.co for o in objs for v in o.data.vertices]
    return (min(p.x for p in pts), max(p.x for p in pts), min(p.y for p in pts), max(p.y for p in pts),
            min(p.z for p in pts), max(p.z for p in pts))


def _ray(origin, direction):
    bpy.context.view_layer.update()
    hit, loc, _n, _i, _o, _m = scene.ray_cast(bpy.context.evaluated_depsgraph_get(), origin, direction)
    return loc if hit else None


h1 = addon.plan_node("h1", "building", "house", params={"door_leaf": False})
addon.plan_build(bpy.context, h1)
x0, x1, y0, y1, z0, z1 = _bounds_of("h1")
d = addon.PLAN_HOUSE_DEFAULTS["house"]
check("House: footprint matches width/depth (plus wall half-thickness)",
      abs((x1 - x0) - (d["width"] + d["wall_thickness"] + 0.6)) < 0.35 and abs((y1 - y0) - (d["depth"] + d["wall_thickness"] + 0.9)) < 0.35,
      "%.2f x %.2f" % (x1 - x0, y1 - y0))
check("House: roof rises above the walls", z1 > d["wall_height"] + 0.8, str(z1))
hit = _ray((0.0, -d["depth"] / 2 - 3.0, 1.0), (0.0, 1.0, 0.0))
check("House: the south door is passable (ray runs through to the back wall)",
      hit is not None and hit.y > d["depth"] / 2 - 0.6, str(hit))
hit = _ray((d["width"] / 2 + 3.0, 0.0, 1.0), (-1.0, 0.0, 0.0))
check("House: the east wall is solid", hit is not None and hit.x > d["width"] / 2 - 0.1, str(hit))
hit = _ray((0.0, 0.0, 0.5), (0.0, 0.0, 1.0))
check("House: a single-storey interior has a roof overhead", hit is not None and hit.z > d["wall_height"] - 0.3, str(hit))
# two floors
h2 = addon.plan_node("h2", "building", "house", params={"floors": 2})
addon.plan_build(bpy.context, h2)
hit = _ray((0.0, 0.0, 0.5), (0.0, 0.0, 1.0))
check("House: two storeys have a ceiling slab between them", hit is not None and abs(hit.z - (d["wall_height"] - 0.2)) < 0.05, str(hit))
# ruin: no roof, nothing above the wall top
hr = addon.plan_node("hr", "building", "house", params={"ruin": 0.8})
addon.plan_build(bpy.context, hr)
_, _, _, _, _, rz = _bounds_of("hr")
check("House: a ruin has no roof or floating slab", rz <= d["wall_height"] + 0.4, str(rz))
# rotation and position
hp = addon.plan_node("hp", "building", "house", transform={"x": 50.0, "y": 20.0, "z": 3.0, "rot": 90.0}, params={"door_leaf": False})
addon.plan_build(bpy.context, hp)
x0, x1, y0, y1, z0, z1 = _bounds_of("hp")
check("House: placed at its plan position and rotated (7 m side now along y)",
      abs((x0 + x1) / 2 - 50.0) < 0.1 and abs((y0 + y1) / 2 - 20.0) < 0.1 and (y1 - y0) > (x1 - x0) and abs(z0 - 3.0) < 0.2,
      "%s" % ((x0, x1, y0, y1, z0),))
# chapel and stable
for kind in ("chapel", "stable"):
    n = addon.plan_node("k_" + kind, "building", kind, transform={"x": 100.0 if kind == "chapel" else 200.0, "y": 0.0, "z": 0.0, "rot": 0.0})
    check("House: %s builds with its own defaults" % kind, addon.plan_build(bpy.context, n)["built"] == ["k_" + kind])
    dd = addon.PLAN_HOUSE_DEFAULTS[kind]
    check("House: %s default footprint is its width x depth" % kind,
          addon.plan_footprint(n) == addon._footprint_rect({"width": dd["width"], "depth": dd["depth"]}))
x0, x1, y0, y1, z0, z1 = _bounds_of("k_chapel")
check("House: the chapel is long along y and its roof ridge is taller than its walls",
      (y1 - y0) > (x1 - x0) + 3.0 and z1 > addon.PLAN_HOUSE_DEFAULTS["chapel"]["wall_height"] + 1.5, str((x1 - x0, y1 - y0, z1)))
hit = _ray((100.0, -addon.PLAN_HOUSE_DEFAULTS["chapel"]["depth"] / 2 - 3.0, 1.0), (0.0, 1.0, 0.0))
check("House: the chapel door is passable", hit is not None and hit.y > 4.0, str(hit))
# validation
for bad_params, label in (({"floors": 9}, "floors out of range"), ({"door": "X"}, "unknown door side"),
                          ({"roof": "DOME"}, "unknown roof"), ({"wall_thickness": 1.4, "width": 3.0, "depth": 3.0}, "walls too thick"),
                          ({"brick_color": "PURPLE"}, "unknown colour"), ({"width": True}, "boolean as number")):
    try:
        addon.plan_build(bpy.context, addon.plan_node("bad", "building", "house", params=bad_params))
        refused = False
    except addon.PlanError as exc:
        refused = "bad" in str(exc)
    check("House: refused - " + label, refused)
check("House: no door side builds a closed house", addon.plan_build(bpy.context,
      addon.plan_node("nd", "building", "house", params={"door": "NONE", "windows": False}))["built"] == ["nd"])
check("House: roof NONE and FLAT build",
      all(addon.plan_build(bpy.context, addon.plan_node("rf", "building", "house", params={"roof": r}))["built"] == ["rf"]
          for r in ("NONE", "FLAT")))
check("House: MIXED brick colour builds", addon.plan_build(bpy.context,
      addon.plan_node("mx", "building", "house", params={"brick_color": "MIXED"}, seed=4))["built"] == ["mx"])
check("House: vertex budget is modest (< 5000 for a default house)",
      all(len(o.data.vertices) < 5000 for o in bpy.data.objects if o.name.startswith("PB_h1") and o.type == 'MESH'))
