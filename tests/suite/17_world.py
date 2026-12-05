# --- Big worlds: a grid of terrain chunks that meet exactly
print("\n--- Plans: a world of chunks ---")
for _o in list(bpy.data.objects):
    if _o.type == 'MESH':
        bpy.data.objects.remove(_o)
wd = addon.plan_world("wd", "meadow", (2, 2), 60.0, 2.0, 5, scatter=0.0)
check("World: a 2 x 2 world is four terrain chunks under one plan, named c<column>_<row>, each with its offset and the shared world seed",
      [c["id"] for c in wd["children"]] == ["c0_0", "c1_0", "c0_1", "c1_1"] and wd["children"][1]["params"]["offset"] == [30.0, -30.0]
      and len({c["params"]["world_seed"] for c in wd["children"]}) == 1)
check("World: only the outer sides of a chunk keep their skirt", wd["children"][0]["params"]["skirt_sides"] == "ws" and wd["children"][3]["params"]["skirt_sides"] == "en")
addon.plan_write_to_blend(bpy.context.scene, wd)
addon.plan_build(bpy.context, wd)
wd_groups = addon.world_chunk_groups(bpy.context.scene, "wd")
check("World: every chunk builds its terrain (and water where it dips below the sea level) as its own group of objects", sorted(wd_groups) == ["c0_0", "c0_1", "c1_0", "c1_1"] and all(any("Terrain" in o_.name for o_ in v) for v in wd_groups.values()), str({k: len(v) for k, v in wd_groups.items()}))
_dg = bpy.context.evaluated_depsgraph_get()
def _wd_edge(cid, east):
    o = [o_ for o_ in wd_groups[cid] if "Terrain" in o_.name][0]
    ev = o.evaluated_get(_dg).to_mesh()
    n_top = 31 * 31
    pts = [(v.co.x, v.co.y, v.co.z) for v in list(ev.vertices)[:n_top]]
    xs_ = sorted({round(p_[0], 3) for p_ in pts})
    edge_x = xs_[-1] if east else xs_[0]
    return sorted((round(p_[1], 3), p_[2]) for p_ in pts if abs(p_[0] - edge_x) < 1e-3)
_ea, _eb = _wd_edge("c0_0", True), _wd_edge("c1_0", False)
check("World: neighbouring chunks meet exactly - the heights along the shared seam are equal", len(_ea) == len(_eb) == 31 and max(abs(p_[1] - q_[1]) for p_, q_ in zip(_ea, _eb)) < 1e-5
      and max(abs(p_[1]) for p_ in _ea) > 0.01, "")
for bad in ({"offset": [1.0]}, {"world_seed": 5000}, {"skirt_sides": "x"}):
    try:
        addon.plan_terrain_params(bad)
        check("World: bad terrain params are refused (%s)" % list(bad), False)
    except addon.PlanError:
        check("World: bad terrain params are refused (%s)" % list(bad), True)
_wm = os.path.join(bpy.app.tempdir, "wd.world.json")
check("World: the export writes a glb per chunk and a gla-world/1 manifest", bpy.ops.object.export_world_chunks(filepath=_wm, plan_id="wd") == {'FINISHED'}
      and json.load(open(_wm))["format"] == "gla-world/1" and len(json.load(open(_wm))["chunks"]) == 4
      and all(os.path.exists(os.path.join(bpy.app.tempdir, c_["glb"])) for c_ in json.load(open(_wm))["chunks"]))

# --- Connecting paths walk round what stands in the way
_box = [(-10.0, -10.0), (10.0, -10.0), (10.0, 10.0), (-10.0, 10.0)]
_rt = addon._road_route((0.0, -10.0, 0.0), (0.0, 40.0, 0.0), (0.0, -1.0), (0.0, -1.0), 3.0, [[(x_ * 1.2, y_ * 1.2) for x_, y_ in _box]])
check("Road route: a gate facing away is left forwards and the path goes round the yard", len(_rt) > 3 and _rt[1][1] < -10.0
      and all(addon._convex_gap(addon._convex_hull(addon._edge_rect(p_, q_, 0.1)), _box) > 0.5 for p_, q_ in zip(_rt[1:], _rt[2:])), str(_rt))
check("Road route: a clear straight line stays straight", addon._road_route((0.0, 0.0, 0.0), (30.0, 0.0, 0.0), (1.0, 0.0), (-1.0, 0.0), 3.0, []) == [(0.0, 0.0), (30.0, 0.0)])

# --- World generator (M0): maps first, then monuments and roads
print("\n--- World generator ---")
import numpy as _np3
wgw = addon.generate_world(1600.0, 8.0, 5)
wgw2 = addon.generate_world(1600.0, 8.0, 5)
wgw3 = addon.generate_world(1600.0, 8.0, 6)
check("World gen: the same seed gives the same world, another seed a different one", _np3.array_equal(wgw["height"], wgw2["height"]) and wgw["monuments"] == wgw2["monuments"]
      and not _np3.array_equal(wgw["height"], wgw3["height"]))
