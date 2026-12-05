"""Tilemap levels."""

import json
import math
import os
import random

import bpy

from .common import _set_input, _set_prop
from .styles import WOOD_SOURCE_SLOT, get_or_create_wood_material
from .masonry import _TowerMesh
from .plan_format import PlanError, _plan_image_pixels
from .plan_buildings import (
    LEAF_SOURCE_SLOT, _build_tree_mesh, _plan_adopt_objects, get_or_create_leaf_material,
)
from .floor_plan import PLAN_TILEMAP_DEFAULTS, TILEMAP_ROLES, _fp_label


def _tilemap_tileset(spec, tile):
    """{tile bytes: role code} of a tileset: spec = {"image": sheet path, "json": roles file} (json: {"tile", "cols", "roles": [...], optional "margin" and "gutter" in px for sheets with a border and lines between the tiles}); None without one."""
    if not spec:
        return None
    path = bpy.path.abspath(spec["image"])
    jp = bpy.path.abspath(spec.get("json") or os.path.splitext(path)[0] + ".json")
    try:
        with open(jp) as f:
            meta = json.load(f)
    except (OSError, ValueError) as exc:
        raise PlanError("params.tileset: cannot read %r (%s)" % (jp, exc))
    t = int(meta.get("tile", tile))
    if t != tile:
        raise PlanError("params.tileset: the tileset's tile size (%d) differs from params.tile (%d)" % (t, tile))
    sheet = _plan_image_pixels(path=path)
    cols = int(meta["cols"])
    lut = {}
    for i, role in enumerate(meta["roles"]):
        if role not in TILEMAP_ROLES:
            raise PlanError("params.tileset: role %r of tile %d is not one of %s" % (role, i, ", ".join(TILEMAP_ROLES)))
        margin, gutter = int(meta.get("margin", 0)), int(meta.get("gutter", 0))
        y, x = margin + (i // cols) * (t + gutter), margin + (i % cols) * (t + gutter)
        lut.setdefault(sheet[y:y + t, x:x + t, :3].round().astype("uint8").tobytes(), TILEMAP_ROLES.index(role))
    return lut


def _tilemap_prop_kinds(spec, tile):
    """{tile bytes: kind} for the tiles a tileset's json lists under `prop_kinds` ({tile index: "apse"}); {} without any."""
    if not spec:
        return {}
    path = bpy.path.abspath(spec["image"])
    jp = bpy.path.abspath(spec.get("json") or os.path.splitext(path)[0] + ".json")
    with open(jp) as f:
        meta = json.load(f)
    kinds = meta.get("prop_kinds") or {}
    if not kinds:
        return {}
    sheet = _plan_image_pixels(path=path)
    t, cols, margin, gutter = int(meta.get("tile", tile)), int(meta["cols"]), int(meta.get("margin", 0)), int(meta.get("gutter", 0))
    out = {}
    for idx, kind in kinds.items():
        i = int(idx)
        y, x = margin + (i // cols) * (t + gutter), margin + (i % cols) * (t + gutter)
        out[sheet[y:y + t, x:x + t, :3].round().astype("uint8").tobytes()] = kind
    return out


def _tilemap_side(spec, tile):
    """(sheet pixels, x, y) of the tile a tileset names `wall_side` (the picture wall faces show instead of the map's own tile), or None."""
    if not spec:
        return None
    path = bpy.path.abspath(spec["image"])
    jp = bpy.path.abspath(spec.get("json") or os.path.splitext(path)[0] + ".json")
    with open(jp) as f:
        meta = json.load(f)
    if "wall_side" not in meta:
        return None
    t, cols, margin, gutter = int(meta.get("tile", tile)), int(meta["cols"]), int(meta.get("margin", 0)), int(meta.get("gutter", 0))
    i = int(meta["wall_side"])
    return _plan_image_pixels(path=path), margin + (i % cols) * (t + gutter), margin + (i // cols) * (t + gutter)


def tilemap_analyze(rgb, tile=16, green=0.375, rough=22.0, roles=None, lut=None):
    """Roles of the tiles of a map picture: an int array (rows top to bottom, tile columns), 0 floor, 1 canopy, 2 stone, 3 water, 4 prop (an object standing on the floor; see `_tilemap_props`), 5 upper (a raised platform), 6 stairs (steps up
    to the upper tile they touch).
    With a tileset (`lut`: tile pixels -> role) every tile that matches a tileset tile exactly takes that tile's role; the others (and every tile
    without a tileset) are read from colour and texture: canopy when the green share of the colour is above `green`, stone when it is not green but
    rough (mean standard deviation of the pixels above `rough`), floor otherwise. `roles` = {"x,y": 0..6} overrides single tiles (tile column x, row y from the top)."""
    import numpy as np
    rgb = np.asarray(rgb, dtype=float)
    h, w = rgb.shape[:2]
    ty, tx = h // tile, w // tile
    if ty < 2 or tx < 2:
        raise PlanError("the map picture is smaller than two tiles of %d px" % tile)
    tiles = rgb[:ty * tile, :tx * tile, :3].reshape(ty, tile, tx, tile, 3).transpose(0, 2, 1, 3, 4)
    mean = tiles.mean(axis=(2, 3))
    std = tiles.std(axis=(2, 3)).mean(axis=2)
    gshare = mean[..., 1] / np.maximum(mean.sum(axis=2), 1.0)
    out = np.zeros((ty, tx), dtype=np.uint8)
    out[gshare > green] = 1
    out[(gshare <= green) & (std > rough)] = 2
    if lut:
        for y in range(ty):
            for x in range(tx):
                code = lut.get(tiles[y, x].round().astype("uint8").tobytes())
                if code is not None:
                    out[y, x] = code
    for key, role in (roles or {}).items():
        x, y = (int(v) for v in str(key).split(","))
        if 0 <= x < tx and 0 <= y < ty and role in (0, 1, 2, 3, 4, 5, 6):
            out[y, x] = role
    return out


def _tilemap_image_size(params):
    import struct
    path = (params or {}).get("image")
    if not path:
        raise PlanError("params.image: the map picture is missing")
    path = bpy.path.abspath(path)
    try:
        with open(path, "rb") as f:
            head = f.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", head[16:24])
    except OSError:
        raise PlanError("params.image: cannot read %r" % path)
    arr = _plan_image_pixels(path=path)
    return arr.shape[1], arr.shape[0]


def tilemap_size(params=None):
    """(width, depth) in metres of the 3D level made from this map."""
    p = {**PLAN_TILEMAP_DEFAULTS, **(params or {})}
    w, h = _tilemap_image_size(p)
    return (w // p["tile"]) * p["tile_m"], (h // p["tile"]) * p["tile_m"]


def _tilemap_props(roles, p):
    """Separates the objects from the masses: a small clump of stone tiles (or of canopy tiles = a bush) that stands alone on the floor (most of its
    surrounding ring is floor, at most `prop_max` tiles and 3 x 3) is not a wall or a forest but a prop. Returns (roles with those tiles set to 4, list of
    props {kind: statue|bush, tiles: [[x, y]], rect: [x0, y0, x1, y1] in tile columns/rows, inclusive})."""
    import numpy as np
    roles = roles.copy()
    props = []
    if not p.get("props", True):
        return roles, props
    ty, tx = roles.shape
    labels, n = _fp_label(roles == 4, diag=False)               # tiles a tileset already calls props (role 4): single ones are pillars
    for k in range(1, n + 1):
        ys, xs = np.nonzero(labels == k)
        props.append({"kind": "pillar" if len(ys) == 1 else "object", "tiles": [[int(x), int(y)] for y, x in zip(ys.tolist(), xs.tolist())],
                      "rect": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]})
    for role, kind in ((2, "statue"), (1, "bush")):
        labels, n = _fp_label(roles == role, diag=True)
        for k in range(1, n + 1):
            ys, xs = np.nonzero(labels == k)
            if len(ys) > int(p["prop_max"]) or xs.max() - xs.min() > 2 or ys.max() - ys.min() > 2:
                continue
            ring = set()
            for y, x in zip(ys.tolist(), xs.tolist()):
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        yy, xx = y + dy, x + dx
                        if (dy or dx) and 0 <= yy < ty and 0 <= xx < tx and labels[yy, xx] != k:
                            ring.add((yy, xx))
            if ring and sum(1 for (yy, xx) in ring if roles[yy, xx] == 0) >= 0.7 * len(ring):
                props.append({"kind": kind, "tiles": [[int(x), int(y)] for y, x in zip(ys.tolist(), xs.tolist())],
                              "rect": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]})
    for pr in props:
        for x, y in pr["tiles"]:
            roles[y, x] = 4
    return roles, props


def _tilemap_depth(roles):
    """Distance in tiles (4-neighbour, the map edge counts as open) from every canopy tile to the nearest tile that is not canopy; 0 elsewhere."""
    import numpy as np
    can = roles == 1
    d = np.where(can, 99.0, 0.0)
    for _ in range(6):
        for axis, shift in ((0, 1), (0, -1), (1, 1), (1, -1)):
            nb = np.roll(d, shift, axis)
            if axis == 0:
                nb[0 if shift == 1 else -1, :] = 0.0
            else:
                nb[:, 0 if shift == 1 else -1] = 0.0
            d = np.where(can, np.minimum(d, nb + 1.0), 0.0)
    return d


def tilemap_walk_check(roles, start=None):
    """Proves the level can be walked: floor (0), stairs (6) and upper platforms (5) are walkable, canopy, stone, water and props block. Floor and upper tiles
    touch without a way across (a step up), only a stairs tile joins them. The walkable tiles are flooded from `start` ([x, y] tile) or, without one, from
    the biggest region. Returns {regions, reached (share of all walkable tiles in the start region), start (a floor tile of it), pockets: sizes of the others}."""
    import numpy as np
    roles = np.asarray(roles)
    ty, tx = roles.shape
    walk = (roles == 0) | (roles == 5) | (roles == 6)
    label = np.zeros((ty, tx), dtype=int)
    sizes = []
    for y0 in range(ty):
        for x0 in range(tx):
            if walk[y0, x0] and not label[y0, x0]:
                n = len(sizes) + 1
                label[y0, x0] = n
                stack, count = [(y0, x0)], 0
                while stack:
                    y, x = stack.pop()
                    count += 1
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        yy, xx = y + dy, x + dx
                        if 0 <= yy < ty and 0 <= xx < tx and walk[yy, xx] and not label[yy, xx] and {int(roles[y, x]), int(roles[yy, xx])} != {0, 5}:
                            label[yy, xx] = n
                            stack.append((yy, xx))
                sizes.append(count)
    if not sizes:
        return {"regions": 0, "reached": 0.0, "start": None, "pockets": []}
    sizes_a = np.array(sizes)
    if start is not None and 0 <= start[1] < ty and 0 <= start[0] < tx and label[start[1], start[0]] > 0:
        main = int(label[start[1], start[0]])
    else:
        main = int(sizes_a.argmax()) + 1
    ys, xs = np.nonzero((label == main) & (roles != 5))
    if len(ys) == 0:
        ys, xs = np.nonzero(label == main)
    return {"regions": len(sizes), "reached": float(sizes_a[main - 1]) / float(sizes_a.sum()), "start": [int(xs[0]), int(ys[0])],
            "pockets": sorted((int(v) for i, v in enumerate(sizes, 1) if i != main), reverse=True)}


def _tilemap_heights(roles, p):
    """Per-tile ground height: floor 0, water a little below, canopy a rounded mound that rises over two tiles from its edge (a different
    bump per tile so a forest is not a smooth cushion). Stone tiles are built separately as walls, so the ground under them is 0."""
    import numpy as np
    ty, tx = roles.shape
    z = np.zeros((ty, tx))
    z[roles == 3] = float(p["water"])
    can = roles == 1
    if can.any():
        d = _tilemap_depth(roles)
        t = np.clip(d / 3.0, 0.0, 1.0)
        t = t * t * (3.0 - 2.0 * t)
        rng = np.random.default_rng(11)
        z = np.where(can, float(p["canopy"]) * (0.35 + 0.65 * t) * (0.9 + 0.2 * rng.random((ty, tx))), z)
    return z


def _build_tilemap(p):
    """((verts, faces, uvs, smooth flags), role grid, layout) of a tile map; the origin is the middle of the map, y up = north = the top of the picture.
    The ground is one smooth surface over the tile corners (banks slope into water, canopy swells into mounds); stone tiles stand on it as walls
    in bands one tile high with a bevelled top, all textured with the picture itself."""
    import numpy as np
    path = bpy.path.abspath(p["image"])
    rgb = _plan_image_pixels(path=path)
    tile, tm = int(p["tile"]), float(p["tile_m"])
    if not 4 <= tile <= 128 or not 0.1 <= tm <= 20.0:
        raise PlanError("params.tile must be 4..128 px and params.tile_m 0.1..20 m")
    roles = tilemap_analyze(rgb, tile, p["green"], p["rough"], p.get("roles"), _tilemap_tileset(p.get("tileset"), tile))
    roles, props = _tilemap_props(roles, p)
    ty, tx = roles.shape
    kinds_lut = _tilemap_prop_kinds(p.get("tileset"), tile)
    for pr in props:                                            # a tileset can name the kind of a prop tile (an apse: a half column built into a wall, facing the room)
        if len(pr["tiles"]) == 1:
            i, j = pr["tiles"][0]
            kind = kinds_lut.get(rgb[j * tile:(j + 1) * tile, i * tile:(i + 1) * tile, :3].round().astype("uint8").tobytes())
            if kind:
                pr["kind"] = kind
                if kind == "apse":
                    wall = [d for d, (di, dj) in {"n": (0, -1), "e": (1, 0), "s": (0, 1), "w": (-1, 0)}.items()
                            if 0 <= i + di < tx and 0 <= j + dj < ty and roles[j + dj, i + di] == 2]
                    pr["facing"] = wall[0] if wall else "n"          # the side the wall is on
    if ty * tx > 90000:
        raise PlanError("the map has %d tiles (at most 90000)" % (ty * tx))
    iw, ih = rgb.shape[1], rgb.shape[0]
    side = _tilemap_side(p.get("tileset"), tile)
    atlas = None
    if side is not None:                                        # the map and the tileset sheet in one picture, so wall faces can show a tile that is not on the map
        sheet_px, sx, sy = side
        width = max(iw, sheet_px.shape[1])
        atlas = np.zeros((ih + sheet_px.shape[0], width, 3))
        atlas[:ih, :iw] = rgb[..., :3]
        atlas[ih:, :sheet_px.shape[1]] = sheet_px[..., :3]
        iw, ih_total = width, atlas.shape[0]
        su0, su1 = sx / iw, (sx + tile) / iw
        sv1, sv0 = 1.0 - (ih + sy) / ih_total, 1.0 - (ih + sy + tile) / ih_total
        ih = ih_total
        side_uv = [(su0, sv0), (su1, sv0), (su1, sv1), (su0, sv1)]
    tz = _tilemap_heights(roles, p)
    pad = np.pad(tz, 1, mode="edge")
    corner = (pad[:-1, :-1] + pad[:-1, 1:] + pad[1:, :-1] + pad[1:, 1:]) / 4.0          # (ty+1, tx+1) heights at tile corners
    if not p.get("smooth", True):
        corner = np.zeros_like(corner)
    verts, faces, uvs, smooth = [], [], [], []
    ox, oy = tx * tm / 2.0, ty * tm / 2.0
    wall_h = float(p["stone"])
    bevel = min(0.12 * tm, 0.4)

    def quad(pts, uv, sm):
        i = len(verts)
        verts.extend(pts)
        faces.append((i, i + 1, i + 2, i + 3))
        uvs.extend(uv)
        smooth.append(sm)
    for j in range(ty):
        for i in range(tx):
            x0, x1 = i * tm - ox, (i + 1) * tm - ox
            y1, y0 = oy - j * tm, oy - (j + 1) * tm
            u0, u1 = i * tile / iw, (i + 1) * tile / iw
            v1, v0 = 1.0 - j * tile / ih, 1.0 - (j + 1) * tile / ih
            if roles[j, i] == 4:                                         # a prop stands here: the ground shows a floor tile next to it, the prop is its own object
                for dj, di in ((0, -1), (0, 1), (-1, 0), (1, 0), (-1, -1), (-1, 1), (1, -1), (1, 1)):
                    nj, ni = j + dj, i + di
                    if 0 <= nj < ty and 0 <= ni < tx and roles[nj, ni] == 0:
                        u0, u1 = ni * tile / iw, (ni + 1) * tile / iw
                        v1, v0 = 1.0 - nj * tile / ih, 1.0 - (nj + 1) * tile / ih
                        break
            uv = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
            stone = roles[j, i] == 2
            c = (corner[j + 1, i], corner[j + 1, i + 1], corner[j, i + 1], corner[j, i])      # sw, se, ne, nw
            role_ij = int(roles[j, i])
            if role_ij == 5:                                                   # an upper platform: a flat top at `upper` height with cliffs down to lower neighbours
                H = float(p["upper"])
                quad([(x0, y0, H), (x1, y0, H), (x1, y1, H), (x0, y1, H)], uv, False)
                for (di, dj), edge in (((1, 0), "e"), ((-1, 0), "w"), ((0, -1), "n"), ((0, 1), "s")):
                    ni, nj = i + di, j + dj
                    if 0 <= ni < tx and 0 <= nj < ty and int(roles[nj, ni]) in (2, 5, 6):
                        continue
                    zl = float(tz[nj, ni]) if 0 <= ni < tx and 0 <= nj < ty else -0.5
                    pts = {"e": [(x1, y0, zl), (x1, y1, zl), (x1, y1, H), (x1, y0, H)], "w": [(x0, y1, zl), (x0, y0, zl), (x0, y0, H), (x0, y1, H)],
                           "n": [(x1, y1, zl), (x0, y1, zl), (x0, y1, H), (x1, y1, H)], "s": [(x0, y0, zl), (x1, y0, zl), (x1, y0, H), (x0, y0, H)]}[edge]
                    quad(pts, side_uv if atlas is not None else uv, False)
                continue
            quad([(x0, y0, c[0]), (x1, y0, c[1]), (x1, y1, c[2]), (x0, y1, c[3])], uv, False if role_ij == 6 else not stone)
            if role_ij == 6:                                                   # stairs: steps rising towards the neighbouring upper tile (flat floor when there is none)
                H, n_st = float(p["upper"]), max(1, int(p["stair_steps"]))
                up = next((d for d, (di, dj) in {"n": (0, -1), "e": (1, 0), "s": (0, 1), "w": (-1, 0)}.items()
                           if 0 <= i + di < tx and 0 <= j + dj < ty and int(roles[j + dj, i + di]) == 5), None)
                if up is not None:
                    wd, dp = x1 - x0, y1 - y0

                    def sp(t_, s_, z_):                                       # t_: 0 at the low edge .. 1 at the high edge, s_: across the stairs
                        return {"n": (x0 + s_ * wd, y0 + t_ * dp, z_), "s": (x0 + s_ * wd, y1 - t_ * dp, z_),
                                "e": (x0 + t_ * wd, y0 + s_ * dp, z_), "w": (x1 - t_ * wd, y0 + s_ * dp, z_)}[up]

                    def oriented(pts, want):                                  # flips a quad whose normal points away from `want`
                        ax_, ay_, az_ = (pts[1][k_] - pts[0][k_] for k_ in range(3))
                        bx_, by_, bz_ = (pts[2][k_] - pts[0][k_] for k_ in range(3))
                        nrm = (ay_ * bz_ - az_ * by_, az_ * bx_ - ax_ * bz_, ax_ * by_ - ay_ * bx_)
                        return pts if nrm[0] * want[0] + nrm[1] * want[1] + nrm[2] * want[2] >= 0 else pts[::-1]
                    low_dir = {"n": (0.0, -1.0, 0.0), "s": (0.0, 1.0, 0.0), "e": (-1.0, 0.0, 0.0), "w": (1.0, 0.0, 0.0)}[up]
                    for k_ in range(n_st):
                        t0_, t1_ = k_ / n_st, (k_ + 1) / n_st
                        zk, zk1 = H * k_ / n_st, H * (k_ + 1) / n_st
                        quad(oriented([sp(t0_, 0, zk1), sp(t1_, 0, zk1), sp(t1_, 1, zk1), sp(t0_, 1, zk1)], (0.0, 0.0, 1.0)), uv, False)
                        quad(oriented([sp(t0_, 0, zk), sp(t0_, 1, zk), sp(t0_, 1, zk1), sp(t0_, 0, zk1)], low_dir), uv, False)
                        for s_ in (0, 1):                                   # the sides of the step, hidden when it stands against a wall
                            quad(oriented([sp(t0_, s_, 0.0), sp(t1_, s_, 0.0), sp(t1_, s_, zk1), sp(t0_, s_, zk1)], ((-1.0, 0.0, 0.0) if s_ == 0 else (1.0, 0.0, 0.0)) if up in ("n", "s") else ((0.0, -1.0, 0.0) if s_ == 0 else (0.0, 1.0, 0.0))), uv, False)
                continue
            if not stone:
                continue
            z0 = min(c)
            ext = {k: not (0 <= ni < tx and 0 <= nj < ty and roles[nj, ni] == 2) for k, (ni, nj) in
                   {"e": (i + 1, j), "w": (i - 1, j), "n": (i, j - 1), "s": (i, j + 1)}.items()}
            E, W, N, S = (bevel if ext[k] else 0.0 for k in ("e", "w", "n", "s"))
            zt, zb2 = z0 + wall_h, z0 + wall_h - bevel
            n_bands = max(1, int(math.ceil((wall_h - bevel) / tm - 1e-6)))
            for edge in ("e", "w", "n", "s"):
                if not ext[edge]:
                    continue
                for bnd in range(n_bands):
                    za = z0 + bnd * tm
                    zb = min(zb2, za + tm)
                    if edge == "e":
                        pts = [(x1, y0, za), (x1, y1, za), (x1, y1, zb), (x1, y0, zb)]
                    elif edge == "w":
                        pts = [(x0, y1, za), (x0, y0, za), (x0, y0, zb), (x0, y1, zb)]
                    elif edge == "n":
                        pts = [(x1, y1, za), (x0, y1, za), (x0, y1, zb), (x1, y1, zb)]
                    else:
                        pts = [(x0, y0, za), (x1, y0, za), (x1, y0, zb), (x0, y0, zb)]
                    quad(pts, side_uv if atlas is not None else uv, False)
                if edge == "e":
                    pts = [(x1, y0, zb2), (x1, y1, zb2), (x1 - E, y1 - N, zt), (x1 - E, y0 + S, zt)]
                elif edge == "w":
                    pts = [(x0, y1, zb2), (x0, y0, zb2), (x0 + W, y0 + S, zt), (x0 + W, y1 - N, zt)]
                elif edge == "n":
                    pts = [(x1, y1, zb2), (x0, y1, zb2), (x0 + W, y1 - N, zt), (x1 - E, y1 - N, zt)]
                else:
                    pts = [(x0, y0, zb2), (x1, y0, zb2), (x1 - E, y0 + S, zt), (x0 + W, y0 + S, zt)]
                quad(pts, side_uv if atlas is not None else uv, False)
            quad([(x0 + W, y0 + S, zt), (x1 - E, y0 + S, zt), (x1 - E, y1 - N, zt), (x0 + W, y1 - N, zt)], uv, False)
    floor = int((roles == 0).sum())
    trees = []
    if p.get("trees", True) and (roles == 1).any():
        depth = _tilemap_depth(roles)
        rng = np.random.default_rng(23)
        step = max(1.0, float(p["tree_spacing"]))                 # a jittered lattice in tiles; only well inside the canopy (not on its fringe)
        for gy in np.arange(0.5, ty, step):
            for gx in np.arange(0.5, tx, step):
                fx, fy = gx + rng.uniform(-0.4, 0.4) * step, gy + rng.uniform(-0.4, 0.4) * step
                ci, cj = int(fx), int(fy)
                if 0 <= ci < tx and 0 <= cj < ty and roles[cj, ci] == 1 and depth[cj, ci] >= 1.5:
                    trees.append([fx * tm - ox, oy - fy * tm, float(tz[cj, ci])])
    layout = {"name": "tilemap", "tile_m": tm, "tiles": [tx, ty], "floor_share": floor / float(tx * ty), "size": [tx * tm, ty * tm],
              "roles": roles.tolist(), "props": props, "trees": trees, "walk": tilemap_walk_check(roles),
              "uvdims": [iw, ih], "atlas": atlas, "upper": float(p["upper"])}
    return (verts, faces, uvs, smooth), roles, layout


def _tilemap_material(path, image=None, name=None):
    name = name or "LA_Tilemap_" + os.path.basename(path)
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = image or bpy.data.images.load(path, check_existing=True)
    tex.interpolation = 'Closest'
    tex.location = (-400, 0)
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    _set_input(bsdf, "Roughness", 1.0)
    _set_input(bsdf, "Specular IOR Level", 0.0)
    return mat


def _tilemap_stone_material():
    mat = bpy.data.materials.get("LA_Tilemap_Stone")
    if mat is None:
        mat = bpy.data.materials.new("LA_Tilemap_Stone")
        mat.use_nodes = True
        bsdf = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        _set_input(bsdf, "Base Color", (0.52, 0.52, 0.56, 1.0))
        _set_input(bsdf, "Roughness", 0.9)
        mat.diffuse_color = (0.52, 0.52, 0.56, 1.0)
    return mat


def _plan_build_tilemap(context, node, world, seed, path):
    import numpy as np
    where = "/".join(path)
    p = {**PLAN_TILEMAP_DEFAULTS, **(node.get("params") or {})}
    try:
        (verts, faces, uvs, smooth), roles, layout = _build_tilemap(p)
    except PlanError as exc:
        raise PlanError("%s: %s" % (where, exc))
    mesh = bpy.data.meshes.new("Tilemap_" + node["id"])
    mesh.from_pydata(verts, [], faces)
    uv_layer = mesh.uv_layers.new(name="UVMap")
    flat = [c for uv in uvs for c in uv]
    # loops follow the faces in order, four per quad, in the same order as the vertices were added
    uv_layer.data.foreach_set("uv", flat)
    mesh.update()
    for poly, sm in zip(mesh.polygons, smooth):
        poly.use_smooth = sm
    atlas = layout.pop("atlas", None)
    if atlas is not None:                                          # the map + the tileset sheet as one picture (wall faces show a tile of the sheet)
        h_, w_ = atlas.shape[:2]
        img = bpy.data.images.new("LA_TilemapAtlas_" + node["id"], w_, h_)
        px = np.ones((h_, w_, 4), dtype=np.float32)
        px[..., :3] = np.clip(atlas[::-1] / 255.0, 0.0, 1.0)
        _set_prop(img.colorspace_settings, 'name', 'sRGB')
        img.pixels.foreach_set(px.ravel())
        img.update()
        img.pack()
        mat = _tilemap_material("", img, "LA_TilemapAtlas_" + node["id"])
    else:
        mat = _tilemap_material(bpy.path.abspath(p["image"]))
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(mesh.name, mesh)
    context.scene.collection.objects.link(obj)
    obj["gla_walk_layout"] = json.dumps({k: v for k, v in layout.items() if k not in ("roles", "trees", "props")})
    obj["gla_tilemap"] = json.dumps({"id": node["id"], "tile_m": layout["tile_m"], "tiles": layout["tiles"], "rows": ["".join(str(v) for v in row) for row in layout["roles"]],
                                     "props": layout["props"], "trees": [[round(v, 3) for v in t_] for t_ in layout["trees"]], "walk": layout["walk"], "upper": layout["upper"]})
    made = [obj]
    tm, (tx, ty) = layout["tile_m"], layout["tiles"]
    iw, ih = layout["uvdims"]
    ox, oy = tx * tm / 2.0, ty * tm / 2.0
    for k, pr in enumerate(layout["props"]):                      # every prop is its own object (a short box carrying its sprite), ready to be swapped for a model
        x0, y0, x1, y1 = pr["rect"]
        inset = 0.12 * tm
        bx0, bx1, by1, by0 = x0 * tm - ox + inset, (x1 + 1) * tm - ox - inset, oy - y0 * tm - inset, oy - (y1 + 1) * tm + inset
        h = float(p["prop_height"]) * (0.55 if pr["kind"] == "bush" else 1.0) * tm
        u0, u1 = x0 * p["tile"] / iw, (x1 + 1) * p["tile"] / iw
        v1, v0 = 1.0 - y0 * p["tile"] / ih, 1.0 - (y1 + 1) * p["tile"] / ih
        if pr["kind"] == "apse":                                  # a half column against a wall: a semicircular shaft bulging into the room, its flat side on the wall
            cx_, cy_ = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0
            rad = tm * 0.5
            wx, wy = {"n": (0.0, 1.0), "s": (0.0, -1.0), "e": (1.0, 0.0), "w": (-1.0, 0.0)}[pr.get("facing", "n")]
            ctr = (cx_ + wx * tm / 2.0, cy_ + wy * tm / 2.0)               # middle of the wall edge of the tile
            ux, uy = -wx, -wy                                              # into the room
            vx, vy = -wy, wx                                               # along the wall
            h = float(p["stone"]) * 0.97
            n_arc = 10
            ring0 = [(ctr[0] + rad * (math.cos(math.pi * i / n_arc) * vx + math.sin(math.pi * i / n_arc) * ux),
                      ctr[1] + rad * (math.cos(math.pi * i / n_arc) * vy + math.sin(math.pi * i / n_arc) * uy), 0.0) for i in range(n_arc + 1)]
            ring1 = [(x_, y_, h) for x_, y_, _z in ring0]
            v_ = ring0 + ring1
            m_ = n_arc + 1
            quads = [(i, i + 1, m_ + i + 1, m_ + i) for i in range(n_arc)] + [tuple(range(m_, 2 * m_))]
            tu0, tv0, tu1, tv1 = (x0 * p["tile"] / iw), 1.0 - (y1 + 1) * p["tile"] / ih, (x0 + 1) * p["tile"] / iw, 1.0 - y0 * p["tile"] / ih
            cap_uv = [(tu0 + (px_ - (cx_ - tm / 2.0)) / tm * (tu1 - tu0), tv0 + (py_ - (cy_ - tm / 2.0)) / tm * (tv1 - tv0)) for px_, py_, _z in ring1]
            uvs_ = [(tu0, tv0)] * (4 * n_arc) + cap_uv
            pm = bpy.data.meshes.new("TilemapProp_%s_%03d" % (node["id"], k))
            pm.from_pydata(v_, [], quads)
            uvl = pm.uv_layers.new(name="UVMap")
            uvl.data.foreach_set("uv", [c for uv_ in uvs_ for c in uv_])
            pm.update()
            pm.materials.append(_tilemap_stone_material())
            pm.materials.append(mat)
            for poly_ in pm.polygons:
                poly_.material_index = 1 if poly_.index == n_arc else 0
                poly_.use_smooth = poly_.index != n_arc
            pobj = bpy.data.objects.new(pm.name, pm)
            pobj["gla_prop"] = json.dumps({"kind": "apse", "rect": pr["rect"], "facing": pr.get("facing", "n")})
            context.scene.collection.objects.link(pobj)
            made.append(pobj)
            continue
        if pr["kind"] == "pillar":                                # a round pillar: a plain stone shaft and a cap that shows the tile's own picture
            cx, cy, rad, sides_ = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0, (bx1 - bx0) / 2.0, 14
            h = float(p["prop_height"]) * 1.3 * tm
            ring0 = [(cx + rad * math.cos(2 * math.pi * i / sides_), cy + rad * math.sin(2 * math.pi * i / sides_), 0.0) for i in range(sides_)]
            ring1 = [(x_, y_, h) for x_, y_, _z in ring0]
            v_ = ring0 + ring1
            quads = [(i, (i + 1) % sides_, sides_ + (i + 1) % sides_, sides_ + i) for i in range(sides_)] + [tuple(range(sides_, 2 * sides_))]
            uvs_ = [(u0, v0)] * (4 * sides_) + [(u0 + (u1 - u0) * (0.5 + 0.5 * math.cos(2 * math.pi * i / sides_)), v0 + (v1 - v0) * (0.5 + 0.5 * math.sin(2 * math.pi * i / sides_))) for i in range(sides_)]
            pm = bpy.data.meshes.new("TilemapProp_%s_%03d" % (node["id"], k))
            pm.from_pydata(v_, [], quads)
            uvl = pm.uv_layers.new(name="UVMap")
            uvl.data.foreach_set("uv", [c for uv_ in uvs_ for c in uv_])
            pm.update()
            pm.materials.append(_tilemap_stone_material())
            pm.materials.append(mat)
            for poly_ in pm.polygons:
                poly_.material_index = 1 if poly_.index == sides_ else 0
                poly_.use_smooth = poly_.index != sides_
            pobj = bpy.data.objects.new(pm.name, pm)
            pobj["gla_prop"] = json.dumps({"kind": pr["kind"], "rect": pr["rect"]})
            context.scene.collection.objects.link(pobj)
            made.append(pobj)
            continue
        v_ = [(bx0, by0, 0), (bx1, by0, 0), (bx1, by1, 0), (bx0, by1, 0), (bx0, by0, h), (bx1, by0, h), (bx1, by1, h), (bx0, by1, h)]
        quads = [(4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        pm = bpy.data.meshes.new("TilemapProp_%s_%03d" % (node["id"], k))
        pm.from_pydata(v_, [], quads)
        uvl = pm.uv_layers.new(name="UVMap")
        uvl.data.foreach_set("uv", [c for _q in quads for uv_ in ((u0, v0), (u1, v0), (u1, v1), (u0, v1)) for c in uv_])
        pm.update()
        pm.materials.append(mat)
        pobj = bpy.data.objects.new(pm.name, pm)
        pobj["gla_prop"] = json.dumps({"kind": pr["kind"], "rect": pr["rect"]})
        context.scene.collection.objects.link(pobj)
        made.append(pobj)
    if layout["trees"]:
        wood, leaf_a, leaf_b = get_or_create_wood_material('BROWN'), get_or_create_leaf_material('GREEN'), get_or_create_leaf_material('DARK')
        merged = _TowerMesh()
        rng = random.Random(seed)
        variants = {}
        for (x, y, z) in layout["trees"]:
            vkey = (rng.randrange(4), rng.randrange(3))
            if vkey not in variants:
                height = round(rng.uniform(3.4, 5.4) * tm * 2.0) / 2.0
                variants[vkey] = _build_tree_mesh({"height": height, "crown": 'ROUND' if vkey[1] != 2 else 'CONE', "leaf": 'GREEN'}, seed + vkey[0] * 7 + vkey[1])
            merged.append(variants[vkey], rot=rng.uniform(0.0, 6.28), offset=(x, y, z - 0.05),
                          mat_map={WOOD_SOURCE_SLOT: 0, LEAF_SOURCE_SLOT: 1 if rng.random() < 0.65 else 2})
        tmesh = merged.to_mesh("TilemapTrees_" + node["id"])
        for m_ in (wood, leaf_a, leaf_b):
            tmesh.materials.append(m_)
        tobj = bpy.data.objects.new(tmesh.name, tmesh)
        context.scene.collection.objects.link(tobj)
        made.append(tobj)
    for o_ in made:
        o_["gla_tilemap_id"] = node["id"]
    _plan_adopt_objects(context.scene, path, world, made)
    return made
