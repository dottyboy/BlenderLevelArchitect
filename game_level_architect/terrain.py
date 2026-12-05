"""Terrain for plans."""

import math
import os
import random

import bpy

from . import styles as _styles
from .common import _set_input, _set_prop
from .styles import (
    INK_PAPERS, WOOD_SOURCE_SLOT, _ink_material, _skin_ink, get_or_create_wood_material,
)
from .masonry import _TowerMesh
from .plan_format import (
    PLAN_BIOMES, PlanError, plan_child_seed, plan_fbm2, plan_footprint, plan_iter, plan_pick_style,
    plan_shape_polygon, plan_terrain_params,
)
from .plan_buildings import (
    LEAF_SOURCE_SLOT, _build_tree_mesh, _plan_adopt_objects, _plan_build_block,
    _plan_build_compound, _soup_box, get_or_create_leaf_material, plan_material_slots,
)
from .water import _chaikin, _terrain_water_mesh, _water_shader
from .world import PLAN_BIOME_RIVERS, PLAN_BUILDERS, PLAN_TERRAIN_SKIP_KINDS


def _np_poly_dist(X, Y, poly):
    """Signed distance from points to a polygon (negative inside), numpy arrays in, array out."""
    import numpy as np
    n = len(poly)
    d2 = np.full(X.shape, 1e18)
    inside = np.zeros(X.shape, dtype=bool)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        ex, ey = bx - ax, by - ay
        L2 = ex * ex + ey * ey
        if L2 > 1e-12:
            t = np.clip(((X - ax) * ex + (Y - ay) * ey) / L2, 0.0, 1.0)
            dx, dy = X - (ax + t * ex), Y - (ay + t * ey)
            d2 = np.minimum(d2, dx * dx + dy * dy)
        if ay != by:
            inside ^= ((ay > Y) != (by > Y)) & (X < ex * (Y - ay) / (by - ay) + ax)
    d = np.sqrt(d2)
    return np.where(inside, -d, d)


def _np_capsule_dist(X, Y, a, b, half, with_t=False):
    """Distance to a road segment's capsule (negative inside); with_t also returns the position along the segment."""
    import numpy as np
    ex, ey = b[0] - a[0], b[1] - a[1]
    L2 = max(ex * ex + ey * ey, 1e-12)
    t = np.clip(((X - a[0]) * ex + (Y - a[1]) * ey) / L2, 0.0, 1.0)
    d = np.sqrt((X - a[0] - t * ex) ** 2 + (Y - a[1] - t * ey) ** 2) - half
    return (d, t) if with_t else d


def _terrain_pads(root, resolved, tpath, with_owners=False):
    """What the terrain flattens under: [(kind, geometry, height)] in the terrain's own coordinates -- polygons for
    buildings and compounds, capsules along the roads of blocks. Nothing below a padded node is padded again."""
    tx, ty, tz, trot = resolved[tpath]["world"]
    c, s = math.cos(math.radians(-trot)), math.sin(math.radians(-trot))

    def to_local(x, y):
        dx, dy = x - tx, y - ty
        return (dx * c - dy * s, dx * s + dy * c)
    pads, done, owners = [], [], []
    for node, path in plan_iter(root):
        if path[:len(tpath)] != tpath or path == tpath or any(path[:len(d)] == d for d in done):
            continue
        if node.get("kind") in PLAN_TERRAIN_SKIP_KINDS or node.get("type") not in ("building", "compound", "block"):
            continue
        info = resolved[path]
        wx, wy, wz, wrot = info["world"]
        cr, sr = math.cos(math.radians(wrot)), math.sin(math.radians(wrot))
        height = wz - tz
        params = node.get("params") or {}
        graph = params.get("road_graph") if node["type"] == "block" else None
        if graph and graph.get("edges"):
            half = float(params.get("road_width", 5.0)) / 2.0 + (float(params.get("lot_depth", 10.0)) if params.get("fill") else 0.8)
            zs = graph.get("z") or {}
            for e in graph["edges"]:
                a_id, b_id = e[0], e[1]
                a, b = graph["nodes"][a_id], graph["nodes"][b_id]
                pa = to_local(wx + a[0] * cr - a[1] * sr, wy + a[0] * sr + a[1] * cr)
                pb = to_local(wx + b[0] * cr - b[1] * sr, wy + b[0] * sr + b[1] * cr)
                pads.append(("capsule", (pa, pb, half, height + zs.get(a_id, 0.0), height + zs.get(b_id, 0.0),
                                         float(params.get("road_width", 5.0)) / 2.0), 0.0))
                owners.append(path)
            done.append(path)
            continue
        fp = plan_footprint({**node, "style": plan_pick_style(info["style"], info["seed"])})
        if fp:
            pads.append(("poly", [to_local(wx + p[0] * cr - p[1] * sr, wy + p[0] * sr + p[1] * cr) for p in fp], height))
            owners.append(path)
            done.append(path)
    return (pads, owners) if with_owners else pads


def _terrain_retarget(root, resolved, tpath, pads, owners, sampler):
    """pad_mode "terrain": every pad takes the natural ground height where it stands, and the plans on it are lifted to match
    (their world z and that of everything below them; a road between two plans slopes between the ground heights at its ends)."""
    tz = resolved[tpath]["world"][2]
    nodes = {path: node for node, path in plan_iter(root)}
    groups = {}
    for i, owner in enumerate(owners):
        groups.setdefault(owner, []).append(i)
    new_pads = list(pads)
    for owner, idx in groups.items():
        node = nodes[owner]
        old_world = resolved[owner]["world"]
        params = node.get("params") or {}
        if pads[idx[0]][0] == "poly":
            pts = pads[idx[0]][1]
            h = sampler(sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts))[0]
            new_pads[idx[0]] = ("poly", pts, h)
            new_world_z = tz + h
        else:
            ends = [(pads[i][1][0], pads[i][1][1]) for i in idx]
            samples = [(sampler(*a)[0], sampler(*b)[0]) for a, b in ends]
            connection = bool(params.get("from") and params.get("to"))
            if connection:                      # one straight road from end to end: slope with the ground at its two ends
                h0, h1 = samples[0][0], samples[-1][1]
                new_world_z = tz + h0
                graph = node["params"]["road_graph"]
                graph["z"] = {"from": 0.0, "to": round(h1 - h0, 4)}
                for i, (a, b) in zip(idx, ends):
                    g = pads[i][1]
                    new_pads[i] = ("capsule", (g[0], g[1], g[2], h0, h1, g[5]), 0.0)
            else:                               # a street network lies flat at the mean ground height under its roads
                h = sum(a + b for a, b in samples) / (2.0 * len(samples))
                new_world_z = tz + h
                node["params"]["road_graph"].pop("z", None)
                for i in idx:
                    g = pads[i][1]
                    new_pads[i] = ("capsule", (g[0], g[1], g[2], h, h, g[5]), 0.0)
        dz = new_world_z - old_world[2]
        for path in list(resolved):
            if path[:len(owner)] == owner:
                x, y, z, rot = resolved[path]["world"]
                resolved[path] = {**resolved[path], "world": (x, y, z + dz, rot)}
    return new_pads


def _terrain_pad_weights(X, Y, pads, margin, inner=1.2, suppress=None):
    """(pad_w, pad_h) arrays: 1 inside a pad (and `inner` metres beyond), easing to 0 over `margin` metres; heights of
    overlapping pads are blended by weight."""
    import numpy as np
    wsum, hsum, wmax = np.zeros(X.shape), np.zeros(X.shape), np.zeros(X.shape)
    for kind, geom, height in pads:
        if kind == "poly":
            d = _np_poly_dist(X, Y, geom)
        else:
            d, along = _np_capsule_dist(X, Y, geom[0], geom[1], geom[2], with_t=True)
            height = geom[3] + (geom[4] - geom[3]) * along                 # a sloping path: linear between its ends
        t = np.clip((d - inner) / margin, 0.0, 1.0)
        w = 1.0 - t * t * (3.0 - 2.0 * t)
        if suppress is not None and kind == "capsule" and len(geom) == 6:
            w = w * (1.0 - suppress)                                 # a road gives way to a river (the bridge spans it)
        wsum += w
        hsum += w * height
        wmax = np.maximum(wmax, w)
    return wmax, np.where(wsum > 1e-9, hsum / np.maximum(wsum, 1e-9), 0.0)


