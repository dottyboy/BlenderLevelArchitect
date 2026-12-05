"""Plan file format: validation, layout, import, storage."""

import hashlib
import heapq
import json
import math
import os
import random
import re

import bpy
from collections import deque

from . import bl_info
from .common import _set_prop
from .scene import _objects_matching_prefix


PLAN_FORMAT = "gla-plan/1"


PLAN_TYPES = ("building", "compound", "block", "settlement", "terrain")


PLAN_ANCHOR_KINDS = ("door", "gate", "road", "path", "water", "stairs")


_PLAN_ID_RE = re.compile(r"^[a-z0-9_]+$")


class PlanError(ValueError):
    """A plan that cannot be read or built (malformed JSON, wrong format id...)."""


def plan_child_seed(parent_seed, child_id):
    """Seed derived from the parent's seed and the child's id (never Python's hash(), which
    changes between runs). Adding or removing a sibling cannot change this child's result."""
    digest = hashlib.sha1(("%d/%s" % (int(parent_seed), child_id)).encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") & 0x7FFFFFFF


def plan_node(node_id, node_type, kind="", **fields):
    """A new plan node with every standard field present. Extra keyword fields override defaults."""
    node = {
        "id": node_id, "type": node_type, "kind": kind, "name": fields.pop("name", node_id),
        "style": None, "seed": None,
        "transform": {"x": 0.0, "y": 0.0, "z": 0.0, "rot": 0.0},
        "footprint": None, "levels": [], "params": {}, "anchors": [], "children": [],
    }
    node.update(fields)
    return node


def plan_iter(root):
    """Pre-order walk yielding (node, path) where path is the tuple of ids from the root."""
    stack = [(root, (root["id"],))]
    while stack:
        node, path = stack.pop()
        yield node, path
        for child in reversed(node.get("children", [])):
            stack.append((child, path + (child["id"],)))


def plan_resolve(root):
    """Top-down inheritance: returns {path: dict(world=(x, y, z, rot_degrees), seed=int, style=str|None)}.
    A child's transform is local to its parent (offset rotated by the parent's rotation); an explicit
    `seed` wins, otherwise the seed is derived from the parent's; `style` is inherited when omitted."""
    resolved = {}
    for node, path in plan_iter(root):
        t = node.get("transform") or {}
        lx, ly, lz, lrot = (float(t.get("x", 0.0)), float(t.get("y", 0.0)),
                            float(t.get("z", 0.0)), float(t.get("rot", 0.0)))
        if len(path) == 1:
            world = (lx, ly, lz, lrot)
            seed = node["seed"] if node.get("seed") is not None else 0
            style = node.get("style")
        else:
            parent = resolved[path[:-1]]
            px, py, pz, prot = parent["world"]
            c, s = math.cos(math.radians(prot)), math.sin(math.radians(prot))
            world = (px + lx * c - ly * s, py + lx * s + ly * c, pz + lz, prot + lrot)
            seed = node["seed"] if node.get("seed") is not None else plan_child_seed(parent["seed"], node["id"])
            style = node.get("style") or parent["style"]
        resolved[path] = {"world": world, "seed": int(seed), "style": style}
    return resolved


def plan_parse_ref(ref):
    """'farm_1/gate' -> (('farm_1',), 'gate'); 'site/castle/gate' -> (('site', 'castle'), 'gate').
    The only place the reference syntax is parsed, so it can be extended without changing stored data."""
    parts = [p for p in str(ref).split("/") if p]
    if len(parts) < 2:
        raise PlanError("Anchor reference needs 'plan_id/anchor_id': %r" % (ref,))
    return tuple(parts[:-1]), parts[-1]


def plan_find_anchor(root, ref):
    """The anchor dict a reference points at, or None. The plan part may be a suffix of the node's path."""
    plan_path, anchor_id = plan_parse_ref(ref)
    n = len(plan_path)
    for node, path in plan_iter(root):
        if path[-n:] == plan_path:
            for anchor in node.get("anchors", []):
                if anchor.get("id") == anchor_id:
                    return anchor
    return None


def _poly_area(points):
    return 0.5 * sum(points[i][0] * points[(i + 1) % len(points)][1]
                     - points[(i + 1) % len(points)][0] * points[i][1] for i in range(len(points)))


def _segments_cross(a, b, c, d):
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    return o1 * o2 < 0 and o3 * o4 < 0


def plan_polygon_problem(points):
    """None if `points` is a usable footprint (>= 3 points, counter-clockwise, simple), else a short reason."""
    try:
        pts = [(float(p[0]), float(p[1])) for p in points]
    except (TypeError, ValueError, IndexError):
        return "footprint must be a list of [x, y] pairs"
    if len(pts) < 3:
        return "footprint needs at least 3 points"
    if _poly_area(pts) <= 1e-9:
        return "footprint must be counter-clockwise with area > 0"
    n = len(pts)
    for i in range(n):
        for j in range(i + 1, n):
            if abs(i - j) in (1, n - 1):
                continue
            if _segments_cross(pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n]):
                return "footprint crosses itself"
    return None


def _point_in_poly(pt, poly):
    x, y = pt
    inside = False
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


# Footprints for kinds that derive theirs from parameters (the node may still give its own).
def _footprint_castle(params):
    w, d = float(params.get("width", 30.0)), float(params.get("depth", 20.0))
    return [[-w / 2, -d / 2], [w / 2, -d / 2], [w / 2, d / 2], [-w / 2, d / 2]]


def _footprint_tower(params, sides=16):
    r = float(params.get("radius", 3.0))
    return [[r * math.cos(2 * math.pi * i / sides), r * math.sin(2 * math.pi * i / sides)] for i in range(sides)]


PLAN_DEFAULT_FOOTPRINTS = {"castle": _footprint_castle, "tower": _footprint_tower}


def plan_footprint(node):
    """The node's own footprint, else the default derived from its kind and params, else None."""
    if node.get("footprint"):
        return node["footprint"]
    shape = (node.get("params") or {}).get("shape")
    if isinstance(shape, dict) and shape.get("kind", "rect") in PLAN_SHAPE_KINDS:
        return plan_shape_polygon(shape)
    maker = PLAN_DEFAULT_FOOTPRINTS.get(node.get("kind"))
    if not maker:
        return None
    params = node.get("params", {})
    pack = PLAN_PACKS.get(node.get("style") or "")
    if pack is not None:                                  # a style pack may change a kind's default size
        defaults = pack["kinds"].get(node.get("kind"), {})
        params = {**{k: v for k, v in defaults.items() if k in ("width", "depth")}, **params}
    return maker(params)


def plan_validate(root):
    """Returns (errors, warnings), lists of strings. Errors stop a build; warnings are reported only."""
    errors, warnings = [], []
    if not isinstance(root, dict):
        return ["plan must be an object"], []
    for node, path in plan_iter(root):
        where = "/".join(path)
        nid = node.get("id", "")
        if not isinstance(nid, str) or not _PLAN_ID_RE.match(nid):
            errors.append("%s: id must match [a-z0-9_]+" % where)
        if node.get("type") not in PLAN_TYPES:
            errors.append("%s: unknown type %r" % (where, node.get("type")))
        seen = set()
        for child in node.get("children", []):
            if child.get("id") in seen:
                errors.append("%s: duplicate child id %r" % (where, child.get("id")))
            seen.add(child.get("id"))
        fp = plan_footprint(node)
        if fp is None:
            if node.get("type") in ("building", "compound"):
                errors.append("%s: %s needs a footprint" % (where, node.get("type")))
        else:
            problem = plan_polygon_problem(fp)
            if problem:
                errors.append("%s: %s" % (where, problem))
        shp = (node.get("params") or {}).get("shape")
        if shp is not None and (not isinstance(shp, dict) or shp.get("kind", "rect") not in PLAN_SHAPE_KINDS):
            errors.append("%s: shape.kind must be one of %s" % (where, ", ".join(PLAN_SHAPE_KINDS)))
        gen_ = (node.get("params") or {}).get("road_generator")
        if gen_ is not None and (not isinstance(gen_, dict) or gen_.get("kind", "grid") not in ("grid", "organic", "ring")):
            errors.append("%s: road_generator.kind must be grid, organic or ring" % where)
        if node.get("type") == "terrain":
            try:
                plan_terrain_params(node.get("params"))
            except PlanError as exc:
                errors.append("%s: %s" % (where, exc))
        if node.get("type") == "block":
            problem = _block_graph_problem(node.get("params") or {})
            if problem:
                errors.append("%s: %s" % (where, problem))
        for rule in (node.get("params") or {}).get("layout") or []:
            problem = _layout_rule_problem(rule)
            if problem:
                errors.append("%s: %s" % (where, problem))
        if node.get("style") not in (None, "mixed", *PLAN_STYLES):
            errors.append("%s: unknown style %r (known: %s, mixed)" % (where, node.get("style"), ", ".join(PLAN_STYLES)))
        zs = [lv.get("z", 0.0) for lv in node.get("levels", [])]
        if any(b <= a for a, b in zip(zs, zs[1:])):
            errors.append("%s: levels must have strictly increasing z" % where)
        for anchor in node.get("anchors", []):
            if anchor.get("kind") not in PLAN_ANCHOR_KINDS:
                errors.append("%s: anchor %r has unknown kind %r" % (where, anchor.get("id"), anchor.get("kind")))
        for key in ("from", "to"):
            ref = (node.get("params") or {}).get(key)
            if ref is not None:
                try:
                    found = plan_find_anchor(root, ref)
                except PlanError as exc:
                    errors.append("%s: %s" % (where, exc))
                    continue
                if found is None:
                    errors.append("%s: params.%s -> unknown anchor %r" % (where, key, ref))
    # children inside the parent's footprint (warning), in the parent's local frame
    for node, path in plan_iter(root):
        parent_fp = plan_footprint(node)
        if not parent_fp or plan_polygon_problem(parent_fp) or (node.get("params") or {}).get("allow_outside"):
            continue
        for child in node.get("children", []):
            cfp = plan_footprint(child)
            if not cfp or plan_polygon_problem(cfp):
                continue
            t = child.get("transform") or {}
            c, s = math.cos(math.radians(t.get("rot", 0.0))), math.sin(math.radians(t.get("rot", 0.0)))
            for px, py in cfp:
                gx = t.get("x", 0.0) + px * c - py * s
                gy = t.get("y", 0.0) + px * s + py * c
                if not _point_in_poly((gx, gy), parent_fp):
                    warnings.append("%s/%s: footprint reaches outside its parent" % ("/".join(path), child.get("id")))
                    break
    return errors, warnings


# ------------------------------------------------------------------------------
# Automatic layout. A compound may carry `params.layout`, a list of rules
#   {"kind": "house", "count": 3 | [2, 4], "near": "free" | "wall", "min_gap": 2.0, "params": {...}}
# that are expanded into ordinary child plans at build time (the stored plan is not
# changed; `Freeze Layout` writes the result into it). Existing children are
# obstacles; a corridor from every gate anchor to the layout target stays free; every
# placed footprint lies inside the compound with a margin, and buildings turn their
# door (local -y) toward the target. Placement is seeded: same plan, same result.
# ------------------------------------------------------------------------------
def _poly_transform(points, x, y, rot_deg):
    c, s = math.cos(math.radians(rot_deg)), math.sin(math.radians(rot_deg))
    return [(x + px * c - py * s, y + px * s + py * c) for px, py in points]


def _convex_hull(points):
    pts = sorted(set((round(p[0], 6), round(p[1], 6)) for p in points))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _convex_gap(a, b):
    """Largest separation found along the edge normals of two convex polygons (>0 means they are apart by at
    least that much along some axis, <= 0 means they overlap)."""
    best = -1e9
    for poly in (a, b):
        n = len(poly)
        for i in range(n):
            ex, ey = poly[(i + 1) % n][0] - poly[i][0], poly[(i + 1) % n][1] - poly[i][1]
            ln = math.hypot(ex, ey)
            if ln < 1e-9:
                continue
            nx, ny = ey / ln, -ex / ln
            pa = [p[0] * nx + p[1] * ny for p in a]
            pb = [p[0] * nx + p[1] * ny for p in b]
            best = max(best, max(min(pb) - max(pa), min(pa) - max(pb)))
    return best


