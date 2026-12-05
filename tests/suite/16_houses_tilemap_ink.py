# ==============================================================================
print("\n--- Plans: the mansion (a plan from data) ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
for c in list(bpy.data.collections):
    bpy.data.collections.remove(c)
mans = addon.plan_new_example(bpy.context.scene, 'MANSION', set())
check("Mansion: the example is a mansion building with the Bear Wood plan", mans["kind"] == "mansion" and mans["params"].get("plan", "bearwood") == "bearwood")
mw, md = addon.mansion_size(mans["params"])
mfp = addon.plan_footprint(mans)
check("Mansion: the footprint is the plan's extent plus a margin", abs((mfp[2][0] - mfp[0][0]) - mw) < 1e-6 and abs((mfp[2][1] - mfp[0][1]) - md) < 1e-6 and mw > 110, "%s x %s" % (mw, md))
addon.plan_build(bpy.context, mans)
mobj = [o for o in bpy.data.objects if "Mansion" in o.name and o.type == 'MESH' and "Door" not in o.name]
check("Mansion: one big mesh (80000+ faces) with eight materials", len(mobj) == 1 and len(mobj[0].data.polygons) > 80000 and len(mobj[0].data.materials) == 8, str(mobj and len(mobj[0].data.polygons)))
mlay = json.loads(mobj[0]["gla_walk_layout"])
mw_ = addon.mansion_walk_check(mlay)
check("Mansion: every one of the 48 rooms is reached from the front door through doors and stair towers, and every room can be walked between its doors", mw_["ok"] and mw_["rooms"] == 48, str(mw_))
check("Mansion: three floors, public rooms round a top-lit gallery, a kitchen, bedrooms, nurseries, a library and a billiard room",
      {r["floor"] for r in mlay["rooms"]} == {0, 1, 2} and {"gallery", "kitchen", "bedroom", "nursery", "library", "billiard", "dining", "servants"} <= {r["kind"] for r in mlay["rooms"]})
check("Mansion: two round stair towers from the plugin's tower builder, serving three floors and two", sorted(len(t_["levels"]) for t_ in mlay["towers"]) == [3, 4], str([len(t_["levels"]) for t_ in mlay["towers"]]))
check("Mansion: 40+ doors found from the plan, a door leaf object for each one and for the three entrances, and a lamp in every room",
      len(mlay["doors"]) >= 40 and len(mlay["door_panels"]) == len(mlay["doors"]) + len(mlay["entrances"]) and len(mlay["lights"]) >= len(mlay["rooms"]),
      "%d doors, %d panels, %d entrances" % (len(mlay["doors"]), len(mlay["door_panels"]), len(mlay["entrances"])))
check("Mansion: the rooms are furnished (150+ pieces) and the door leaves are separate ..._Panel_NNN objects", mlay["furniture"] >= 150 and len([o for o in bpy.data.objects if "_Panel_" in o.name]) == len(mlay["door_panels"]))
_fs_a, fl_a = addon._build_mansion(dict(addon.PLAN_MANSION_DEFAULTS, facade=False), 1)
_fs_b, fl_b = addon._build_mansion(dict(addon.PLAN_MANSION_DEFAULTS), 1)
check("Mansion: the façade (window frames, cornice, pilasters, bay windows, dormers, porch pediment) adds geometry and stays walkable; facade=False leaves it off",
      len(_fs_b.faces) > len(_fs_a.faces) + 2000 and addon.mansion_walk_check(fl_b)["ok"] and addon.mansion_walk_check(fl_a)["ok"], "%d vs %d" % (len(_fs_b.faces), len(_fs_a.faces)))
# --- the plan generator: many different houses, all walkable
gen_shapes = {}
for shp_ in addon.MAN_SHAPES:
    for sd_ in (1, 2, 3):
        for fl_ in (1, 3):
            pl_ = addon.mansion_generate_plan(shp_, sd_, fl_, 30.0 + 6 * sd_)
            _, gl_ = addon._build_mansion({**addon.PLAN_MANSION_DEFAULTS, "plan": pl_, "interiors": sd_ != 2}, sd_)
            gw_ = addon.mansion_walk_check(gl_)
            check("Mansion generator: %s seed %d, %d floor(s) is walkable from the front door (%d rooms, %d towers)" % (shp_, sd_, fl_, len(gl_["rooms"]), len(gl_["towers"])),
                  gw_["ok"] and gw_["rooms"] == len(pl_["rooms"]), str(gw_))
            gen_shapes.setdefault(shp_, set()).add((len(pl_["rooms"]), tuple(sorted(r["kind"] for r in pl_["rooms"]))))
check("Mansion generator: the same seed gives the same plan, another seed another plan, 'random' picks any of the five shapes",
      addon.mansion_generate_plan("U", 5) == addon.mansion_generate_plan("U", 5) and addon.mansion_generate_plan("U", 5) != addon.mansion_generate_plan("U", 6)
      and len({addon.mansion_generate_plan("random", k_)["name"].split("-")[1] for k_ in range(1, 40)}) == 5)
check("Mansion generator: a plan_shape in params builds through plan_build and the footprint follows it",
      addon.mansion_size({"plan": "random", "plan_shape": "O", "plan_seed": 4}) != addon.mansion_size({"plan": "random", "plan_shape": "bar", "plan_seed": 4}))
try:
    addon.mansion_generate_plan("spiral", 1)
    check("Mansion generator: an unknown shape is refused", False)
except addon.PlanError:
    check("Mansion generator: an unknown shape is refused", True)
vill = addon.plan_new_example(bpy.context.scene, 'VILLA', set())
check("Mansion generator: the Villa example is a mansion with a random plan", vill["kind"] == "mansion" and vill["params"]["plan"] == "random")
# --- Swan castle variants
for kw_ in (dict(top="spire", roof_pitch=0.7, turret_r=2.2, shuffle=True), dict(top="lantern", roof_pitch=1.3, turret_r=3.8, shuffle=True, floors=5)):
    _, swl_ = addon._build_swan_castle({**addon.PLAN_SWAN_DEFAULTS, **kw_}, 7)
    check("Swan castle: variant %s is walkable" % kw_, addon.swan_castle_walk_check(swl_)["ok"])
check("Swan castle: shuffle puts the hall themes in another order", [r_["name"] for f_ in addon._build_swan_castle({**addon.PLAN_SWAN_DEFAULTS, "shuffle": True, "interiors": False}, 3)[1]["floors"] for r_ in f_["rooms"]] !=
      [r_["name"] for f_ in addon._build_swan_castle({**addon.PLAN_SWAN_DEFAULTS, "interiors": False}, 3)[1]["floors"] for r_ in f_["rooms"]])
for sd_ in (2, 3, 4):
    _, ml_ = addon._build_mansion(dict(addon.PLAN_MANSION_DEFAULTS), sd_)
    check("Mansion: seed %d is walkable too" % sd_, addon.mansion_walk_check(ml_)["ok"])
tiny = {"name": "tiny", "heights": [3.6, 3.2], "rooms": [
    {"name": "hall", "floor": 0, "rect": [0, 0, 8, 8], "kind": "hall", "circ": True}, {"name": "salon", "floor": 0, "rect": [8, 0, 18, 8], "kind": "drawing"},
    {"name": "landing", "floor": 1, "rect": [0, 0, 8, 8], "kind": "hall", "circ": True}, {"name": "bed", "floor": 1, "rect": [8, 0, 18, 8], "kind": "bedroom"}],
    "towers": [{"name": "t", "x": -3.6, "y": 4.0, "R": 3.0, "links": [("hall", 0, "W"), ("landing", 1, "W")]}],
    "entrances": [{"room": "hall", "side": "S", "t": 0.5, "w": 1.6}], "roofs": [{"rect": (0, 0, 18, 8), "top": 1, "kind": "GABLE", "pitch": 0.8}]}
_, tl = addon._build_mansion({**addon.PLAN_MANSION_DEFAULTS, "plan": tiny}, 1)
check("Mansion: your own plan (a dict of rooms) builds and is walkable: 4 rooms, 2 doors, 1 tower", addon.mansion_walk_check(tl)["ok"] and len(tl["rooms"]) == 4 and len(tl["doors"]) == 2 and len(tl["towers"]) == 1,
      str(addon.mansion_walk_check(tl)))
island = {**tiny, "rooms": tiny["rooms"] + [{"name": "island", "floor": 0, "rect": [30, 30, 38, 38], "kind": "storage"}]}
_, il = addon._build_mansion({**addon.PLAN_MANSION_DEFAULTS, "plan": island}, 1)
iw = addon.mansion_walk_check(il)
check("Mansion: the walk check notices a room nobody can get to", not iw["ok"] and "island@0" in iw["unreached"], str(iw))
try:
    addon.plan_build(bpy.context, addon.plan_node("nope", "building", "mansion", params={"plan": "versailles"}))
    check("Mansion: an unknown plan name is refused", False)
except addon.PlanError as exc:
    check("Mansion: an unknown plan name is refused", "versailles" in str(exc), str(exc))

# --- House from a floor-plan picture: walls, windows, doors read from a drawing; stacked floors with stairs; walk check
import numpy as _np
def _fp_drawing():
    """A 10 m x 6 m house drawn at 1 cm per pixel: outer walls 22 px, one inner wall with a door and its swing arc, a window gap in the north wall, a front opening in the south wall."""
    cv = _np.full((800, 1200), 255.0)
    def box(x0, y0, x1, y1, v=0.0):
        cv[y0:y1, x0:x1] = v
    box(100, 100, 1122, 122); box(100, 678, 1122, 700); box(100, 100, 122, 700); box(1100, 100, 1122, 700)    # outer walls
    box(595, 122, 606, 678)                                                                                    # inner wall
    cv[300:392, 595:606] = 255.0                                                                               # a doorway
    for th in _np.linspace(0, _np.pi / 2, 400):                                                                # the swing arc (grey, thin) and the open leaf
        x, y = int(round(600 - 90 * _np.sin(th))), int(round(300 + 90 * _np.cos(th)))
        cv[y - 1:y + 1, x - 1:x + 1] = 120.0
    cv[299:301, 510:600] = 120.0
    cv[100:122, 250:400] = 255.0; cv[108:110, 250:400] = 120.0; cv[112:114, 250:400] = 120.0                  # a window (thin lines in a wall gap)
    cv[678:700, 700:800] = 255.0                                                                               # the front opening
    cv[400:440, 700:760] = 120.0                                                                               # furniture outline (thin lines) must be ignored
    cv[400:402, 700:760] = 0.0; cv[438:440, 700:760] = 0.0
    return cv
fpd = addon.floorplan_trace(_fp_drawing(), width=10.22)
check("House picture: the walls are read (thick strokes only), the furniture outline is ignored", len(fpd["walls"]) >= 4 and abs(fpd["size"][0] - 10.22) < 0.05 and abs(fpd["size"][1] - 6.0) < 0.1, str(fpd["size"]) + " %d" % len(fpd["walls"]))
check("House picture: the window gap in the north wall is found as a window, the swing arc as a door",
      any(w[4] == "window" and w[3] > 2.5 for w in fpd["windows"]) and len(fpd["doors"]) == 1, str(fpd["windows"]) + str(fpd["doors"]))
check("House picture: the lowest opening is the front entrance and stays open", fpd["entrance"] is not None and fpd["entrance"][1] < -2.5, str(fpd["entrance"]))
fpd2_img = _fp_drawing(); fpd2_img[480:572, 595:606] = 255.0                                                    # a second doorway in the inner wall, with no swing arc drawn
fpd2 = addon.floorplan_trace(fpd2_img, width=10.22)
check("House picture: a door-width doorway between two rooms without a drawn arc gets a guessed door (and is counted)", len(fpd2["doors"]) == 2 and fpd2["door_guesses"] == 1, str((len(fpd2["doors"]), fpd2.get("door_guesses"))))
check("House picture: the drawn arc is still a recognised door, not a guess", fpd["door_guesses"] == 0 and len(fpd["doors"]) == 1, str(fpd.get("door_guesses")))
fp_node = addon.plan_node("fp_test", "building", "floor_plan", params={"floors": [fpd, fpd], "heights": [2.7, 2.6], "stairs": [{"floor": 0, "x": -3.5, "y": 2.4, "dir": "-y", "width": 1.0}]})
fp_made = addon.plan_build(bpy.context, fp_node)
fp_obj = [o for o in bpy.data.objects if o.type == "MESH" and o.data.name.startswith("FloorPlan_fp_test")]
check("House picture: builds one mesh, a hinged door leaf object for the drawn door, lights", len(fp_obj) == 1 and len([o for o in bpy.data.objects if o.type == "MESH" and o.data.name.startswith("FpDoor_")]) >= 2 and len(bpy.data.lights) >= 2)
fl_ = json.loads(fp_obj[0]["gla_walk_layout"])
fwk = addon.floor_plan_walk_check(fl_)
check("House picture: both floors can be walked from the front opening, through the doorway and up the stairs", fwk["rooms_reached"] > 0.95 and min(fwk["storeys"]) > 0.95 and not fwk["unreached"], str(fwk))
fl_ns = dict(fl_, stairs=[])
fwk2 = addon.floor_plan_walk_check(fl_ns)
check("House picture: without the stairs the upper floor is not reachable", fwk2["storeys"][1] < 0.05, str(fwk2))
for bad, why in (({"floors": None}, "floors"), ({"floors": [fpd], "stairs": [{"floor": 3, "x": 0, "y": 0}]}, "stairs"), ({"floors": [fpd], "heights": [1.0]}, "heights")):
    try:
        addon.plan_build(bpy.context, addon.plan_node("fp_bad", "building", "floor_plan", params=bad))
        check("House picture: bad %s are refused" % why, False)
    except addon.PlanError as exc:
        check("House picture: bad %s are refused" % why, why in str(exc), str(exc))


# --- Level from a tile map picture
print("\n--- Plans: a level from a tile map picture ---")
import numpy as _np2
_tm_img = _np2.zeros((96, 160, 3))
_tm_img[:] = (104, 104, 88)                                    # floor tiles: flat brown-grey
_tm_img[:32, :] = (88, 136, 104)                               # a band of green mass (flat, 2 tile rows)
_tm_rng = _np2.random.default_rng(5)
_tm_img[64:96, 96:160] = _tm_rng.integers(40, 200, (32, 64, 3))   # a block of rough grey noise = stone
tmx = addon.tilemap_analyze(_tm_img, 16)
check("Tile map: roles are found from colour and texture (green mass, floor, rough stone)",
      tmx.shape == (6, 10) and (tmx[:2] == 1).all() and (tmx[2:4] == 0).all() and (tmx[4:, 6:] == 2).all(), str(tmx.tolist()))
check("Tile map: single tiles can be overridden", addon.tilemap_analyze(_tm_img, 16, roles={"0,3": 2})[3, 0] == 2)
_tm_name = "gla_tm_test.png"
_tm_im = bpy.data.images.new(_tm_name, 160, 96)
_tm_px = _np2.ones((96, 160, 4)); _tm_px[..., :3] = _tm_img[::-1] / 255.0
_tm_im.pixels.foreach_set(_tm_px.ravel().astype(_np2.float32)); _tm_path = os.path.join(bpy.app.tempdir, _tm_name)
_tm_im.filepath_raw = _tm_path; _tm_im.file_format = 'PNG'; _tm_im.save()
tm_root = addon.plan_from_tilemap_picture(_tm_path, "tm_test", 16, 1.0)
check("Tile map: the level is as big as the picture in tiles", addon.tilemap_size(tm_root["params"]) == (10.0, 6.0), str(addon.tilemap_size(tm_root["params"])))
addon.plan_build(bpy.context, tm_root)
tm_obj = [o for o in bpy.data.objects if o.type == "MESH" and o.data.name.startswith("Tilemap_tm_test")]
check("Tile map: builds one mesh with the picture as its texture and UVs inside 0..1", len(tm_obj) == 1 and len(tm_obj[0].data.materials) == 1
      and all(-1e-4 <= c <= 1 + 1e-4 for d_ in tm_obj[0].data.uv_layers[0].data for c in d_.uv))
tzs = [v.co.z for v in tm_obj[0].data.vertices]
check("Tile map: stone stands up to its height and the floor stays at 0", abs(max(tzs) - 3.0) < 1e-3 and abs(min(tzs)) < 0.8, str((min(tzs), max(tzs))))
# a tileset matches tiles exactly: here the second tile of a 2-tile sheet is declared water, and a map made of it is all water (lowered)
_ts = _np2.zeros((16, 32, 3)); _ts[:, :16] = (30, 200, 30); _ts[:, 16:] = (200, 30, 30)
_ts_im = bpy.data.images.new("gla_ts_test.png", 32, 16); _ts_px = _np2.ones((16, 32, 4)); _ts_px[..., :3] = _ts[::-1] / 255.0
_ts_im.pixels.foreach_set(_ts_px.ravel().astype(_np2.float32)); _ts_path = os.path.join(bpy.app.tempdir, "gla_ts_test.png")
_ts_im.filepath_raw = _ts_path; _ts_im.file_format = 'PNG'; _ts_im.save()
with open(os.path.join(bpy.app.tempdir, "gla_ts_test.json"), "w") as _f:
    json.dump({"tile": 16, "cols": 2, "roles": ["floor", "water"]}, _f)
_lut = addon._tilemap_tileset({"image": _ts_path, "json": os.path.join(bpy.app.tempdir, "gla_ts_test.json")}, 16)
_mp = _np2.zeros((64, 64, 3)); _mp[:] = (30, 200, 30); _mp[16:48, 16:48] = (200, 30, 30)
# a sheet with a border and 1-px lines between the tiles (margin / gutter in the json)
_gs = _np2.zeros((18, 35, 3)); _gs[:] = (255, 0, 255); _gs[1:17, 1:17] = (30, 200, 30); _gs[1:17, 18:34] = (200, 30, 30)
_gs_im = bpy.data.images.new("gla_gs_test.png", 35, 18); _gs_px = _np2.ones((18, 35, 4)); _gs_px[..., :3] = _gs[::-1] / 255.0
_gs_im.pixels.foreach_set(_gs_px.ravel().astype(_np2.float32)); _gs_path = os.path.join(bpy.app.tempdir, "gla_gs_test.png")
_gs_im.filepath_raw = _gs_path; _gs_im.file_format = 'PNG'; _gs_im.save()
with open(os.path.join(bpy.app.tempdir, "gla_gs_test.json"), "w") as _f:
    json.dump({"tile": 16, "cols": 2, "margin": 1, "gutter": 1, "roles": ["canopy", "stone"]}, _f)
_glut = addon._tilemap_tileset({"image": _gs_path, "json": os.path.join(bpy.app.tempdir, "gla_gs_test.json")}, 16)
check("Tile map: a tileset sheet with margin and gutter is read tile by tile", sorted(_glut.values()) == [1, 2], str(sorted(_glut.values())))
_rl = addon.tilemap_analyze(_mp, 16, lut=_lut)
check("Tile map: a tileset gives the roles by exact tile match (green here is floor, not canopy)", (_rl[1:3, 1:3] == 3).all() and (_rl[0] == 0).all() and (_rl[:, 0] == 0).all(), str(_rl.tolist()))

# props and the walk check: a lone rough tile on the floor is a prop (statue), a long rough wall is stone; a wall across the floor makes two regions
_pm = _np2.zeros((160, 160, 3)); _pm[:] = (104, 104, 88)
_pm[48:64, 48:64] = _tm_rng.integers(40, 200, (16, 16, 3))               # a lone rough tile at column 3, row 3
_pm[:, 112:128] = _tm_rng.integers(40, 200, (160, 16, 3))                 # a wall across the whole map at column 7
_pr, _props = addon._tilemap_props(addon.tilemap_analyze(_pm, 16), {"props": True, "prop_max": 6})
check("Tile map: a lone rough tile on the floor is a prop, the long wall stays stone", len(_props) == 1 and _props[0]["rect"] == [3, 3, 3, 3] and _pr[3, 3] == 4 and (_pr[:, 7] == 2).all(), str(_props))
_wk = addon.tilemap_walk_check(_pr)
check("Tile map: the walk check finds the wall splits the floor in two regions and the props block", _wk["regions"] == 2 and 0.5 < _wk["reached"] < 1.0 and len(_wk["pockets"]) == 1, str(_wk))
check("Tile map: the walk check from a start tile reaches that side", addon.tilemap_walk_check(_pr, [9, 5])["reached"] < 0.5)
_forest = _np2.zeros((16 * 14, 16 * 14, 3)); _forest[:] = (88, 136, 104)
_forest[:16 * 4] = (104, 104, 88)
_fm = addon.tilemap_analyze(_forest, 16)
_fl = addon._build_tilemap({**addon.PLAN_TILEMAP_DEFAULTS, "image": _tm_path})[2]                      # a normal map still builds with trees off the fringe
check("Tile map: a layout carries props, trees and the walk check", all(k in _fl for k in ("props", "trees", "walk")))
# tiles a tileset calls props (role 4): a single one is a pillar and becomes a cylinder object with its own stone shaft and a picture cap
_pl = _np2.zeros((160, 160), dtype=_np2.uint8); _pl[3, 3] = 4; _pl[6, 6] = 4; _pl[6, 7] = 4
_pr2, _props2 = addon._tilemap_props(_pl, {"props": True, "prop_max": 6})
check("Tile map: role-4 tiles from a tileset become props (a single tile is a pillar, a pair an object)", sorted(p_["kind"] for p_ in _props2) == ["object", "pillar"], str(_props2))
_ik = _np2.zeros((96, 96, 3)); _ik[:] = (200, 200, 205); _ik[32:48, 32:48] = (30, 30, 40)
_ik_im = bpy.data.images.new("gla_ik_test.png", 96, 96); _ik_px = _np2.ones((96, 96, 4)); _ik_px[..., :3] = _ik[::-1] / 255.0
_ik_im.pixels.foreach_set(_ik_px.ravel().astype(_np2.float32)); _ik_path = os.path.join(bpy.app.tempdir, "gla_ik_test.png")
_ik_im.filepath_raw = _ik_path; _ik_im.file_format = 'PNG'; _ik_im.save()
_ik_ts = _np2.zeros((16, 32, 3)); _ik_ts[:, :16] = (200, 200, 205); _ik_ts[:, 16:] = (30, 30, 40)
_ikt_im = bpy.data.images.new("gla_ikt_test.png", 32, 16); _ikt_px = _np2.ones((16, 32, 4)); _ikt_px[..., :3] = _ik_ts[::-1] / 255.0
_ikt_im.pixels.foreach_set(_ikt_px.ravel().astype(_np2.float32)); _ikt_path = os.path.join(bpy.app.tempdir, "gla_ikt_test.png")
_ikt_im.filepath_raw = _ikt_path; _ikt_im.file_format = 'PNG'; _ikt_im.save()
with open(os.path.join(bpy.app.tempdir, "gla_ikt_test.json"), "w") as _f:
    json.dump({"tile": 16, "cols": 2, "roles": ["floor", "prop"]}, _f)
addon.plan_build(bpy.context, addon.plan_from_tilemap_picture(_ik_path, "tm_pillar", 16, 1.0, tileset={"image": _ikt_path, "json": os.path.join(bpy.app.tempdir, "gla_ikt_test.json")}))
_pil = [o for o in bpy.data.objects if o.type == "MESH" and o.get("gla_prop") and json.loads(o["gla_prop"])["kind"] == "pillar" and o.get("gla_tilemap_id") == "tm_pillar"]
check("Tile map: a pillar tile builds a cylinder with two materials (stone shaft, picture cap)", len(_pil) == 1 and len(_pil[0].data.materials) == 2 and len(_pil[0].data.polygons) == 15, str([len(o.data.polygons) for o in _pil]))
# a tileset with `wall_side`: the map and the sheet become one atlas picture and wall faces show the named tile
with open(os.path.join(bpy.app.tempdir, "gla_ikt_test.json"), "w") as _f:
    json.dump({"tile": 16, "cols": 2, "roles": ["floor", "stone"], "wall_side": 1}, _f)
_wmap = _np2.zeros((64, 64, 3)); _wmap[:] = (200, 200, 205); _wmap[16:48, 16:48] = (30, 30, 40)
_wm_im = bpy.data.images.new("gla_wm_test.png", 64, 64); _wm_px = _np2.ones((64, 64, 4)); _wm_px[..., :3] = _wmap[::-1] / 255.0
_wm_im.pixels.foreach_set(_wm_px.ravel().astype(_np2.float32)); _wm_path = os.path.join(bpy.app.tempdir, "gla_wm_test.png")
_wm_im.filepath_raw = _wm_path; _wm_im.file_format = 'PNG'; _wm_im.save()
addon.plan_build(bpy.context, addon.plan_from_tilemap_picture(_wm_path, "tm_side", 16, 1.0, tileset={"image": _ikt_path, "json": os.path.join(bpy.app.tempdir, "gla_ikt_test.json")}))
_sd = [o for o in bpy.data.objects if o.type == "MESH" and o.data.name.startswith("Tilemap_tm_side")]
_img = _sd[0].data.materials[0].node_tree.nodes["Image Texture"].image if _sd else None
check("Tile map: wall_side builds an atlas picture (map + tileset sheet) as the texture", len(_sd) == 1 and _img is not None and _img.name.startswith("LA_TilemapAtlas_") and _img.size[1] == 64 + 16 and _img.size[0] == 64, str(_img.size[:] if _img else None))
_uvs = [c for d_ in _sd[0].data.uv_layers[0].data for c in d_.uv]
check("Tile map: with an atlas the UVs stay inside 0..1", all(-1e-4 <= c <= 1 + 1e-4 for c in _uvs))
# an apse: a tile the tileset lists under prop_kinds becomes a half column that faces away from the wall it stands against
_ap_ts = _np2.zeros((16, 48, 3)); _ap_ts[:, :16] = (200, 200, 205); _ap_ts[:, 16:32] = (150, 60, 60); _ap_ts[:, 32:] = (30, 30, 40)
_apt_im = bpy.data.images.new("gla_apt_test.png", 48, 16); _apt_px = _np2.ones((16, 48, 4)); _apt_px[..., :3] = _ap_ts[::-1] / 255.0
_apt_im.pixels.foreach_set(_apt_px.ravel().astype(_np2.float32)); _apt_path = os.path.join(bpy.app.tempdir, "gla_apt_test.png")
_apt_im.filepath_raw = _apt_path; _apt_im.file_format = 'PNG'; _apt_im.save()
with open(os.path.join(bpy.app.tempdir, "gla_apt_test.json"), "w") as _f:
    json.dump({"tile": 16, "cols": 3, "roles": ["floor", "prop", "stone"], "prop_kinds": {"1": "apse"}}, _f)
_apm = _np2.zeros((80, 80, 3)); _apm[:] = (200, 200, 205); _apm[:16, :] = (30, 30, 40); _apm[16:32, 32:48] = (150, 60, 60)      # a wall along the top, an apse just below it
_ap_im = bpy.data.images.new("gla_apm_test.png", 80, 80); _ap_px = _np2.ones((80, 80, 4)); _ap_px[..., :3] = _apm[::-1] / 255.0
_ap_im.pixels.foreach_set(_ap_px.ravel().astype(_np2.float32)); _apm_path = os.path.join(bpy.app.tempdir, "gla_apm_test.png")
_ap_im.filepath_raw = _apm_path; _ap_im.file_format = 'PNG'; _ap_im.save()
_apq = {**addon.PLAN_TILEMAP_DEFAULTS, "image": _apm_path, "tileset": {"image": _apt_path, "json": os.path.join(bpy.app.tempdir, "gla_apt_test.json")}}
_aplay = addon._build_tilemap(_apq)[2]
check("Tile map: a prop tile named apse in prop_kinds is an apse facing away from its wall (wall on the north side)", len(_aplay["props"]) == 1 and _aplay["props"][0]["kind"] == "apse" and _aplay["props"][0].get("facing") == "n", str(_aplay["props"]))
addon.plan_build(bpy.context, addon.plan_node("tm_apse", "building", "tilemap", params=_apq))
_apo = [o for o in bpy.data.objects if o.type == "MESH" and o.get("gla_prop") and json.loads(o["gla_prop"])["kind"] == "apse" and o.get("gla_tilemap_id") == "tm_apse"]
check("Tile map: the apse is its own half-cylinder object with a stone shaft and a picture cap", len(_apo) == 1 and len(_apo[0].data.polygons) == 11 and len(_apo[0].data.materials) == 2, str([len(o.data.polygons) for o in _apo]))
# two heights and stairs: an upper platform joins the floor only through a stairs tile
_np_ = _np2
_rl2 = _np_.zeros((5, 7), dtype=_np_.uint8); _rl2[0:2, :] = 5                   # an upper platform on the two top rows
check("Tile map: an upper platform touching the floor is a separate region without stairs", addon.tilemap_walk_check(_rl2)["regions"] == 2, str(addon.tilemap_walk_check(_rl2)))
_rl2[2, 3] = 6                                                                  # one stairs tile between them
_wk2 = addon.tilemap_walk_check(_rl2)
check("Tile map: a stairs tile joins the platform and the floor into one region", _wk2["regions"] == 1 and _wk2["reached"] == 1.0, str(_wk2))
_flat = _np_.zeros((80, 112, 3)); _flat[:] = (200, 200, 205)
_fl_im = bpy.data.images.new("gla_flat_test.png", 112, 80); _fl_px = _np_.ones((80, 112, 4)); _fl_px[..., :3] = _flat[::-1] / 255.0
_fl_im.pixels.foreach_set(_fl_px.ravel().astype(_np_.float32)); _fl_path = os.path.join(bpy.app.tempdir, "gla_flat_test.png")
_fl_im.filepath_raw = _fl_path; _fl_im.file_format = 'PNG'; _fl_im.save()
_st_roles = {"%d,%d" % (x, y): 5 for y in (0, 1) for x in range(7)}; _st_roles["3,2"] = 6
_st_node = addon.plan_node("tm_stairs", "building", "tilemap", params={"image": _fl_path, "tile": 16, "tile_m": 1.0, "roles": _st_roles, "upper": 1.2, "stair_steps": 4})
addon.plan_build(bpy.context, _st_node)
_st_o = [o for o in bpy.data.objects if o.type == "MESH" and o.data.name.startswith("Tilemap_tm_stairs")]
_sz = sorted({round(v.co.z, 3) for v in _st_o[0].data.vertices})
check("Tile map: the platform stands at the upper height and the stairs rise in four steps", abs(max(_sz) - 1.2) < 1e-3 and all(abs(z_ - e_) < 1e-3 for z_, e_ in zip([0.3, 0.6, 0.9], [z for z in _sz if 0.2 < z < 1.1])), str(_sz))
_stpk = addon.tilemap_game_package(json.loads(_st_o[0]["gla_tilemap"]), "x.glb")
check("Tile map: the package has a second floor at the upper height and a stairs entry that goes up north", len(_stpk["floors"]) == 2 and abs(_stpk["floors"][1]["y"] - 1.2) < 1e-6
      and len(_stpk["stairs"]) == 1 and _stpk["stairs"][0]["up"] == "north", str((_stpk["floors"], _stpk["stairs"])))
# the game package of a tile-map level: floor tiles as exact walk rectangles, entrance and exit on the floor, props and trees listed
_pk_root = addon.plan_from_tilemap_picture(_tm_path, "tm_pkg", 16, 1.0)
addon.plan_build(bpy.context, _pk_root)
_pk_ground = [o for o in bpy.data.objects if o.type == "MESH" and "gla_tilemap" in o.keys() and json.loads(o["gla_tilemap"])["id"] == "tm_pkg"]
check("Tile map: the ground object carries its map (gla_tilemap) and every built object is tagged with the plan id", len(_pk_ground) == 1
      and all(o.get("gla_tilemap_id") == "tm_pkg" for o in bpy.data.objects if o.type == "MESH" and o.data.name.startswith("Tilemap_tm_pkg")))
_pk = addon.tilemap_game_package(json.loads(_pk_ground[0]["gla_tilemap"]), "x.glb")
_area = sum((r[2] - r[0]) * (r[3] - r[1]) for r in _pk["floors"][0]["walk_rects"])
check("Tile map: the walk rectangles cover exactly the floor tiles", abs(_area - _pk["floors"][0]["cells"] * _pk["tile_size"] ** 2) < 1e-6 and _pk["format"] == addon.GAME_PACKAGE_FORMAT, str((_area, _pk["floors"][0]["cells"])))
_inside = lambda pos: any(r[0] <= pos[0] <= r[2] and r[1] <= pos[2] <= r[3] for r in _pk["floors"][0]["walk_rects"])
check("Tile map: entrance and exit are on walkable ground and differ", _inside(_pk["entrance"]["pos"]) and _inside(_pk["exit"]["pos"]) and _pk["entrance"]["pos"] != _pk["exit"]["pos"], str((_pk["entrance"], _pk["exit"])))
for bad in ({"image": None}, {"image": _tm_path, "tile": 2}):
    try:
        addon.plan_build(bpy.context, addon.plan_node("tm_bad", "building", "tilemap", params=bad))
        check("Tile map: bad params are refused (%s)" % list(bad), False)
    except addon.PlanError:
        check("Tile map: bad params are refused (%s)" % list(bad), True)

# --- The ink-on-paper style pack
print("\n--- Plans: the ink style ---")
check("Ink style: the pack exists, is selectable and is not part of a mixed plan", "ink" in addon.PLAN_STYLES and "ink" in addon.PLAN_STYLE_CHOICES
      and all(addon.plan_pick_style("mixed", sd) != "ink" for sd in range(1, 200)))
ink_tree = addon.plan_node("ink_tree", "building", "tree", style="ink", params={"height": 6.0, "crown": "ROUND"})
ink_house = addon.plan_node("ink_house", "building", "house", style="ink", transform={"x": 12.0, "y": 0.0, "z": 0.0, "rot": 0.0})
ink_land = addon.plan_node("ink_land", "terrain", "terrain", style="ink", params={"biome": "meadow", "width": 80.0, "depth": 80.0, "scatter": 1.0, "rivers": "none"}, children=[ink_tree, ink_house])
addon.plan_build(bpy.context, ink_land)
ink_mats = {m.name for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("PB_ink_land") for m in o.data.materials if m}
check("Ink style: the terrain, trees and houses of an ink plan get ink materials (terrain, leaf, wall, roof)",
      {"LA_Ink_Terrain", "LA_Ink_Leaf"} <= ink_mats and any(n.startswith("LA_Style_Ink") for n in ink_mats), str(sorted(ink_mats)))
check("Ink style: the skin is switched off again after the build", addon._ACTIVE_SKIN == "" and addon.get_or_create_leaf_material("GREEN").name == "LA_Leaf_Green")

# paper kinds of the ink style: the plan's paper tints every surface, green things greenish, water bluish
ink_old = dict(addon.plan_node("ink_old", "terrain", "terrain", style="ink", params={"biome": "meadow", "width": 80.0, "depth": 80.0, "scatter": 1.0, "rivers": "none"},
                               children=[addon.plan_node("ink_old_tree", "building", "tree", style="ink", params={"height": 6.0, "crown": "ROUND"})]), paper="old")
addon.plan_build(bpy.context, ink_old)
def _ink_paper_rgb(mat):
    mix = next(n for n in mat.node_tree.nodes if n.type == 'MIX')
    return tuple(mix.inputs[6].default_value)[:3]
old_leaf = bpy.data.materials.get("LA_Ink_Leaf_Old")
check("Ink paper: a plan with paper 'old' builds its own leaf and wall materials (the white ones stay)", old_leaf is not None and bpy.data.materials.get("LA_Ink_Leaf") is not None
      and any(m.name.startswith("LA_Style_InkWall_Old") for m in bpy.data.materials if m.users or True), str([m.name for m in bpy.data.materials if "Ink" in m.name]))
lf = _ink_paper_rgb(old_leaf)
check("Ink paper: leaves tint the old paper green (green above red and blue), water bluish", lf[1] > lf[0] and lf[1] > lf[2], str(lf))
wt = _ink_paper_rgb(addon._ink_material("water"))
check("Ink paper: water paper is bluish (blue above red)", wt[2] > wt[0], str(wt))
check("Ink paper: the paper choice is switched off after the build", addon._INK_PAPER == "white")

# the ink blockout toggle: a medieval plan gets ink materials everywhere, and the originals come back
for _o in list(bpy.data.objects):
    if _o.type == 'MESH':
        bpy.data.objects.remove(_o)
addon.plan_build(bpy.context, addon.plan_node("bo_land", "terrain", "terrain", params={"biome": "meadow", "width": 80.0, "depth": 80.0, "scatter": 1.0, "rivers": "none"},
                 children=[addon.plan_node("bo_house", "building", "house", transform={"x": 10.0, "y": 0.0, "z": 0.0, "rot": 0.0}), addon.plan_node("bo_tree", "building", "tree", transform={"x": -10.0, "y": 0.0, "z": 0.0, "rot": 0.0})]))
bo_before = {o.name: [s_.material.name if s_.material else None for s_ in o.material_slots] for o in bpy.data.objects if o.type == 'MESH'}
state_on, n_on = addon.ink_blockout(bpy.context.scene, "old")
bo_names = {s_.material.name for o in bpy.data.objects if o.type == 'MESH' for s_ in o.material_slots if s_.material}
check("Ink blockout: the first call turns the ink look on for the scene's meshes", state_on == "on" and n_on > 0 and any("Ink" in n_ for n_ in bo_names)
      and not any(n_.startswith("LA_Leaf_") or n_.startswith("LA_Terrain_") for n_ in bo_names), str(sorted(bo_names)))
state_off, n_off = addon.ink_blockout(bpy.context.scene, "old")
bo_after = {o.name: [s_.material.name if s_.material else None for s_ in o.material_slots] for o in bpy.data.objects if o.type == 'MESH'}
check("Ink blockout: the second call restores every original material", state_off == "off" and n_off == n_on and bo_after == bo_before)

# ink pictures for export: an ink plan with ink_textures uses image-textured materials, the terrain sheet has UVs and the glTF carries the pictures
import struct as _struct
ink_img = dict(addon.plan_node("ink_img", "terrain", "terrain", style="ink", params={"biome": "meadow", "width": 80.0, "depth": 80.0, "scatter": 1.0, "rivers": "none"},
                               children=[addon.plan_node("ink_img_tree", "building", "tree", style="ink", params={"height": 6.0, "crown": "ROUND"})]), paper="old", ink_textures=True)
addon.plan_build(bpy.context, ink_img)
ink_img_objs = [o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("PB_ink_img")]
ink_img_names = {m.name for o in ink_img_objs for m in o.data.materials if m}
check("Ink images: an ink plan with ink_textures uses the image-textured materials (LA_InkTex_*)", any(n_.startswith("LA_InkTex_Terrain") for n_ in ink_img_names)
      and any(n_.startswith("LA_InkTex_Leaf") for n_ in ink_img_names), str(sorted(ink_img_names)))
check("Ink images: the terrain sheet has UVs (needed to carry a picture)", any(o.data.uv_layers for o in ink_img_objs if "Terrain" in o.name))
for _o in bpy.data.objects:
    _o.select_set(_o in ink_img_objs)
_glb = os.path.join(bpy.app.tempdir, "ink_img.glb")
bpy.ops.export_scene.gltf(filepath=_glb, export_format='GLB', use_selection=True)
_d = open(_glb, "rb").read()
_meta = json.loads(_d[20:20 + _struct.unpack("<I", _d[12:16])[0]])
check("Ink images: the glTF export carries the ink pictures", len(_meta.get("images", [])) >= 3, str(len(_meta.get("images", []))))
check("Ink images: the flags are switched off after the build", addon._INK_IMAGES is False and addon._INK_PAPER == "white")