def _terrain_ring(nx, ny):
    """Vertex ids around the edge of the grid, counter-clockwise (the skirt hangs from them)."""
    return (list(range(nx + 1)) + [j * (nx + 1) + nx for j in range(1, ny + 1)] +
            [ny * (nx + 1) + i for i in range(nx - 1, -1, -1)] + [j * (nx + 1) for j in range(ny - 1, 0, -1)])


def _terrain_arrays(tp, pads, river_pads=()):
    """Grid coordinates and the pad weight / height / edge arrays (rivers sit under plan pads in priority)."""
    import numpy as np
    w, d, res = tp["width"], tp["depth"], tp["resolution"]
    nx, ny = max(2, int(round(w / res))), max(2, int(round(d / res)))
    xs, ys = np.linspace(-w / 2.0, w / 2.0, nx + 1), np.linspace(-d / 2.0, d / 2.0, ny + 1)
    X, Y = np.meshgrid(xs, ys)
    X, Y = X.ravel(), Y.ravel()
    rw = rh = None
    if river_pads:
        rw, rh = _terrain_pad_weights(X, Y, river_pads, max(4.0, tp["river_bank"]), inner=0.0)
    pad_w, pad_h = _terrain_pad_weights(X, Y, pads, max(tp["pad_margin"], tp["amplitude"] * 0.9), inner=1.2 + 0.75 * res, suppress=rw)
    if river_pads:
        total = pad_w + (1.0 - pad_w) * rw
        pad_h = np.where(total > 1e-9, (pad_w * pad_h + (1.0 - pad_w) * rw * rh) / np.maximum(total, 1e-9), pad_h)
        pad_w = 1.0 - (1.0 - pad_w) * (1.0 - rw)
    edge = np.clip(np.sqrt((X / (w / 2.0)) ** 2 + (Y / (d / 2.0)) ** 2), 0.0, 1.5)
    hm = _terrain_heightmap(tp["heightmap"], X, Y, w, d) if tp.get("heightmap") else np.zeros(X.shape)
    return nx, ny, X, Y, pad_w, pad_h, edge, _terrain_masks(tp, X, Y), hm


def _terrain_masks(tp, X, Y):
    """One mask per extra biome: 0 where the terrain's own biome rules, 1 where that extra biome does (noise mask and/or polygons)."""
    import numpy as np
    masks = []
    for k, e in enumerate(tp.get("extras") or []):
        mask = np.zeros(X.shape)
        if e["noise"]:
            sc = e["scale"]
            seed = tp.get("noise_seed", 0) + 311 + 97 * k
            ox_, oy_ = tp.get("offset", (0.0, 0.0))
            n = np.array([plan_fbm2((x + ox_) / sc, (y + oy_) / sc, seed, 3) for x, y in zip(X.tolist(), Y.tolist())]) + e["bias"]
            n = 0.5 + (n - 0.5) * 2.2                     # fbm clusters near 0.5; stretch it so the biomes get comparable shares
            lo, hi = 0.5 - e["blend"], 0.5 + e["blend"]
            t = np.clip((n - lo) / (hi - lo), 0.0, 1.0)
            mask = t * t * (3.0 - 2.0 * t)
        for item in e["polygons"]:                        # inside a polygon the extra biome rules; it fades out over `blend` metres
            d = _np_poly_dist(X, Y, item["polygon"])
            t = np.clip(d / item["blend"], 0.0, 1.0)
            mask = np.maximum(mask, 1.0 - t * t * (3.0 - 2.0 * t))
        masks.append(mask)
    return masks


def _terrain_region(tp, X, Y):
    """The first extra biome's mask (all zero without one)."""
    import numpy as np
    masks = _terrain_masks(tp, X, Y)
    return masks[0] if masks else np.zeros(X.shape)


def _terrain_heightmap(hm, X, Y, w, d):
    """Heightmap values 0..1 at the grid points, bilinear, from a file or an image of the .blend (rows bottom-up = +y)."""
    import numpy as np
    img, loaded = None, False
    if hm.get("image"):
        img = bpy.data.images.get(hm["image"])
        if img is None:
            raise PlanError("params.heightmap.image: no image named %r in this file" % hm["image"])
    else:
        path = bpy.path.abspath(hm["file"])
        if not os.path.exists(path):
            raise PlanError("params.heightmap.file: %r does not exist" % hm["file"])
        try:
            known = {os.path.normpath(bpy.path.abspath(i.filepath)) for i in bpy.data.images if i.filepath}
            img = bpy.data.images.load(path, check_existing=True)
            loaded = os.path.normpath(path) not in known              # only drop what we loaded ourselves
        except RuntimeError as exc:
            raise PlanError("params.heightmap.file: cannot read %r (%s)" % (hm["file"], exc))
        _set_prop(img.colorspace_settings, 'name', 'Non-Color')
    iw, ih = img.size
    if iw < 2 or ih < 2:
        raise PlanError("the heightmap image is empty")
    px = np.empty(iw * ih * img.channels, dtype=np.float32)
    img.pixels.foreach_get(px)
    arr = px.reshape(ih, iw, img.channels)
    grey = arr[..., :3].mean(axis=2) if img.channels >= 3 else arr[..., 0]
    if loaded:
        bpy.data.images.remove(img)
    fx = np.clip((X / w + 0.5) * (iw - 1), 0, iw - 1 - 1e-6)
    fy = np.clip((Y / d + 0.5) * (ih - 1), 0, ih - 1 - 1e-6)
    i, j = fx.astype(int), fy.astype(int)
    u, v = fx - i, fy - j
    vals = (grey[j, i] * (1 - u) + grey[j, i + 1] * u) * (1 - v) + (grey[j + 1, i] * (1 - u) + grey[j + 1, i + 1] * u) * v
    lo, hi = float(grey.min()), float(grey.max())
    vals = (vals - lo) / (hi - lo) if hi - lo > 1e-6 else np.zeros_like(vals)
    return 1.0 - vals if hm.get("invert") else vals


def _terrain_write_attributes(mesh, nx, ny, pad_w, pad_h, edge, masks, hm):
    import numpy as np
    ring_idx = np.array(_terrain_ring(nx, ny))
    k, n_top = len(ring_idx), (nx + 1) * (ny + 1)
    # skirt: 0 on the sheet, a hair above 0 on the ring that carries the skirt colour, 1 on the ring that drops away
    named_arrays = [("pad_h", pad_h), ("pad_w", pad_w), ("edge", edge), ("hm", hm), ("skirt", None)]
    named_arrays += [("region" if k == 0 else "region_%d" % (k + 1), m_) for k, m_ in enumerate(masks)]
    for attr, top in named_arrays:
        a = mesh.attributes.get(attr) or mesh.attributes.new(attr, 'FLOAT', 'POINT')
        if top is None:
            keep = np.ones(k)                                      # the skirt of a side that is not listed in `gla_skirt_sides` (the inner side of a chunk) stays flat
            sides = mesh.get("gla_skirt_sides", "nsew")
            if sides != "nsew":
                xs_ = np.array([mesh.vertices[n_top + q].co.x for q in range(k)])
                ys_ = np.array([mesh.vertices[n_top + q].co.y for q in range(k)])
                hx_, hy_ = max(abs(xs_).max(), 1e-9), max(abs(ys_).max(), 1e-9)
                for side, mask_ in (("e", xs_ > hx_ - 1e-3), ("w", xs_ < -hx_ + 1e-3), ("n", ys_ > hy_ - 1e-3), ("s", ys_ < -hy_ + 1e-3)):
                    if side not in sides:
                        keep[mask_] = 0.0
            vals = np.concatenate([np.zeros(n_top), 0.002 * keep, keep])
        else:
            vals = np.concatenate([top, top[ring_idx], top[ring_idx]])
        a.data.foreach_set("value", vals.astype(np.float32))