def _dist_point_segment(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


def _inside_with_margin(poly, container, margin):
    n = len(container)
    for p in poly:
        if not _point_in_poly(p, container):
            return False
        if min(_dist_point_segment(p, container[i], container[(i + 1) % n]) for i in range(n)) < margin:
            return False
    return True


def _layout_corridors(node, target_xy, width):
    """Rectangles (as polygons) from each of the compound's gate anchors to the target."""
    out = []
    if target_xy is None:
        return out
    for anchor in node.get("anchors", []):
        if anchor.get("kind") != "gate":
            continue
        gx, gy = anchor["pos"][0], anchor["pos"][1]
        dx, dy = target_xy[0] - gx, target_xy[1] - gy
        ln = math.hypot(dx, dy)
        if ln < 1e-6:
            continue
        ux, uy, hw = dx / ln, dy / ln, max(width, float(anchor.get("width", 3.0))) / 2.0
        px, py = -uy * hw, ux * hw
        out.append([(gx + px, gy + py), (gx - px, gy - py), (target_xy[0] - px, target_xy[1] - py), (target_xy[0] + px, target_xy[1] + py)])
    return out


def _concrete_style(rng, style):
    """The style of one generated child: a `mixed` parent gives each child a random concrete pack (so its footprint
    is known while the layout is computed); otherwise None = inherit."""
    if style == 'mixed':
        names_ = [n_ for n_ in PLAN_STYLES if n_ != 'ink']
        return names_[rng.randrange(len(names_))]
    return None


def _apply_vary(rng, params, rule, style=None):
    """Per-building random choice from rule["vary"] = {"brick_color": [...], "roof_color": [...]} (any param).
    Brick tints and tile roofs belong to the medieval pack, so they are not applied under another style."""
    for key, choices in (rule.get("vary") or {}).items():
        pick = rng.choice(list(choices))                  # always draw, so the rest of the layout does not shift
        if key in ("brick_color", "roof_color") and style not in (None, 'medieval'):
            continue
        params[key] = pick
    return params


def _vary_problem(rule):
    vary = rule.get("vary")
    if vary is None:
        return None
    if not isinstance(vary, dict) or not all(isinstance(v, (list, tuple)) and v for v in vary.values()):
        return "'vary' must map parameter names to non-empty lists"
    return None


# ------------------------------------------------------------------------------
# Noise, free-form shapes and road generators. A footprint can come from `params.shape`
# ({"kind": "rect|circle|ellipse|blob|lshape", "width", "depth", "irregularity", "seed"}) and a
# block can generate its roads from `params.road_generator`
# ({"kind": "grid|ring|organic", ...}); everything is seeded and deterministic.
# ------------------------------------------------------------------------------
def _hash01(ix, iy, seed):
    """A deterministic pseudo-random float in [0, 1) for an integer lattice point."""
    h = (ix * 374761393 + iy * 668265263 + int(seed) * 2147483647) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    h ^= h >> 16
    return (h & 0xFFFFFF) / float(0x1000000)


def plan_noise2(x, y, seed=0):
    """Smooth value noise in [0, 1) (quintic-interpolated lattice values)."""
    ix, iy = math.floor(x), math.floor(y)
    fx, fy = x - ix, y - iy
    fx, fy = fx * fx * fx * (fx * (fx * 6 - 15) + 10), fy * fy * fy * (fy * (fy * 6 - 15) + 10)
    a, b = _hash01(ix, iy, seed), _hash01(ix + 1, iy, seed)
    c, d = _hash01(ix, iy + 1, seed), _hash01(ix + 1, iy + 1, seed)
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


def plan_fbm2(x, y, seed=0, octaves=3):
    """Fractal noise in [0, 1): octaves of plan_noise2 at doubling frequency and halving weight."""
    total, amp, norm, freq = 0.0, 1.0, 0.0, 1.0
    for o in range(octaves):
        total += amp * plan_noise2(x * freq, y * freq, seed + 101 * o)
        norm += amp
        amp *= 0.5
        freq *= 2.0
    return total / norm


PLAN_SHAPE_KINDS = ("rect", "circle", "ellipse", "blob", "lshape")


def plan_shape_polygon(shape):
    """Counter-clockwise footprint polygon for a shape description (centred on the origin)."""
    kind = shape.get("kind", "rect")
    w, d = float(shape.get("width", 40.0)), float(shape.get("depth", shape.get("width", 40.0)))
    seed = int(shape.get("seed", 0))
    irr = float(shape.get("irregularity", 0.25))
    if kind == "rect":
        return [[-w / 2, -d / 2], [w / 2, -d / 2], [w / 2, d / 2], [-w / 2, d / 2]]
    if kind == "lshape":
        cx, cy = w * 0.45, d * 0.45
        return [[-w / 2, -d / 2], [w / 2, -d / 2], [w / 2, -d / 2 + cy], [-w / 2 + cx, -d / 2 + cy], [-w / 2 + cx, d / 2], [-w / 2, d / 2]]
    n = max(12, int(shape.get("points", 28 if kind == "blob" else 24)))
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        r = 1.0
        if kind == "blob":
            r = 1.0 + irr * (2.0 * plan_fbm2(math.cos(a) * 1.3 + 7.0, math.sin(a) * 1.3 + 7.0, seed) - 1.0)
            r = max(0.45, r)
        pts.append([round(w / 2 * r * math.cos(a), 3), round(d / 2 * r * math.sin(a), 3)])
    return pts


def plan_generate_roads(gen, seed):
    """Road graph {"nodes", "edges"} from a generator description; deterministic for (gen, seed)."""
    kind = gen.get("kind", "grid")
    seed = int(gen.get("seed", seed)) % 1_000_000
    nodes, edges = {}, []

    def add(nid, x, y):
        nodes[nid] = [round(x, 3), round(y, 3)]
        return nid

    if kind in ("grid", "organic"):
        cols, rows = max(1, int(gen.get("cols", 3))), max(1, int(gen.get("rows", 3)))
        cell = float(gen.get("cell", 24.0))
        jitter = float(gen.get("jitter", 0.0 if kind == "grid" else 0.18)) * cell
        amp = float(gen.get("amplitude", 0.0 if kind == "grid" else 0.22)) * cell
        seg = float(gen.get("segment", 8.0))
        x0, y0 = -cols * cell / 2.0, -rows * cell / 2.0

        def corner(i, j):
            nid = "n_%d_%d" % (i, j)
            if nid not in nodes:
                dx = (plan_noise2(i * 1.7, j * 1.7, seed) - 0.5) * 2 * jitter
                dy = (plan_noise2(i * 1.7 + 50, j * 1.7 + 50, seed) - 0.5) * 2 * jitter
                add(nid, x0 + i * cell + dx, y0 + j * cell + dy)
            return nid

        def link(a, b, tag):
            pa, pb = nodes[a], nodes[b]
            length = math.hypot(pb[0] - pa[0], pb[1] - pa[1])
            pieces = max(1, int(round(length / seg))) if amp > 0 else 1
            prev = a
            for k in range(1, pieces):
                t = k / pieces
                x, y = pa[0] + (pb[0] - pa[0]) * t, pa[1] + (pb[1] - pa[1]) * t
                x += (plan_fbm2(x * 0.05, y * 0.05, seed + 7) - 0.5) * 2 * amp
                y += (plan_fbm2(x * 0.05 + 31, y * 0.05 + 31, seed + 9) - 0.5) * 2 * amp
                mid = add("%s_%d" % (tag, k), x, y)
                edges.append([prev, mid])
                prev = mid
            edges.append([prev, b])

        for j in range(rows + 1):
            for i in range(cols):
                link(corner(i, j), corner(i + 1, j), "h_%d_%d" % (i, j))
        for i in range(cols + 1):
            for j in range(rows):
                link(corner(i, j), corner(i, j + 1), "v_%d_%d" % (i, j))
    elif kind == "ring":
        radius = float(gen.get("radius", 32.0))
        rings = max(1, int(gen.get("rings", 2)))
        spokes = max(0, int(gen.get("spokes", 6)))
        seg_n = max(12, int(gen.get("segments", 24)))
        wobble = float(gen.get("wobble", 0.0))
        add("c", 0.0, 0.0)
        for r in range(1, rings + 1):
            rr = radius * r / rings
            for k in range(seg_n):
                a = 2 * math.pi * k / seg_n
                w = 1.0 + wobble * (2.0 * plan_fbm2(math.cos(a) + r * 3, math.sin(a) + r * 3, seed) - 1.0)
                add("r%d_%d" % (r, k), rr * w * math.cos(a), rr * w * math.sin(a))
            for k in range(seg_n):
                edges.append(["r%d_%d" % (r, k), "r%d_%d" % (r, (k + 1) % seg_n)])
        for s_ in range(spokes):
            k = int(round(s_ * seg_n / spokes)) % seg_n
            prev = "c"
            for r in range(1, rings + 1):
                nid = "r%d_%d" % (r, k)
                edges.append([prev, nid])
                prev = nid
    else:
        raise PlanError("road_generator kind %r is not one of grid, organic, ring" % (kind,))
    return {"nodes": nodes, "edges": edges}


def _plan_materialise_shapes_and_roads(node, seed):
    """Fills in a footprint from params.shape and a road graph from params.road_generator (on the expanded copy)."""
    params = node.get("params") or {}
    if not node.get("footprint") and isinstance(params.get("shape"), dict):
        node["footprint"] = plan_shape_polygon(params["shape"])
    if node.get("type") == "block" and not params.get("road_graph") and isinstance(params.get("road_generator"), dict):
        node["params"] = dict(params)
        node["params"]["road_graph"] = plan_generate_roads(params["road_generator"], plan_child_seed(seed, "roads"))


def _layout_rule_problem(rule):
    if not isinstance(rule, dict) or not isinstance(rule.get("kind"), str):
        return "each layout rule needs a string 'kind'"
    count = rule.get("count", 1)
    ok = (isinstance(count, int) and not isinstance(count, bool) and count >= 0) or (
        isinstance(count, (list, tuple)) and len(count) == 2 and all(isinstance(c, int) and not isinstance(c, bool) and c >= 0 for c in count)
        and count[0] <= count[1])
    if not ok:
        return "layout count must be an integer >= 0 or [min, max]"
    if rule.get("near", "free") not in ("free", "wall", "ring", "attach"):
        return "layout 'near' must be 'free', 'wall', 'ring' or 'attach'"
    ring = rule.get("ring")
    if ring is not None and not (isinstance(ring, (list, tuple)) and len(ring) == 2
                                 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in ring) and 0 <= ring[0] <= ring[1]):
        return "layout 'ring' must be [inner, outer] radii"
    if rule.get("at", None) not in (None, "corners"):
        return "layout 'at' must be 'corners'"
    if _vary_problem(rule):
        return _vary_problem(rule)
    gap = rule.get("min_gap", 2.0)
    if isinstance(gap, bool) or not isinstance(gap, (int, float)) or gap < 0:
        return "layout min_gap must be a number >= 0"
    return None


def _expand_compound(node, seed, style=None):
    """Returns (generated_children, warnings) for one compound's layout rules."""
    params = node.get("params") or {}
    rules = params.get("layout") or []
    fp_local = plan_footprint(node)
    if not rules or not fp_local or plan_polygon_problem(fp_local):
        return [], []
    container = [tuple(p) for p in fp_local]
    margin = float(params.get("layout_margin", 1.5)) + (float(params.get("fence_thickness", 0.5)) if params.get("fence", "none") != "none" else 0.0)
    target = None
    target_id = params.get("layout_target")
    cxs, cys = [p[0] for p in container], [p[1] for p in container]
    centre = (sum(cxs) / len(cxs), sum(cys) / len(cys))
    for child in node.get("children", []):
        if (target_id and child.get("id") == target_id) or (not target_id and child.get("kind") in ("castle", "keep")):
            t = child.get("transform") or {}
            target = (float(t.get("x", 0.0)), float(t.get("y", 0.0)))
            break
    if target is None:
        target = centre                            # no castle / layout_target: doors face the middle of the compound
    placed = []                                    # convex polygons already taken (existing children first)
    for child in node.get("children", []):
        cfp = plan_footprint(child)
        if cfp and not plan_polygon_problem(cfp):
            t = child.get("transform") or {}
            placed.append(_convex_hull(_poly_transform(cfp, t.get("x", 0.0), t.get("y", 0.0), t.get("rot", 0.0))))
    corridors = [_convex_hull(c) for c in _layout_corridors(node, target, float(params.get("corridor_width", 5.0)))]
    used_ids = {c.get("id") for c in node.get("children", [])}
    out, warnings = [], []
    for ri, rule in enumerate(rules):
        rng = random.Random(plan_child_seed(seed, "layout%d_%s" % (ri, rule["kind"])))
        count = rule.get("count", 1)
        n = rng.randint(count[0], count[1]) if isinstance(count, (list, tuple)) else count
        gap = float(rule.get("min_gap", 2.0))
        proto = plan_node("proto", "building", rule["kind"], params=dict(rule.get("params") or {}), style=style if style != 'mixed' else None)
        base = plan_footprint(proto)
        if not base:
            warnings.append("layout: kind %r has no footprint, skipped" % rule["kind"])
            continue
        if rule.get("at") == "corners":
            # one building centred on every vertex of the footprint (corner towers of the enclosure): not tested
            # against the fence, only against what is already placed
            every = max(1, int(rule.get("every", 1)))
            for vi, (vx, vy) in enumerate(container):
                if vi % every:
                    continue
                if any(a_.get("kind") == "gate" and math.hypot(vx - a_["pos"][0], vy - a_["pos"][1]) < float(a_.get("width", 4.0)) / 2.0 + 4.0
                       for a_ in node.get("anchors", [])):
                    continue                                              # never a tower in the gateway
                poly = _convex_hull(_poly_transform(base, vx, vy, 0.0))
                if any(_convex_gap(poly, q) <= 0.0 for q in placed):
                    warnings.append("layout: a corner %s overlaps another building and was skipped" % rule["kind"])
                    continue
                placed.append(poly)
                k = 1
                while "%s_%d" % (rule["kind"], k) in used_ids:
                    k += 1
                cid = "%s_%d" % (rule["kind"], k)
                used_ids.add(cid)
                child = plan_node(cid, "building", rule["kind"], params=_apply_vary(rng, dict(rule.get("params") or {}), rule, style),
                                  transform={"x": round(vx, 3), "y": round(vy, 3), "z": 0.0, "rot": 0.0})
                child["generated"] = True
                out.append(child)
            continue
        not_placed = 0
        for _ in range(n):
            cstyle = _concrete_style(rng, style)
            if cstyle:
                base = plan_footprint(plan_node("proto", "building", rule["kind"], params=dict(rule.get("params") or {}), style=cstyle))
            for attempt in range(250):
                if rule.get("near") == "attach":
                    cparams = _apply_vary(rng, dict(rule.get("params") or {}), rule, style)
                    base = plan_footprint(plan_node("proto", "building", rule["kind"], params=cparams))
                    mods = [(c_, _hut_walls_of(c_)) for c_ in list(node.get("children", [])) + out
                            if c_.get("kind") == "hut" and (c_.get("transform") or {}).get("rot", 0.0) == 0.0
                            and _hut_walls_of(c_)[2] in ("BOX", "AFRAME")]
                    bw, bd = max(q[0] for q in base) - min(q[0] for q in base), max(q[1] for q in base) - min(q[1] for q in base)
                    if mods:
                        anchor_c, (aw, ad, _f) = mods[rng.randrange(len(mods))]
                        at = anchor_c["transform"]
                        side = rng.choice(("E", "W", "N", "S"))
                        if side in ("E", "W"):
                            sgn = 1.0 if side == "E" else -1.0
                            cx, cy = at["x"] + sgn * (aw / 2.0 + bw / 2.0), at["y"]
                        else:
                            sgn = 1.0 if side == "N" else -1.0
                            cx, cy = at["x"], at["y"] + sgn * (ad / 2.0 + bd / 2.0)
                        rot = 0.0
                        opposite = {"E": "W", "W": "E", "N": "S", "S": "N"}[side]
                    else:                                   # the first module: anywhere inside
                        xs, ys = [q[0] for q in container], [q[1] for q in container]
                        cx, cy = rng.uniform(min(xs), max(xs)), rng.uniform(min(ys), max(ys))
                        rot, anchor_c, side, opposite = 0.0, None, None, None
                    poly = _convex_hull(_poly_transform(base, cx, cy, rot))
                    if not _inside_with_margin(poly, container, margin):
                        continue
                    if any(_convex_gap(poly, q) < -2e-3 for q in placed) or any(_convex_gap(poly, q) <= 0.0 for q in corridors):
                        continue
                    # only the module it is joined to may touch: everything else keeps the minimum gap
                    if any(2e-3 < _convex_gap(poly, q) < gap for q in placed):
                        continue
                    placed.append(poly)
                    k = 1
                    while "%s_%d" % (rule["kind"], k) in used_ids:
                        k += 1
                    cid = "%s_%d" % (rule["kind"], k)
                    used_ids.add(cid)
                    if side is not None:
                        cparams["doors"] = sorted(set(cparams.get("doors", [])) | {opposite})
                        ap = anchor_c.setdefault("params", {})
                        if anchor_c.get("generated"):
                            ap["doors"] = sorted(set(ap.get("doors", [])) | {side})
                    child = plan_node(cid, "building", rule["kind"], params=cparams,
                                      transform={"x": round(cx, 3), "y": round(cy, 3), "z": 0.0, "rot": rot})
                    child["generated"] = True
                    out.append(child)
                    break
                if rule.get("near") == "wall":
                    i = rng.randrange(len(container))
                    a, b = container[i], container[(i + 1) % len(container)]
                    f = rng.random()
                    ex, ey = b[0] - a[0], b[1] - a[1]
                    ln = math.hypot(ex, ey) or 1.0
                    inward = (-ey / ln, ex / ln)
                    depth = max(abs(p[1]) for p in base) + margin + 0.3
                    cx, cy = a[0] + ex * f + inward[0] * depth, a[1] + ey * f + inward[1] * depth
                elif rule.get("near") == "ring":
                    r0, r1 = rule.get("ring", [6.0, 14.0])
                    ang = rng.uniform(0.0, 2.0 * math.pi)
                    rad = rng.uniform(r0, r1)
                    cx, cy = centre[0] + rad * math.cos(ang), centre[1] + rad * math.sin(ang)
                else:
                    xs, ys = [p[0] for p in container], [p[1] for p in container]
                    cx, cy = rng.uniform(min(xs), max(xs)), rng.uniform(min(ys), max(ys))
                if target is not None:
                    want = math.degrees(math.atan2(target[1] - cy, target[0] - cx))      # direction the door should face
                    rot = min((0.0, 90.0, 180.0, 270.0), key=lambda r: abs(((want - (r - 90.0) + 180.0) % 360.0) - 180.0))
                else:
                    rot = rng.choice((0.0, 90.0, 180.0, 270.0))
                poly = _convex_hull(_poly_transform(base, cx, cy, rot))
                if not _inside_with_margin(poly, container, margin):
                    continue
                if any(_convex_gap(poly, q) < gap for q in placed) or any(_convex_gap(poly, q) <= 0.0 for q in corridors):
                    continue
                placed.append(poly)
                k = 1
                while "%s_%d" % (rule["kind"], k) in used_ids:
                    k += 1
                cid = "%s_%d" % (rule["kind"], k)
                used_ids.add(cid)
                child = plan_node(cid, "building", rule["kind"], params=_apply_vary(rng, dict(rule.get("params") or {}), rule, style),
                                  transform={"x": round(cx, 3), "y": round(cy, 3), "z": 0.0, "rot": rot})
                if cstyle:
                    child["style"] = cstyle
                child["generated"] = True
                out.append(child)
                break
            else:
                not_placed += 1
        if not_placed:
            warnings.append("layout: placed %d of %d %s (no room left)" % (n - not_placed, n, rule["kind"]))
    return out, warnings