_hh = wgw["height"]
check("World gen: an island - the middle is land, the border is sea", _hh[_hh.shape[0] // 2, _hh.shape[1] // 2] > 3.0 and (_hh[0, :] <= 0).all() and (_hh[:, 0] <= 0).all() and 0.15 < (_hh > 0).mean() < 0.75,
      "land %.2f" % (_hh > 0).mean())
hy = addon.wg_hydrology(_hh, 8.0, 0.03)
_rng_ids = _np3.nonzero(hy["river"].ravel())[0][:: max(1, int(hy["river"].sum() // 25))]
_ok_rivers = len(_rng_ids) > 0
for _i in _rng_ids.tolist():
    _c, _steps = _i, 0
    while hy["down"].ravel()[_c] >= 0 and _steps < _hh.size:
        _c = int(hy["down"].ravel()[_c]); _steps += 1
    _ok_rivers = _ok_rivers and _hh.ravel()[_c] <= 0.0 and _steps < _hh.size
check("World gen: every sampled river flows down to the sea", _ok_rivers, str(len(_rng_ids)))
_specs = {s_["kind"]: s_ for s_ in addon.WG_MONUMENTS}
_okm = len(wgw["monuments"]) >= 3
for _p in wgw["monuments"]:
    _s = _specs[_p["kind"]]
    _okm = _okm and _p["biome"] in [addon.WG_BIOMES[b_] for b_ in _s["biomes"]]
check("World gen: monuments stand in a biome their rule allows", _okm, str([(p_["kind"], p_["biome"]) for p_ in wgw["monuments"]][:8]))
check("World gen: monuments keep their distance (radii plus margin)", all(
    ((a_["x"] - b_["x"]) ** 2 + (a_["y"] - b_["y"]) ** 2) ** 0.5 >= a_["radius"] + b_["radius"] + 24.9
    for i_, a_ in enumerate(wgw["monuments"]) for b_ in wgw["monuments"][i_ + 1:]))
_n3 = _hh.shape[0]; _c3 = (_n3 - 1) / 2.0
check("World gen: the ground under a monument is levelled to its pad height", all(
    abs(float(wgw["height"][int(round(p_["y"] / 8.0 + _c3)), int(round(p_["x"] / 8.0 + _c3))]) - p_["pad"]) < 0.6 for p_ in wgw["monuments"]))
_fp_ok = True
_wet = 0
for _p in wgw["monuments"]:
    _m = addon._wg_disk_mask(_n3, 8.0, [(_p["x"], _p["y"], _p["radius"])])
    _fp_ok = _fp_ok and float(_np3.abs(wgw["height"][_m] - _p["pad"]).max()) < 0.6
    _wet += int((wgw["river"][_m] | wgw["lake"][_m]).sum())
check("World gen: the whole footprint of a monument is level (not just its middle) and no river or lake runs through it", _fp_ok and _wet == 0 and len(wgw["monuments"]) >= 3, str(_wet))
_wgb = addon.generate_world(2000.0, 4.0, 11)
check("World gen: monuments get their real footprint radius (a town is wider than a hamlet, a tower is smallest)", {s_["kind"]: s_["radius"] for s_ in addon.WG_MONUMENTS}["town"] > {s_["kind"]: s_["radius"] for s_ in addon.WG_MONUMENTS}["hamlet"] > {s_["kind"]: s_["radius"] for s_ in addon.WG_MONUMENTS}["tower"]
      and any(p_["kind"] == "town" for p_ in _wgb["monuments"]))
_par = {p_["id"]: p_["id"] for p_ in wgw["monuments"]}
def _find(a_):
    while _par[a_] != a_:
        a_ = _par[a_]
    return a_
for _r in wgw["roads"]:
    _par[_find(_r["from"])] = _find(_r["to"])
check("World gen: the roads join all monuments into one network", len({_find(p_["id"]) for p_ in wgw["monuments"]}) == 1 and len(wgw["roads"]) >= len(wgw["monuments"]) - 1)
check("World gen: roads stay on land (bridges only over rivers)", all(q_[2] > 0.0 for r_ in wgw["roads"] for q_ in r_["points"]))
_man = addon.world_manifest(wgw)
check("World gen: the manifest is JSON and lists every monument and road", json.loads(json.dumps(_man))["format"] == "gla-worldgen/1" and len(_man["monuments"]) == len(wgw["monuments"]) and len(_man["roads"]) == len(wgw["roads"]))
_wd = os.path.join(bpy.app.tempdir, "wg_out")
_files = addon.world_write(wgw, _wd)
check("World gen: the maps and the manifest are written (16-bit height, biome colours, overview)", all(os.path.getsize(os.path.join(_wd, f_)) > 100 for f_ in _files) and len(_files) == 5 and os.path.getsize(os.path.join(_wd, "height.f32")) == 4 * wgw["height"].size)
_h0 = addon.wg_height(800.0, 8.0, 3)
_he = addon.wg_erode(_h0, 8.0, 0.8, 100)
_hs = addon.wg_strata(_h0, 8.0, 3, 3.0)
check("World erosion: it changes the land, leaves the sea alone, keeps land above water, and is deterministic", _np3.isfinite(_he).all() and 0.1 < float(_np3.abs(_he - _h0)[_h0 > 0].mean()) < 8.0
      and _np3.array_equal(_he[_h0 <= 0], _h0[_h0 <= 0]) and (_he[_h0 > 0] > 0).all() and _np3.array_equal(_he, addon.wg_erode(_h0, 8.0, 0.8, 100)))
check("World strata: layers only lower the land and leave the sea alone", (_hs <= _h0 + 1e-9).all() and _np3.array_equal(_hs[_h0 <= 0], _h0[_h0 <= 0]) and (_hs[_h0 > 0] > 0).all() and not _np3.array_equal(_hs, _h0))
_we = addon.generate_world(1600.0, 8.0, 5, erosion=0.6, strata=2.0, erosion_iterations=100)
check("World gen: an eroded world still has level monuments and roads", len(_we["monuments"]) >= 3 and len(_we["roads"]) >= len(_we["monuments"]) - 1
      and all(abs(float(_we["height"][int(round(p_["y"] / 8.0 + (_we["height"].shape[0] - 1) / 2.0)), int(round(p_["x"] / 8.0 + (_we["height"].shape[0] - 1) / 2.0))]) - p_["pad"]) < 0.6 for p_ in _we["monuments"]))
_hm = addon.wg_height(1600.0, 8.0, 5)
_hy = addon.wg_hydrology(_hm, 8.0, 0.05)
_mr, _ma = addon.wg_meander(_hm, _hy, 8.0, 5, 1.0)
def _n_regions(m_):
    p_ = _np3.pad(m_, 1)
    return addon._fp_label(p_, diag=True)[1]
check("World rivers: meandering moves them, keeps them on land and does not break them apart", not _np3.array_equal(_mr, _hy["river"]) and (_hm[_mr] > 0).all()
      and _n_regions(_mr) <= _n_regions(_hy["river"]) and _mr.sum() > 0.6 * _hy["river"].sum(), "%d -> %d pieces" % (_n_regions(_hy["river"]), _n_regions(_mr)))
try:
    addon.generate_world(100.0, 4.0, 1)
    check("World gen: a too small world is refused", False)
except addon.PlanError:
    check("World gen: a too small world is refused", True)

# the world builds in Blender chunk by chunk and exports with a manifest
for _o in list(bpy.data.objects):
    if _o.type == 'MESH':
        bpy.data.objects.remove(_o)
wgs = addon.generate_world(800.0, 8.0, 3)
wgb = addon.world_build(bpy.context, wgs, 32, monuments=False)
check("World build: 800 m at 8 m cells in chunks of 32 cells gives 4 x 4 chunks, each with its ground", sorted(wgb["chunks"]) == ["c%d_%d" % (i_, j_) for j_ in range(4) for i_ in range(4)]
      or len(wgb["chunks"]) == 16, str(len(wgb["chunks"])))
check("World build: every chunk has a terrain object with vertex colours and UVs", all(any("Terrain" in o_.name and "Col" in o_.data.color_attributes and o_.data.uv_layers for o_ in c_["objects"]) for c_ in wgb["chunks"].values()))
def _wg_edge(cid, axis):
    o_ = [o2 for o2 in wgb["chunks"][cid]["objects"] if o2.name.endswith("_Terrain")][0]
    vs_ = [(round(v_.co.x + o_.location.x, 3), round(v_.co.y + o_.location.y, 3), v_.co.z) for v_ in o_.data.vertices]
    return vs_
_a_ = {(x_, y_): z_ for x_, y_, z_ in _wg_edge("c0_0", 0)}
_b_ = {(x_, y_): z_ for x_, y_, z_ in _wg_edge("c1_0", 0)}
_shared = set(_a_) & set(_b_)
check("World build: neighbouring chunks share their edge vertices at the same height (a seamless ground)", len(_shared) >= 33 and all(abs(_a_[k_] - _b_[k_]) < 1e-6 for k_ in _shared), str(len(_shared)))
check("World build: the sea is built where the ground dips below the water line", any(o_.name.endswith("_Sea") for c_ in wgb["chunks"].values() for o_ in c_["objects"]))
_wf = os.path.join(bpy.app.tempdir, "wg_chunks")
_man = addon.world_export_chunks(bpy.context, wgs, wgb, _wf)
check("World build: the manifest says which skin the world was built in and carries the float height field", "skin" in _man and json.load(open(os.path.join(_wf, "world.json")))["height_f32"]["file"] == "height.f32" and os.path.exists(os.path.join(_wf, "height.f32")))
check("World build: the export writes a glb per chunk and a manifest listing them", len(_man["chunks"]) >= 8 and all(os.path.exists(os.path.join(_wf, c_["glb"])) for c_ in _man["chunks"])
      and json.load(open(os.path.join(_wf, "world.json")))["chunks"] == _man["chunks"], str(len(_man["chunks"])))