def _terrain_grid_mesh(tp, pads, name):
    """The ground sheet: (nx+1)*(ny+1) vertices at z = 0 plus two skirt rings, with the four attributes."""
    nx, ny, X, Y, pad_w, pad_h, edge, masks, hm = _terrain_arrays(tp, pads)
    ring = _terrain_ring(nx, ny)
    n_top = (nx + 1) * (ny + 1)
    verts = ([(float(x), float(y), 0.0) for x, y in zip(X, Y)] + [(float(X[v]), float(Y[v]), 0.0) for v in ring]
             + [(float(X[v]), float(Y[v]), 0.0) for v in ring])
    faces = [(j * (nx + 1) + i, j * (nx + 1) + i + 1, (j + 1) * (nx + 1) + i + 1, (j + 1) * (nx + 1) + i)
             for j in range(ny) for i in range(nx)]
    k = len(ring)
    faces += [(n_top + q, n_top + k + q, n_top + k + (q + 1) % k, n_top + (q + 1) % k) for q in range(k)]
    mesh = bpy.data.meshes.new(name + "_Mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    mesh["gla_skirt_sides"] = tp.get("skirt_sides", "nsew")
    for poly in mesh.polygons:
        poly.use_smooth = True
    uvl = mesh.uv_layers.new(name="UVMap")                          # planar, one repeat per 8 m: image-textured (exportable) ground materials need it
    xy = [(v[0] / 8.0, v[1] / 8.0) for v in verts]
    uvl.data.foreach_set("uv", [c for loop in mesh.loops for c in xy[loop.vertex_index]])
    _terrain_write_attributes(mesh, nx, ny, pad_w, pad_h, edge, masks, hm)
    return mesh, (nx, ny)


def _terrain_river_paths(tp, pads, seed):
    """The rivers to cut: explicit paths, or (auto) meandering ones from one side to the other that keep clear of the pads."""
    import numpy as np
    spec_n = PLAN_BIOME_RIVERS.get(tp["biome"], 0)
    if isinstance(tp["rivers"], list):
        return [{"path": _chaikin(r["path"]), "width": float(r.get("width", 6.0))} for r in tp["rivers"]]
    if tp["rivers"] == "none" or not spec_n:
        return []
    rng = random.Random(seed + 4242)
    w, d = tp["width"], tp["depth"]
    best, best_clear = None, -1e9
    for attempt in range(8):
        x0 = rng.uniform(-w * 0.38, w * 0.38)
        wob = rng.uniform(18.0, 40.0)
        phase = rng.uniform(0, 100)
        pts = [(max(-w / 2 + 3, min(w / 2 - 3, x0 + (plan_fbm2(y / 70.0 + phase, 0.5, seed, 3) - 0.5) * 2 * wob * 2.0 + math.sin(y / 38.0 + phase) * wob * 0.6)), y)
               for y in np.arange(-d / 2.0, d / 2.0 + 0.1, 10.0)]
        px, py = np.array([q[0] for q in pts]), np.array([q[1] for q in pts])
        clear = 1e9
        for k, g, _h in pads:
            dist = _np_poly_dist(px, py, g) if k == "poly" else _np_capsule_dist(px, py, g[0], g[1], g[2])
            clear = min(clear, float(dist.min()))
        if clear > best_clear:
            best, best_clear = pts, clear
    return [{"path": _chaikin(best), "width": 7.0}]


def _terrain_bridges(pads, rivers):
    """[(start, end, z_start, z_end, half_width)] for every stretch where a block's road crosses a river (terrain coordinates)."""
    import numpy as np
    out = []
    for kind, g, _h in pads:
        if kind != "capsule" or len(g) != 6:
            continue
        a, b, _half, ha, hb, road_half = g
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if length < 1.0:
            continue
        n = int(length / 0.5) + 1
        t = np.linspace(0.0, 1.0, n)
        X, Y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        inside = np.zeros(n, dtype=bool)
        for river in rivers:
            pts = river["pts"]
            for q in range(len(pts) - 1):
                inside |= _np_capsule_dist(X, Y, pts[q], pts[q + 1], river["width"] / 2.0 + 0.5) < 0.0
        i = 0
        while i < n:
            if inside[i]:
                j = i
                while j + 1 < n and inside[j + 1]:
                    j += 1
                t0 = max(0.0, (t[i] * length - 3.0) / length)
                t1 = min(1.0, (t[j] * length + 3.0) / length)
                out.append(((a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0), (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1),
                            ha + (hb - ha) * t0, ha + (hb - ha) * t1, road_half))
                i = j + 1
            else:
                i += 1
    return out


def _build_bridge_mesh(spans):
    """A stone deck with low parapets for each crossing: boxes laid along the road (local coordinates)."""
    soup = _TowerMesh()
    for (a, b, za, zb, half) in spans:
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        rot = math.atan2(b[1] - a[1], b[0] - a[0])
        z0 = min(za, zb)
        piece = _TowerMesh()
        thick = 0.5 + abs(zb - za)
        _soup_box(piece, L / 2.0, 0.0, -0.5, L, 2 * half + 0.6, thick, 1)
        for side in (1.0, -1.0):
            _soup_box(piece, L / 2.0, side * (half + 0.15), thick - 0.5, L, 0.3, 0.9, 0)
        for end in (0.0, L):
            for side in (1.0, -1.0):
                _soup_box(piece, end, side * (half + 0.15), thick - 0.5, 0.5, 0.5, 1.1, 1)
        soup.append(piece, rot=rot, offset=(a[0], a[1], z0))
    return soup


def _terrain_river_profile(path, sampler, sea):
    """Bed heights along the path: the terrain's own height, forced never to rise downstream (the water must run downhill),
    then eased and lowered a little so the bed sits in a channel."""
    pts = [(float(x), float(y)) for x, y in path]
    if pts[0][1] > pts[-1][1]:
        pts.reverse()
    hs = [sampler(x, y)[0] for x, y in pts]
    low = []
    for h in hs:
        low.append(min(h, low[-1]) if low else h)
    for _ in range(3):
        low = [low[0]] + [(low[i - 1] + 2 * low[i] + low[i + 1]) / 4.0 for i in range(1, len(low) - 1)] + [low[-1]]
        for i in range(1, len(low)):
            low[i] = min(low[i], low[i - 1])
    return pts, [h - 0.9 for h in low]


def _gn_in(node, name, kind=None):
    for s in node.inputs:
        if s.name == name and s.enabled and (kind is None or s.type == kind):
            return s
    raise KeyError("%s has no enabled input %r" % (node.bl_idname, name))


def _terrain_node_group(name, tp):
    """The Geometry Nodes tree of one terrain (biome colours baked in, shape numbers exposed as inputs)."""
    spec = PLAN_BIOMES[tp["biome"]]
    lin = lambda rgb: tuple(c ** 2.2 for c in rgb)                  # the palettes below are written as sRGB-ish values
    g = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    iface = g.interface
    iface.new_socket(name="Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    iface.new_socket(name="Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    for label, default, lo, hi in (("Amplitude", tp["amplitude"], 0.0, 200.0), ("Feature Size", tp["feature_size"], 5.0, 600.0),
                                   ("Detail", tp["detail"], 0.0, 12.0), ("Roughness", tp["roughness"], 0.0, 1.0),
                                   ("Seed", float(tp["noise_seed"]), 0.0, 10000.0), ("Base", tp["base"], -100.0, 100.0),
                                   ("Sea Level", tp["sea_level"], -200.0, 200.0), ("Island", tp["island"], 0.0, 1.0),
                                   ("Skirt Depth", max([tp["amplitude"]] + [e["amplitude"] for e in tp["extras"]]
                                                       + [tp["heightmap"]["height"] * tp["heightmap"]["mix"] if tp["heightmap"] else 0.0]) * 1.5 + 8.0, 0.0, 800.0),
                                   ("Ridged", tp["ridged"], 0.0, 1.0), ("Warp", tp["warp"], 0.0, 300.0), ("Sharp", tp["sharp"], 0.5, 3.0),
                                   ("Offset X", tp["offset"][0], -1e6, 1e6), ("Offset Y", tp["offset"][1], -1e6, 1e6),
                                   ("Heightmap Height", tp["heightmap"]["height"] if tp["heightmap"] else 0.0, 0.0, 500.0),
                                   ("Heightmap Mix", tp["heightmap"]["mix"] if tp["heightmap"] else 0.0, 0.0, 1.0)) + tuple(
            item for k, e in enumerate(tp["extras"]) for item in (
                ("Amplitude " + "BCD"[k], e["amplitude"], 0.0, 200.0), ("Feature Size " + "BCD"[k], e["feature"], 5.0, 600.0),
                ("Base " + "BCD"[k], e["base"], -100.0, 100.0), ("Sea Level " + "BCD"[k], e["sea"], -200.0, 200.0))):
        sock = iface.new_socket(name=label, in_out='INPUT', socket_type='NodeSocketFloat')
        sock.default_value = default
        _set_prop(sock, 'min_value', lo)
        _set_prop(sock, 'max_value', hi)
    nodes, links = g.nodes, g.links
    gin = nodes.new("NodeGroupInput")
    gout = nodes.new("NodeGroupOutput")
    gin.location, gout.location = (-1500, 0), (1900, 0)

    def math_(op, a=None, b=None, x=0, y=0):
        n = nodes.new("ShaderNodeMath")
        n.operation = op
        n.location = (x, y)
        for idx, v in ((0, a), (1, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[idx].default_value = float(v)
            else:
                links.new(v, n.inputs[idx])
        return n.outputs[0]

    def named(attr, x, y):
        n = nodes.new("GeometryNodeInputNamedAttribute")
        n.data_type = 'FLOAT'
        n.location = (x, y)
        _set_input(n, "Name", attr)
        return n.outputs["Attribute"]

    def map_range(value, lo, hi, x, y, smooth=False, clamp=True):
        n = nodes.new("ShaderNodeMapRange")
        n.location = (x, y)
        n.clamp = clamp
        if smooth:
            _set_prop(n, 'interpolation_type', 'SMOOTHSTEP')
        for key, v in (("Value", value), ("From Min", lo), ("From Max", hi)):
            sock = _gn_in(n, key, 'VALUE')
            if isinstance(v, (int, float)):
                sock.default_value = float(v)
            else:
                links.new(v, sock)
        _gn_in(n, "To Min", 'VALUE').default_value = 0.0
        _gn_in(n, "To Max", 'VALUE').default_value = 1.0
        return n.outputs["Result"]

    def mix(factor, a, b, x, y):
        n = nodes.new("ShaderNodeMix")
        n.data_type = 'RGBA'
        n.location = (x, y)
        links.new(factor, _gn_in(n, "Factor", 'VALUE'))
        for key, v in (("A", a), ("B", b)):
            sock = _gn_in(n, key, 'RGBA')
            if isinstance(v, tuple):
                sock.default_value = (*v, 1.0)
            else:
                links.new(v, sock)
        return n.outputs["Result"]

    regs = [named("region" if k == 0 else "region_%d" % (k + 1), -1700, 600 - 60 * k) for k in range(len(tp["extras"]))]

    def chain(name, y):                       # the terrain's own number, pulled toward each extra biome's where its mask is 1
        v = gin.outputs[name]
        for k, reg in enumerate(regs):
            other_ = gin.outputs["%s %s" % (name, "BCD"[k])]
            v = math_('ADD', v, math_('MULTIPLY', math_('SUBTRACT', other_, v, -1500 + 300 * k, y), reg, -1400 + 300 * k, y), -1300 + 300 * k, y)
        return v
    amp = chain("Amplitude", 450)
    feat = chain("Feature Size", 350)
    base_l = chain("Base", 250)
    sea_l = chain("Sea Level", 150)
    region = None
    for reg in regs:                           # how much any extra biome rules here
        region = reg if region is None else math_('MAXIMUM', region, reg, -1100, 700)
    pos0 = nodes.new("GeometryNodeInputPosition")
    pos0.location = (-1500, 300)
    offv = nodes.new("ShaderNodeCombineXYZ")                  # the noise is read at the world position (the sheet's position plus its offset), so chunks of a world join up
    offv.location = (-1500, 450)
    links.new(gin.outputs["Offset X"], offv.inputs["X"])
    links.new(gin.outputs["Offset Y"], offv.inputs["Y"])
    pos = nodes.new("ShaderNodeVectorMath")
    pos.operation = 'ADD'
    pos.location = (-1300, 300)
    links.new(pos0.outputs["Position"], pos.inputs[0])
    links.new(offv.outputs["Vector"], pos.inputs[1])
    inv = math_('DIVIDE', 1.0, feat, -1300, 150)
    noise = nodes.new("ShaderNodeTexNoise")
    noise.noise_dimensions = '4D'
    noise.location = (-1100, 250)
    _set_prop(noise, 'normalize', True)
    if tp["warp"] > 0.0:                      # domain warp: the noise is read at a position pushed about by a slower vector noise
        wn = nodes.new("ShaderNodeTexNoise")
        wn.noise_dimensions = '3D'
        wn.location = (-1300, 520)
        links.new(pos.outputs["Vector"], wn.inputs["Vector"])
        links.new(math_('DIVIDE', 1.0, math_('MULTIPLY', feat, 1.7, -1450, 120), -1450, 80), wn.inputs["Scale"])
        wn.inputs["Detail"].default_value = 2.0
        wc = nodes.new("ShaderNodeVectorMath")
        wc.operation = 'SUBTRACT'
        wc.location = (-1200, 520)
        links.new(wn.outputs["Color"], wc.inputs[0])
        wc.inputs[1].default_value = (0.5, 0.5, 0.5)
        ws = nodes.new("ShaderNodeVectorMath")
        ws.operation = 'SCALE'
        ws.location = (-1100, 520)
        links.new(wc.outputs["Vector"], ws.inputs[0])
        links.new(gin.outputs["Warp"], ws.inputs["Scale"])
        wp = nodes.new("ShaderNodeVectorMath")
        wp.operation = 'ADD'
        wp.location = (-1000, 520)
        links.new(pos.outputs["Vector"], wp.inputs[0])
        links.new(ws.outputs["Vector"], wp.inputs[1])
        links.new(wp.outputs["Vector"], noise.inputs["Vector"])
    else:
        links.new(pos.outputs["Vector"], noise.inputs["Vector"])
    links.new(gin.outputs["Seed"], noise.inputs["W"])
    links.new(inv, noise.inputs["Scale"])
    links.new(gin.outputs["Detail"], noise.inputs["Detail"])
    links.new(gin.outputs["Roughness"], noise.inputs["Roughness"])
    if tp["sharp"] != 1.0:                    # raise the noise to a power: broad low ground, narrower high crests
        raised = math_('POWER', noise.outputs["Fac"], gin.outputs["Sharp"], -1000, 330)
        smooth_c = math_('MULTIPLY', math_('SUBTRACT', raised, math_('POWER', 0.5, gin.outputs["Sharp"], -1000, 250), -900, 330), 1.0 / (tp["sharp"] * 0.5 ** (tp["sharp"] - 1.0)), -800, 330)
    else:
        smooth_c = math_('SUBTRACT', noise.outputs["Fac"], 0.5, -900, 330)
    crest = math_('SUBTRACT', math_('SUBTRACT', 1.0, math_('MULTIPLY', math_('ABSOLUTE', smooth_c, None, -1000, 420), 2.6, -900, 420), -800, 420), 0.85, -700, 420)
    centred = math_('ADD', smooth_c, math_('MULTIPLY', math_('SUBTRACT', crest, smooth_c, -700, 330), gin.outputs["Ridged"], -600, 330), -600, 250)
    doubled = math_('MULTIPLY', centred, 6.0, -750, 250)
    scaled = math_('MULTIPLY', doubled, amp, -600, 250)
    noisy = math_('ADD', scaled, base_l, -450, 250)
    hm_attr = named("hm", -600, 520)
    hm_h = math_('ADD', math_('MULTIPLY', hm_attr, gin.outputs["Heightmap Height"], -450, 520), base_l, -300, 520)
    based = math_('ADD', math_('MULTIPLY', noisy, math_('SUBTRACT', 1.0, gin.outputs["Heightmap Mix"], -450, 400), -300, 400),
                  math_('MULTIPLY', hm_h, gin.outputs["Heightmap Mix"], -150, 520), -100, 450)
    edge_t = map_range(named("edge", -900, -50), 0.45, 1.0, -750, -50, smooth=True)
    drop = math_('MULTIPLY', math_('MULTIPLY', edge_t, gin.outputs["Island"], -600, -50), gin.outputs["Skirt Depth"], -450, -50)
    low_ = math_('SUBTRACT', based, drop, -300, 200)
    # inside a second biome the ground never dips below the first biome's water line (no flooded mountain valleys)
    if region is not None:
        floored = math_('MAXIMUM', low_, math_('ADD', gin.outputs["Sea Level"], 0.4, -300, 330), -150, 300)
        rolling = math_('ADD', low_, math_('MULTIPLY', math_('SUBTRACT', floored, low_, -150, 250), region, 0, 250), 100, 250)
    else:
        rolling = low_
    pad_h, pad_w = named("pad_h", -450, -250), named("pad_w", -450, -400)
    blended = math_('ADD', rolling, math_('MULTIPLY', math_('SUBTRACT', pad_h, rolling, -300, -250), pad_w, -150, -250), -0, 100)
    skirt = named("skirt", -300, -550)
    final = math_('SUBTRACT', blended, math_('MULTIPLY', skirt, gin.outputs["Skirt Depth"], -150, -550), 150, 0)
    offset = nodes.new("ShaderNodeCombineXYZ")
    offset.location = (300, 0)
    links.new(final, offset.inputs["Z"])
    setpos = nodes.new("GeometryNodeSetPosition")
    setpos.location = (500, 100)
    links.new(gin.outputs["Geometry"], setpos.inputs["Geometry"])
    links.new(offset.outputs["Vector"], setpos.inputs["Offset"])
    # Colours: altitude ramp -> rock on steep faces -> trodden earth under plans -> dark skirt.
    lo = math_('SUBTRACT', sea_l, 1.0, 150, -300)
    colour_range = math_('MAXIMUM', amp, math_('MULTIPLY', gin.outputs["Heightmap Height"], gin.outputs["Heightmap Mix"], -150, -500), -100, -420)
    hi = math_('ADD', math_('ADD', math_('MULTIPLY', colour_range, 1.6, 0, -420), sea_l, 150, -420), 1.0, 300, -420)
    t = map_range(blended, lo, hi, 450, -300)
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.location = (650, -300)
    els = ramp.color_ramp.elements
    stops = spec["ramp"]
    els[0].position, els[0].color = stops[0][0], (*lin(stops[0][1]), 1.0)
    els[1].position, els[1].color = stops[-1][0], (*lin(stops[-1][1]), 1.0)
    for pos_, rgb in stops[1:-1]:
        e = els.new(pos_)
        e.color = (*lin(rgb), 1.0)
    links.new(t, ramp.inputs["Fac"])
    ground = ramp.outputs["Color"]
    rock, earth = lin(spec["rock"]), lin(spec["earth"])
    for k, e in enumerate(tp["extras"]):
        spec_b = PLAN_BIOMES[e["biome"]]
        ramp_b = nodes.new("ShaderNodeValToRGB")
        ramp_b.location = (650, -900 - 300 * k)
        els_b = ramp_b.color_ramp.elements
        stops_b = spec_b["ramp"]
        els_b[0].position, els_b[0].color = stops_b[0][0], (*lin(stops_b[0][1]), 1.0)
        els_b[1].position, els_b[1].color = stops_b[-1][0], (*lin(stops_b[-1][1]), 1.0)
        for pos_, rgb in stops_b[1:-1]:
            e_ = els_b.new(pos_)
            e_.color = (*lin(rgb), 1.0)
        links.new(t, ramp_b.inputs["Fac"])
        ground = mix(regs[k], ground, ramp_b.outputs["Color"], 900 + 250 * k, -300)
        rock = mix(regs[k], rock, lin(spec_b["rock"]), 900 + 250 * k, -700)
        earth = mix(regs[k], earth, lin(spec_b["earth"]), 900 + 250 * k, -800)
    normal = nodes.new("GeometryNodeInputNormal")
    normal.location = (500, -600)
    sep = nodes.new("ShaderNodeSeparateXYZ")
    sep.location = (650, -600)
    links.new(normal.outputs["Normal"], sep.inputs["Vector"])
    slope = map_range(math_('SUBTRACT', 1.0, sep.outputs["Z"], 800, -600), 0.1, 0.34, 950, -600)
    col1 = mix(slope, ground, rock, 1100, -300)
    col2 = mix(math_('MULTIPLY', pad_w, 0.85, 1100, -450), col1, earth, 1300, -300)
    col3 = mix(math_('MINIMUM', math_('MULTIPLY', skirt, 500.0, 1300, -700), 1.0, 1450, -700), col2, lin((0.16, 0.11, 0.07)), 1500, -300)
    store = nodes.new("GeometryNodeStoreNamedAttribute")
    store.data_type = 'FLOAT_COLOR'
    store.domain = 'POINT'
    store.location = (1700, 0)
    _set_input(store, "Name", "Col")
    links.new(setpos.outputs["Geometry"], store.inputs["Geometry"])
    links.new(col3, _gn_in(store, "Value", 'RGBA'))
    links.new(store.outputs["Geometry"], gout.inputs["Geometry"])
    return g


def _terrain_material(name):
    if _skin_ink():
        return _ink_material("terrain")
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    attr = nt.nodes.new("ShaderNodeAttribute")
    attr.attribute_name = "Col"
    _set_prop(attr, 'attribute_type', 'GEOMETRY')
    attr.location = (-300, 200)
    # ground detail made in the shader (no geometry, nothing the walk checks can see): the baked colour is multiplied by two noises
    # (patches of ~6 m and grain of ~0.5 m, a little lighter or darker and a little warmer or cooler) and a fine noise bumps the normal
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-900, 0)

    def noise(scale, detail, rough, x, y):
        n = nt.nodes.new("ShaderNodeTexNoise")
        n.location = (x, y)
        n.inputs["Scale"].default_value, n.inputs["Detail"].default_value, n.inputs["Roughness"].default_value = scale, detail, rough
        nt.links.new(tc.outputs["Object"], n.inputs["Vector"])
        return n

    def mix_(blend, fac, a_out, b_val, x, y):
        m = nt.nodes.new("ShaderNodeMix")
        m.data_type, m.blend_type = 'RGBA', blend
        m.location = (x, y)
        m.inputs[0].default_value = fac
        if b_val is not None:
            m.inputs[7].default_value = b_val
        nt.links.new(a_out, m.inputs[6])
        return m
    patches = noise(0.16, 5.0, 0.6, -700, 300)
    grain = noise(2.0, 6.0, 0.55, -700, 100)
    tint = noise(0.05, 3.0, 0.5, -700, -100)
    m1 = mix_('OVERLAY', 0.55, attr.outputs["Color"], None, -450, 300)
    nt.links.new(patches.outputs["Fac"], m1.inputs[7])
    m2 = mix_('OVERLAY', 0.28, m1.outputs[2], None, -250, 300)
    nt.links.new(grain.outputs["Fac"], m2.inputs[7])
    m3 = mix_('SOFT_LIGHT', 0.35, m2.outputs[2], None, -50, 300)
    nt.links.new(tint.outputs["Fac"], m3.inputs[7])
    nt.links.new(m3.outputs[2], bsdf.inputs["Base Color"])
    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-250, -100)
    bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = 0.35, 0.3
    nt.links.new(grain.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    _set_input(bsdf, "Roughness", 1.0)
    _set_input(bsdf, "Specular IOR Level", 0.05)
    mat.diffuse_color = (0.3, 0.38, 0.2, 1.0)
    return mat


def _terrain_sampler(heights, nx, ny, w, d):
    """Bilinear height and slope (1 - normal.z) lookup on the evaluated grid, in terrain coordinates."""
    import numpy as np
    sx, sy = w / nx, d / ny

    def at(x, y):
        fx = min(max((x + w / 2.0) / sx, 0.0), nx - 1e-6)
        fy = min(max((y + d / 2.0) / sy, 0.0), ny - 1e-6)
        i, j = int(fx), int(fy)
        u, v = fx - i, fy - j
        h00, h10, h01, h11 = heights[j, i], heights[j, i + 1], heights[j + 1, i], heights[j + 1, i + 1]
        z = (h00 * (1 - u) + h10 * u) * (1 - v) + (h01 * (1 - u) + h11 * u) * v
        gx = ((h10 - h00) * (1 - v) + (h11 - h01) * v) / sx
        gy = ((h01 - h00) * (1 - u) + (h11 - h10) * u) / sy
        return float(z), 1.0 - 1.0 / math.sqrt(1.0 + gx * gx + gy * gy)
    return at


def _build_rock_mesh(seed):
    rng = random.Random(seed)
    soup = _TowerMesh()
    r = rng.uniform(0.5, 1.3)
    h = r * rng.uniform(0.5, 0.9)
    sides = 7
    rings = [(0.0, 1.0), (h * 0.55, 0.92), (h, 0.5)]
    pts = []
    for z, f in rings:
        pts.append([((r * f * rng.uniform(0.8, 1.15)) * math.cos(2 * math.pi * i / sides),
                     (r * f * rng.uniform(0.8, 1.15)) * math.sin(2 * math.pi * i / sides), z) for i in range(sides)])
    for lv in range(2):
        for i in range(sides):
            a, b = pts[lv][i], pts[lv][(i + 1) % sides]
            c, d = pts[lv + 1][(i + 1) % sides], pts[lv + 1][i]
            soup.poly('rock', [a, b, c, d], [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)], (a[0] + b[0], a[1] + b[1], 0.2), 1)
    soup.poly('rocktop', pts[2], [(q[0], q[1]) for q in pts[2]], (0.0, 0.0, 1.0), 1)
    return soup


def _build_cactus_mesh(seed):
    rng = random.Random(seed)
    soup = _TowerMesh()
    h = rng.uniform(1.8, 3.2)
    _soup_box(soup, 0.0, 0.0, 0.0, 0.42, 0.42, h, 1)
    for sign in (1, -1):
        if rng.random() < 0.7:
            z = rng.uniform(0.7, h * 0.6)
            arm = rng.uniform(0.5, 0.9)
            _soup_box(soup, sign * 0.4, 0.0, z, 0.55, 0.26, 0.26, 1)
            _soup_box(soup, sign * 0.55, 0.0, z, 0.26, 0.26, arm, 1)
    return soup


def _build_bush_mesh(seed):
    rng = random.Random(seed)
    soup = _TowerMesh()
    r = rng.uniform(0.5, 0.9)
    rows, sides = 3, 7
    for ri in range(rows):
        a0, a1 = math.pi * (ri / rows) / 2.0, math.pi * ((ri + 1) / rows) / 2.0
        for i in range(sides):
            t0, t1 = 2 * math.pi * i / sides, 2 * math.pi * (i + 1) / sides
            pts = [(r * math.cos(a) * math.cos(t), r * math.cos(a) * math.sin(t), r * 0.8 * math.sin(a))
                   for a, t in ((a0, t0), (a0, t1), (a1, t1), (a1, t0))]
            soup.poly('bush', pts, [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)], (sum(q[0] for q in pts), sum(q[1] for q in pts), 1.0), LEAF_SOURCE_SLOT)
    return soup


FLOWER_COLORS = {"YELLOW": (0.95, 0.78, 0.12), "WHITE": (0.93, 0.93, 0.88), "VIOLET": (0.55, 0.3, 0.8), "RED": (0.82, 0.12, 0.1), "PINK": (0.93, 0.5, 0.65)}


def _flower_material(color):
    name = "LA_Flower_" + color.title()
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = next((n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    rgb = FLOWER_COLORS[color]
    if bsdf is not None:
        _set_input(bsdf, 'Base Color', (*rgb, 1.0))
        _set_input(bsdf, 'Roughness', 0.8)
    mat.diffuse_color = (*rgb, 1.0)
    return mat


def _build_grass_mesh(seed):
    """A tuft: five thin blades that lean out, a handful of triangles."""
    rng = random.Random(seed)
    soup = _TowerMesh()
    for _ in range(5):
        a = rng.uniform(0.0, 2 * math.pi)
        h, lean, wd = rng.uniform(0.4, 0.8), rng.uniform(0.05, 0.28), 0.07
        c, sn = math.cos(a), math.sin(a)
        tip = (c * lean, sn * lean, h)
        soup.poly('blade', [(-sn * wd, c * wd, 0.0), (sn * wd, -c * wd, 0.0), tip], [(0.0, 0.0), (1.0, 0.0), (0.5, 1.0)], (c, sn, 0.3), LEAF_SOURCE_SLOT)
        soup.poly('blade', [(sn * wd, -c * wd, 0.0), (-sn * wd, c * wd, 0.0), tip], [(0.0, 0.0), (1.0, 0.0), (0.5, 1.0)], (-c, -sn, 0.3), LEAF_SOURCE_SLOT)
    return soup


def _build_flower_mesh(seed):
    """A stem and a flat six-petal head (source slot 1 is the petal colour, LEAF_SOURCE_SLOT the stem)."""
    rng = random.Random(seed)
    soup = _TowerMesh()
    h = rng.uniform(0.25, 0.45)
    lean = rng.uniform(-0.05, 0.05)
    soup.poly('stem', [(-0.012, 0.0, 0.0), (0.012, 0.0, 0.0), (lean, 0.0, h)], [(0.0, 0.0), (1.0, 0.0), (0.5, 1.0)], (0.0, -1.0, 0.0), LEAF_SOURCE_SLOT)
    soup.poly('stem', [(0.012, 0.0, 0.0), (-0.012, 0.0, 0.0), (lean, 0.0, h)], [(0.0, 0.0), (1.0, 0.0), (0.5, 1.0)], (0.0, 1.0, 0.0), LEAF_SOURCE_SLOT)
    r = rng.uniform(0.07, 0.11)
    for i in range(6):
        t0, t1 = 2 * math.pi * i / 6, 2 * math.pi * (i + 1) / 6
        soup.poly('petal', [(lean, 0.0, h), (lean + r * math.cos(t0), r * math.sin(t0), h + 0.03), (lean + r * math.cos(t1), r * math.sin(t1), h + 0.03)],
                  [(0.5, 0.0), (0.0, 1.0), (1.0, 1.0)], (0.0, 0.0, 1.0), 1)
        soup.poly('petal', [(lean, 0.0, h), (lean + r * math.cos(t1), r * math.sin(t1), h + 0.03), (lean + r * math.cos(t0), r * math.sin(t0), h + 0.03)],
                  [(0.5, 0.0), (0.0, 1.0), (1.0, 1.0)], (0.0, 0.0, -1.0), 1)
    return soup


def _terrain_scatter(context, tp, sampler, pads, seed, path, world, sea_level, weights_at=None, shares=None):
    """Trees, bushes, rocks and cacti of the biome: one merged mesh per kind, so a forest is a handful of objects."""
    import numpy as np
    spec = PLAN_BIOMES[tp["biome"]]
    area_ha = tp["width"] * tp["depth"] / 10000.0
    amp = tp["amplitude"]
    rng = random.Random(seed)
    wood_mat = get_or_create_wood_material('BROWN')
    rock_mat = _ink_material("rock") if _skin_ink() else (bpy.data.materials.get("LA_Rock") or bpy.data.materials.new("LA_Rock"))
    if not _skin_ink() and not rock_mat.use_nodes:
        rock_mat.use_nodes = True
        bsdf = next(n for n in rock_mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        _set_input(bsdf, "Base Color", (0.36, 0.34, 0.31, 1.0))
        _set_input(bsdf, "Roughness", 0.95)
        rock_mat.diffuse_color = (0.36, 0.34, 0.31, 1.0)
    cactus_mat = _ink_material("cactus") if _skin_ink() else (bpy.data.materials.get("LA_Cactus") or bpy.data.materials.new("LA_Cactus"))
    if not _skin_ink() and not cactus_mat.use_nodes:
        cactus_mat.use_nodes = True
        bsdf = next(n for n in cactus_mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        _set_input(bsdf, "Base Color", (0.18, 0.34, 0.16, 1.0))
        _set_input(bsdf, "Roughness", 0.8)
        cactus_mat.diffuse_color = (0.18, 0.34, 0.16, 1.0)
    objects, counts = [], {}
    taken = {}                                                       # spatial hash for minimum spacing
    biomes = [tp["biome"]] + [e["biome"] for e in tp["extras"]]
    rules = [(r_, i) for i, b_ in enumerate(biomes) for r_ in PLAN_BIOMES[b_]["scatter"]]
    for si, (rule, side) in enumerate(rules):
        kind = rule["kind"]
        share = shares[side] if shares else 1.0
        n_want = int(round(rule["per_ha"] * area_ha * tp["scatter"] * share))
        if kind in ("grass", "flower"):
            n_want = min(n_want, 6000)                                   # ground cover is plentiful; keep big terrains buildable
        if n_want <= 0:
            continue
        leaves = list(rule.get("leaf", ["GREEN"]))
        flowers = sorted(set(rule.get("colors", ["YELLOW"]))) if kind == "flower" else []
        slots = [wood_mat, rock_mat, cactus_mat] + [get_or_create_leaf_material(c) for c in sorted(set(leaves))] + [_flower_material(c) for c in flowers]
        leaf_slot = {c: 3 + i for i, c in enumerate(sorted(set(leaves)))}
        flower_slot = {c: 3 + len(leaf_slot) + i for i, c in enumerate(flowers)}
        merged = _TowerMesh()
        variants = {}
        placed = 0
        cell = 3.0
        for _ in range(n_want * 4):
            if placed >= n_want:
                break
            x = rng.uniform(-tp["width"] / 2.0 + 2.0, tp["width"] / 2.0 - 2.0)
            y = rng.uniform(-tp["depth"] / 2.0 + 2.0, tp["depth"] / 2.0 - 2.0)
            if rule.get("cluster"):
                scale, thresh = rule["cluster"]
                cval = plan_fbm2(x / scale, y / scale, seed + 17 * si, 3)
                if cval < thresh and rng.random() > 0.12:
                    continue
            wts = weights_at(x, y) if weights_at else [1.0]
            if len(wts) > 1 and rng.random() > wts[side]:
                continue
            z, slope = sampler(x, y)
            if z < sea_level + 0.5 or slope > rule.get("slope", 0.3):
                continue
            if rule.get("wet") and rng.random() > (1.0 - rule["wet"]) + rule["wet"] * math.exp(-(z - sea_level) / 7.0):
                continue                                                   # this kind likes low, damp ground (near water)
            amp_l = wts[0] * tp["amplitude"] + sum(wk * e["amplitude"] for wk, e in zip(wts[1:], tp["extras"]))
            sea_l = wts[0] * tp["sea_level"] + sum(wk * e["sea"] for wk, e in zip(wts[1:], tp["extras"]))
            if tp["heightmap"]:
                amp_l = max(amp_l, tp["heightmap"]["height"] * tp["heightmap"]["mix"])
            tz = (z - (sea_l - 1.0)) / (amp_l * 1.6 + 1.0)
            lo, hi = rule.get("alt", (0.0, 1.0))
            if tz < lo or tz > hi:
                continue
            key = (int(x // cell), int(y // cell))
            if any((key[0] + dx, key[1] + dy) in taken for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                   if any(math.hypot(x - q[0], y - q[1]) < (2.6 if kind == "tree" else 0.45 if kind in ("grass", "flower") else 1.6) for q in taken.get((key[0] + dx, key[1] + dy), ()))):
                continue
            if pads:
                px, py = np.array([x]), np.array([y])
                clear = min(float((_np_poly_dist(px, py, g) if k == "poly" else _np_capsule_dist(px, py, g[0], g[1], g[2]))[0]) for k, g, _h in pads)
                if clear < tp["pad_margin"] * 0.55 + 1.0:
                    continue
            taken.setdefault(key, []).append((x, y))
            if kind == "tree":
                leaf = rng.choice(leaves)
                height = round(rng.uniform(*rule["height"]) * 2.0) / 2.0
                vkey = ("tree", rule["crown"], leaf, height, rng.randrange(3))
                if vkey not in variants:
                    soup = _build_tree_mesh({"height": height, "crown": rule["crown"], "leaf": leaf}, plan_child_seed(seed, "%s%s%s%s" % vkey[:4]) % 9973 + vkey[4])
                    variants[vkey] = (soup, {WOOD_SOURCE_SLOT: 0, LEAF_SOURCE_SLOT: leaf_slot[leaf]})
            elif kind == "bush":
                leaf = rng.choice(leaves)
                vkey = ("bush", leaf, rng.randrange(4))
                if vkey not in variants:
                    variants[vkey] = (_build_bush_mesh(seed + vkey[2] * 31), {LEAF_SOURCE_SLOT: leaf_slot[leaf]})
            elif kind == "grass":
                leaf = rng.choice(leaves)
                vkey = ("grass", leaf, rng.randrange(6))
                if vkey not in variants:
                    variants[vkey] = (_build_grass_mesh(seed + vkey[2] * 29), {LEAF_SOURCE_SLOT: leaf_slot[leaf]})
            elif kind == "flower":
                leaf, col = rng.choice(leaves), rng.choice(flowers)
                vkey = ("flower", leaf, col, rng.randrange(4))
                if vkey not in variants:
                    variants[vkey] = (_build_flower_mesh(seed + vkey[3] * 17), {LEAF_SOURCE_SLOT: leaf_slot[leaf], 1: flower_slot[col]})
            elif kind == "cactus":
                vkey = ("cactus", rng.randrange(5))
                if vkey not in variants:
                    variants[vkey] = (_build_cactus_mesh(seed + vkey[1] * 13), {1: 2})
            else:
                vkey = ("rock", rng.randrange(6))
                if vkey not in variants:
                    variants[vkey] = (_build_rock_mesh(seed + vkey[1] * 7), {1: 1})
            soup, mat_map = variants[vkey]
            scale = rng.uniform(0.85, 1.25) if kind in ("rock", "bush") else rng.uniform(0.7, 1.4) if kind in ("grass", "flower") else 1.0
            sink = 0.15 + (min(slope, 1.0) * 1.5 * scale if kind == "rock" else 0.0)           # a rock on a slope is sunk in by its radius times the slope: the downhill side must not hang in the air
            merged.append(soup, rot=rng.uniform(0.0, 2 * math.pi), sx=scale, sy=scale, offset=(x, y, z - sink), mat_map=mat_map)
            placed += 1
        if placed:
            mesh = merged.to_mesh("Scatter_%s_%d" % (kind, si))
            for mat_ in slots:
                mesh.materials.append(mat_)
            obj = bpy.data.objects.new(mesh.name, mesh)
            context.scene.collection.objects.link(obj)
            objects.append(obj)
            counts[kind] = counts.get(kind, 0) + placed
    if objects:
        _plan_adopt_objects(context.scene, path + ("scatter",), world, objects)
    return counts


def _plan_build_terrain(context, root, resolved, node, path):
    """Builds the ground sheet, the Geometry Nodes tree, the water and the scatter of a terrain plan."""
    import numpy as np
    try:
        tp = plan_terrain_params(node.get("params"))
    except PlanError as exc:
        raise PlanError("%s: %s" % ("/".join(path), exc))
    info = resolved[path]
    tp["noise_seed"] = tp["world_seed"] if tp.get("world_seed") is not None else info["seed"] % 997
    pads, owners = _terrain_pads(root, resolved, path, with_owners=True)
    name = "Terrain_" + node["id"]
    mesh, (nx, ny) = _terrain_grid_mesh(tp, [] if tp["pad_mode"] == "terrain" else pads, name)
    mesh.materials.append(_terrain_material("LA_Terrain_" + tp["biome"]))
    obj = bpy.data.objects.new(name, mesh)
    context.scene.collection.objects.link(obj)
    group = _terrain_node_group("GLA_" + name, tp)
    mod = obj.modifiers.new("GLA Terrain", 'NODES')
    mod.node_group = group
    objects = [obj]
    _plan_adopt_objects(context.scene, path, info["world"], objects)

    def read_heights():
        context.view_layer.update()
        ev = obj.evaluated_get(context.evaluated_depsgraph_get())
        ev_mesh = ev.to_mesh()
        co = np.empty(len(ev_mesh.vertices) * 3, dtype=np.float32)
        ev_mesh.vertices.foreach_get("co", co)
        ev.to_mesh_clear()
        return co.reshape(-1, 3)[:(nx + 1) * (ny + 1), 2].reshape(ny + 1, nx + 1).astype(float)
    heights = read_heights()
    sea = tp["sea_level"]
    river_pads, river_soup, river_stats, river_defs = [], _TowerMesh(), 0, []
    first = _terrain_sampler(heights, nx, ny, tp["width"], tp["depth"])
    retargeted = tp["pad_mode"] == "terrain" and bool(pads)
    if retargeted:
        pads = _terrain_retarget(root, resolved, path, pads, owners, first)
    for river in _terrain_river_paths(tp, pads, info["seed"]):
        pts, bed = _terrain_river_profile(river["path"], first, sea)
        half = river["width"] / 2.0
        for i in range(len(pts) - 1):
            river_pads.append(("capsule", (pts[i], pts[i + 1], half, bed[i], bed[i + 1]), 0.0))
            ax, ay = pts[i]
            bx, by = pts[i + 1]
            ln = math.hypot(bx - ax, by - ay) or 1.0
            nxn, nyn = -(by - ay) / ln * half * 1.25, (bx - ax) / ln * half * 1.25
            za, zb = bed[i] + 0.75, bed[i + 1] + 0.75
            k_ = int(min(9, max(0, round((bed[i] - bed[i + 1]) / ln / 0.08 * 9.0))))          # how steep the bed is here, 0-9, carried in the whole part of u
            river_soup.poly('river', [(ax + nxn, ay + nyn, za), (bx + nxn, by + nyn, zb), (bx - nxn, by - nyn, zb), (ax - nxn, ay - nyn, za)],
                            [(float(k_), 0.0), (k_ + 1.0, 0.0), (k_ + 1.0, 1.0), (float(k_), 1.0)], (0.0, 0.0, 1.0), 0)
        river_stats += 1
        river_defs.append({"pts": pts, "width": river["width"]})
    bridges = _terrain_bridges(pads, river_defs) if river_defs else []
    if river_pads or retargeted:
        tp["river_bank"] = 8.0
        _n, _m, _X, _Y, pad_w, pad_h, edge, masks, hm = _terrain_arrays(tp, pads, river_pads)
        _terrain_write_attributes(mesh, nx, ny, pad_w, pad_h, edge, masks, hm)
        mesh.update()
        mesh.update_tag()
        obj.update_tag()
        heights = read_heights()
    if river_pads:
        rmesh = river_soup.to_mesh("River_" + node["id"])
        rmesh.materials.append(_water_shader("LA_River", "river"))
        robj = bpy.data.objects.new(rmesh.name, rmesh)
        context.scene.collection.objects.link(robj)
        _plan_adopt_objects(context.scene, path + ("river",), info["world"], [robj])
        if bridges:
            bmesh_ = _build_bridge_mesh(bridges).to_mesh("Bridges_" + node["id"])
            for mat_ in plan_material_slots(None, 'PLAIN'):
                bmesh_.materials.append(mat_)
            bobj = bpy.data.objects.new(bmesh_.name, bmesh_)
            context.scene.collection.objects.link(bobj)
            _plan_adopt_objects(context.scene, path + ("bridges",), info["world"], [bobj])
    stats = {"min": float(heights.min()), "max": float(heights.max()), "rivers": river_stats, "bridges": len(bridges)}
    if tp["water"] and heights.min() < sea - 0.2:
        w, d = tp["width"], tp["depth"]
        wmesh = _terrain_water_mesh(heights, nx, ny, w, d, sea, "Water_" + node["id"])
        if wmesh is None:
            wmesh = bpy.data.meshes.new("Water_" + node["id"])
        wmesh.materials.append(_water_shader("LA_Lake", "lake"))
        wobj = bpy.data.objects.new(wmesh.name, wmesh)
        context.scene.collection.objects.link(wobj)
        _plan_adopt_objects(context.scene, path + ("water",), info["world"], [wobj])
        stats["water"] = True
    sampler = _terrain_sampler(heights, nx, ny, tp["width"], tp["depth"])
    weights_at, shares = None, None
    if tp["extras"]:
        rx, ry = np.meshgrid(np.linspace(-tp["width"] / 2.0, tp["width"] / 2.0, 41), np.linspace(-tp["depth"] / 2.0, tp["depth"] / 2.0, 41))
        grids = [m_.reshape(41, 41) for m_ in _terrain_masks(tp, rx.ravel(), ry.ravel())]

        def weights_at(x, y):
            i = min(40, max(0, int(round((x / tp["width"] + 0.5) * 40))))
            j = min(40, max(0, int(round((y / tp["depth"] + 0.5) * 40))))
            rs = [float(g[j, i]) for g in grids]
            w = [0.0] * (len(rs) + 1)
            w[0] = 1.0
            for k, r in enumerate(rs):                       # cascade: the new biome takes r of everything so far
                w = [v * (1.0 - r) for v in w]
                w[k + 1] = r
            return w
        samples = np.array([weights_at(x, y) for x in np.linspace(-tp["width"] / 2.0, tp["width"] / 2.0, 21)
                            for y in np.linspace(-tp["depth"] / 2.0, tp["depth"] / 2.0, 21)])
        shares = [float(v) for v in samples.mean(axis=0)]
        stats["region_share"] = shares[1:]
    stats["scatter"] = (_terrain_scatter(context, tp, sampler, pads + river_pads, info["seed"], path, info["world"], sea, weights_at, shares)
                        if tp["scatter"] > 0 else {})
    stats["pads"] = len(pads)
    return stats


def _plan_build_nodes(context, root, resolved, built, skipped, warnings):
    _styles._INK_PAPER = root.get("paper", "white") if root.get("paper", "white") in INK_PAPERS else "white"
    _styles._INK_IMAGES = bool(root.get("ink_textures", False))
    try:
        return _plan_build_nodes_skinned(context, root, resolved, built, skipped, warnings)
    finally:
        _styles._ACTIVE_SKIN = ""
        _styles._INK_PAPER = "white"
        _styles._INK_IMAGES = False


def _plan_build_nodes_skinned(context, root, resolved, built, skipped, warnings):
    for node, path in plan_iter(root):
        _styles._ACTIVE_SKIN = "ink" if plan_pick_style(resolved[path]["style"], resolved[path]["seed"]) == "ink" else ""
        if node["type"] == "terrain":
            stats = _plan_build_terrain(context, root, resolved, {**node, "style": None}, path)
            built.append("/".join(path))
            warnings.append("%s: terrain %d..%d m, %d pad%s, scatter %s" % (
                "/".join(path), round(stats["min"]), round(stats["max"]), stats["pads"], "" if stats["pads"] == 1 else "s",
                ", ".join("%d %s" % (n, k) for k, n in sorted(stats["scatter"].items())) or "none"))
            continue
        if node["type"] == "compound":
            if _plan_build_compound(context, {**node, "style": plan_pick_style(resolved[path]["style"], resolved[path]["seed"])}, resolved[path]["world"],
                                    resolved[path]["seed"], path):
                built.append("/".join(path))
            continue
        if node["type"] == "block":
            if _plan_build_block(context, {**node, "style": plan_pick_style(resolved[path]["style"], resolved[path]["seed"])}, resolved[path]["world"],
                                 resolved[path]["seed"], path):
                built.append("/".join(path))
            continue
        if node["type"] != "building":
            continue
        fn = PLAN_BUILDERS.get(node.get("kind"))
        if fn is None:
            skipped.append(("/".join(path), "no builder for kind %r yet" % node.get("kind")))
            continue
        info = resolved[path]
        fn(context, {**node, "style": plan_pick_style(info["style"], info["seed"])}, info["world"], info["seed"], path)
        built.append("/".join(path))
    return {"built": built, "skipped": skipped, "warnings": warnings}


def plan_apply_shape(plan, mode):
    """Turns a regular example plan into a round or organic one: compounds get a circle / blob footprint (the stone
    or wooden enclosure follows it, the gate snaps to the outline), blocks get a ring or organic road generator."""
    if mode == 'REGULAR':
        return plan
    seed = plan_child_seed(7, plan["id"]) % 100000
    params = plan.setdefault("params", {})
    if plan["type"] == "compound" and plan.get("footprint"):
        xs, ys = [q[0] for q in plan["footprint"]], [q[1] for q in plan["footprint"]]
        w, d = max(xs) - min(xs), max(ys) - min(ys)
        shape = {"kind": "circle" if mode == 'ROUND' else "blob", "width": round(w, 2), "depth": round(d, 2),
                 "irregularity": 0.22, "seed": seed}
        params["shape"] = shape
        plan["footprint"] = None
        n = len(plan_shape_polygon(shape))
        for anchor in plan.get("anchors", []):
            if anchor.get("kind") == "gate":
                anchor["pos"] = [0.0, -d / 2.0, 0.0]
        for rule in params.get("layout") or []:
            if rule.get("at") == "corners":
                rule["every"] = max(1, n // 6)
    elif plan["type"] == "block":
        params.pop("road_graph", None)
        if mode == 'ROUND':
            params["road_generator"] = {"kind": "ring", "radius": 34.0, "rings": 2, "spokes": 6, "segments": 24, "seed": seed}
        else:
            params["road_generator"] = {"kind": "organic", "cols": 3, "rows": 3, "cell": 24.0, "jitter": 0.2, "amplitude": 0.2, "seed": seed}
            params["shape"] = {"kind": "blob", "width": 96.0, "depth": 96.0, "irregularity": 0.18, "seed": seed}
    return plan