# ------------------------------------------------------------------------------
# Blocks: a road graph plus lots along it. `params.road_graph` = {"nodes": {id: [x, y]},
# "edges": [[a, b] | [a, b, {"width": w}]]} (straight edges, block-local metres). Buildings
# are generated along both sides of every edge, their door turned toward the road, and
# skipped where they would touch a road, another building or the block's footprint.
#   lot_width, lot_depth, setback, lot_gap, skip_chance, road_width,
#   fill: [{"kind": "house", "weight": 3, "params": {...},
#           "size": {"width": [6, 9], "depth": [5, 7], "floors": [1, 2]}}]
# A block with params.from / params.to (anchor references) and no road_graph becomes a straight road
# between those two anchors. Dead ends of the graph get `road` anchors (id = node id).
# ------------------------------------------------------------------------------
PLAN_BLOCK_DEFAULTS = dict(lot_width=9.0, lot_depth=12.0, setback=1.5, lot_gap=1.0, skip_chance=0.1, road_width=5.0)


PLAN_BLOCK_DEFAULT_FILL = [{"kind": "house", "weight": 1}]


def plan_block_graph(node):
    """(nodes {id: (x, y)}, edges [(a, b, width)]) from a block's road_graph; ([], []) when it has none."""
    params = node.get("params") or {}
    graph = params.get("road_graph")
    if not graph:
        return {}, []
    width0 = float(params.get("road_width", PLAN_BLOCK_DEFAULTS["road_width"]))
    nodes = {k: (float(v[0]), float(v[1])) for k, v in graph.get("nodes", {}).items()}
    edges = []
    for e in graph.get("edges", []):
        opts = e[2] if len(e) > 2 and isinstance(e[2], dict) else {}
        edges.append((e[0], e[1], float(opts.get("width", width0))))
    return nodes, edges


def _block_graph_problem(params):
    graph = params.get("road_graph")
    if graph is None:
        return None
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), dict) or not isinstance(graph.get("edges"), list):
        return "road_graph needs 'nodes' (object) and 'edges' (list)"
    for k, v in graph["nodes"].items():
        if not (isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in v)):
            return "road_graph node %r must be [x, y]" % (k,)
    for e in graph["edges"]:
        if not isinstance(e, (list, tuple)) or len(e) < 2 or e[0] not in graph["nodes"] or e[1] not in graph["nodes"]:
            return "road_graph edge %r refers to an unknown node" % (e,)
        if e[0] == e[1]:
            return "road_graph edge %r joins a node to itself" % (e,)
        a, b = graph["nodes"][e[0]], graph["nodes"][e[1]]
        if math.hypot(a[0] - b[0], a[1] - b[1]) < 1.0:
            return "road_graph edge %r is shorter than 1 m" % (e,)
        if len(e) > 2 and isinstance(e[2], dict):
            w = e[2].get("width", 5.0)
            if isinstance(w, bool) or not isinstance(w, (int, float)) or not 1.0 <= w <= 20.0:
                return "road width must be 1..20 m"
    for key, lo, hi in (("road_width", 1.0, 20.0), ("lot_width", 3.0, 30.0), ("lot_depth", 3.0, 40.0),
                        ("setback", 0.0, 10.0), ("lot_gap", 0.0, 10.0), ("skip_chance", 0.0, 1.0)):
        v = params.get(key)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi):
            return "%s must be a number in %s..%s" % (key, lo, hi)
    for rule in params.get("fill") or []:
        if not isinstance(rule, dict) or not isinstance(rule.get("kind"), str):
            return "each fill rule needs a string 'kind'"
        if _vary_problem(rule):
            return _vary_problem(rule)
        w = rule.get("weight", 1)
        if isinstance(w, bool) or not isinstance(w, (int, float)) or w < 0:
            return "fill weight must be a number >= 0"
        for key, rng_ in (rule.get("size") or {}).items():
            if not (isinstance(rng_, (list, tuple)) and len(rng_) == 2 and rng_[0] <= rng_[1]):
                return "fill size %r must be [min, max]" % (key,)
    return None


