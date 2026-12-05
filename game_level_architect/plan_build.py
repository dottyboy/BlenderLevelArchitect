"""Building a plan or a generated world into the scene."""

import math
import random

import bpy

from . import styles as _styles
from .common import _set_input
from .styles import _ink_material
from .plan_format import (
    PLAN_CASTLE_PARAMS, PLAN_TOWER_PARAMS, PlanError, plan_clear_built, plan_default_params,
    plan_expand_layout, plan_list_ids, plan_node, plan_resolve, plan_shape_polygon, plan_validate,
    plan_write_to_blend,
)
from .plan_buildings import _PLAN_INSTANCING
from .water import _terrain_water_mesh, _water_material, _water_shader
from .cities import terrace_city_heightmap
from .world import WG_BIOME_COLORS, WG_MOUNTAIN, WG_OCEAN, _wg_mesh_from_arrays, plan_world
from .terrain import _plan_build_nodes


def world_build(context, w, chunk_cells=64, monuments=True, skin=""):
    """Builds a generated world in Blender, chunk by chunk (chunk_cells x res metres square, the chunks share their edge vertices so the ground is seamless): the ground
    with vertex colours from the biome map, the sea and each lake as depth-shaded water, river water, roads as ribbons on the ground, and every monument as its plan
    (levelled ground, styled by biome; skin 'ink' dresses everything in the ink look). Returns {"chunks": {"c<i>_<j>": {"objects": [...], "x", "y", "size", "monuments": [ids]}}}."""
    import numpy as np
    res, h, n = w["res"], w["height"], w["height"].shape[0]
    cx = (n - 1) / 2.0
    scene = context.scene
    saved_skin, saved_images = _styles._ACTIVE_SKIN, _styles._INK_IMAGES
    _styles._ACTIVE_SKIN = skin
    _styles._INK_IMAGES = skin == "ink"                              # ink pictures, so an exported glb carries the look
    try:
        if skin == "ink":
            mat_ground = _ink_material("terrain")
        else:                                                # the ground colour is the baked vertex colour: a Color Attribute node, which glTF exports as COLOR_0
            mat_ground = bpy.data.materials.get("LA_WorldGround")
            if mat_ground is None:
                mat_ground = bpy.data.materials.new("LA_WorldGround")
                mat_ground.use_nodes = True
                nt_ = mat_ground.node_tree
                bsdf_ = next(nd for nd in nt_.nodes if nd.type == 'BSDF_PRINCIPLED')
                vc_ = nt_.nodes.new("ShaderNodeVertexColor")
                vc_.layer_name = "Col"
                nt_.links.new(vc_.outputs["Color"], bsdf_.inputs["Base Color"])
                _set_input(bsdf_, "Roughness", 1.0)
                _set_input(bsdf_, "Specular IOR Level", 0.0)
        mat_sea, mat_river = _water_shader("LA_Lake", "lake"), _water_material()
        if skin == "ink":
            mat_road = _ink_material("rock")
        else:
            mat_road = bpy.data.materials.get("LA_Road")
            if mat_road is None:
                mat_road = bpy.data.materials.new("LA_Road")
                mat_road.use_nodes = True
                bsdf = next(nd for nd in mat_road.node_tree.nodes if nd.type == 'BSDF_PRINCIPLED')
                _set_input(bsdf, "Base Color", (0.42, 0.33, 0.22, 1.0))
                _set_input(bsdf, "Roughness", 1.0)
                mat_road.diffuse_color = (0.42, 0.33, 0.22, 1.0)
    finally:
        _styles._ACTIVE_SKIN, _styles._INK_IMAGES = saved_skin, saved_images
    pal = np.array(WG_BIOME_COLORS) ** 2.2
    if skin == "ink":                                            # paler, less saturated baked colours: the ink terrain reads green-dominance as stipple density
        pal = pal * 0.35 + 0.22
    rng = np.random.default_rng(w["seed"] + 3)
    k = int(chunk_cells)
    n_c = int(math.ceil((n - 1) / float(k)))
    chunks = {}
    coll = bpy.data.collections.new("World_%d" % w["seed"])
    scene.collection.children.link(coll)

    def new_obj(name, mesh, loc):
        o = bpy.data.objects.new(name, mesh)
        coll.objects.link(o)
        o.location = loc
        return o
    for cj in range(n_c):
        for ci in range(n_c):
            i0, j0 = ci * k, cj * k
            i1, j1 = min(i0 + k, n - 1), min(j0 + k, n - 1)
            sub = h[j0:j1 + 1, i0:i1 + 1]
            ny, nx = sub.shape[0] - 1, sub.shape[1] - 1
            x_c, y_c = ((i0 + i1) / 2.0 - cx) * res, ((j0 + j1) / 2.0 - cx) * res
            cid = "c%d_%d" % (ci, cj)
            info = {"objects": [], "x": x_c, "y": y_c, "size": k * res, "monuments": []}
            chunks[cid] = info
            xs = (np.arange(nx + 1) - nx / 2.0) * res
            ys = (np.arange(ny + 1) - ny / 2.0) * res
            X, Y = np.meshgrid(xs, ys)
            verts = np.stack([X, Y, sub], -1).reshape(-1, 3).tolist()
            idx = np.arange((ny + 1) * (nx + 1)).reshape(ny + 1, nx + 1)
            faces = np.stack([idx[:-1, :-1], idx[:-1, 1:], idx[1:, 1:], idx[1:, :-1]], -1).reshape(-1, 4).tolist()
            mesh = _wg_mesh_from_arrays("Terrain_" + cid, verts, faces)
            for poly in mesh.polygons:
                poly.use_smooth = True
            bsub = w["biome"][j0:j1 + 1, i0:i1 + 1]
            ssub = w["slope"][j0:j1 + 1, i0:i1 + 1]
            col = pal[bsub] * (0.88 + 0.24 * rng.random(bsub.shape))[..., None]
            rock = np.clip((ssub - 0.35) / 0.4, 0.0, 1.0)[..., None] * (bsub != WG_OCEAN)[..., None]
            col = col * (1.0 - rock) + pal[WG_MOUNTAIN] * rock
            attr = mesh.color_attributes.new("Col", 'FLOAT_COLOR', 'POINT')
            attr.data.foreach_set("color", np.concatenate([col, np.ones(col.shape[:2] + (1,))], -1).reshape(-1).astype(np.float32))
            uvl = mesh.uv_layers.new(name="UVMap")
            uv = [(v[0] / 8.0, v[1] / 8.0) for v in verts]
            uvl.data.foreach_set("uv", [c for lp in mesh.loops for c in uv[lp.vertex_index]])
            mesh.materials.append(mat_ground)
            info["objects"].append(new_obj("WG_%s_Terrain" % cid, mesh, (x_c, y_c, 0.0)))
            if (sub <= 0.7).any():
                wm = _terrain_water_mesh(sub, nx, ny, nx * res, ny * res, 0.0, "Sea_" + cid)
                if wm is not None:
                    wm.materials.append(mat_sea)
                    info["objects"].append(new_obj("WG_%s_Sea" % cid, wm, (x_c, y_c, 0.0)))
            lsub = w["lake_label"][j0:j1 + 1, i0:i1 + 1]
            for lk in sorted(set(np.unique(lsub).tolist()) - {0}):
                level = w["lake_levels"][lk - 1]
                masked = np.where(lsub == lk, sub, 1e3)
                wm = _terrain_water_mesh(masked, nx, ny, nx * res, ny * res, level, "Lake_%s_%d" % (cid, lk))
                if wm is not None:
                    wm.materials.append(mat_sea)
                    info["objects"].append(new_obj("WG_%s_Lake%d" % (cid, lk), wm, (x_c, y_c, 0.0)))
            rsub = w["river"][j0:j1 + 1, i0:i1 + 1] & (sub > 0.0)
            if rsub.any():
                rv, rf = [], []
                for (yy, xx) in zip(*np.nonzero(rsub)):
                    x0_, y0_, z_ = xs[xx] - res / 2.0, ys[yy] - res / 2.0, float(sub[yy, xx]) + 0.7
                    b0 = len(rv)
                    rv += [(x0_, y0_, z_), (x0_ + res, y0_, z_), (x0_ + res, y0_ + res, z_), (x0_, y0_ + res, z_)]
                    rf.append((b0, b0 + 1, b0 + 2, b0 + 3))
                rm = _wg_mesh_from_arrays("River_" + cid, rv, rf)
                rm.materials.append(mat_river)
                info["objects"].append(new_obj("WG_%s_River" % cid, rm, (x_c, y_c, 0.0)))
    # roads: a ribbon per segment, collected per chunk by the segment's middle
    road_geo = {}
    for road in w["roads"]:
        pts = road["points"]
        for a, b in zip(pts, pts[1:]):
            mx, my = (a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0
            ci_, cj_ = min(max(int((mx / res + cx) // k), 0), n_c - 1), min(max(int((my / res + cx) // k), 0), n_c - 1)
            dx, dy = b[0] - a[0], b[1] - a[1]
            ln = math.hypot(dx, dy)
            if ln < 1e-6:
                continue
            nx_, ny_ = -dy / ln * 2.6, dx / ln * 2.6
            road_geo.setdefault("c%d_%d" % (ci_, cj_), []).append([(a[0] + nx_, a[1] + ny_, a[2] + 0.18), (b[0] + nx_, b[1] + ny_, b[2] + 0.18), (b[0] - nx_, b[1] - ny_, b[2] + 0.18), (a[0] - nx_, a[1] - ny_, a[2] + 0.18)])
    for cid, quads in road_geo.items():
        info = chunks[cid]
        verts, faces = [], []
        for qd in quads:
            b0 = len(verts)
            verts += [(v[0] - info["x"], v[1] - info["y"], v[2]) for v in qd]
            faces.append((b0, b0 + 1, b0 + 2, b0 + 3))
        rm = _wg_mesh_from_arrays("Road_" + cid, verts, faces)
        rm.materials.append(mat_road)
        info["objects"].append(new_obj("WG_%s_Roads" % cid, rm, (info["x"], info["y"], 0.0)))
    # monuments: each is its plan, standing on its levelled ground, styled by biome
    if monuments:
        ids = set(plan_list_ids())
        styles = {"desert": "egyptian", "tundra": "alpine", "snow": "alpine", "mountain": "alpine"}
        for p in w["monuments"]:
            plan = plan_new_example(scene, p["plan"], ids)
            plan["id"] = "wg_" + p["id"]
            plan["transform"] = {"x": p["x"], "y": p["y"], "z": p["z"], "rot": float(rng.uniform(0.0, 360.0))}
            plan["style"] = "ink" if skin == "ink" else styles.get(p["biome"])
            if skin == "ink":
                plan["paper"] = {"castle": "grey", "fortress": "grey", "tower": "grey", "town": "grey", "hamlet": "old", "huts": "old", "farm": "old", "mansion": "old", "rock_city": "cream"}.get(p["kind"], "white")      # a paper for each kind of place
                plan["ink_textures"] = True
            plan_write_to_blend(scene, plan)
            plan_build(context, plan)
            ids.add(plan["id"])
            ci_, cj_ = min(max(int((p["x"] / res + cx) // k), 0), n_c - 1), min(max(int((p["y"] / res + cx) // k), 0), n_c - 1)
            chunks["c%d_%d" % (ci_, cj_)]["monuments"].append(plan["id"])
    return {"chunks": chunks, "collection": coll, "skin": skin}


def plan_build(context, root):
    """Validates and builds a plan tree. Returns {'built': [paths], 'skipped': [(path, why)], 'warnings': [...]}.
    Raises PlanError on validation errors or a builder failure. Rebuilding replaces the earlier result."""
    errors, warnings = plan_validate(root)
    if errors:
        raise PlanError("Plan has errors: " + "; ".join(errors))
    root, layout_warnings = plan_expand_layout(root)
    warnings = list(warnings) + layout_warnings
    resolved = plan_resolve(root)
    plan_clear_built(root["id"])
    built, skipped = [], []
    inst = (root.get("params") or {}).get("instancing")
    _PLAN_INSTANCING["variants"] = 4 if inst is True else (int(inst) if isinstance(inst, int) and not isinstance(inst, bool) and inst > 0 else 0)
    _PLAN_INSTANCING["cache"] = {}
    try:
        return _plan_build_nodes(context, root, resolved, built, skipped, warnings)
    finally:
        _PLAN_INSTANCING["variants"], _PLAN_INSTANCING["cache"] = 0, {}


def plan_new_example(scene, kind, existing_ids):
    """A starter plan at the 3D cursor: 'tower', 'castle', or 'grounds' (a compound holding a castle and a tower)."""
    def unique(base):
        n = 1
        while "%s_%d" % (base, n) in existing_ids:
            n += 1
        return "%s_%d" % (base, n)
    cx, cy, cz = scene.cursor.location
    transform = {"x": round(cx, 3), "y": round(cy, 3), "z": round(cz, 3), "rot": 0.0}
    if kind == 'TOWER':
        return plan_node(unique("tower"), "building", "tower", transform=transform,
                         params=plan_default_params(scene, PLAN_TOWER_PARAMS))
    if kind == 'FORTRESS':
        castle = plan_node("keep", "building", "keep", params={"size": 11.0, "wall_height": 7.0})
        half_w, half_d = scene.wfc_castle_width / 2 + 11.0, scene.wfc_castle_depth / 2 + 9.0
        return plan_node(
            unique("fortress"), "compound", "fortress", transform=transform,
            footprint=[[-half_w, -half_d], [half_w, -half_d], [half_w, half_d], [-half_w, half_d]],
            params={"fence": "stone", "fence_height": 3.6, "fence_thickness": 0.8, "gate_height": 3.4, "layout": [
                {"kind": "tower", "at": "corners", "params": {"radius": 2.8, "height": 9.0, "interior": False, "props": False,
                                                              "lights": False, "windows": 1}},
                {"kind": "house", "count": [1, 2], "near": "wall"},
            ]},
            anchors=[{"id": "gate", "kind": "gate", "pos": [0.0, -half_d, 0.0], "dir": 270.0, "width": 4.0, "level": 0}],
            children=[castle])
    if kind == 'TERRAIN':
        hamlet = plan_new_example(scene, 'HAMLET', set())
        hamlet.update(id="hamlet", transform={"x": 0.0, "y": 0.0, "z": 0.0, "rot": 0.0})
        hamlet["anchors"] = [{"id": "road", "kind": "road", "pos": [-26.0, -4.0, 0.0], "dir": 180.0, "width": 3.0, "level": 0}]
        farm = plan_new_example(scene, 'FARM', set())
        farm.update(id="farm", transform={"x": -72.0, "y": -48.0, "z": 0.0, "rot": 145.0})
        watch = plan_node("watch", "building", "tower", transform={"x": 62.0, "y": 44.0, "z": 0.0, "rot": 0.0},
                          params=plan_default_params(scene, PLAN_TOWER_PARAMS))
        path_ = plan_node("path", "block", "path", params={"from": "farm/gate", "to": "hamlet/road", "road_width": 3.0, "fill": []})
        return plan_node(unique("land"), "terrain", "terrain", transform=transform,
                         params={"biome": scene.wfc_plan_biome, "width": 240.0, "depth": 240.0},
                         children=[hamlet, farm, watch, path_])
    if kind == 'MANSION':
        return plan_node(unique("mansion"), "building", "mansion", transform=transform, params={})
    if kind == 'ROCK':
        return plan_node(unique("rock_city"), "building", "rock_city", transform=transform, params={})
    if kind == 'WORLD':
        world = plan_world(unique("world"), scene.wfc_plan_biome, (3, 3), 160.0, 2.0, random.randint(1, 996))
        world["transform"] = transform
        return world
    if kind == 'VILLA':
        return plan_node(unique("villa"), "building", "mansion", transform=transform,
                         params={"plan": "random", "plan_shape": "random", "plan_seed": random.randint(1, 99999), "floors": random.choice((2, 3)), "wing": float(random.choice((30, 36, 44)))})
    if kind == 'SWAN':
        return plan_node(unique("swan_castle"), "building", "swan_castle", transform=transform, params={})
    if kind == 'LAND':
        city = plan_node("city", "building", "terrace_city", transform={"x": 0.0, "y": 0.0, "z": 0.0, "rot": 0.0}, params={"palace": "castle"})
        return plan_node(unique("hill_land"), "terrain", "terrain", transform=transform,
                         params={"biome": "mountain", "width": 800.0, "depth": 800.0, "resolution": 4.0, "pad_margin": 40.0, "pad_mode": "terrain",
                                 "heightmap": {"image": terrace_city_heightmap(), "height": 130.0, "mix": 0.9}, "rivers": "none"},
                         children=[city])
    if kind in ('TERRACES', 'TWIN'):
        return plan_node(unique("terraces" if kind == 'TERRACES' else "twin_peaks"), "building", "terrace_city", transform=transform,
                         params={} if kind == 'TERRACES' else {"peaks": 2, "tiers": 4})
    if kind == 'CITY':
        shape = {"kind": "circle", "width": 250.0, "depth": 250.0, "seed": 5}
        n = len(plan_shape_polygon(shape))
        houses = lambda w_, extra=None: {"kind": "house", "weight": w_, "size": {"width": [6.0, 9.0], "depth": [5.0, 7.0], "floors": [1, 3]},
                                         "vary": {"brick_color": ["PLAIN", "OCHRE", "SLATE", "SAND", "ROSE"], "roof_color": ["TERRACOTTA", "SLATE"]}}
        centre = plan_node(
            "centre", "block", "market",
            params={"road_generator": {"kind": "ring", "radius": 34.0, "rings": 1, "spokes": 8, "segments": 24},
                    "shape": {"kind": "circle", "width": 84.0, "depth": 84.0, "seed": 5}, "road_width": 6.0, "lot_width": 9.0, "lot_depth": 12.0,
                    "infill": 1.0, "fill": [{"kind": "chapel", "weight": 2}, houses(5), {"kind": "stable", "weight": 1}]})
        east = plan_node(
            "east", "block", "craft_quarter", transform={"x": 76.0, "y": 0.0, "z": 0.0, "rot": 0.0},
            params={"road_generator": {"kind": "grid", "cols": 2, "rows": 3, "cell": 26.0}, "road_width": 5.0, "lot_width": 8.0, "lot_depth": 10.0,
                    "infill": 1.5, "fill": [houses(6), {"kind": "stable", "weight": 2}, {"kind": "barn", "weight": 1}]})
        west = plan_node(
            "west", "block", "old_town", transform={"x": -76.0, "y": 0.0, "z": 0.0, "rot": 0.0},
            params={"road_generator": {"kind": "organic", "cols": 2, "rows": 3, "cell": 26.0, "jitter": 0.2, "amplitude": 0.22},
                    "road_width": 4.0, "lot_width": 7.0, "lot_depth": 9.0, "infill": 1.5, "fill": [houses(8), {"kind": "chapel", "weight": 0.3}]})
        north = plan_node(
            "north", "block", "gardens", transform={"x": 0.0, "y": 84.0, "z": 0.0, "rot": 0.0},
            params={"road_generator": {"kind": "grid", "cols": 3, "rows": 1, "cell": 28.0}, "road_width": 4.0, "lot_width": 8.0, "lot_depth": 10.0,
                    "infill": 1.0, "fill": [houses(3), {"kind": "tree", "weight": 3, "params": {"height": 6.0}}]})
        south = plan_node(
            "south", "block", "harbour_road", transform={"x": 0.0, "y": -84.0, "z": 0.0, "rot": 0.0},
            params={"road_generator": {"kind": "grid", "cols": 3, "rows": 1, "cell": 28.0}, "road_width": 5.0, "lot_width": 9.0, "lot_depth": 10.0,
                    "infill": 1.0, "fill": [houses(5), {"kind": "barn", "weight": 2}, {"kind": "stable", "weight": 1}]})
        gate_roads = [plan_node("avenue_ns", "block", "road", params={
            "road_graph": {"nodes": {"a": [0.0, -132.0], "b": [0.0, 125.0]}, "edges": [["a", "b"]]}, "road_width": 7.0, "fill": []}),
            plan_node("avenue_ew", "block", "road", params={
                "road_graph": {"nodes": {"a": [-125.0, 0.0], "b": [138.0, 0.0]}, "edges": [["a", "b"]]}, "road_width": 7.0, "fill": []})]
        return plan_node(
            unique("city"), "compound", "city", transform=transform, params={
                "instancing": 4, "shape": shape, "fence": "stone", "fence_height": 6.0, "fence_thickness": 1.2, "gate_height": 4.6,
                "layout": [{"kind": "tower", "at": "corners", "every": max(1, n // 12),
                            "params": {"radius": 3.6, "height": 11.0, "interior": False, "props": False, "lights": False, "windows": 1}}]},
            anchors=[{"id": "gate", "kind": "gate", "pos": [0.0, -125.0, 0.0], "dir": 270.0, "width": 7.0, "level": 0},
                     {"id": "gate_east", "kind": "gate", "pos": [125.0, 0.0, 0.0], "dir": 0.0, "width": 7.0, "level": 0},
                     {"id": "gate_west", "kind": "gate", "pos": [-125.0, 0.0, 0.0], "dir": 180.0, "width": 7.0, "level": 0},
                     {"id": "gate_north", "kind": "gate", "pos": [0.0, 125.0, 0.0], "dir": 90.0, "width": 7.0, "level": 0}],
            children=[centre, east, west, north, south] + gate_roads)
    if kind == 'TOWN':
        shape = {"kind": "circle", "width": 136.0, "depth": 136.0, "seed": 11}
        n = len(plan_shape_polygon(shape))
        streets = plan_node(
            "streets", "block", "district",
            params={"road_generator": {"kind": "ring", "radius": 54.0, "rings": 2, "spokes": 6, "segments": 24, "wobble": 0.04},
                    "shape": {"kind": "circle", "width": 124.0, "depth": 124.0, "seed": 11}, "road_width": 5.0,
                    "lot_width": 7.0, "lot_depth": 9.0, "skip_chance": 0.1, "infill": 2.0,
                    "fill": [{"kind": "house", "weight": 8, "size": {"width": [6.0, 8.0], "depth": [5.0, 6.5], "floors": [1, 2]},
                              "vary": {"brick_color": ["PLAIN", "OCHRE", "SLATE", "SAND", "ROSE"], "roof_color": ["TERRACOTTA", "SLATE"]}},
                             {"kind": "chapel", "weight": 1}, {"kind": "stable", "weight": 1}]})
        gate_road = plan_node("gate_road", "block", "road", params={
            "road_graph": {"nodes": {"a": [0.0, -76.0], "b": [0.0, -40.0]}, "edges": [["a", "b"]]}, "road_width": 5.0, "fill": []})
        return plan_node(
            unique("town"), "compound", "town", transform=transform, params={
                "shape": shape, "fence": "stone", "fence_height": 5.0, "fence_thickness": 1.2, "gate_height": 4.0,
                "layout": [{"kind": "tower", "at": "corners", "every": max(1, n // 8),
                            "params": {"radius": 3.2, "height": 10.0, "interior": False, "props": False, "lights": False, "windows": 1}}]},
            anchors=[{"id": "gate", "kind": "gate", "pos": [0.0, -68.0, 0.0], "dir": 270.0, "width": 5.0, "level": 0}],
            children=[streets, gate_road])
    if kind == 'HUT':
        return plan_node(unique("hut"), "building", "hut", transform=transform, params={"construction": "timber"})
    if kind == 'HUTS':
        return plan_node(
            unique("huts"), "compound", "huts", transform=transform,
            footprint=[[-22.0, -16.0], [22.0, -16.0], [22.0, 16.0], [-22.0, 16.0]],
            params={"fence": "none", "layout": [
                {"kind": "hut", "count": 7, "near": "attach", "min_gap": 3.0,
                 "vary": {"construction": ["timber", "straw", "earth", "earthbag", "branch", "aircrete"],
                          "width": [3.0, 4.0, 5.0], "depth": [4.0, 5.0, 6.0, 8.0], "levels": [1, 1, 2, 3],
                          "basement": [0, 0, 1], "stilts": [0.0, 0.0, 1.2]}},
            ]})
    if kind == 'STREET':
        return plan_node(
            unique("street"), "block", "street", transform=transform,
            params={"road_graph": {"nodes": {"west": [-36.0, 0.0], "east": [36.0, 0.0]}, "edges": [["west", "east"]]},
                    "road_width": 5.0, "lot_width": 9.0, "lot_depth": 11.0, "skip_chance": 0.1,
                    "fill": [{"kind": "house", "weight": 5, "size": {"width": [6.0, 9.0], "depth": [5.0, 7.0], "floors": [1, 2]},
                              "vary": {"brick_color": ["PLAIN", "OCHRE", "SLATE", "SAND", "ROSE"], "roof_color": ["TERRACOTTA", "SLATE"]}},
                             {"kind": "stable", "weight": 1}, {"kind": "barn", "weight": 1}]})
    if kind == 'BLOCK':
        pts = {"sw": [-30, -30], "s": [0, -30], "se": [30, -30], "e": [30, 0], "ne": [30, 30], "n": [0, 30],
               "nw": [-30, 30], "w": [-30, 0], "c": [0, 0]}
        edges = [["sw", "s"], ["s", "se"], ["se", "e"], ["e", "ne"], ["ne", "n"], ["n", "nw"], ["nw", "w"], ["w", "sw"],
                 ["w", "c"], ["c", "e"], ["s", "c"], ["c", "n"]]
        return plan_node(
            unique("block"), "block", "district", transform=transform,
            params={"road_graph": {"nodes": pts, "edges": edges}, "road_width": 5.0, "lot_width": 8.0, "lot_depth": 10.0,
                    "skip_chance": 0.08,
                    "fill": [{"kind": "house", "weight": 6, "size": {"width": [6.0, 8.0], "depth": [5.0, 6.5], "floors": [1, 2]},
                              "vary": {"brick_color": ["PLAIN", "OCHRE", "SLATE", "SAND", "ROSE", "MOSS"], "roof_color": ["TERRACOTTA", "SLATE"]}},
                             {"kind": "stable", "weight": 1}]})
    if kind == 'FARM':
        return plan_node(
            unique("farm"), "compound", "farm", transform=transform,
            footprint=[[-22.0, -16.0], [22.0, -16.0], [22.0, 16.0], [-22.0, 16.0]],
            params={"fence": "wood", "fence_height": 1.3, "layout": [
                {"kind": "barn", "count": 1, "near": "wall"},
                {"kind": "house", "count": 1, "near": "wall"},
                {"kind": "stable", "count": [0, 1], "near": "wall"},
                {"kind": "well", "count": 1, "near": "ring", "ring": [0.0, 5.0]},
                {"kind": "haystack", "count": [1, 3], "near": "wall"},
                {"kind": "barrel", "count": [2, 4], "near": "wall", "min_gap": 0.6},
                {"kind": "crate", "count": [1, 3], "near": "wall", "min_gap": 0.6},
            ]},
            anchors=[{"id": "gate", "kind": "gate", "pos": [0.0, -16.0, 0.0], "dir": 270.0, "width": 4.0, "level": 0}])
    if kind == 'HAMLET':
        return plan_node(
            unique("hamlet"), "compound", "hamlet", transform=transform,
            footprint=[[26.0 * math.cos(2 * math.pi * i / 16), 26.0 * math.sin(2 * math.pi * i / 16)] for i in range(16)],
            params={"fence": "none", "layout": [
                {"kind": "chapel", "count": 1, "near": "ring", "ring": [10.0, 20.0], "min_gap": 3.0},   # the big one first
                {"kind": "house", "count": [5, 7], "near": "ring", "ring": [8.0, 19.0], "min_gap": 3.0,
                 "vary": {"brick_color": ["PLAIN", "OCHRE", "SAND", "SLATE"], "roof_color": ["TERRACOTTA", "SLATE"]}},
                {"kind": "tree", "count": [6, 10], "near": "ring", "ring": [19.0, 23.0], "min_gap": 0.5,
                 "vary": {"leaf": ["GREEN", "DARK", "AUTUMN"], "crown": ["CONE", "ROUND"]}, "params": {"height": 6.5}},
            ]},
            children=[plan_node("well", "building", "well")])
    if kind in ('HOUSE', 'CHAPEL', 'STABLE'):
        return plan_node(unique(kind.lower()), "building", kind.lower(), transform=transform, params={})
    castle = plan_node("castle", "building", "castle", params=plan_default_params(scene, PLAN_CASTLE_PARAMS))
    if kind == 'CASTLE':
        castle["id"] = unique("castle")
        castle["transform"] = transform
        return castle
    w = scene.wfc_castle_width
    watch = plan_node("watchtower", "building", "tower", transform={"x": w / 2 + 12.0, "y": 0.0, "z": 0.0, "rot": 0.0},
                      params=plan_default_params(scene, PLAN_TOWER_PARAMS))
    half_w, half_d = w / 2 + 20.0, scene.wfc_castle_depth / 2 + 15.0
    well = plan_node("well", "building", "well", transform={"x": -(w / 2 + 8.0), "y": -6.0, "z": 0.0, "rot": 0.0})
    grounds = plan_node(unique("grounds"), "compound", "castle_grounds", transform=transform,
                        footprint=[[-half_w, -half_d], [half_w, -half_d], [half_w, half_d], [-half_w, half_d]],
                        params={"fence": "stone", "layout": [
                            {"kind": "chapel", "count": 1, "near": "wall"},
                            {"kind": "stable", "count": [1, 2], "near": "wall"},
                            {"kind": "house", "count": [2, 4]},
                            {"kind": "tree", "count": 4, "near": "wall", "min_gap": 0.5, "vary": {"leaf": ["GREEN", "DARK"]}},
                        ]},
                        anchors=[{"id": "gate", "kind": "gate", "pos": [0.0, -half_d, 0.0], "dir": 270.0,
                                  "width": 4.0, "level": 0}],
                        children=[castle, watch, well])
    return grounds