def _edge_rect(a, b, half_width):
    """The road ribbon of one edge as a polygon (extended by half a width at both ends)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    ln = math.hypot(dx, dy)
    ux, uy = dx / ln, dy / ln
    px, py = -uy * half_width, ux * half_width
    ax, ay, bx, by = a[0] - ux * half_width, a[1] - uy * half_width, b[0] + ux * half_width, b[1] + uy * half_width
    return [(ax + px, ay + py), (bx + px, by + py), (bx - px, by - py), (ax - px, ay - py)]


def _anchor_world(root, resolved, ref):
    """World (x, y, z) of the anchor a reference points at, or None."""
    plan_path, anchor_id = plan_parse_ref(ref)
    n = len(plan_path)
    for node, path in plan_iter(root):
        if path[-n:] == plan_path:
            for anchor in node.get("anchors", []):
                if anchor.get("id") == anchor_id:
                    wx, wy, wz, wrot = resolved[path]["world"]
                    c, s = math.cos(math.radians(wrot)), math.sin(math.radians(wrot))
                    px, py = anchor["pos"][0], anchor["pos"][1]
                    return (wx + px * c - py * s, wy + px * s + py * c, wz + (anchor["pos"][2] if len(anchor["pos"]) > 2 else 0.0))
    return None


def _expand_block(node, seed, style=None, obstacles=()):
    """(generated buildings, road-end anchors, warnings) for one block."""
    params = node.get("params") or {}
    nodes, edges = plan_block_graph(node)
    if not edges:
        return [], [], []
    p = {**PLAN_BLOCK_DEFAULTS, **params}
    fills = params["fill"] if "fill" in params else PLAN_BLOCK_DEFAULT_FILL        # "fill": [] = a bare road, no lots
    if not fills:
        return [], [], []
    rng = random.Random(plan_child_seed(seed, "block"))
    footprint = plan_footprint(node)
    container = [tuple(q) for q in footprint] if footprint and not plan_polygon_problem(footprint) else None
    roads = [_convex_hull(_edge_rect(nodes[a], nodes[b], w / 2.0)) for a, b, w in edges]
    placed, out, warnings = [list(o) for o in obstacles], [], []         # obstacles: what other plans already occupy (block coordinates)
    used_ids = {c.get("id") for c in node.get("children", [])}
    for child in node.get("children", []):
        cfp = plan_footprint(child)
        if cfp and not plan_polygon_problem(cfp):
            t = child.get("transform") or {}
            placed.append(_convex_hull(_poly_transform(cfp, t.get("x", 0.0), t.get("y", 0.0), t.get("rot", 0.0))))
    weights = [max(0.0, float(r.get("weight", 1))) for r in fills]
    total = tried = 0
    for (a, b, w), _road in zip(edges, roads):
        ax, ay = nodes[a]
        bx, by = nodes[b]
        L = math.hypot(bx - ax, by - ay)
        ux, uy = (bx - ax) / L, (by - ay) / L
        for side in (1.0, -1.0):
            nx, ny = -uy * side, ux * side
            u = p["lot_width"] / 2.0 if L >= p["lot_width"] else L / 2.0
            while u + min(p["lot_width"], L) / 2.0 <= L + 1e-6:
                total += 1
                step = (p["lot_width"] + p["lot_gap"]) if L >= p["lot_width"] else L + 1.0
                rule = rng.choices(fills, weights=weights if sum(weights) > 0 else None)[0]
                if rng.random() < p["skip_chance"]:
                    u += step
                    continue
                bparams = dict(rule.get("params") or {})
                for key, (lo, hi) in (rule.get("size") or {}).items():
                    bparams[key] = rng.randint(int(lo), int(hi)) if key == "floors" else round(rng.uniform(lo, hi), 2)
                _apply_vary(rng, bparams, rule, style)
                cstyle = _concrete_style(rng, style)
                proto = plan_node("proto", "building", rule["kind"], params=bparams, style=cstyle or (style if style != 'mixed' else None))
                base = plan_footprint(proto)
                if not base:
                    u += step
                    continue
                half_depth = max(abs(q[1]) for q in base)
                off = w / 2.0 + p["setback"] + half_depth
                cx, cy = ax + ux * u + nx * off, ay + uy * u + ny * off
                rot = math.degrees(math.atan2(-ny, -nx)) + 90.0          # door (local -y) toward the road
                poly = _convex_hull(_poly_transform(base, cx, cy, rot))
                tried += 1
                ok = (container is None or _inside_with_margin(poly, container, 0.5))
                ok = ok and all(_convex_gap(poly, r_) > 0.4 for r_ in roads)
                ok = ok and all(_convex_gap(poly, q) >= p["lot_gap"] for q in placed)
                if ok:
                    placed.append(poly)
                    k = 1
                    while "%s_%d" % (rule["kind"], k) in used_ids:
                        k += 1
                    cid = "%s_%d" % (rule["kind"], k)
                    used_ids.add(cid)
                    child = plan_node(cid, "building", rule["kind"], params=bparams,
                                      transform={"x": round(cx, 3), "y": round(cy, 3), "z": 0.0, "rot": round(rot, 3)})
                    if cstyle:
                        child["style"] = cstyle
                    child["generated"] = True
                    out.append(child)
                u += step
    infill = float(p.get("infill", 0.0))
    if infill > 0.0 and container:
        # second pass: fill the space between the streets -- random spots turned toward the nearest road
        xs_, ys_ = [q[0] for q in container], [q[1] for q in container]
        for _ in range(int(500 * infill)):
            rule = rng.choices(fills, weights=weights if sum(weights) > 0 else None)[0]
            bparams = dict(rule.get("params") or {})
            for key, (lo, hi) in (rule.get("size") or {}).items():
                bparams[key] = rng.randint(int(lo), int(hi)) if key == "floors" else round(rng.uniform(lo, hi), 2)
            _apply_vary(rng, bparams, rule, style)
            cstyle = _concrete_style(rng, style)
            proto = plan_node("proto", "building", rule["kind"], params=bparams, style=cstyle or (style if style != 'mixed' else None))
            base = plan_footprint(proto)
            if not base:
                continue
            cx, cy = rng.uniform(min(xs_), max(xs_)), rng.uniform(min(ys_), max(ys_))
            best = None
            for a, b, w in edges:
                (ax, ay), (bx, by) = nodes[a], nodes[b]
                L2 = max((bx - ax) ** 2 + (by - ay) ** 2, 1e-9)
                t = min(max(((cx - ax) * (bx - ax) + (cy - ay) * (by - ay)) / L2, 0.0), 1.0)
                qx, qy = ax + t * (bx - ax), ay + t * (by - ay)
                d = math.hypot(cx - qx, cy - qy)
                if best is None or d < best[0]:
                    best = (d, qx, qy)
            if best is None or best[0] > float(p.get("infill_reach", 24.0)):
                continue
            rot = math.degrees(math.atan2(cy - best[2], cx - best[1])) + 90.0 if best[0] > 1e-6 else 0.0
            poly = _convex_hull(_poly_transform(base, cx, cy, rot))
            tried += 1
            if not _inside_with_margin(poly, container, 0.5) or any(_convex_gap(poly, r_) <= 0.6 for r_ in roads) \
                    or any(_convex_gap(poly, q) < p["lot_gap"] + 0.6 for q in placed):
                continue
            placed.append(poly)
            k = 1
            while "%s_%d" % (rule["kind"], k) in used_ids:
                k += 1
            cid = "%s_%d" % (rule["kind"], k)
            used_ids.add(cid)
            child = plan_node(cid, "building", rule["kind"], params=bparams,
                              transform={"x": round(cx, 3), "y": round(cy, 3), "z": 0.0, "rot": round(rot, 3)})
            if cstyle:
                child["style"] = cstyle
            child["generated"] = True
            out.append(child)
    if total and len(out) < total * 0.3 and not infill:
        warnings.append("block: only %d of %d lots could be used" % (len(out), total))
    degree = {}
    for a, b, _w in edges:
        degree[a] = degree.get(a, 0) + 1
        degree[b] = degree.get(b, 0) + 1
    anchors = []
    have = {an.get("id") for an in node.get("anchors", [])}
    for nid, d in degree.items():
        if d == 1 and nid not in have:
            (a, b, w) = next(e for e in edges if nid in (e[0], e[1]))
            other = nodes[b if a == nid else a]
            here = nodes[nid]
            ang = math.degrees(math.atan2(here[1] - other[1], here[0] - other[0])) % 360.0
            anchors.append({"id": nid, "kind": "road", "pos": [here[0], here[1], 0.0], "dir": round(ang, 3), "width": w, "level": 0})
    return out, anchors, warnings


def _anchor_dir(root, resolved, ref):
    """World unit (x, y) an anchor faces (out of its owner), or None when it has no `dir`."""
    plan_path, anchor_id = plan_parse_ref(ref)
    n = len(plan_path)
    for node, path in plan_iter(root):
        if path[-n:] == plan_path:
            for anchor in node.get("anchors", []):
                if anchor.get("id") == anchor_id:
                    if anchor.get("dir") is None:
                        return None
                    a = math.radians(float(anchor["dir"]) + resolved[path]["world"][3])
                    return (math.cos(a), math.sin(a))
    return None


def _road_obstacles(root, resolved, grow):
    """World outlines of every building and compound, each pushed `grow` metres outward: what a connecting path walks round."""
    out = []
    for node, path in plan_iter(root):
        if node.get("type") not in ("building", "compound"):
            continue
        fp = plan_footprint({**node, "style": plan_pick_style(resolved[path]["style"], resolved[path]["seed"])})
        if not fp or plan_polygon_problem(fp):
            continue
        wx, wy, _wz, wrot = resolved[path]["world"]
        hull = _convex_hull(_poly_transform(fp, wx, wy, wrot))
        cx, cy = sum(q[0] for q in hull) / len(hull), sum(q[1] for q in hull) / len(hull)
        grown = []
        for q in hull:                                   # square corners: four points round every vertex, then the hull
            for dx, dy in ((grow, grow), (-grow, grow), (grow, -grow), (-grow, -grow)):
                grown.append((q[0] + dx, q[1] + dy))
        out.append(_convex_hull(grown))
    return out


def _road_route(a, b, dir_a, dir_b, width, obstacles):
    """World (x, y) points from a to b: out of each anchor the way it faces, then round the `obstacles` (shortest way over their corners).
    Just [a, b] when the straight line already leaves both anchors forwards and hits nothing, or when no way round exists."""
    stub = width + 2.0
    ends = []
    for p, d in ((a, dir_a), (b, dir_b)):
        ends.append((p[0] + d[0] * stub, p[1] + d[1] * stub) if d else (p[0], p[1]))
    start, goal = ends
    a2, b2 = (a[0], a[1]), (b[0], b[1])
    boxes = [o for o in obstacles]

    def clear(p, q):
        if math.hypot(q[0] - p[0], q[1] - p[1]) < 1e-6:
            return True
        seg = _convex_hull(_edge_rect(p, q, 0.05))
        return all(_convex_gap(seg, o) > 0.0 for o in boxes)
    forwards = all(d is None or (o[0] - p[0]) * d[0] + (o[1] - p[1]) * d[1] > 0.0
                   for p, o, d in ((a2, b2, dir_a), (b2, a2, dir_b)))
    if forwards and clear(start, goal):
        return [a2, b2]
    pts = [start, goal] + [(q[0] + (0.2 if q[0] > sum(v[0] for v in o) / len(o) else -0.2),
                            q[1] + (0.2 if q[1] > sum(v[1] for v in o) / len(o) else -0.2)) for o in boxes for q in o]
    best, prev, todo = {0: 0.0}, {}, [(0.0, 0)]
    while todo:
        d, i = heapq.heappop(todo)
        if i == 1:
            break
        if d > best[i]:
            continue
        for j, q in enumerate(pts):
            nd = d + math.hypot(q[0] - pts[i][0], q[1] - pts[i][1])
            if j != i and nd < best.get(j, 1e18) and clear(pts[i], q):
                best[j], prev[j] = nd, i
                heapq.heappush(todo, (nd, j))
    if 1 not in prev:
        return [a2, b2]
    chain = [1]
    while chain[-1] != 0:
        chain.append(prev[chain[-1]])
    route = [a2] + [pts[i] for i in reversed(chain)] + [b2]
    out = [route[0]]
    for q in route[1:-1]:
        if math.hypot(q[0] - out[-1][0], q[1] - out[-1][1]) >= 1.5:
            out.append(q)
    while len(out) > 1 and math.hypot(b2[0] - out[-1][0], b2[1] - out[-1][1]) < 1.5:
        out.pop()
    return out + [b2]


def _plan_connect_roads(root):
    """Turns blocks that only have from/to anchor references into road graphs (block-local): straight where that is clear,
    otherwise out of each anchor the way it faces and round the buildings and yards in between."""
    resolved = plan_resolve(root)
    for node, path in plan_iter(root):
        params = node.get("params") or {}
        if node.get("type") != "block" or params.get("road_graph") or not params.get("from") or not params.get("to"):
            continue
        a = _anchor_world(root, resolved, params["from"])
        b = _anchor_world(root, resolved, params["to"])
        if a is None or b is None:
            continue
        wx, wy, wz, wrot = resolved[path]["world"]
        c, s = math.cos(math.radians(-wrot)), math.sin(math.radians(-wrot))

        def local(pt):
            dx, dy = pt[0] - wx, pt[1] - wy
            return [round(dx * c - dy * s, 4), round(dx * s + dy * c, 4)]
        width = float(params.get("road_width", PLAN_BLOCK_DEFAULTS["road_width"]))
        route = _road_route(a, b, _anchor_dir(root, resolved, params["from"]), _anchor_dir(root, resolved, params["to"]),
                            width, _road_obstacles(root, resolved, width / 2.0 + 0.5))
        ids = ["from"] + ["via%d" % i for i in range(1, len(route) - 1)] + ["to"]
        node["params"] = dict(params)
        node["params"]["road_graph"] = {"nodes": {i: local(q) for i, q in zip(ids, route)}, "edges": [[i, j] for i, j in zip(ids, ids[1:])]}
        if abs(a[2] - wz) > 1e-6 or abs(b[2] - wz) > 1e-6:           # a path between plans on different heights slopes
            run = [0.0]
            for p_, q_ in zip(route, route[1:]):
                run.append(run[-1] + math.hypot(q_[0] - p_[0], q_[1] - p_[1]))
            node["params"]["road_graph"]["z"] = {i: round(a[2] - wz + (b[2] - a[2]) * d / max(run[-1], 1e-6), 4) for i, d in zip(ids, run)}


def _block_obstacles(root, bpath):
    """Convex outlines (in the block's own coordinates) of every building and road of the rest of the tree, so blocks
    side by side -- the districts of a city -- never put a house on another district's street or house."""
    resolved = plan_resolve(root)
    bx, by, _bz, brot = resolved[bpath]["world"]
    c, s_ = math.cos(math.radians(-brot)), math.sin(math.radians(-brot))
    out = []

    def to_local(poly):
        return [((x - bx) * c - (y - by) * s_, (x - bx) * s_ + (y - by) * c) for x, y in poly]
    for node, path in plan_iter(root):
        if path[:len(bpath)] == bpath:
            continue
        wx, wy, _wz, wrot = resolved[path]["world"]
        if node.get("type") == "building":
            fp = plan_footprint({**node, "style": plan_pick_style(resolved[path]["style"], resolved[path]["seed"])})
            if fp and not plan_polygon_problem(fp):
                out.append(_convex_hull(to_local(_poly_transform(fp, wx, wy, wrot))))
        elif node.get("type") == "block" and (node.get("params") or {}).get("road_graph"):
            nodes, edges = plan_block_graph(node)
            for a, b, w in edges:
                out.append(_convex_hull(to_local(_poly_transform(_edge_rect(nodes[a], nodes[b], w / 2.0), wx, wy, wrot))))
    return out


def plan_expand_layout(root):
    """A copy of the tree in which every compound's layout rules are replaced by the child plans they produce.
    Returns (expanded_root, warnings). Generated children carry "generated": true; the input is not modified."""
    root = json.loads(json.dumps(root))
    _plan_connect_roads(root)
    resolved_seed = {}
    warnings = []

    def walk(node, path, parent_seed, parent_style=None):
        style = node.get("style") or parent_style
        seed = node["seed"] if node.get("seed") is not None else (plan_child_seed(parent_seed, node["id"]) if parent_seed is not None else 0)
        resolved_seed[path] = seed
        _plan_materialise_shapes_and_roads(node, seed)
        generated, warn = _expand_compound(node, seed, style) if node.get("type") == "compound" else ([], [])
        if node.get("type") == "block":
            generated, road_anchors, warn = _expand_block(node, seed, style, _block_obstacles(root, path))
            node["anchors"] = list(node.get("anchors", [])) + road_anchors
        warnings.extend("%s: %s" % ("/".join(path), w) for w in warn)
        node["children"] = node.get("children", []) + generated
        if generated and isinstance(node.get("params"), dict):
            node["params"].pop("layout", None)
        for child in node["children"]:
            walk(child, path + (child["id"],), seed, style)

    walk(root, (root["id"],), None)
    return root, warnings


def plan_summary(root):
    """One short line for the panel: type counts, building kinds, and whether layout rules / roads will add more."""
    kinds, other = {}, {}
    rules = roads = 0
    for node, _path in plan_iter(root):
        if node["type"] == "building":
            kinds[node["kind"]] = kinds.get(node["kind"], 0) + 1
        elif node is not root:
            other[node["type"]] = other.get(node["type"], 0) + 1
        params = node.get("params") or {}
        rules += len(params.get("layout") or []) + (len(params.get("fill") or []) if params.get("road_graph") else 0)
        roads += len((params.get("road_graph") or {}).get("edges", []))
    parts = ["%d %s" % (n, k) for k, n in sorted(kinds.items())]
    parts += ["%d %s" % (n, k) for k, n in sorted(other.items())]
    extra = []
    if rules:
        extra.append("%d layout rule%s" % (rules, "" if rules == 1 else "s"))
    if roads:
        extra.append("%d road segment%s" % (roads, "" if roads == 1 else "s"))
    return ", ".join(parts + extra) or "empty"


def plan_set_param(root, node_ref, key, value):
    """Sets one value in a plan tree (in place): `node_ref` is '' for the root or a node id / path suffix ('farm', 'land/farm');
    `key` is 'style', 'seed', 'name', 'transform.x' (x y z rot) or a params key ('biome', 'fence', 'roof'...). `value` may be JSON
    text ('3', 'true', '[1, 2]', '\"stone\"') or a plain word. Returns the old value. Raises PlanError."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            pass
    target = None
    parts = [q for q in str(node_ref).split("/") if q]
    for node, path in plan_iter(root):
        if not parts or path[-len(parts):] == tuple(parts):
            target = node
            break
    if target is None:
        raise PlanError("no plan node %r" % (node_ref,))
    if key in ("style", "seed", "name", "kind"):
        old = target.get(key)
        target[key] = None if value in ("", None) else value
    elif key.startswith("transform."):
        axis = key.split(".", 1)[1]
        if axis not in ("x", "y", "z", "rot") or not isinstance(value, (int, float)) or isinstance(value, bool):
            raise PlanError("transform.%s needs a number (x, y, z or rot)" % axis)
        old = target.setdefault("transform", {}).get(axis)
        target["transform"][axis] = float(value)
    else:
        if not key or not re.match(r"^[a-z0-9_]+$", key):
            raise PlanError("parameter names are lower-case words like 'biome' or 'fence_height'")
        params = target.setdefault("params", {})
        old = params.get(key)
        if value is None:
            params.pop(key, None)
        else:
            params[key] = value
    errors, _w = plan_validate(root)
    if errors:
        raise PlanError("that value breaks the plan: " + errors[0])
    return old


# ------------------------------------------------------------------------------
# Floor plans: SVG and DXF drawings become plans. Closed shapes are buildings (an oriented rectangle: width, depth,
# rotation) or, when their label says "compound / yard / wall / fence", compounds that adopt the buildings inside
# them; open lines are roads (one bare-road block); circles are trees or towers. A shape's kind comes from its label
# (SVG id or inkscape:label, DXF layer): "house", "chapel_2", "stable-north" ...
# ------------------------------------------------------------------------------
PLAN_IMPORT_KINDS = {"house": "house", "cottage": "house", "home": "house", "chapel": "chapel", "church": "chapel", "stable": "stable",
                     "stall": "stable", "barn": "barn", "shed": "barn", "well": "well", "hut": "hut", "tower": "tower", "keep": "keep",
                     "tree": "tree", "barrel": "barrel", "crate": "crate", "haystack": "haystack", "hay": "haystack"}


PLAN_IMPORT_YARDS = {"compound": "none", "yard": "none", "farm": "wood", "fence": "wood", "pen": "wood", "ward": "stone", "wall": "stone",
                     "enclosure": "stone", "castle": "stone", "fortress": "stone"}


def _svg_matrix(text):
    """The 2D affine matrix (a, b, c, d, e, f) of an SVG transform attribute."""
    m = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

    def mul(p, q):
        return (p[0] * q[0] + p[2] * q[1], p[1] * q[0] + p[3] * q[1], p[0] * q[2] + p[2] * q[3], p[1] * q[2] + p[3] * q[3],
                p[0] * q[4] + p[2] * q[5] + p[4], p[1] * q[4] + p[3] * q[5] + p[5])
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", text or ""):
        v = [float(x) for x in re.findall(r"-?\d*\.?\d+(?:[eE][-+]?\d+)?", args)]
        if name == "translate" and v:
            t = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0.0)
        elif name == "scale" and v:
            t = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "rotate" and v:
            a = math.radians(v[0])
            c, s = math.cos(a), math.sin(a)
            t = (c, s, -s, c, 0, 0)
            if len(v) >= 3:
                t = mul(mul((1, 0, 0, 1, v[1], v[2]), t), (1, 0, 0, 1, -v[1], -v[2]))
        elif name == "matrix" and len(v) == 6:
            t = tuple(v)
        else:
            continue
        m = mul(m, t)
    return m


def _svg_path_points(d):
    """Subpaths [(points, closed)] of an SVG path (curves are reduced to their end points)."""
    tokens = re.findall(r"([MmLlHhVvZzCcSsQqTtAa])|(-?\d*\.?\d+(?:[eE][-+]?\d+)?)", d or "")
    subs, cur, closed = [], [], False
    cx = cy = 0.0
    cmd, nums, i = None, [], 0
    arity = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
    seq = []
    for c, n in tokens:
        seq.append(c if c else float(n))
    pos = 0
    start = (0.0, 0.0)
    while pos < len(seq):
        if isinstance(seq[pos], str):
            cmd = seq[pos]
            pos += 1
            if cmd in "Zz":
                if cur:
                    subs.append((cur, True))
                    cx, cy = start
                    cur = []
                continue
        k = arity.get(cmd.upper(), 2)
        if cmd is None or pos + k > len(seq) or any(isinstance(x, str) for x in seq[pos:pos + k]):
            pos += 1
            continue
        a = seq[pos:pos + k]
        pos += k
        rel = cmd.islower()
        u = cmd.upper()
        if u == "H":
            cx = a[0] + (cx if rel else 0.0)
        elif u == "V":
            cy = a[0] + (cy if rel else 0.0)
        else:
            ex, ey = a[-2], a[-1]
            cx, cy = (cx + ex, cy + ey) if rel else (ex, ey)
        if u == "M":
            if cur:
                subs.append((cur, False))
            cur, start = [], (cx, cy)
            cmd = "l" if rel else "L"
        cur.append((cx, cy))
    if cur:
        subs.append((cur, False))
    return subs


def plan_parse_svg(text):
    """Shapes of an SVG drawing: [{'kind': 'poly'|'line'|'circle', 'pts': [...], 'r': float, 'label': str, 'width': float}]."""
    import xml.etree.ElementTree as ET
    try:
        tree = ET.fromstring(text)
    except ET.ParseError as exc:
        raise PlanError("not a readable SVG file: %s" % exc)
    shapes = []
    ink = "{http://www.inkscape.org/namespaces/inkscape}label"

    def tag(e):
        return e.tag.split("}")[-1]

    def stroke_width(e):
        m = re.search(r"stroke-width:\s*([\d.]+)", e.get("style", "")) or None
        return float(m.group(1)) if m else float(e.get("stroke-width", 0) or 0)

    def walk(e, mat, inherited):
        t = _svg_matrix(e.get("transform"))
        a, b, c, d, ee, ff = mat
        mat = (a * t[0] + c * t[1], b * t[0] + d * t[1], a * t[2] + c * t[3], b * t[2] + d * t[3], a * t[4] + c * t[5] + ee, b * t[4] + d * t[5] + ff)
        label = e.get(ink) or e.get("data-kind") or e.get("id") or inherited
        if tag(e) in ("defs", "metadata", "style", "title", "desc"):
            return

        def tr(x, y):
            return (mat[0] * x + mat[2] * y + mat[4], mat[1] * x + mat[3] * y + mat[5])
        scale = math.sqrt(abs(mat[0] * mat[3] - mat[1] * mat[2]))
        name = tag(e)
        sw = stroke_width(e) * scale
        if name == "rect":
            x, y, w, h = (float(e.get(k, 0) or 0) for k in ("x", "y", "width", "height"))
            if w > 0 and h > 0:
                shapes.append({"kind": "poly", "pts": [tr(x, y), tr(x + w, y), tr(x + w, y + h), tr(x, y + h)], "label": label or "", "width": sw})
        elif name in ("polygon", "polyline"):
            v = [float(q) for q in re.findall(r"-?\d*\.?\d+(?:[eE][-+]?\d+)?", e.get("points", ""))]
            pts = [tr(v[i], v[i + 1]) for i in range(0, len(v) - 1, 2)]
            if len(pts) >= 2:
                shapes.append({"kind": "poly" if name == "polygon" and len(pts) >= 3 else "line", "pts": pts, "label": label or "", "width": sw})
        elif name == "line":
            x1, y1, x2, y2 = (float(e.get(k, 0) or 0) for k in ("x1", "y1", "x2", "y2"))
            shapes.append({"kind": "line", "pts": [tr(x1, y1), tr(x2, y2)], "label": label or "", "width": sw})
        elif name in ("circle", "ellipse"):
            rx = float(e.get("r", e.get("rx", 0)) or 0)
            ry = float(e.get("r", e.get("ry", rx)) or rx)
            if rx > 0:
                shapes.append({"kind": "circle", "pts": [tr(float(e.get("cx", 0) or 0), float(e.get("cy", 0) or 0))],
                               "r": (rx + ry) / 2.0 * scale, "label": label or "", "width": sw})
        elif name == "path":
            for pts, closed in _svg_path_points(e.get("d", "")):
                pts = [tr(x, y) for x, y in pts]
                if len(pts) >= 3 and closed:
                    shapes.append({"kind": "poly", "pts": pts, "label": label or "", "width": sw})
                elif len(pts) >= 2:
                    shapes.append({"kind": "line", "pts": pts, "label": label or "", "width": sw})
        for child in e:
            walk(child, mat, label if tag(e) == "g" else inherited)
    walk(tree, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), "")
    return shapes


def plan_parse_dxf(text):
    """Shapes of an ASCII DXF drawing (LINE, LWPOLYLINE, POLYLINE/VERTEX, CIRCLE); the layer name is the label."""
    lines = [ln.strip() for ln in text.splitlines()]
    pairs = []
    for i in range(0, len(lines) - 1, 2):
        try:
            pairs.append((int(lines[i]), lines[i + 1]))
        except ValueError:
            raise PlanError("not a readable ASCII DXF file (line %d)" % (i + 1))
    shapes, ent, in_entities = [], None, False

    def flush(e):
        if not e:
            return
        kind, d = e["type"], e["data"]
        label = d.get("layer", "")
        if kind == "LINE" and all(k in d for k in ("x", "y", "x2", "y2")):
            shapes.append({"kind": "line", "pts": [(d["x"][0], d["y"][0]), (d["x2"][0], d["y2"][0])], "label": label, "width": 0.0})
        elif kind in ("LWPOLYLINE", "POLYLINE"):
            pts = list(zip(d.get("x", []), d.get("y", [])))
            closed = bool(int(d.get("flag", [0])[0]) & 1)
            if len(pts) >= 3 and closed:
                shapes.append({"kind": "poly", "pts": pts, "label": label, "width": 0.0})
            elif len(pts) >= 2:
                shapes.append({"kind": "line", "pts": pts, "label": label, "width": 0.0})
        elif kind == "CIRCLE" and "x" in d and "r" in d:
            shapes.append({"kind": "circle", "pts": [(d["x"][0], d["y"][0])], "r": d["r"][0], "label": label, "width": 0.0})
    for code, val in pairs:
        if code == 0 and val == "SECTION":
            continue
        if code == 2 and val == "ENTITIES":
            in_entities = True
            continue
        if code == 0 and val == "ENDSEC":
            flush(ent)
            ent, in_entities = None, False
            continue
        if not in_entities:
            continue
        if code == 0:
            if val == "VERTEX" and ent and ent["type"] == "POLYLINE":
                ent["vertex"] = True
                continue
            if val == "SEQEND":
                flush(ent)
                ent = None
                continue
            flush(ent)
            ent = {"type": val, "data": {}} if val in ("LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE") else None
            continue
        if ent is None:
            continue
        d = ent["data"]
        if ent["type"] == "POLYLINE" and not ent.get("vertex") and code in (10, 20, 30):
            continue                                              # the header's own point is not a vertex
        try:
            if code == 8:
                d["layer"] = val
            elif code == 70:
                d["flag"] = [int(float(val))]
            elif code == 10:
                d.setdefault("x", []).append(float(val)) if ent["type"] != "LINE" else d.__setitem__("x", [float(val)])
            elif code == 20:
                d.setdefault("y", []).append(float(val)) if ent["type"] != "LINE" else d.__setitem__("y", [float(val)])
            elif code == 11:
                d["x2"] = [float(val)]
            elif code == 21:
                d["y2"] = [float(val)]
            elif code == 40 and ent["type"] == "CIRCLE":
                d["r"] = [float(val)]
        except ValueError:
            continue
    flush(ent)
    return shapes


def _min_rect(points):
    """(cx, cy, w, d, rot_degrees) of the smallest rectangle around a polygon (w >= d, rot = direction of w)."""
    hull = _convex_hull(points)
    best = None
    for i in range(len(hull)):
        a, b = hull[i], hull[(i + 1) % len(hull)]
        ang = math.atan2(b[1] - a[1], b[0] - a[0])
        c, s = math.cos(-ang), math.sin(-ang)
        xs = [p[0] * c - p[1] * s for p in hull]
        ys = [p[0] * s + p[1] * c for p in hull]
        w, d = max(xs) - min(xs), max(ys) - min(ys)
        if best is None or w * d < best[0]:
            mx, my = (max(xs) + min(xs)) / 2.0, (max(ys) + min(ys)) / 2.0
            cr, sr = math.cos(ang), math.sin(ang)
            best = (w * d, mx * cr - my * sr, mx * sr + my * cr, w, d, math.degrees(ang))
    _a, cx, cy, w, d, rot = best
    if d > w:
        w, d, rot = d, w, rot + 90.0
    return cx, cy, w, d, rot % 360.0


def plan_import_shapes(shapes, plan_id="imported", scale=1.0, flip_y=True, style=None):
    """Turns parsed drawing shapes into a plan tree (a 'settlement' root). `scale` converts drawing units to metres;
    SVG y points down, so flip_y mirrors it. Raises PlanError if nothing usable is found."""
    if not shapes:
        raise PlanError("the drawing has no shapes")
    biome_words = {**{b: b for b in PLAN_BIOMES}, "mountains": "mountain", "region": None}
    region_shapes, rest = [], []
    for s_ in shapes:                          # closed shapes labelled with a biome ("desert", "forest_2") mark biome regions
        word = next((w for w in re.split(r"[^a-zA-Z]+", (s_["label"] or "").lower()) if w in biome_words), None)
        if word is not None and s_["kind"] == "poly":
            region_shapes.append((biome_words[word], s_))
        else:
            rest.append(s_)
    regions = [(b, s_) for b, s_ in region_shapes if b]
    allp = [p for s_ in shapes for p in s_["pts"]]
    shapes = rest
    ox = (min(p[0] for p in allp) + max(p[0] for p in allp)) / 2.0
    oy = (min(p[1] for p in allp) + max(p[1] for p in allp)) / 2.0
    sy = -1.0 if flip_y else 1.0

    def m(p):
        return ((p[0] - ox) * scale, (p[1] - oy) * scale * sy)
    counters, roads, buildings, yards = {}, [], [], []

    def new_id(kind):
        counters[kind] = counters.get(kind, 0) + 1
        return "%s_%d" % (kind, counters[kind])

    def kind_of(label, table):
        for word in re.split(r"[^a-zA-Z]+", (label or "").lower()):
            if word in table:
                return table[word], word
        return None, None
    lo_hi = PLAN_HOUSE_RANGES
    for s_ in shapes:
        if s_["kind"] == "line":
            roads.append(([m(p) for p in s_["pts"]], s_.get("width", 0.0) * scale))
        elif s_["kind"] == "circle":
            c = m(s_["pts"][0])
            r = s_["r"] * scale
            kind = kind_of(s_["label"], PLAN_IMPORT_KINDS)[0] or ("tree" if r < 2.2 else "tower")
            if kind == "tower":
                params = {"radius": round(min(max(r, 1.5), 12.0), 2)}
            elif kind == "tree":
                params = {"height": round(min(max(r * 3.0, 2.0), 20.0), 1)}
            else:
                params = {}
            buildings.append(plan_node(new_id(kind), "building", kind, transform={"x": round(c[0], 3), "y": round(c[1], 3), "z": 0.0, "rot": 0.0},
                                       params=params))
        else:
            pts = [m(p) for p in s_["pts"]]
            if abs(_poly_area(pts)) < 1.0:
                continue
            yard, word = kind_of(s_["label"], PLAN_IMPORT_YARDS)
            if yard is not None:
                fence = yard
                for w_ in re.split(r"[^a-zA-Z]+", (s_["label"] or "").lower()):
                    if w_ in ("wood", "stone", "none"):
                        fence = w_
                if _poly_area(pts) < 0:
                    pts = pts[::-1]
                cx = sum(p[0] for p in pts) / len(pts)
                cy = sum(p[1] for p in pts) / len(pts)
                rel = [[round(p[0] - cx, 3), round(p[1] - cy, 3)] for p in pts]
                node = plan_node(new_id("yard"), "compound", "yard", transform={"x": round(cx, 3), "y": round(cy, 3), "z": 0.0, "rot": 0.0},
                                 footprint=rel, params={"fence": fence})
                if fence != "none":                      # a gate in the middle of the southernmost edge
                    edges = [(rel[i], rel[(i + 1) % len(rel)]) for i in range(len(rel))]
                    a, b = min(edges, key=lambda e_: (e_[0][1] + e_[1][1]))
                    mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
                    out_ang = math.degrees(math.atan2(-(b[0] - a[0]), b[1] - a[1])) % 360.0
                    node["anchors"] = [{"id": "gate", "kind": "gate", "pos": [round(mid[0], 3), round(mid[1], 3), 0.0],
                                        "dir": round(out_ang, 1), "width": 4.0, "level": 0}]
                yards.append((node, pts))
                continue
            kind = kind_of(s_["label"], PLAN_IMPORT_KINDS)[0] or "house"
            cx, cy, w, d, rot = _min_rect(pts)
            if kind in ("house", "chapel", "stable", "barn", "hut"):
                params = {"width": round(min(max(w, 2.5 if kind != "house" else 2.0), lo_hi["width"][1]), 2),
                          "depth": round(min(max(d, 2.5 if kind != "house" else 2.0), lo_hi["depth"][1]), 2)}
            elif kind == "keep":
                params = {"size": round(min(max(max(w, d), 6.0), 30.0), 1)}
            elif kind == "tower":
                params = {"radius": round(min(max(math.sqrt(abs(_poly_area(pts)) / math.pi), 1.5), 12.0), 2)}
            elif kind == "tree":
                params = {"height": round(min(max(math.sqrt(abs(_poly_area(pts))) * 2.5, 2.0), 20.0), 1)}
            else:
                params = {}
            buildings.append(plan_node(new_id(kind), "building", kind, transform={"x": round(cx, 3), "y": round(cy, 3), "z": 0.0, "rot": round(rot, 2)},
                                       params=params))
    children = []
    for b in buildings:                                  # adopt buildings into the smallest yard that contains their centre
        t = b["transform"]
        holders = [(abs(_poly_area(pts)), node, pts) for node, pts in yards if _point_in_poly((t["x"], t["y"]), pts)]
        if holders:
            _a, node, _pts = min(holders, key=lambda h: h[0])
            b["transform"] = {**t, "x": round(t["x"] - node["transform"]["x"], 3), "y": round(t["y"] - node["transform"]["y"], 3)}
            node["children"].append(b)
        else:
            children.append(b)
    children = [node for node, _p in yards] + children
    if roads:
        index, nodes_, edges_ = {}, {}, []

        def node_id(p):
            key = (round(p[0] / 0.5), round(p[1] / 0.5))
            if key not in index:
                index[key] = "n%d" % len(index)
                nodes_[index[key]] = [round(p[0], 3), round(p[1], 3)]
            return index[key]
        for pts, _w in roads:
            for a, b in zip(pts, pts[1:]):
                ia, ib = node_id(a), node_id(b)
                if ia != ib and [ia, ib] not in edges_ and [ib, ia] not in edges_:
                    edges_.append([ia, ib])
        widths = sorted(w for _p, w in roads if w > 0)
        width = round(min(max(widths[len(widths) // 2] if widths else 5.0, 3.0), 9.0), 1)
        if edges_:
            children.append(plan_node("roads", "block", "street", params={"road_graph": {"nodes": nodes_, "edges": edges_}, "road_width": width,
                                                                        "fill": []}))
    if not children and not regions:
        raise PlanError("no usable shapes (closed outlines, lines or circles) in the drawing")
    if regions:                                # biome regions turn the plan into a terrain; each labelled shape is a region (three biomes at most)
        distinct = []
        for b, _s in regions:
            if b not in distinct:
                distinct.append(b)
        w = (max(p[0] for p in allp) - min(p[0] for p in allp)) * scale + 80.0
        d = (max(p[1] for p in allp) - min(p[1] for p in allp)) * scale + 80.0
        base = "meadow" if "meadow" not in distinct else "forest"
        return plan_node(plan_id, "terrain", "terrain", style=style, children=children, params={
            "biome": base, "width": round(min(max(w, 40.0), 1000.0), 0), "depth": round(min(max(d, 40.0), 1000.0), 0),
            "regions": [{"biome": b, "polygon": [[round(q[0], 2), round(q[1], 2)] for q in (m(p) for p in s_["pts"])], "blend": 14.0}
                        for b, s_ in regions if b in distinct[:3]]})
    return plan_node(plan_id, "settlement", "imported", style=style, children=children)


# Raster floor plans (PNG, JPG ...): a colour legend says what each colour is (red = house, grey = road ...); filled areas of a colour
# become buildings / yards / biome regions, thin or thick grey strokes become roads (thinned to a centre line), blobs become trees or towers.
PLAN_RASTER_LEGEND = {
    "house": (200, 50, 50), "chapel": (200, 60, 200), "barn": (235, 140, 30), "stable": (235, 210, 40), "tower": (130, 70, 170),
    "tree": (50, 160, 60), "yard_wood": (150, 100, 50), "yard_stone": (110, 110, 125), "road": (70, 70, 70),
    "desert": (237, 201, 125), "forest": (20, 90, 40), "tundra": (200, 225, 240), "mountain": (160, 160, 165),
}


def _thin_mask(mask):
    """Zhang-Suen thinning of a boolean image to one-pixel-wide centre lines."""
    import numpy as np
    img = mask.astype(np.int16)
    changed = True
    while changed:
        changed = False
        for step in (0, 1):
            P = np.pad(img, 1)
            p2, p3, p4, p5 = P[:-2, 1:-1], P[:-2, 2:], P[1:-1, 2:], P[2:, 2:]
            p6, p7, p8, p9 = P[2:, 1:-1], P[2:, :-2], P[1:-1, :-2], P[:-2, :-2]
            nb = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            ring = [p2, p3, p4, p5, p6, p7, p8, p9, p2]
            trans = sum(((ring[k] == 0) & (ring[k + 1] == 1)).astype(np.int16) for k in range(8))
            cond = (img == 1) & (nb >= 2) & (nb <= 6) & (trans == 1)
            cond &= ((p2 * p4 * p6 == 0) & (p4 * p6 * p8 == 0)) if step == 0 else ((p2 * p4 * p8 == 0) & (p2 * p6 * p8 == 0))
            if cond.any():
                img[cond] = 0
                changed = True
    return img.astype(bool)


def _trace_skeleton(skel):
    """Polylines [(x, y), ...] (pixel centres) following a one-pixel skeleton from end to end and junction to junction."""
    import numpy as np
    pts = {(int(x), int(y)) for y, x in np.argwhere(skel)}
    nbrs = {p: [(p[0] + dx, p[1] + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if (dx or dy) and (p[0] + dx, p[1] + dy) in pts] for p in pts}
    seen_edges, lines = set(), []

    def walk(start, nxt):
        line = [start, nxt]
        seen_edges.add((start, nxt))
        seen_edges.add((nxt, start))
        prev, cur = start, nxt
        while len(nbrs[cur]) == 2:
            cand = [q for q in nbrs[cur] if q != prev and (cur, q) not in seen_edges]
            if not cand:
                break
            nxt2 = cand[0]
            seen_edges.add((cur, nxt2))
            seen_edges.add((nxt2, cur))
            line.append(nxt2)
            prev, cur = cur, nxt2
            if cur == start:
                break
        return line
    for p in sorted(pts):
        if len(nbrs[p]) != 2:
            for q in nbrs[p]:
                if (p, q) not in seen_edges:
                    lines.append(walk(p, q))
    for p in sorted(pts):                                      # closed loops without end or junction
        for q in nbrs[p]:
            if (p, q) not in seen_edges:
                lines.append(walk(p, q))
    return lines


def _simplify_line(points, tol):
    """Douglas-Peucker simplification."""
    if len(points) <= 2:
        return list(points)
    (ax, ay), (bx, by) = points[0], points[-1]
    L = math.hypot(bx - ax, by - ay) or 1e-9
    far, idx = 0.0, 0
    for i in range(1, len(points) - 1):
        d = abs((points[i][0] - ax) * (by - ay) - (points[i][1] - ay) * (bx - ax)) / L if L > 1e-9 else math.hypot(points[i][0] - ax, points[i][1] - ay)
        if d > far:
            far, idx = d, i
    if far <= tol:
        return [points[0], points[-1]]
    return _simplify_line(points[:idx + 1], tol)[:-1] + _simplify_line(points[idx:], tol)


def plan_parse_raster(rgb, legend=None, tolerance=55.0, max_size=320, min_area=6):
    """Shapes (like plan_parse_svg) from an RGB image array (rows top to bottom, 0..255). Each legend colour names a kind;
    pixels farther than `tolerance` from every legend colour are ignored. Large images are reduced to `max_size` pixels."""
    import numpy as np
    from collections import deque
    legend = legend or PLAN_RASTER_LEGEND
    arr = np.asarray(rgb, dtype=np.float32)
    if arr.ndim != 3 or arr.shape[2] < 3:
        raise PlanError("the image needs colour (RGB) pixels")
    arr = arr[..., :3]
    names = list(legend)
    cols = np.array([legend[n] for n in names], dtype=np.float32)
    dist = np.sqrt(((arr[:, :, None, :] - cols[None, None, :, :]) ** 2).sum(axis=3))
    cls = np.where(dist.min(axis=2) <= tolerance, dist.argmin(axis=2), -1)
    h, w = cls.shape
    f = max(1, int(math.ceil(max(h, w) / float(max_size))))
    if f > 1:                                                     # reduce: a block takes the class that fills most of it (any class beats nothing)
        h2, w2 = h // f, w // f
        blocks = cls[:h2 * f, :w2 * f].reshape(h2, f, w2, f).transpose(0, 2, 1, 3).reshape(h2, w2, f * f)
        counts = np.stack([(blocks == k).sum(axis=2) for k in range(len(names))], axis=2)
        best = counts.argmax(axis=2)
        cls = np.where(counts.max(axis=2) > 0, best, -1)
        h, w = h2, w2
    shapes = []
    for k, name in enumerate(names):
        mask = cls == k
        if not mask.any():
            continue
        if name == "road":
            for line in _trace_skeleton(_thin_mask(mask)):
                pts = _simplify_line([(x + 0.5, y + 0.5) for x, y in line], 1.5)
                if len(pts) >= 2 and math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]) >= 2.0:
                    shapes.append({"kind": "line", "pts": pts, "label": "road", "width": float(mask.sum()) / max(len(line), 1)})
            continue
        seen = np.zeros_like(mask)
        for y0, x0 in np.argwhere(mask):
            if seen[y0, x0]:
                continue
            comp, queue = [], deque([(int(x0), int(y0))])
            seen[y0, x0] = True
            while queue:
                x, y = queue.popleft()
                comp.append((x, y))
                for nx_, ny_ in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if 0 <= nx_ < w and 0 <= ny_ < h and mask[ny_, nx_] and not seen[ny_, nx_]:
                        seen[ny_, nx_] = True
                        queue.append((nx_, ny_))
            if len(comp) < min_area:
                continue
            if name in ("tree", "tower") and not name.startswith("yard"):
                cx = sum(p[0] for p in comp) / len(comp) + 0.5
                cy = sum(p[1] for p in comp) / len(comp) + 0.5
                shapes.append({"kind": "circle", "pts": [(cx, cy)], "r": math.sqrt(len(comp) / math.pi), "label": name, "width": 0.0})
                continue
            corners = [(x + dx, y + dy) for x, y in comp for dx in (0, 1) for dy in (0, 1)]
            if name.startswith("yard") or name in ("desert", "forest", "tundra", "mountain", "meadow", "island"):
                poly = _convex_hull(corners)
            else:
                cx, cy, rw, rd, rot = _min_rect(corners)
                c, s_ = math.cos(math.radians(rot)), math.sin(math.radians(rot))
                poly = [(cx + (a * rw / 2.0) * c - (b * rd / 2.0) * s_, cy + (a * rw / 2.0) * s_ + (b * rd / 2.0) * c)
                        for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            shapes.append({"kind": "poly", "pts": [(float(x) * f, float(y) * f) for x, y in poly], "label": name, "width": 0.0})
    if not shapes:
        raise PlanError("no legend colour found in the image (red = house, grey = road, green = tree ...)")
    for s_ in shapes:                                          # back to the original pixel size
        if s_["kind"] == "circle":
            s_["pts"] = [(s_["pts"][0][0] * f, s_["pts"][0][1] * f)]
            s_["r"] *= f
        elif s_["kind"] == "line":
            s_["pts"] = [(x * f, y * f) for x, y in s_["pts"]]
            s_["width"] *= f
    return shapes


def _plan_image_pixels(path=None, name=None):
    """(rows top to bottom, 0..255 RGB array) of an image file or of an image of the .blend."""
    import numpy as np
    img, loaded = None, False
    if name:
        img = bpy.data.images.get(name)
        if img is None:
            raise PlanError("no image named %r in this file" % name)
    else:
        known = {os.path.normpath(bpy.path.abspath(i.filepath)) for i in bpy.data.images if i.filepath}
        try:
            img = bpy.data.images.load(path, check_existing=True)
        except RuntimeError as exc:
            raise PlanError("cannot read the image %r (%s)" % (path, exc))
        loaded = os.path.normpath(path) not in known
        _set_prop(img.colorspace_settings, 'name', 'sRGB')
    iw, ih = img.size
    if iw < 2 or ih < 2:
        raise PlanError("the image is empty")
    px = np.empty(iw * ih * img.channels, dtype=np.float32)
    img.pixels.foreach_get(px)
    ch = img.channels
    cs = img.colorspace_settings.name
    is_float = bool(img.is_float)
    arr = px.reshape(ih, iw, ch)[::-1]                           # Blender stores rows bottom-up
    arr = arr[..., :3] if ch >= 3 else np.repeat(arr[..., :1], 3, axis=2)
    if loaded:
        bpy.data.images.remove(img)
    arr = np.clip(arr, 0.0, 1.0)
    if is_float and cs != 'Non-Color':                           # float images hold scene-linear values; 8-bit ones already hold the familiar sRGB values
        arr = np.where(arr <= 0.0031308, arr * 12.92, 1.055 * np.power(arr, 1.0 / 2.4) - 0.055)
    return arr * 255.0


def plan_import_file(path, plan_id=None, scale=1.0, style=None, legend=None):
    """Reads an .svg, .dxf or a picture (.png/.jpg ..., coloured by PLAN_RASTER_LEGEND) and returns the plan tree (not stored). Raises PlanError / OSError."""
    ext = os.path.splitext(path)[1].lower()
    base = re.sub(r"[^a-z0-9_]+", "_", os.path.splitext(os.path.basename(path))[0].lower()).strip("_") or "imported"
    if ext in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"):
        return plan_import_shapes(plan_parse_raster(_plan_image_pixels(path=path), legend), plan_id or base, scale, True, style)
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    if ext == ".svg":
        return plan_import_shapes(plan_parse_svg(text), plan_id or base, scale, True, style)
    if ext == ".dxf":
        return plan_import_shapes(plan_parse_dxf(text), plan_id or base, scale, False, style)
    raise PlanError("only .svg, .dxf drawings and .png / .jpg pictures can be imported (got %r)" % ext)


def plan_to_json(root, revision=1):
    """The full tree as a gla-plan/1 JSON document (text)."""
    doc = dict(root)
    doc["format"] = PLAN_FORMAT
    doc["revision"] = int(revision)
    doc["saved_with"] = ".".join(str(v) for v in bl_info["version"])
    return json.dumps(doc, indent=2)


def plan_from_json(text):
    """Parses a gla-plan/1 document; unknown fields are kept untouched. Raises PlanError."""
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise PlanError("Not valid JSON: %s" % exc)
    if not isinstance(doc, dict) or doc.get("format") != PLAN_FORMAT:
        raise PlanError("Not a %s document." % PLAN_FORMAT)
    for node, _path in plan_iter(doc):
        for key, default in (("children", []), ("anchors", []), ("levels", []), ("params", {}),
                             ("transform", {"x": 0.0, "y": 0.0, "z": 0.0, "rot": 0.0})):
            node.setdefault(key, default)
    return doc


# ------------------------------------------------------------------------------
# Plans stored in the .blend: one Collection per plan node, nested like the tree.
# The node's JSON (children excluded) lives on a root Empty as custom property
# `gla_plan`. Built geometry goes in separate `Built_<path>` collections so a
# rebuild removes only what it made. The .blend is the source of truth while open.
# ------------------------------------------------------------------------------
PLAN_COLLECTION_PREFIX = "Plan_"


PLAN_ROOT_PREFIX = "PlanRoot_"


PLAN_BUILT_PREFIX = "Built_"


def _plan_key(path):
    return ".".join(path)


def _plan_root_empty(collection):
    for obj in collection.objects:
        if obj.name.startswith(PLAN_ROOT_PREFIX) and "gla_plan" in obj.keys():
            return obj
    return None


def _plan_write_node(parent_collection, node, path, order, resolved):
    key = _plan_key(path)
    coll = bpy.data.collections.new(PLAN_COLLECTION_PREFIX + key)
    parent_collection.children.link(coll)
    empty = bpy.data.objects.new(PLAN_ROOT_PREFIX + key, None)
    empty.empty_display_type = 'PLAIN_AXES'
    empty.empty_display_size = 1.0
    coll.objects.link(empty)
    empty["gla_plan"] = json.dumps({k: v for k, v in node.items() if k != "children"})
    empty["gla_plan_order"] = order
    wx, wy, wz, wrot = resolved[path]["world"]
    empty.location = (wx, wy, wz)          # display only; the JSON stays authoritative
    empty.rotation_euler = (0.0, 0.0, math.radians(wrot))
    for i, child in enumerate(node.get("children", [])):
        _plan_write_node(coll, child, path + (child["id"],), i, resolved)
    return coll


def plan_clear_built(plan_id):
    """Removes every object (and its data) in this plan's Built_ collections, then the collections."""
    for coll in [c for c in bpy.data.collections
                 if c.name == PLAN_BUILT_PREFIX + plan_id or c.name.startswith(PLAN_BUILT_PREFIX + plan_id + ".")]:
        for obj in list(coll.all_objects):
            data = obj.data
            kind = obj.type
            bpy.data.objects.remove(obj, do_unlink=True)
            if data is not None and data.users == 0:
                if kind == 'MESH':
                    bpy.data.meshes.remove(data)
                elif kind == 'LIGHT':
                    bpy.data.lights.remove(data)
        bpy.data.collections.remove(coll)


def plan_clear_stored(plan_id):
    """Removes the stored plan (collections and root empties); leaves Built_ geometry alone."""
    name = PLAN_COLLECTION_PREFIX + plan_id
    colls = [c for c in bpy.data.collections if c.name == name or c.name.startswith(name + ".")]
    for coll in colls:
        for obj in list(coll.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
    for coll in colls:
        bpy.data.collections.remove(coll)


def plan_write_to_blend(scene, root, revision=None):
    """Stores the whole tree in the file, replacing any stored plan with the same root id."""
    old = bpy.data.collections.get(PLAN_COLLECTION_PREFIX + root["id"])
    if revision is None:
        empty = _plan_root_empty(old) if old else None
        revision = int(empty.get("gla_plan_revision", 0)) if empty else 0
    plan_clear_stored(root["id"])
    resolved = plan_resolve(root)
    top = _plan_write_node(scene.collection, root, (root["id"],), 0, resolved)
    _plan_root_empty(top)["gla_plan_revision"] = int(revision)
    return top


def _plan_read_node(coll):
    empty = _plan_root_empty(coll)
    if empty is None:
        raise PlanError("Collection %s has no plan root." % coll.name)
    node = json.loads(empty["gla_plan"])
    kids = [c for c in coll.children if c.name.startswith(PLAN_COLLECTION_PREFIX) and _plan_root_empty(c)]
    kids.sort(key=lambda c: _plan_root_empty(c).get("gla_plan_order", 0))
    node["children"] = [_plan_read_node(c) for c in kids]
    return node


def plan_read_from_blend(plan_id):
    coll = bpy.data.collections.get(PLAN_COLLECTION_PREFIX + plan_id)
    if coll is None:
        raise PlanError("No stored plan %r in this file." % plan_id)
    return _plan_read_node(coll)


def plan_list_ids():
    """Ids of the plans stored in this file (top-level plan collections only)."""
    plan_colls = [c for c in bpy.data.collections if c.name.startswith(PLAN_COLLECTION_PREFIX) and _plan_root_empty(c)]
    nested = {child.name for c in plan_colls for child in c.children}
    return sorted(c.name[len(PLAN_COLLECTION_PREFIX):] for c in plan_colls if c.name not in nested)


def plan_save_file(plan_id, filepath):
    """Writes the stored plan to a .plan.json file and bumps its revision. Returns the new revision."""
    root = plan_read_from_blend(plan_id)
    empty = _plan_root_empty(bpy.data.collections[PLAN_COLLECTION_PREFIX + plan_id])
    revision = int(empty.get("gla_plan_revision", 0)) + 1
    with open(filepath, "w", encoding="utf-8") as fh:
        fh.write(plan_to_json(root, revision))
    empty["gla_plan_revision"] = revision
    return revision


def plan_load_file(scene, filepath):
    """Reads a .plan.json into the file, replacing a stored plan of the same id. Returns the root node."""
    with open(filepath, "r", encoding="utf-8") as fh:
        root = plan_from_json(fh.read())
    errors, _warnings = plan_validate(root)
    if errors:
        raise PlanError("Plan has errors: " + "; ".join(errors))
    plan_write_to_blend(scene, root, revision=int(root.get("revision", 0)))
    return root


# ------------------------------------------------------------------------------
# Building plans. M1: the Tower and the Castle are wrapped, not rewritten -- a
# plan's params are written to the scene settings the existing operator reads,
# the operator runs at the plan's world position, and everything it made is moved
# into the plan's Built_ collection. The output is therefore identical to
# pressing the panel button with the same settings (tests compare both).
# ------------------------------------------------------------------------------
PLAN_TOWER_PARAMS = {
    "radius": "wfc_tower_radius", "height": "wfc_tower_height", "wall": "wfc_tower_wall",
    "battlements": "wfc_tower_battlements", "detail": "wfc_tower_detail", "brick_color": "wfc_tower_brick_color",
    "ruin": "wfc_tower_ruin", "door": "wfc_tower_door", "door_angle": "wfc_tower_door_angle",
    "windows": "wfc_tower_windows", "interior": "wfc_tower_interior", "stair_width": "wfc_tower_stair_width",
    "rail": "wfc_tower_stair_rail", "lights": "wfc_tower_lights", "props": "wfc_tower_props",
}


PLAN_CASTLE_PARAMS = {
    "width": "wfc_castle_width", "depth": "wfc_castle_depth", "wall_height": "wfc_castle_wall_height",
    "wall_thickness": "wfc_castle_wall_thickness", "tower_radius": "wfc_castle_tower_radius",
    "tower_height": "wfc_castle_tower_height", "detail": "wfc_tower_detail",
    "brick_color": "wfc_castle_brick_color", "gate": "wfc_castle_gate", "keep": "wfc_castle_keep",
    "hall_props": "wfc_castle_hall_props", "ruin": "wfc_castle_ruin",
}


PLAN_SHARED_SCENE_PROPS = ("wfc_seed", "wfc_torch_light_energy", "wfc_torch_light_color", "wfc_torch_light_radius",
                           "wfc_uv_tile_size")


def plan_default_params(scene, mapping):
    """The scene's current values for a kind's parameters (JSON-safe), used when a plan is created."""
    out = {}
    for key, prop in mapping.items():
        value = getattr(scene, prop)
        out[key] = value if isinstance(value, (bool, int, float, str)) else list(value)
    return out


def _plan_stash(prefixes):
    """Parks objects the wrapped operator would delete (it clears by name prefix) so a plan build
    never destroys a tower or castle made from the panel; returns a function that restores them."""
    parked = []
    for prefix in prefixes:
        for obj in _objects_matching_prefix(prefix):
            parked.append((obj, obj.name))
            obj.name = "zz_stash_" + obj.name
    def restore():
        for obj, name in parked:
            obj.name = name
    return restore


def _plan_check_param(scene, where, key, prop, value):
    """Refuses a value the matching scene property would silently clamp or reject."""
    rna = scene.bl_rna.properties[prop]
    if rna.type in ('INT', 'FLOAT'):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise PlanError("%s: params.%s must be a number" % (where, key))
        if value < rna.hard_min or value > rna.hard_max:
            raise PlanError("%s: params.%s = %s is outside %s..%s" % (where, key, value, rna.hard_min, rna.hard_max))
    elif rna.type == 'ENUM':
        if value not in {item.identifier for item in rna.enum_items}:
            raise PlanError("%s: params.%s = %r is not one of %s" % (
                where, key, value, ", ".join(i.identifier for i in rna.enum_items)))
    elif rna.type == 'BOOLEAN' and not isinstance(value, bool):
        raise PlanError("%s: params.%s must be true or false" % (where, key))


# ------------------------------------------------------------------------------
# Simple masonry buildings (house, chapel, stable): four wall runs on a rectangular
# footprint, a stone floor, optional storey slabs and a gable or flat roof. Built
# directly from the plan (no scene settings involved).
# ------------------------------------------------------------------------------
PLAN_HOUSE_DEFAULTS = {
    "house": dict(width=7.0, depth=5.0, wall_height=2.8, floors=1, wall_thickness=0.45, roof='GABLE',
                  roof_pitch=0.65, door='S', door_style='arch', door_width=1.1, door_height=2.1,
                  window_kind='rect', window_width=0.8, window_height=1.0, window_sill=1.0, windows=True, chimney=True),
    "chapel": dict(width=6.0, depth=11.0, wall_height=5.0, floors=1, wall_thickness=0.6, roof='GABLE',
                   roof_pitch=1.0, door='S', door_style='pointed', door_width=1.5, door_height=3.0,
                   window_kind='pointed', window_width=0.7, window_height=1.8, window_sill=1.8, windows=True),
    "barn": dict(width=10.0, depth=7.0, wall_height=3.6, floors=1, wall_thickness=0.45, roof='GABLE',
                 roof_pitch=0.7, door='S', door_style='rect', door_width=3.0, door_height=2.9,
                 window_kind='rect', window_width=0.5, window_height=0.6, window_sill=2.4, windows=False),
    "stable": dict(width=12.0, depth=5.5, wall_height=2.6, floors=1, wall_thickness=0.45, roof='GABLE',
                   roof_pitch=0.55, door='S', door_style='rect', door_width=2.6, door_height=2.1,
                   window_kind='rect', window_width=0.6, window_height=0.5, window_sill=1.6, windows=True),
}


PLAN_HOUSE_RANGES = {
    "width": (2.0, 60.0), "depth": (2.0, 60.0), "wall_height": (1.8, 10.0), "floors": (1, 4),
    "wall_thickness": (0.2, 1.4), "roof_pitch": (0.2, 1.6), "ruin": (0.0, 1.0),
    "door_width": (0.6, 4.0), "door_height": (1.4, 6.0), "window_width": (0.2, 2.5),
    "window_height": (0.2, 4.0), "window_sill": (0.2, 4.0), "roof_overhang": (0.1, 2.5), "parapet": (0.0, 1.5), "roof_lift": (0.0, 2.0), "basement": (0, 2),
    "stilts": (0.0, 2.5),
}


def _footprint_rect(params):
    w, d = float(params.get("width", 7.0)), float(params.get("depth", 5.0))
    return [[-w / 2, -d / 2], [w / 2, -d / 2], [w / 2, d / 2], [-w / 2, d / 2]]


for _kind in PLAN_HOUSE_DEFAULTS:
    PLAN_DEFAULT_FOOTPRINTS[_kind] = (lambda k: lambda params: _footprint_rect(
        {"width": PLAN_HOUSE_DEFAULTS[k]["width"], "depth": PLAN_HOUSE_DEFAULTS[k]["depth"], **params}))(_kind)


# ------------------------------------------------------------------------------
# Style packs. A style is data: wall / trim / roof / wood materials and per-kind default
# parameters (roof form, door and window shapes, proportions). A plan node's `style`
# (inherited from its parent) picks the pack; explicit `params` always win over the
# style's defaults. `medieval` is today's look (brick + stone, tintable).
# ------------------------------------------------------------------------------
PLAN_STYLES = {
    'medieval': dict(label="Medieval", wall=None, trim=None, wood='BROWN', roof_color='TERRACOTTA', fence='stone',
                     kinds={'chapel': dict(roof_color='SLATE')}),
    'egyptian': dict(
        label="Egyptian", wall='SANDSTONE', trim='SANDSTONE_DARK', wood='DARK', roof_color='SANDROOF', fence='stone',
        kinds={
            'house': dict(wall_height=3.2, roof='FLAT', parapet=0.5, wall_thickness=0.7, door_style='rect', door_width=1.1,
                          door_height=2.5, window_kind='rect', window_width=0.4, window_height=0.6, window_sill=2.2, chimney=False),
            'chapel': dict(width=9.0, depth=14.0, wall_height=7.0, roof='FLAT', parapet=0.8, wall_thickness=1.0,
                           door_style='rect', door_width=2.4, door_height=4.4, windows=False, chimney=False),
            'stable': dict(roof='FLAT', parapet=0.3, wall_thickness=0.7, door_style='rect', window_kind='rect', chimney=False),
            'barn': dict(roof='FLAT', parapet=0.3, wall_thickness=0.7, door_style='rect', chimney=False),
        }),
    'mexican': dict(
        label="Mexican adobe", wall='ADOBE', trim='ADOBE_TRIM', wood='DARK', roof_color='TERRACOTTA', fence='stone',
        kinds={
            'house': dict(wall_height=3.0, roof='HIP', roof_pitch=0.4, roof_overhang=0.6, wall_thickness=0.6,
                          door_style='arch', window_kind='arch', window_width=0.7, window_height=1.1, chimney=False),
            'chapel': dict(roof='GABLE', roof_pitch=0.55, wall_thickness=0.8, door_style='arch', window_kind='arch',
                           roof_color='TERRACOTTA', chimney=False),
            'stable': dict(roof='HIP', roof_pitch=0.35, roof_overhang=0.6, wall_thickness=0.6, chimney=False),
            'barn': dict(roof='HIP', roof_pitch=0.4, roof_overhang=0.6, wall_thickness=0.6, chimney=False),
        }),
    'chinese': dict(
        label="Chinese", wall='TIMBER', trim='TIMBER_DARK', wood='RED', roof_color='TILE_GREY', fence='wood',
        kinds={
            'house': dict(wall_height=3.0, roof='CURVED', roof_pitch=0.62, roof_overhang=1.2, wall_thickness=0.3,
                          door_style='rect', door_width=1.4, door_height=2.3, window_kind='rect', window_width=1.2,
                          window_height=1.1, window_sill=0.9, chimney=False),
            'chapel': dict(width=8.0, depth=10.0, wall_height=4.5, roof='CURVED', roof_pitch=0.65, roof_overhang=1.5,
                           wall_thickness=0.35, door_style='rect', door_width=2.0, door_height=3.4, window_kind='rect',
                           window_width=1.4, window_height=1.6, window_sill=1.2, chimney=False),
            'stable': dict(roof='CURVED', roof_pitch=0.5, roof_overhang=0.9, wall_thickness=0.3, door_style='rect', chimney=False),
            'barn': dict(roof='CURVED', roof_pitch=0.5, roof_overhang=0.9, wall_thickness=0.3, door_style='rect', chimney=False),
        }),
    'inca': dict(
        label="Inca", wall='FITTED', trim='FITTED_DARK', wood='DARK', roof_color='THATCH', fence='stone',
        kinds={
            'house': dict(wall_height=2.6, roof='GABLE', roof_pitch=1.15, roof_overhang=0.5, wall_thickness=0.7,
                          door_style='rect', door_width=0.95, door_height=1.9, window_kind='rect', window_width=0.35,
                          window_height=0.5, window_sill=1.6, chimney=False),
            'chapel': dict(width=7.0, depth=12.0, wall_height=4.0, roof='GABLE', roof_pitch=1.1, wall_thickness=0.9,
                           door_style='rect', door_width=1.4, door_height=3.0, window_kind='rect', window_width=0.4,
                           window_height=0.6, window_sill=2.4, chimney=False),
            'stable': dict(roof='GABLE', roof_pitch=1.0, wall_thickness=0.7, door_style='rect', chimney=False),
            'barn': dict(roof='GABLE', roof_pitch=1.0, wall_thickness=0.7, door_style='rect', chimney=False),
        }),
    'futuristic': dict(
        label="Modern", wall='PANEL', trim='PANEL_DARK', wood='METAL', roof_color='METAL', fence='stone',
        kinds={
            'house': dict(width=8.0, depth=7.0, wall_height=3.4, floors=2, roof='FLAT', parapet=0.25, wall_thickness=0.4,
                          door_style='rect', door_width=1.6, door_height=2.5, window_kind='rect', window_width=1.6,
                          window_height=1.4, window_sill=0.8, chimney=False),
            'chapel': dict(width=10.0, depth=10.0, wall_height=6.0, roof='FLAT', parapet=0.3, wall_thickness=0.5,
                           door_style='rect', door_width=2.6, door_height=3.4, window_kind='rect', window_width=2.0,
                           window_height=2.6, window_sill=1.2, chimney=False),
            'stable': dict(roof='FLAT', parapet=0.2, wall_thickness=0.4, door_style='rect', window_kind='rect', chimney=False),
            'barn': dict(roof='FLAT', parapet=0.2, wall_thickness=0.4, door_style='rect', chimney=False),
        }),
    'ink': dict(label="Ink on paper", wall='INK_WALL', trim='INK_TRIM', wood='INK_WOOD', roof_color='INK_ROOF', fence='stone', skin='ink', kinds={}),
    'alpine': dict(
        label="Alpine chalet", wall='ALPINE_LOG', trim='FITTED_DARK', wood='DARK', roof_color='SHINGLE', fence='wood',
        kinds={
            'house': dict(wall_height=2.7, floors=2, roof='GABLE', roof_pitch=0.48, roof_overhang=1.3, wall_thickness=0.3,
                          door_style='rect', door_width=1.1, door_height=2.2, window_kind='rect', window_width=0.8,
                          window_height=0.9, window_sill=1.0, chimney=True),
            'chapel': dict(width=6.0, depth=9.0, wall_height=4.5, roof='GABLE', roof_pitch=0.9, roof_overhang=0.9,
                           wall_thickness=0.4, door_style='arch', window_kind='arch', chimney=False),
            'stable': dict(roof='GABLE', roof_pitch=0.45, roof_overhang=1.2, wall_thickness=0.3, door_style='rect', chimney=False),
            'barn': dict(roof='GABLE', roof_pitch=0.45, roof_overhang=1.2, wall_thickness=0.3, door_style='rect', chimney=False),
        }),
}


PLAN_CONSTRUCTIONS = {
    'straw': dict(label="Straw bale", wall='STRAW', trim='BRANCH', wood='BROWN', roof_color='THATCH', fence='wood',
                  kinds={'house': dict(roof='GABLE', roof_pitch=1.0, roof_overhang=0.6, wall_thickness=0.45, door_style='rect',
                                       chimney=False)}),
    'branch': dict(label="Woven branches", wall='BRANCH', trim='ALPINE_LOG', wood='BROWN', roof_color='THATCH', fence='wood',
                   kinds={'house': dict(roof='GABLE', roof_pitch=1.1, roof_overhang=0.5, wall_thickness=0.25, door_style='rect',
                                        chimney=False)}),
    'timber': dict(label="Timber", wall='ALPINE_LOG', trim='FITTED_DARK', wood='DARK', roof_color='SHINGLE', fence='wood',
                   kinds={'house': dict(roof='GABLE', roof_pitch=0.6, roof_overhang=0.7, wall_thickness=0.3, door_style='rect',
                                        chimney=False)}),
    'earth': dict(label="Cob / rammed earth", wall='EARTH', trim='ADOBE_TRIM', wood='DARK', roof_color='SOD', fence='stone',
                  kinds={'house': dict(roof='FLAT', parapet=0.25, wall_thickness=0.5, door_style='arch', window_kind='arch',
                                       chimney=False)}),
    'earthbag': dict(label="Earthbag", wall='EARTHBAG', trim='EARTH', wood='DARK', roof_color='SOD', fence='stone',
                     kinds={'house': dict(roof='FLAT', parapet=0.2, wall_thickness=0.45, door_style='arch', window_kind='arch',
                                          chimney=False)}),
    'aircrete': dict(label="Aircrete", wall='AIRCRETE', trim='EARTH', wood='DARK', roof_color='AIRCRETE', fence='stone',
                     kinds={'house': dict(roof='FLAT', parapet=0.15, wall_thickness=0.35, door_style='arch', window_kind='arch',
                                          chimney=False)}),
}


PLAN_PACKS = {**PLAN_STYLES, **PLAN_CONSTRUCTIONS}


def plan_pick_style(style, seed):
    """The concrete style of one node: a `mixed` plan gives every building, fence and road its own pack,
    chosen from its (derived, deterministic) seed; anything else is returned unchanged."""
    if style == 'mixed':
        names = [n_ for n_ in PLAN_STYLES if n_ != 'ink']                      # the ink look is a deliberate choice, not part of a mix
        return names[plan_child_seed(int(seed), "style") % len(names)]
    return style


for _k, _sz in (("barrel", 1.0), ("crate", 1.1), ("haystack", 2.6)):
    PLAN_DEFAULT_FOOTPRINTS[_k] = (lambda sz: lambda params: _footprint_rect({"width": sz, "depth": sz}))(_sz)


PLAN_HUT_DEFAULTS = dict(construction='timber', form='BOX', width=4.0, depth=6.0, levels=1, level_height=2.5)


def _hut_walls_of(child):
    """(width, depth, kind-of-form) of a hut child, from its params (defaults filled in)."""
    p = child.get("params") or {}
    return (float(p.get("width", PLAN_HUT_DEFAULTS["width"])), float(p.get("depth", PLAN_HUT_DEFAULTS["depth"])),
            p.get("form", "BOX"))


# ------------------------------------------------------------------------------
# Terrain. A terrain plan is a gridded ground sheet. Python lays the grid and writes four per-vertex attributes
# (pad_h / pad_w = flatten target and weight under the child plans, skirt, edge); a Geometry Nodes modifier then
# makes the heights (4D noise, island fall-off, pad blend, skirt) and the biome colours (altitude ramp, rock on steep
# slopes, trodden earth under plans). Water, trees, bushes, rocks and cacti are placed from the evaluated heights.
# Everything below the sheet's parameters stays editable in the modifier panel.
# ------------------------------------------------------------------------------
PLAN_BIOMES = {
    "meadow": dict(label="Meadow", warp=18.0, amplitude=4.0, feature=60.0, detail=3.0, rough=0.45, base=0.0, sea=-2.4, island=0.0,
                   water=True, rock=(0.40, 0.38, 0.34), earth=(0.30, 0.23, 0.15),
                   ramp=[(0.0, (0.20, 0.16, 0.10)), (0.07, (0.55, 0.50, 0.32)), (0.13, (0.20, 0.34, 0.10)),
                         (0.5, (0.27, 0.42, 0.12)), (0.8, (0.36, 0.33, 0.25)), (1.0, (0.5, 0.48, 0.44))],
                   scatter=[dict(kind="tree", per_ha=7, crown="ROUND", leaf=["GREEN", "GREEN", "AUTUMN"], height=(5.0, 8.0), slope=0.2, wet=0.5, cluster=(45.0, 0.45)),
                            dict(kind="bush", per_ha=16, leaf=["GREEN", "DARK"], slope=0.25, cluster=(30.0, 0.4)),
                            dict(kind="grass", per_ha=900, leaf=["GREEN", "GREEN", "DARK"], slope=0.3, cluster=(22.0, 0.25)),
                            dict(kind="flower", per_ha=160, colors=["YELLOW", "WHITE", "VIOLET", "PINK"], leaf=["DARK"], slope=0.25, cluster=(16.0, 0.5)),
                            dict(kind="rock", per_ha=3, slope=0.6)]),
    "forest": dict(label="Forest", amplitude=6.0, feature=55.0, detail=4.0, rough=0.5, base=0.0, sea=-4.5, island=0.0,
                   water=True, rock=(0.33, 0.32, 0.29), earth=(0.26, 0.2, 0.12),
                   ramp=[(0.0, (0.15, 0.12, 0.08)), (0.07, (0.30, 0.27, 0.17)), (0.13, (0.10, 0.22, 0.07)),
                         (0.55, (0.12, 0.26, 0.08)), (0.82, (0.30, 0.28, 0.22)), (1.0, (0.45, 0.44, 0.4))],
                   scatter=[dict(kind="tree", per_ha=70, crown="CONE", leaf=["DARK", "DARK", "GREEN"], height=(6.0, 11.0), slope=0.25, cluster=(40.0, 0.35)),
                            dict(kind="tree", per_ha=30, crown="ROUND", leaf=["GREEN", "DARK", "AUTUMN"], height=(5.0, 9.0), slope=0.25, cluster=(55.0, 0.4)),
                            dict(kind="bush", per_ha=30, leaf=["DARK", "GREEN"], slope=0.3),
                            dict(kind="grass", per_ha=160, leaf=["DARK", "GREEN"], slope=0.35, cluster=(20.0, 0.4)),
                            dict(kind="flower", per_ha=20, colors=["WHITE", "VIOLET", "RED"], leaf=["DARK"], slope=0.3, cluster=(14.0, 0.6)),
                            dict(kind="rock", per_ha=4, slope=0.6)]),
    "desert": dict(label="Desert", ridged=0.85, warp=25.0, amplitude=5.0, feature=90.0, detail=2.0, rough=0.35, base=0.0, sea=-6.0, island=0.0,
                   water=False, rock=(0.52, 0.40, 0.30), earth=(0.55, 0.44, 0.28),
                   ramp=[(0.0, (0.66, 0.54, 0.34)), (0.07, (0.78, 0.64, 0.40)), (0.5, (0.84, 0.68, 0.40)),
                         (0.8, (0.72, 0.50, 0.30)), (1.0, (0.60, 0.42, 0.28))],
                   scatter=[dict(kind="cactus", per_ha=5, slope=0.2, cluster=(60.0, 0.4)),
                            dict(kind="rock", per_ha=6, slope=0.7)]),
    "tundra": dict(label="Tundra", amplitude=4.0, feature=70.0, detail=3.0, rough=0.5, base=0.0, sea=-2.2, island=0.0,
                   water=True, rock=(0.42, 0.42, 0.42), earth=(0.28, 0.25, 0.2),
                   ramp=[(0.0, (0.18, 0.20, 0.20)), (0.07, (0.45, 0.45, 0.40)), (0.15, (0.50, 0.52, 0.45)),
                         (0.5, (0.72, 0.74, 0.76)), (0.8, (0.9, 0.92, 0.95)), (1.0, (0.95, 0.96, 1.0))],
                   scatter=[dict(kind="tree", per_ha=6, crown="CONE", leaf=["DARK"], height=(3.0, 5.0), slope=0.2, cluster=(50.0, 0.5)),
                            dict(kind="grass", per_ha=70, leaf=["DARK"], slope=0.3, cluster=(25.0, 0.4)),
                            dict(kind="rock", per_ha=10, slope=0.7)]),
    "mountain": dict(label="Mountains", ridged=0.7, warp=45.0, sharp=1.6, amplitude=30.0, feature=110.0, detail=5.0, rough=0.5, base=0.0, sea=-20.0, island=0.0,
                     water=True, rock=(0.40, 0.38, 0.36), earth=(0.30, 0.26, 0.2),
                     ramp=[(0.0, (0.20, 0.16, 0.10)), (0.06, (0.28, 0.30, 0.15)), (0.22, (0.20, 0.30, 0.12)),
                           (0.34, (0.33, 0.30, 0.26)), (0.5, (0.44, 0.42, 0.40)), (0.62, (0.62, 0.63, 0.66)), (0.7, (0.92, 0.93, 0.96)), (1.0, (0.97, 0.98, 1.0))],
                     scatter=[dict(kind="tree", per_ha=22, crown="CONE", leaf=["DARK", "DARK", "GREEN"], height=(6.0, 10.0), slope=0.3, alt=(0.0, 0.42), cluster=(60.0, 0.4)),
                              dict(kind="grass", per_ha=60, leaf=["DARK", "GREEN"], slope=0.4, alt=(0.0, 0.3), cluster=(30.0, 0.4)),
                              dict(kind="rock", per_ha=14, slope=1.0, alt=(0.0, 0.85))]),
    "island": dict(label="Island", amplitude=4.0, feature=50.0, detail=3.0, rough=0.45, base=1.0, sea=-2.2, island=1.0,
                   water=True, rock=(0.40, 0.38, 0.34), earth=(0.45, 0.38, 0.24),
                   ramp=[(0.0, (0.25, 0.20, 0.12)), (0.06, (0.85, 0.78, 0.55)), (0.11, (0.22, 0.40, 0.12)),
                         (0.6, (0.15, 0.30, 0.10)), (1.0, (0.4, 0.38, 0.3))],
                   scatter=[dict(kind="tree", per_ha=35, crown="ROUND", leaf=["GREEN", "GREEN", "DARK"], height=(5.0, 8.0), slope=0.25, alt=(0.04, 0.6), cluster=(40.0, 0.35)),
                            dict(kind="bush", per_ha=20, leaf=["GREEN"], slope=0.3, alt=(0.03, 0.6)),
                            dict(kind="grass", per_ha=120, leaf=["GREEN"], slope=0.35, alt=(0.04, 0.6), cluster=(20.0, 0.4)),
                            dict(kind="flower", per_ha=25, colors=["YELLOW", "RED", "WHITE"], leaf=["GREEN"], slope=0.3, alt=(0.04, 0.5), cluster=(14.0, 0.55)),
                            dict(kind="rock", per_ha=5, slope=0.7)]),
}


PLAN_TERRAIN_DEFAULTS = dict(biome="meadow", width=240.0, depth=240.0, resolution=2.0, pad_margin=10.0, scatter=1.0)


PLAN_TERRAIN_RANGES = {"width": (40.0, 1000.0), "depth": (40.0, 1000.0), "resolution": (0.5, 10.0), "pad_margin": (2.0, 40.0),
                       "scatter": (0.0, 4.0)}


PLAN_TERRAIN_REGION = {"region_scale": (30.0, 600.0), "region_bias": (-0.35, 0.35), "region_blend": (0.02, 0.5)}


PLAN_TERRAIN_OPTIONAL = {"amplitude": (0.0, 120.0), "feature_size": (10.0, 400.0), "detail": (0.0, 8.0),
                         "roughness": (0.0, 1.0), "base": (-50.0, 50.0), "sea_level": (-150.0, 150.0), "island": (0.0, 1.0),
                         "warp": (0.0, 300.0), "sharp": (0.5, 3.0)}


def plan_terrain_params(params):
    """Terrain defaults + the biome's numbers + the node's own params, validated. Raises PlanError."""
    params = dict(params or {})
    merged = {**PLAN_TERRAIN_DEFAULTS, **{k: v for k, v in params.items() if k in PLAN_TERRAIN_DEFAULTS or k in PLAN_TERRAIN_OPTIONAL
                                          or k in ("water", "rivers", "ridged", "regions", "heightmap", "pad_mode", "region_polygons", "region_noise", "region_biome", "region_scale", "region_bias", "region_blend",
                                                   "offset", "world_seed", "skirt_sides")}}
    if merged["biome"] not in PLAN_BIOMES:
        raise PlanError("params.biome = %r is not one of %s" % (merged["biome"], ", ".join(PLAN_BIOMES)))
    for key, (lo, hi) in {**PLAN_TERRAIN_RANGES, **{k: v for k, v in PLAN_TERRAIN_OPTIONAL.items() if k in params}}.items():
        v = merged[key]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < lo or v > hi:
            raise PlanError("params.%s = %r is outside %s..%s" % (key, v, lo, hi))
    if (merged["width"] / merged["resolution"]) * (merged["depth"] / merged["resolution"]) > 250000:
        raise PlanError("terrain grid is too fine: %d cells (coarsen params.resolution)"
                        % ((merged["width"] / merged["resolution"]) * (merged["depth"] / merged["resolution"])))
    spec = PLAN_BIOMES[merged["biome"]]
    merged["amplitude"] = float(params.get("amplitude", spec["amplitude"]))
    merged["feature_size"] = float(params.get("feature_size", spec["feature"]))
    merged["detail"] = float(params.get("detail", spec["detail"]))
    merged["roughness"] = float(params.get("roughness", spec["rough"]))
    merged["base"] = float(params.get("base", spec["base"]))
    merged["sea_level"] = float(params.get("sea_level", spec["sea"]))
    merged["island"] = float(params.get("island", spec["island"]))
    # world chunks: `offset` = where this sheet's centre lies in the world (the noise is read there, so neighbouring sheets continue each other), `world_seed` replaces the
    # per-node noise seed (equal for all chunks of a world), `skirt_sides` = the sides of the sheet that keep their skirt (inner sides of a chunk grid drop it)
    off = params.get("offset", [0.0, 0.0])
    if not (isinstance(off, (list, tuple)) and len(off) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in off)):
        raise PlanError("params.offset must be [x, y] in metres")
    merged["offset"] = (float(off[0]), float(off[1]))
    ws = params.get("world_seed")
    if ws is not None and (isinstance(ws, bool) or not isinstance(ws, int) or not 0 <= ws <= 996):
        raise PlanError("params.world_seed must be an integer 0..996")
    merged["world_seed"] = ws
    sides = params.get("skirt_sides", "nsew")
    if not isinstance(sides, str) or set(sides) - set("nsew"):
        raise PlanError("params.skirt_sides must be a string of n, s, e, w")
    merged["skirt_sides"] = sides
    merged["warp"] = float(params.get("warp", spec.get("warp", 0.0)))          # domain warp in metres: bends ridges and valleys
    merged["sharp"] = float(params.get("sharp", spec.get("sharp", 1.0)))       # >1: sharper crests, broader flats
    merged["water"] = bool(params.get("water", spec["water"]))
    merged["ridged"] = float(params.get("ridged", spec.get("ridged", 0.0)))
    if not 0.0 <= merged["ridged"] <= 1.0:
        raise PlanError("params.ridged = %r is outside 0.0..1.0" % (merged["ridged"],))
    rivers = params.get("rivers", "auto")
    if rivers not in ("auto", "none"):
        if not isinstance(rivers, list):
            raise PlanError("params.rivers must be 'auto', 'none' or a list of {path, width}")
        for r in rivers:
            pts = r.get("path") if isinstance(r, dict) else None
            if not (isinstance(pts, list) and len(pts) >= 2 and all(isinstance(q, (list, tuple)) and len(q) == 2 for q in pts)):
                raise PlanError("params.rivers: each river needs a 'path' of at least two [x, y] points")
            if not isinstance(r.get("width", 6.0), (int, float)) or not 2.0 <= r.get("width", 6.0) <= 40.0:
                raise PlanError("params.rivers: width must be 2..40")
    merged["rivers"] = rivers
    # a second biome that takes over where a slow noise mask says so (hills of one biome inside another, forest edges ...)
    other = params.get("region_biome")
    if other is not None and other not in PLAN_BIOMES:
        raise PlanError("params.region_biome = %r is not one of %s" % (other, ", ".join(PLAN_BIOMES)))
    merged["region_biome"] = other
    polys = params.get("region_polygons")
    if polys is not None:
        if other is None:
            raise PlanError("params.region_polygons needs params.region_biome (the biome that takes over inside them)")
        if not isinstance(polys, list) or not polys:
            raise PlanError("params.region_polygons must be a list of polygons")
        clean = []
        for item in polys:
            pts = item.get("polygon") if isinstance(item, dict) else item
            blend = float(item.get("blend", 12.0)) if isinstance(item, dict) else 12.0
            if not (isinstance(pts, list) and len(pts) >= 3 and all(isinstance(q, (list, tuple)) and len(q) == 2
                                                                     and all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in q) for q in pts)):
                raise PlanError("params.region_polygons: each region needs at least three [x, y] points")
            if not 0.5 <= blend <= 100.0:
                raise PlanError("params.region_polygons: blend must be 0.5..100 metres")
            clean.append({"polygon": [(float(q[0]), float(q[1])) for q in pts], "blend": blend})
        merged["region_polygons"] = clean
        merged["region_noise"] = bool(params.get("region_noise", False))
    else:
        merged["region_polygons"], merged["region_noise"] = None, True
    for key, (lo, hi) in PLAN_TERRAIN_REGION.items():
        v = params.get(key, {"region_scale": 140.0, "region_bias": 0.0, "region_blend": 0.15}[key])
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < lo or v > hi:
            raise PlanError("params.%s = %r is outside %s..%s" % (key, v, lo, hi))
        merged[key] = float(v)
    # the biomes that can take over somewhere: the legacy region_biome first, then those named in params.regions (at most three in all)
    extras = []
    if other is not None:
        extras.append({"biome": other, "noise": merged["region_noise"], "scale": merged["region_scale"], "bias": merged["region_bias"],
                       "blend": merged["region_blend"], "polygons": list(merged["region_polygons"] or [])})
    regions = params.get("regions")
    if regions is not None:
        if not isinstance(regions, list) or not regions:
            raise PlanError("params.regions must be a list of {biome, polygon | noise}")
        for item in regions:
            if not isinstance(item, dict) or item.get("biome") not in PLAN_BIOMES:
                raise PlanError("params.regions: each region needs a 'biome' (one of %s)" % ", ".join(PLAN_BIOMES))
            entry = next((e for e in extras if e["biome"] == item["biome"]), None)
            if entry is None:
                entry = {"biome": item["biome"], "noise": False, "scale": 140.0, "bias": 0.0, "blend": 0.15, "polygons": []}
                extras.append(entry)
            if "polygon" in item or "polygons" in item:
                polys_ = item.get("polygons") if "polygons" in item else [item["polygon"]]
                blend = float(item.get("blend", 12.0))
                if not 0.5 <= blend <= 100.0:
                    raise PlanError("params.regions: blend must be 0.5..100 metres")
                for pts in polys_:
                    if not (isinstance(pts, list) and len(pts) >= 3 and all(isinstance(q, (list, tuple)) and len(q) == 2
                                                                             and all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in q) for q in pts)):
                        raise PlanError("params.regions: each polygon needs at least three [x, y] points")
                    entry["polygons"].append({"polygon": [(float(q[0]), float(q[1])) for q in pts], "blend": blend})
            else:
                nz = item.get("noise", True)
                nz = nz if isinstance(nz, dict) else {}
                entry["noise"] = True
                for key, default, (lo, hi) in (("scale", 140.0, PLAN_TERRAIN_REGION["region_scale"]), ("bias", 0.0, PLAN_TERRAIN_REGION["region_bias"]),
                                               ("blend", 0.15, PLAN_TERRAIN_REGION["region_blend"])):
                    v = nz.get(key, default)
                    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                        raise PlanError("params.regions: noise %s = %r is outside %s..%s" % (key, v, lo, hi))
                    entry[key] = float(v)
    if len(extras) > 3:
        raise PlanError("a terrain can mix at most three extra biomes with its own (got %d)" % len(extras))
    for e in extras:
        spec_x = PLAN_BIOMES[e["biome"]]
        e.update(amplitude=spec_x["amplitude"], feature=spec_x["feature"], base=spec_x["base"], sea=spec_x["sea"])
    merged["extras"] = extras
    if extras:
        merged["amplitude_b"], merged["feature_b"], merged["base_b"], merged["sea_b"] = (extras[0]["amplitude"], extras[0]["feature"],
                                                                                     extras[0]["base"], extras[0]["sea"])
    else:
        merged["amplitude_b"], merged["feature_b"] = merged["amplitude"], merged["feature_size"]
        merged["base_b"], merged["sea_b"] = merged["base"], merged["sea_level"]
    merged["pad_mode"] = params.get("pad_mode", "plan")
    if merged["pad_mode"] not in ("plan", "terrain"):
        raise PlanError("params.pad_mode = %r is not one of plan, terrain" % (merged["pad_mode"],))
    hm = params.get("heightmap")
    if hm is not None:
        if not isinstance(hm, dict) or not (isinstance(hm.get("file"), str) or isinstance(hm.get("image"), str)):
            raise PlanError("params.heightmap needs {'file': path} or {'image': name of an image in the .blend}")
        height = hm.get("height", 30.0)
        mixv = hm.get("mix", 1.0)
        for key, v, (lo, hi) in (("height", height, (1.0, 500.0)), ("mix", mixv, (0.0, 1.0))):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                raise PlanError("params.heightmap.%s = %r is outside %s..%s" % (key, v, lo, hi))
        merged["heightmap"] = {"file": hm.get("file"), "image": hm.get("image"), "height": float(height), "mix": float(mixv), "invert": bool(hm.get("invert", False))}
    else:
        merged["heightmap"] = None
    return merged
