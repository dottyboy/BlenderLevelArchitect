"""Plan building builders, houses, fences and roads."""

import json
import math
import random

import bpy

from .common import (
    CASTLE_OBJECT_NAME, HALL_PROPS_OBJECT_NAME, INTERIOR_PROPS_OBJECT_NAME, TOWER_LIGHT_PREFIX,
    TOWER_OBJECT_NAME, TOWER_TILE_W, _set_input,
)
from .styles import (
    BRICK_COLOR_INDEX, BRICK_TINTS, ROOF_COLORS, ROOF_SOURCE_SLOT, TOWER_ROWS, TOWER_ROW_H,
    WOOD_SOURCE_SLOT, _ink_material, _skin_ink, get_or_create_roof_material,
    get_or_create_wood_material, get_style_material, masonry_material_list,
)
from .masonry import _TowerMesh, _WallRunBuilder
from .meshes import _add_viewport_color_attribute
from .structures import _build_castle_mesh
from .plan_format import (
    PLAN_BUILT_PREFIX, PLAN_CASTLE_PARAMS, PLAN_CONSTRUCTIONS, PLAN_DEFAULT_FOOTPRINTS,
    PLAN_HOUSE_DEFAULTS, PLAN_HOUSE_RANGES, PLAN_HUT_DEFAULTS, PLAN_PACKS, PLAN_SHARED_SCENE_PROPS,
    PLAN_STYLES, PLAN_TOWER_PARAMS, PlanError, _convex_hull, _edge_rect, _footprint_rect,
    _plan_check_param, _plan_key, _plan_stash, plan_block_graph, plan_child_seed, plan_footprint,
)


def _plan_run_scene_operator(context, node, world, seed, path, op, mapping, prefixes):
    scene = context.scene
    wx, wy, wz, wrot = world
    watched = list(dict.fromkeys(list(mapping.values()) + list(PLAN_SHARED_SCENE_PROPS)))
    saved = {prop: getattr(scene, prop) for prop in watched}
    saved_cursor = tuple(scene.cursor.location)
    before = set(bpy.data.objects.keys())
    restore = _plan_stash(prefixes)
    try:
        for key, prop in mapping.items():
            if key in node.get("params", {}):
                _plan_check_param(scene, "/".join(path), key, prop, node["params"][key])
                setattr(scene, prop, node["params"][key])
        scene.wfc_seed = int(seed) % 1_000_000
        scene.cursor.location = (wx, wy, wz)
        try:
            result = op()
        except RuntimeError as exc:
            raise PlanError("%s: %s" % ("/".join(path), exc))
        if 'FINISHED' not in result:
            raise PlanError("%s: the %s builder refused these parameters." % ("/".join(path), node.get("kind")))
    finally:
        restore()
        for prop, value in saved.items():
            setattr(scene, prop, value)
        scene.cursor.location = saved_cursor
    new_objects = [bpy.data.objects[n] for n in bpy.data.objects.keys() if n not in before]
    style = plan_style_name(node.get("style"))
    if style != 'medieval':
        spec = PLAN_STYLES[style]
        for obj in new_objects:
            if obj.type != 'MESH' or len(obj.data.materials) < 2 or obj.name.endswith("Props"):
                continue
            mesh = obj.data
            n_slots = len(mesh.materials)
            for poly in mesh.polygons:
                poly.material_index = 1 if poly.material_index >= n_slots - 1 else 0     # last slot = stone/trim, the rest = walls
            mesh.materials.clear()
            mesh.materials.append(get_style_material(spec["wall"]))
            mesh.materials.append(get_style_material(spec["trim"]))
    _plan_adopt_objects(scene, path, world, new_objects, absolute=True)
    return new_objects


_PLAN_INSTANCING = {"variants": 0, "cache": {}}          # filled by plan_build while a plan with params.instancing builds


def _plan_instance_key(key, seed):
    """With instancing on, buildings of the same kind and parameters share a handful of meshes (variants chosen by seed): returns
    (seed to build with, cache slot or None). Without instancing: (seed, None)."""
    variants = _PLAN_INSTANCING["variants"]
    if not variants:
        return seed, None
    v = int(seed) % variants
    slot = _PLAN_INSTANCING["cache"].setdefault(key + (v,), {"mesh": None})
    return plan_child_seed(v, "|".join(str(k) for k in key)) % 1_000_000, slot


def _plan_instance_params(params):
    """With instancing on, sizes snap to whole metres (heights to half metres) so that houses that differ by centimetres share a mesh."""
    if not _PLAN_INSTANCING["variants"]:
        return params
    out = dict(params)
    for key, step in (("width", 1.0), ("depth", 1.0), ("wall_height", 0.5)):
        if isinstance(out.get(key), (int, float)):
            out[key] = max(step, round(out[key] / step) * step)
    return out


def _plan_add_instance(context, mesh, name, path, world):
    """A new object that shares an existing mesh (a linked duplicate): the geometry is stored once."""
    obj = bpy.data.objects.new(name, mesh)
    context.scene.collection.objects.link(obj)
    _plan_adopt_objects(context.scene, path, world, [obj])
    return obj


def _plan_adopt_objects(scene, path, world, objects, absolute=False):
    """Moves freshly made objects into the plan's Built_ collection under a pivot Empty at the plan's world
    position (rotated by its rotation), renaming them PB_<path>_<name> so later builds cannot clear them.
    `absolute`: the objects were created at their world position (the wrapped operators place them at the
    cursor), so the parent inverse cancels the pivot's translation; otherwise they sit at the pivot's origin."""
    from mathutils import Matrix
    wx, wy, wz, wrot = world
    built = bpy.data.collections.new(PLAN_BUILT_PREFIX + _plan_key(path))
    scene.collection.children.link(built)
    pivot = bpy.data.objects.new("PlanBuilt_" + _plan_key(path), None)
    pivot.empty_display_type = 'PLAIN_AXES'
    pivot.location = (wx, wy, wz)
    built.objects.link(pivot)
    for obj in objects:
        for coll in list(obj.users_collection):
            coll.objects.unlink(obj)
        built.objects.link(obj)
        obj.name = "PB_%s_%s" % (_plan_key(path), obj.name)
        obj.parent = pivot
        obj.matrix_parent_inverse = Matrix.Translation((-wx, -wy, -wz)) if absolute else Matrix.Identity(4)
    pivot.rotation_euler = (0.0, 0.0, math.radians(wrot))


def _plan_build_tower(context, node, world, seed, path):
    return _plan_run_scene_operator(
        context, node, world, seed, path, bpy.ops.object.generate_level_tower, PLAN_TOWER_PARAMS,
        (TOWER_OBJECT_NAME, TOWER_LIGHT_PREFIX, INTERIOR_PROPS_OBJECT_NAME))


def _plan_build_castle(context, node, world, seed, path):
    return _plan_run_scene_operator(
        context, node, world, seed, path, bpy.ops.object.generate_level_castle, PLAN_CASTLE_PARAMS,
        (CASTLE_OBJECT_NAME, HALL_PROPS_OBJECT_NAME))


PLAN_HOUSE_COMMON = dict(brick_color='PLAIN', ruin=0.0, detail='MEDIUM', chimney=False, roof_overhang=0.45, parapet=0.0,
                         stairs=True, door_leaf=True, roof_lift=0.7, basement=0, stilts=0.0, doors=(), use='dwelling')


PLAN_HOUSE_ENUMS = {
    "roof": ('GABLE', 'HIP', 'CURVED', 'FLAT', 'NONE'), "door": ('S', 'E', 'N', 'W', 'NONE'),
    "door_style": ('arch', 'pointed', 'rect'), "window_kind": ('arch', 'pointed', 'rect'),
    "detail": ('LOW', 'MEDIUM', 'HIGH'), "roof_color": ROOF_COLORS, "use": ('dwelling', 'storage'),
}


PLAN_STYLE_CHOICES = list(PLAN_STYLES) + ['mixed']


def plan_style_name(style):
    return style if style in PLAN_PACKS else 'medieval'


def _style_wood_material(spec):
    if spec["wood"] == 'INK_WOOD':
        return get_style_material('INK_WOOD')
    return get_style_material('PANEL_DARK') if spec["wood"] == 'METAL' else get_or_create_wood_material(spec["wood"])


def plan_material_slots(style, brick_color='PLAIN', roof_color=None, wood=False):
    """Material slots of a plan-built mesh. Medieval keeps the brick/stone list (tints, optional roof and wood);
    every other style gets exactly [wall, trim, roof, wood] and ignores brick tints."""
    spec = PLAN_PACKS[plan_style_name(style)]
    if spec["wall"] is None:
        return masonry_material_list(brick_color != 'PLAIN', roof=roof_color, wood=wood)
    return [get_style_material(spec["wall"]), get_style_material(spec["trim"]),
            get_or_create_roof_material(roof_color or spec["roof_color"]), _style_wood_material(spec)]


def plan_house_params(kind, params, style=None):
    """Defaults for the kind, then the style's overrides, then the node's params; raises PlanError on bad values.
    The result carries the resolved "style" name."""
    style = plan_style_name(style)
    spec = PLAN_PACKS[style]
    merged = {**PLAN_HOUSE_COMMON, "roof_color": spec["roof_color"], **PLAN_HOUSE_DEFAULTS[kind],
              **spec["kinds"].get(kind, {}), **(params or {}), "style": style}
    for key, (lo, hi) in PLAN_HOUSE_RANGES.items():
        v = merged[key]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < lo or v > hi:
            raise PlanError("params.%s = %r is outside %s..%s" % (key, v, lo, hi))
    for key, allowed in PLAN_HOUSE_ENUMS.items():
        if merged[key] not in allowed:
            raise PlanError("params.%s = %r is not one of %s" % (key, merged[key], ", ".join(allowed)))
    if merged["brick_color"] not in BRICK_COLOR_INDEX and merged["brick_color"] != 'MIXED':
        raise PlanError("params.brick_color = %r is not a known brick colour" % (merged["brick_color"],))
    for key in ("windows", "chimney", "stairs", "door_leaf"):
        if not isinstance(merged[key], bool):
            raise PlanError("params.%s must be true or false" % key)
    doors = merged["doors"]
    if not isinstance(doors, (list, tuple)) or any(d_ not in ('S', 'E', 'N', 'W') for d_ in doors):
        raise PlanError("params.doors must be a list of sides from S, E, N, W")
    merged["doors"] = tuple(doors)
    if merged["floors"] + merged["basement"] > 5:
        raise PlanError("floors + basement may not exceed 5 levels")
    if merged["use"] == 'storage' and "windows" not in (params or {}):
        merged["windows"] = False
    if min(merged["width"], merged["depth"]) < 2.0 * merged["wall_thickness"] + 1.2:
        raise PlanError("walls are too thick for a %.1f x %.1f m building" % (merged["width"], merged["depth"]))
    return merged


def _house_roof_curved(rm, W, D, H, t, pitch, overhang, lift):
    """A sweeping, concave roof with upturned eave corners (Chinese style): a height field over the roof
    rectangle, steeper toward the ridge, with the corners lifted by `lift` metres."""
    Lr, Sp = max(W, D), min(W, D)
    th = 0.2
    hs = (Sp + t) / 2.0 + overhang
    hl = (Lr + t) / 2.0 + overhang
    rise = pitch * hs
    nx, ny = 20, 12
    tile, th_tile = TOWER_TILE_W, TOWER_ROWS * TOWER_ROW_H

    def height(x, y):
        d = min(hs - abs(y), hl - abs(x))
        dn = max(0.0, min(1.0, d / hs))
        z = H + rise * dn ** 1.6
        edge = max(abs(x) / hl, abs(y) / hs)
        z += 0.22 * lift * (1.0 - dn) ** 3                               # the eaves curl up all round
        z += lift * (abs(x) / hl) ** 5 * (abs(y) / hs) ** 5              # and the four corners flick up
        return z
    grid = [[(-hl + 2.0 * hl * i / nx, -hs + 2.0 * hs * j / ny) for j in range(ny + 1)] for i in range(nx + 1)]
    z = [[height(*grid[i][j]) for j in range(ny + 1)] for i in range(nx + 1)]
    for i in range(nx):
        for j in range(ny):
            quad = [(grid[i][j][0], grid[i][j][1], z[i][j]), (grid[i + 1][j][0], grid[i + 1][j][1], z[i + 1][j]),
                    (grid[i + 1][j + 1][0], grid[i + 1][j + 1][1], z[i + 1][j + 1]), (grid[i][j + 1][0], grid[i][j + 1][1], z[i][j + 1])]
            uv = [(q[0] / tile, q[1] / th_tile) for q in quad]
            rm.poly('curved', quad, uv, (0.0, 0.0, 1.0), ROOF_SOURCE_SLOT)
            rm.poly('curvedu', [(q[0], q[1], q[2] - th) for q in quad], uv, (0.0, 0.0, -1.0), ROOF_SOURCE_SLOT)
    border = ([(i, 0) for i in range(nx + 1)], [(nx, j) for j in range(ny + 1)],
              [(i, ny) for i in range(nx, -1, -1)], [(0, j) for j in range(ny, -1, -1)])
    for side in border:
        for (i0, j0), (i1, j1) in zip(side[:-1], side[1:]):
            a, b = grid[i0][j0], grid[i1][j1]
            quad = [(a[0], a[1], z[i0][j0]), (b[0], b[1], z[i1][j1]), (b[0], b[1], z[i1][j1] - th), (a[0], a[1], z[i0][j0] - th)]
            rm.poly('curvede', quad, [(0.0, 0.0), (0.5, 0.0), (0.5, 0.1), (0.0, 0.1)], (b[1] - a[1], -(b[0] - a[0]), 0.0), ROOF_SOURCE_SLOT)


def _house_roof_hip(rm, W, D, H, t, pitch, overhang):
    """Hipped roof (four slopes; a pyramid on a square) in the frame where the longer side runs along x."""
    Lr, Sp = max(W, D), min(W, D)
    th = 0.18
    hs = (Sp + t) / 2.0 + overhang
    hl = (Lr + t) / 2.0 + overhang
    rise = pitch * hs
    rl = max(0.0, hl - hs)
    tile, th_tile = TOWER_TILE_W, TOWER_ROWS * TOWER_ROW_H
    ridge = [(-rl, 0.0), (rl, 0.0)]
    faces = [
        ([(-hl, -hs, H), (hl, -hs, H), (rl, 0.0, H + rise), (-rl, 0.0, H + rise)], (0.0, -rise, hs)),
        ([(hl, hs, H), (-hl, hs, H), (-rl, 0.0, H + rise), (rl, 0.0, H + rise)], (0.0, rise, hs)),
        ([(hl, -hs, H), (hl, hs, H), (rl, 0.0, H + rise)], (rise, 0.0, hs)),
        ([(-hl, hs, H), (-hl, -hs, H), (-rl, 0.0, H + rise)], (-rise, 0.0, hs)),
    ]
    for pts, nrm in faces:
        uv = [(q[0] / tile + q[1] / tile, math.hypot(q[1], q[2] - H) / th_tile + abs(q[0]) * 0.0) for q in pts]
        rm.poly('hip', pts, uv, nrm, ROOF_SOURCE_SLOT)
        under = [(q[0], q[1], q[2] - th) for q in pts]
        rm.poly('hipu', under, uv, (-nrm[0], -nrm[1], -nrm[2]), ROOF_SOURCE_SLOT)
    eave = [(-hl, -hs), (hl, -hs), (hl, hs), (-hl, hs)]
    for i in range(4):
        (x0, y0), (x1, y1) = eave[i], eave[(i + 1) % 4]
        quad = [(x0, y0, H), (x1, y1, H), (x1, y1, H - th), (x0, y0, H - th)]
        ln = math.hypot(x1 - x0, y1 - y0)
        rm.poly('hipe', quad, [(0.0, H / th_tile), (ln / tile, H / th_tile), (ln / tile, (H - th) / th_tile), (0.0, (H - th) / th_tile)],
                (y1 - y0, -(x1 - x0), 0.0), ROOF_SOURCE_SLOT)


def _house_roof(rm, W, D, H, t, pitch, kind, overhang=0.45):
    """Gable roof (ridge along the longer side) into mesh `rm`, built in a frame where the ridge runs along x."""
    Lr, Sp = max(W, D), min(W, D)                 # ridge-axis and span (centreline) lengths
    over_side, over_end, th = overhang, overhang * 0.65, 0.18
    hs = (Sp + t) / 2.0 + over_side               # half span at the eaves
    xe = Lr / 2.0 + t / 2.0 + over_end            # half length incl. end overhang
    rise = pitch * hs
    tile, th_tile = TOWER_TILE_W, TOWER_ROWS * TOWER_ROW_H
    slope_len = math.hypot(hs, rise)
    for sgn in (-1.0, 1.0):
        top = [(-xe, sgn * hs, H), (xe, sgn * hs, H), (xe, 0.0, H + rise), (-xe, 0.0, H + rise)]
        uv = [(p[0] / tile, (slope_len if p[1] != 0.0 else 0.0) / th_tile) for p in top]
        rm.poly('roof', top, uv, (0.0, -sgn * rise, hs), ROOF_SOURCE_SLOT)
        under = [(p[0], p[1], p[2] - th) for p in top]
        rm.poly('roofu', under, uv, (0.0, sgn * rise, -hs), ROOF_SOURCE_SLOT)
        # eave edge
        edge = [(-xe, sgn * hs, H), (xe, sgn * hs, H), (xe, sgn * hs, H - th), (-xe, sgn * hs, H - th)]
        rm.poly('roofe', edge, [(p[0] / tile, p[2] / th_tile) for p in edge], (0.0, sgn, 0.0), ROOF_SOURCE_SLOT)
        for xs in (-1.0, 1.0):
            quad = [(xs * xe, sgn * hs, H), (xs * xe, 0.0, H + rise), (xs * xe, 0.0, H + rise - th), (xs * xe, sgn * hs, H - th)]
            rm.poly('roofg', quad, [(p[1] / tile, p[2] / th_tile) for p in quad], (xs, 0.0, 0.0), ROOF_SOURCE_SLOT)
    # gable fill in wall brick, outer and inner face of each end wall
    so = (Sp + t) / 2.0
    zb = H + pitch * (hs - so) - th
    za = H + pitch * hs - th
    for xs in (-1.0, 1.0):
        for xo, face in ((xs * (Lr / 2.0 + t / 2.0), xs), (xs * (Lr / 2.0 - t / 2.0), -xs)):
            si = so if face == xs else so - t
            zbi = H + pitch * (hs - si) - th
            pts = [(xo, -si, H), (xo, si, H), (xo, si, zbi), (xo, 0.0, za), (xo, -si, zbi)]
            rm.poly('gable', pts, [(p[1] / tile, p[2] / tile) for p in pts], (face, 0.0, 0.0), 0)


def _house_stilts(mesh, W, D, t, st, p, nb):
    """Posts under the building corners and wall midpoints, an underside for the floor, and steps up to the door."""
    posts = [(-W / 2, -D / 2), (W / 2, -D / 2), (W / 2, D / 2), (-W / 2, D / 2), (0.0, -D / 2), (0.0, D / 2), (-W / 2, 0.0), (W / 2, 0.0)]
    for px, py in posts:
        _soup_box(mesh, px, py, 0.0, 0.26, 0.26, st, WOOD_SOURCE_SLOT)
    iw, idp = W / 2.0 + t / 2.0, D / 2.0 + t / 2.0
    under = [(-iw, -idp, st), (-iw, idp, st), (iw, idp, st), (iw, -idp, st)]
    mesh.poly('stiltfloor', under, [(q[0] / TOWER_TILE_W, q[1] / TOWER_TILE_W) for q in under], (0.0, 0.0, -1.0), WOOD_SOURCE_SLOT)
    side = p["door"]
    if side != 'NONE':
        n = int(math.ceil(st / 0.2))
        dw = p["door_width"] + 0.5
        steps = _TowerMesh()
        out = (D if side in ("S", "N") else W) / 2.0 + t / 2.0
        for i in range(n):
            top = st - (i + 1) * (st / n) + st / n
            _soup_box(steps, 0.0, -out - (i + 0.5) * 0.3, 0.0, dw, 0.3, max(0.1, st - i * (st / n) - 0.05), WOOD_SOURCE_SLOT)
        mesh.append(steps, rot={"S": 0.0, "E": math.pi / 2.0, "N": math.pi, "W": 3.0 * math.pi / 2.0}[side])


def _build_house_mesh(kind, p, seed):
    big = _TowerMesh()
    W, D, h, t = p["width"], p["depth"], p["wall_height"], p["wall_thickness"]
    nb = int(p.get("basement", 0))
    floors = int(p["floors"]) + nb                    # all levels, basement included; the building is shifted down by nb levels at the end
    H = h * floors
    ruin = p["ruin"]
    door_sides = {p["door"], *p.get("doors", ())} - {'NONE'}
    tint = BRICK_COLOR_INDEX.get(p["brick_color"], 0)
    if p["brick_color"] == 'MIXED':
        tint = (2, 3, 4, 6, 1, 5)[seed % 6]
    if p.get("style", "medieval") != 'medieval':
        tint = 0                                   # style packs have their own wall materials
    mat_map = ({0: tint, 1: len(BRICK_TINTS), ROOF_SOURCE_SLOT: len(BRICK_TINTS) + 1, WOOD_SOURCE_SLOT: len(BRICK_TINTS) + 2}
               if tint else None)
    stones_scale = {'LOW': 0.0, 'MEDIUM': 1.0, 'HIGH': 3.0}[p["detail"]]
    parapet = p["parapet"] if p["roof"] == 'FLAT' else 0.0
    corners = [(-W / 2, -D / 2), (W / 2, -D / 2), (W / 2, D / 2), (-W / 2, D / 2)]
    dirs = [(1, 0, 0.0), (0, 1, math.pi / 2), (-1, 0, math.pi), (0, -1, 3 * math.pi / 2)]
    spans = (W, D, W, D)
    for i, ((cx, cy), (dx, dy, rot)) in enumerate(zip(corners, dirs)):
        # the east and west runs stop at the corner squares of the south and north runs (no coplanar caps fighting there)
        inset = t if i % 2 else 0.0
        L = spans[i] + t - 2.0 * inset
        wb = _WallRunBuilder(L, H + parapet, t, battlements=False, seed=seed + 11 * i, ruin=ruin,
                             stones=int(L * (H + parapet) * 0.3 * stones_scale), end_caps=(i % 2 == 0))      # the south and north runs cover the corner squares: close their ends
        side = "SENW"[i]
        if side in door_sides:
            wb.add_opening(L / 2.0, p["door_width"], nb * h, min(p["door_height"], wb.Hs - nb * h - 0.5), p["door_style"])
        if p["windows"]:
            n = max(1, int((spans[i] - 1.2) / 2.8))
            for k in range(nb, floors):
                for j in range(n):
                    wb.add_opening((j + 0.5) * L / n, p["window_width"], k * h + p["window_sill"],
                                   p["window_height"], p["window_kind"])
        wb.geometry()
        big.append(wb.mb, rot=rot, offset=(cx - dx * (t / 2.0 - inset), cy - dy * (t / 2.0 - inset), 0.0), mat_map=mat_map)
    iw, idp = W / 2.0 - t / 2.0, D / 2.0 - t / 2.0
    tile = TOWER_TILE_W
    # straight stair along the wall opposite the door (when there is room); the slabs get an opening above it
    stair = None
    if floors > 1 and p["stairs"]:
        n_steps = int(math.ceil(h / 0.2))
        run = n_steps * 0.27
        xs0 = -iw + 0.35
        if xs0 + run + 0.4 <= iw - 1.0 and idp > 1.6:
            north = 'N' not in door_sides
            band = (idp - 0.95, idp - 0.05) if north else (-idp + 0.05, -idp + 0.95)
            stair = dict(n=n_steps, rise=h / n_steps, x0=xs0, run=run, band=band, ox=(xs0 + 0.3 * run, min(iw, xs0 + run + 0.5)))
            for k in range(floors - 1):
                for i in range(n_steps):
                    _soup_box(big, xs0 + (i + 0.5) * 0.27, (band[0] + band[1]) / 2.0, k * h, 0.27, band[1] - band[0],
                              (i + 1) * stair["rise"], 1)

    def slab_rects(b):
        """Rectangles (x0, y0, x1, y1) covering the inner floor area minus the stair opening."""
        if stair is None:
            return [(-iw, -idp, iw, idp)]
        y0, y1 = stair["band"]
        ox0, ox1 = stair["ox"]
        rects = []
        if y0 > -idp + 1e-6:
            rects.append((-iw, -idp, iw, y0))
        if y1 < idp - 1e-6:
            rects.append((-iw, y1, iw, idp))
        rects += [(-iw, y0, ox0, y1), (ox1, y0, iw, y1)]
        return [r for r in rects if r[2] - r[0] > 1e-3 and r[3] - r[1] > 1e-3]

    for k in range(floors + 1):
        z = k * h
        if k == 0:
            fl = [(-iw, -idp, z), (iw, -idp, z), (iw, idp, z), (-iw, idp, z)]
            big.poly('floor', fl, [(q[0] / tile, q[1] / tile) for q in fl], (0.0, 0.0, 1.0), 1)
            continue
        zt = z - 0.2
        roofed = p["roof"] != 'NONE' and ruin < 0.35
        if k == floors and not roofed:
            continue                                  # open top (ruin / no roof): no ceiling slab floating above the walls
        rects = slab_rects(k) if k < floors else [(-iw, -idp, iw, idp)]
        for (x0, y0, x1, y1) in rects:
            quad = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            uvs = [(q[0] / tile, q[1] / tile) for q in quad]
            if k < floors:
                big.poly('slab', [(q[0], q[1], z) for q in quad], uvs, (0.0, 0.0, 1.0), 1)
            big.poly('slabu', [(q[0], q[1], zt) for q in quad], uvs, (0.0, 0.0, -1.0), 1)
        if stair is not None and k < floors:
            y0, y1 = stair["band"]
            ox0, ox1 = stair["ox"]
            for (ax, ay, bx, by, nrm) in ((ox0, y0, ox1, y0, (0, -1, 0)), (ox0, y1, ox1, y1, (0, 1, 0)), (ox1, y0, ox1, y1, (1, 0, 0)),
                                          (ox0, y0, ox0, y1, (-1, 0, 0))):
                edge = [(ax, ay, z), (bx, by, z), (bx, by, zt), (ax, ay, zt)]
                big.poly('slabe', edge, [(0.0, 0.0), (0.5, 0.0), (0.5, 0.1), (0.0, 0.1)], nrm, 1)
    # the door leaf, standing open beside the doorway (built on the south side, then turned to the door's side)
    if p["door"] != 'NONE' and p["door_leaf"] and ruin < 0.35:
        dw = p["door_width"]
        dh = min(p["door_height"], H - nb * h - 0.5) - 0.1
        out = (D if p["door"] in ("S", "N") else W) / 2.0 + t / 2.0
        leaf = _TowerMesh()
        _soup_box(leaf, -dw / 2.0 - 0.03, -out - dw * 0.475, nb * h + 0.05, 0.06, dw * 0.95, dh, WOOD_SOURCE_SLOT)
        big.append(leaf, rot={"S": 0.0, "E": math.pi / 2.0, "N": math.pi, "W": 3.0 * math.pi / 2.0}[p["door"]], mat_map=mat_map)
    if p["roof"] != 'NONE' and ruin < 0.35:
        if p["roof"] == 'FLAT':
            slab = [(-W / 2 - 0.2, -D / 2 - 0.2, H), (W / 2 + 0.2, -D / 2 - 0.2, H),
                    (W / 2 + 0.2, D / 2 + 0.2, H), (-W / 2 - 0.2, D / 2 + 0.2, H)]
            big.poly('flat', slab, [(q[0] / tile, q[1] / (TOWER_ROWS * TOWER_ROW_H)) for q in slab], (0.0, 0.0, 1.0), ROOF_SOURCE_SLOT)
        elif p["roof"] == 'HIP':
            rm = _TowerMesh()
            _house_roof_hip(rm, W, D, H, t, p["roof_pitch"], p["roof_overhang"])
            big.append(rm, rot=0.0 if W >= D else math.pi / 2.0, mat_map=mat_map)
        elif p["roof"] == 'CURVED':
            rm = _TowerMesh()
            _house_roof_curved(rm, W, D, H, t, p["roof_pitch"], p["roof_overhang"], p["roof_lift"])
            big.append(rm, rot=0.0 if W >= D else math.pi / 2.0, mat_map=mat_map)
        else:
            rm = _TowerMesh()
            _house_roof(rm, W, D, H, t, p["roof_pitch"], kind, p["roof_overhang"])
            if p["chimney"]:
                rise_c = p["roof_pitch"] * ((min(W, D) + t) / 2.0 + 0.45)
                _soup_box(rm, max(W, D) * 0.27, 0.0, H - 0.3, 0.7, 0.7, rise_c + 1.2, 1)
                _soup_box(rm, max(W, D) * 0.27, 0.0, H + rise_c + 0.85, 0.9, 0.9, 0.12, 1)
            big.append(rm, rot=0.0 if W >= D else math.pi / 2.0, mat_map=mat_map)
    st = float(p.get("stilts", 0.0))
    if nb == 0 and st <= 0.0:
        return big
    out_mesh = _TowerMesh()
    out_mesh.append(big, offset=(0.0, 0.0, st - nb * h), mat_map=None)
    if st > 0.0:
        _house_stilts(out_mesh, W, D, t, st, p, nb)
    return out_mesh


# ------------------------------------------------------------------------------
# Well and stone enclosure. The enclosure belongs to a *compound* plan: its
# `fence` parameter runs a wall along the compound's footprint, with an arched
# opening wherever one of the compound's own `gate` anchors sits on an edge.
# ------------------------------------------------------------------------------
PLAN_WELL_DEFAULTS = dict(radius=1.0, wall_height=0.9, roof=True, brick_color='PLAIN', ruin=0.0, roof_color='TERRACOTTA')


PLAN_WELL_RANGES = {"radius": (0.5, 3.0), "wall_height": (0.4, 1.5), "ruin": (0.0, 1.0)}


PLAN_FENCE_DEFAULTS = dict(fence='none', fence_height=2.4, fence_thickness=0.5, gate_height=3.0,
                           brick_color='PLAIN', ruin=0.0, detail='MEDIUM')


PLAN_FENCE_RANGES = {"fence_height": (0.8, 6.0), "fence_thickness": (0.2, 1.2), "gate_height": (1.8, 6.0),
                     "ruin": (0.0, 1.0)}


PLAN_DEFAULT_FOOTPRINTS["well"] = lambda params: _footprint_rect(
    {"width": 2 * float(params.get("radius", 1.0)) + 0.8, "depth": 2 * float(params.get("radius", 1.0)) + 0.8})


def _plan_checked(merged, ranges, enums=None):
    """Range/enum checks shared by the small plan builders; raises PlanError."""
    for key, (lo, hi) in ranges.items():
        v = merged[key]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < lo or v > hi:
            raise PlanError("params.%s = %r is outside %s..%s" % (key, v, lo, hi))
    for key, allowed in (enums or {}).items():
        if merged[key] not in allowed:
            raise PlanError("params.%s = %r is not one of %s" % (key, merged[key], ", ".join(allowed)))
    if merged["brick_color"] not in BRICK_COLOR_INDEX and merged["brick_color"] != 'MIXED':
        raise PlanError("params.brick_color = %r is not a known brick colour" % (merged["brick_color"],))
    return merged


def _soup_box(mesh, cx, cy, z0, sx, sy, sz, mat=1):
    """Axis-aligned box into a _TowerMesh (all six faces, outward normals)."""
    x0, x1, y0, y1, z1 = cx - sx / 2, cx + sx / 2, cy - sy / 2, cy + sy / 2, z0 + sz
    tile = TOWER_TILE_W
    faces = [
        ([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], (0, -1, 0)),
        ([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], (1, 0, 0)),
        ([(x1, y1, z0), (x0, y1, z0), (x0, y1, z1), (x1, y1, z1)], (0, 1, 0)),
        ([(x0, y1, z0), (x0, y0, z0), (x0, y0, z1), (x0, y1, z1)], (-1, 0, 0)),
        ([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], (0, 0, 1)),
        ([(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)], (0, 0, -1)),
    ]
    for pts, nrm in faces:
        mesh.poly('box', pts, [(q[0] / tile + q[1] / tile, q[2] / tile) for q in pts], nrm, mat)


def _build_well_mesh(p, seed):
    big = _TowerMesh()
    r, h, n, tile = p["radius"], p["wall_height"], 14, TOWER_TILE_W
    ri = r - 0.35
    tint = BRICK_COLOR_INDEX.get(p["brick_color"], 0)
    mat_map = {0: tint, 1: len(BRICK_TINTS), ROOF_SOURCE_SLOT: len(BRICK_TINTS) + 1} if tint else None
    ang = [2 * math.pi * i / n for i in range(n)]
    for i in range(n):
        a0, a1 = ang[i], ang[(i + 1) % n]
        am = (a0 + a1) / 2
        ro = (math.cos(am), math.sin(am), 0.0)
        o0, o1 = (r * math.cos(a0), r * math.sin(a0)), (r * math.cos(a1), r * math.sin(a1))
        i0, i1 = (ri * math.cos(a0), ri * math.sin(a0)), (ri * math.cos(a1), ri * math.sin(a1))
        u0, u1 = i * 0.6, (i + 1) * 0.6
        big.poly('wo', [(o0[0], o0[1], 0.0), (o1[0], o1[1], 0.0), (o1[0], o1[1], h), (o0[0], o0[1], h)],
                 [(u0, 0.0), (u1, 0.0), (u1, h / tile), (u0, h / tile)], ro, 1, smooth=True)
        big.poly('wi', [(i0[0], i0[1], 0.0), (i1[0], i1[1], 0.0), (i1[0], i1[1], h), (i0[0], i0[1], h)],
                 [(u0, 0.0), (u1, 0.0), (u1, h / tile), (u0, h / tile)], (-ro[0], -ro[1], 0.0), 1, smooth=True)
        big.poly('wt', [(o0[0], o0[1], h), (o1[0], o1[1], h), (i1[0], i1[1], h), (i0[0], i0[1], h)],
                 [(q[0] / tile, q[1] / tile) for q in (o0, o1, i1, i0)], (0.0, 0.0, 1.0), 1)
    shaft = [(ri * math.cos(a), ri * math.sin(a), h * 0.25) for a in ang]
    big.poly('wd', shaft, [(q[0] / tile, q[1] / tile) for q in shaft], (0.0, 0.0, 1.0), 1)
    if p["roof"] and p["ruin"] < 0.5:
        px, top = r * 0.85, h + 1.45
        for sx in (-px, px):
            _soup_box(big, sx, 0.0, h, 0.16, 0.16, top - h, 1)
        _soup_box(big, 0.0, 0.0, top, 2 * px + 0.16, 0.14, 0.14, 1)
        hs, rise, over = 0.75, 0.55, 0.25
        xe = px + 0.08 + over
        for sgn in (-1.0, 1.0):
            sl = [(-xe, sgn * hs, top + 0.14), (xe, sgn * hs, top + 0.14), (xe, 0.0, top + 0.14 + rise), (-xe, 0.0, top + 0.14 + rise)]
            big.poly('wr', sl, [(q[0] / tile, q[1] / tile) for q in sl], (0.0, -sgn * rise, hs), ROOF_SOURCE_SLOT)
            big.poly('wru', [(q[0], q[1], q[2] - 0.08) for q in sl], [(q[0] / tile, q[1] / tile) for q in sl], (0.0, sgn * rise, -hs), ROOF_SOURCE_SLOT)
    out = _TowerMesh()
    out.append(big, mat_map=mat_map)
    return out


def _snap_gates_to_edges(footprint, gates, max_dist=3.0):
    """{edge index: [(u along the edge, gate width)]}: every gate anchor goes to the nearest footprint edge
    (its projection onto it) when it lies within max_dist of the outline, so gates work on any shape."""
    out = {}
    n = len(footprint)
    for gate in gates:
        gx, gy = gate["pos"][0], gate["pos"][1]
        best = None
        for i in range(n):
            ax, ay = footprint[i]
            bx, by = footprint[(i + 1) % n]
            L0 = math.hypot(bx - ax, by - ay)
            if L0 < 0.5:
                continue
            ux, uy = (bx - ax) / L0, (by - ay) / L0
            u = max(0.0, min(L0, (gx - ax) * ux + (gy - ay) * uy))
            gw_ = float(gate.get("width", 3.0))
            if L0 > gw_ + 0.7:
                u = max(gw_ / 2.0 + 0.35, min(L0 - gw_ / 2.0 - 0.35, u))     # keep the opening inside the edge
            dist = math.hypot(gx - (ax + ux * u), gy - (ay + uy * u))
            if best is None or dist < best[0]:
                best = (dist, i, u)
        if best is not None and best[0] <= max_dist:
            out.setdefault(best[1], []).append((best[2], float(gate.get("width", 3.0))))
    return out


def _build_fence_mesh(footprint, p, seed, gates):
    """Stone wall along the polygon edges (counter-clockwise: the outside is on each edge's right)."""
    big = _TowerMesh()
    H, t, ruin = p["fence_height"], p["fence_thickness"], p["ruin"]
    tint = BRICK_COLOR_INDEX.get(p["brick_color"], 0)
    mat_map = {0: tint, 1: len(BRICK_TINTS)} if tint else None
    stones_scale = {'LOW': 0.0, 'MEDIUM': 1.0, 'HIGH': 3.0}[p["detail"]]
    n = len(footprint)
    snapped = _snap_gates_to_edges(footprint, gates)
    for i in range(n):
        ax, ay = footprint[i]
        bx, by = footprint[(i + 1) % n]
        L0 = math.hypot(bx - ax, by - ay)
        if L0 < 0.5:
            continue
        ux, uy = (bx - ax) / L0, (by - ay) / L0
        wb = _WallRunBuilder(L0 + t, H, t, battlements=False, seed=seed + 17 * i, ruin=ruin,
                             stones=int(L0 * H * 0.3 * stones_scale))
        for u, gw in snapped.get(i, []):
            gh = min(p["gate_height"], wb.Hs - 0.4)
            # an arch needs (width / 2) of rise above its springing: narrow it to fit a low wall,
            # and fall back to a plain rectangular, then a full-height gap, rather than drop the gate
            gw_arch = min(gw, 2.0 * (wb.Hs - 0.9))
            if not (gw_arch >= 1.0 and wb.add_opening(u + t / 2.0, gw_arch, 0.0, gh, 'arch')):
                if not wb.add_opening(u + t / 2.0, gw, 0.0, gh, 'rect'):
                    wb.add_opening(u + t / 2.0, gw, 0.0, gh, 'gap')
        wb.geometry()
        big.append(wb.mb, rot=math.atan2(uy, ux), offset=(ax - ux * t / 2.0, ay - uy * t / 2.0, 0.0), mat_map=mat_map)
    return big


def _build_wood_fence_mesh(footprint, p, seed, gates):
    """Posts every ~2 m and two rails along the polygon edges; gaps (with taller gate posts) at `gate` anchors."""
    big = _TowerMesh()
    H = p["fence_height"]
    n_pts = len(footprint)
    snapped = _snap_gates_to_edges(footprint, gates)
    for i in range(n_pts):
        ax, ay = footprint[i]
        bx, by = footprint[(i + 1) % n_pts]
        L0 = math.hypot(bx - ax, by - ay)
        if L0 < 0.5:
            continue
        ux, uy = (bx - ax) / L0, (by - ay) / L0
        gaps = [(max(0.0, u - gw / 2.0), min(L0, u + gw / 2.0)) for u, gw in snapped.get(i, [])]
        gaps.sort()
        local = _TowerMesh()
        n = max(1, int(round(L0 / 2.0)))
        for k in range(n + 1):
            x = L0 * k / n
            if any(g0 + 0.05 < x < g1 - 0.05 for g0, g1 in gaps):
                continue
            _soup_box(local, x, 0.0, 0.0, 0.16, 0.16, H, WOOD_SOURCE_SLOT)
        for g0, g1 in gaps:
            for x in (g0, g1):
                _soup_box(local, x, 0.0, 0.0, 0.2, 0.2, H + 0.35, WOOD_SOURCE_SLOT)
        edges = [0.0] + [v for g in gaps for v in g] + [L0]
        for s0, s1 in zip(edges[0::2], edges[1::2]):
            if s1 - s0 < 0.1:
                continue
            for zr in (H * 0.38, H * 0.78):
                _soup_box(local, (s0 + s1) / 2.0, 0.0, zr - 0.05, s1 - s0, 0.07, 0.1, WOOD_SOURCE_SLOT)
        big.append(local, rot=math.atan2(uy, ux), offset=(ax, ay, 0.0))
    return big


def _plan_add_mesh_object(context, soup, name, brick_color, path, world, roof_color=None, wood=False, style=None):
    mesh = soup.to_mesh(name)
    obj = bpy.data.objects.new(name, mesh)
    context.scene.collection.objects.link(obj)
    for mat_ in plan_material_slots(style, brick_color, roof_color, wood):
        mesh.materials.append(mat_)
    _add_viewport_color_attribute(mesh)
    _plan_adopt_objects(context.scene, path, world, [obj])
    return obj


def _plan_build_well(context, node, world, seed, path):
    try:
        p = _plan_checked({**PLAN_WELL_DEFAULTS, **(node.get("params") or {})}, PLAN_WELL_RANGES,
                          {"roof_color": ROOF_COLORS})
    except PlanError as exc:
        raise PlanError("%s: %s" % ("/".join(path), exc))
    style = plan_style_name(node.get("style"))
    if style != 'medieval':
        p = {**p, "brick_color": 'PLAIN', "roof_color": (node.get("params") or {}).get("roof_color", PLAN_STYLES[style]["roof_color"])}
    soup = _build_well_mesh(p, int(seed) % 1_000_000)
    return [_plan_add_mesh_object(context, soup, "Well_" + node["id"], p["brick_color"], path, world, p["roof_color"], style=style)]


def _plan_build_compound(context, node, world, seed, path):
    """Builds what a compound itself owns (currently the stone enclosure); its children are built on their own."""
    if (node.get("params") or {}).get("fence", "none") == "none":
        return []
    try:
        p = _plan_checked({**PLAN_FENCE_DEFAULTS, **(node.get("params") or {})}, PLAN_FENCE_RANGES,
                          {"fence": ('none', 'stone', 'wood', 'auto'), "detail": ('LOW', 'MEDIUM', 'HIGH')})
    except PlanError as exc:
        raise PlanError("%s: %s" % ("/".join(path), exc))
    style = plan_style_name(node.get("style"))
    if p["fence"] == 'auto':
        p = {**p, "fence": PLAN_STYLES[style]["fence"]}
    if style != 'medieval':
        p = {**p, "brick_color": 'PLAIN'}
    gates = [a for a in node.get("anchors", []) if a.get("kind") == "gate"]
    if p["fence"] == 'wood':
        soup = _build_wood_fence_mesh(plan_footprint(node), p, int(seed) % 1_000_000, gates)
        return [_plan_add_mesh_object(context, soup, "Fence_" + node["id"], 'PLAIN', path, world, 'STONE', wood=True, style=style)]
    soup = _build_fence_mesh(plan_footprint(node), p, int(seed) % 1_000_000, gates)
    return [_plan_add_mesh_object(context, soup, "Fence_" + node["id"], p["brick_color"], path, world, style=style)]


def _clip_segment_to_convex(p, q, poly):
    """(t0, t1) of the part of segment p->q inside a convex polygon (any winding), or None."""
    area2 = sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in range(len(poly)))
    sign = 1.0 if area2 > 0 else -1.0
    t0, t1 = 0.0, 1.0
    dx, dy = q[0] - p[0], q[1] - p[1]
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        nx, ny = (b[1] - a[1]) * sign, -(b[0] - a[0]) * sign            # outward normal
        num = (a[0] - p[0]) * nx + (a[1] - p[1]) * ny
        den = dx * nx + dy * ny
        if abs(den) < 1e-12:
            if num < 0:
                return None
            continue
        t = num / den
        if den > 0:
            t1 = min(t1, t)
        else:
            t0 = max(t0, t)
        if t0 > t1:
            return None
    return (t0, t1)


def _build_road_mesh(nodes, edges, zs=None):
    """Flat stone ribbons, one per edge, a hair above the ground (each edge a touch higher so overlaps at
    junctions do not fight; ends are extended by half a width so junctions and dead ends are covered),
    plus a raised kerb along both sides of every edge, cut away wherever another road crosses."""
    soup = _TowerMesh()
    tile = TOWER_TILE_W
    rects = [_edge_rect(nodes[a], nodes[b], w / 2.0) for a, b, w in edges]
    # Rounded corners: at a dead end and at a bend (more than 12 degrees) the ribbon stops at the node and a disc closes it,
    # with a curved kerb around the outside; junctions of three or more roads keep the square overlap.
    incident = {}
    for idx, (a, b, w) in enumerate(edges):
        incident.setdefault(a, []).append((idx, b, w))
        incident.setdefault(b, []).append((idx, a, w))
    rounded = {}
    for n, lst in incident.items():
        if len(lst) == 1:
            rounded[n] = "end"
        elif len(lst) == 2:
            (_i1, o1, _w1), (_i2, o2, _w2) = lst
            u1 = (nodes[n][0] - nodes[o1][0], nodes[n][1] - nodes[o1][1])
            u2 = (nodes[o2][0] - nodes[n][0], nodes[o2][1] - nodes[n][1])
            ang = math.atan2(u1[0] * u2[1] - u1[1] * u2[0], u1[0] * u2[0] + u1[1] * u2[1])
            if abs(ang) > math.radians(12.0):
                rounded[n] = "bend"
    ribbons = []
    for a, b, w in edges:
        dx, dy = nodes[b][0] - nodes[a][0], nodes[b][1] - nodes[a][1]
        ln = math.hypot(dx, dy)
        ux, uy = dx / ln, dy / ln
        pa = (nodes[a][0] - ux * (0.0 if a in rounded else w / 2.0), nodes[a][1] - uy * (0.0 if a in rounded else w / 2.0))
        pb = (nodes[b][0] + ux * (0.0 if b in rounded else w / 2.0), nodes[b][1] + uy * (0.0 if b in rounded else w / 2.0))
        hx, hy = -uy * w / 2.0, ux * w / 2.0
        ribbons.append([(pa[0] + hx, pa[1] + hy), (pb[0] + hx, pb[1] + hy), (pb[0] - hx, pb[1] - hy), (pa[0] - hx, pa[1] - hy)])
    zs = zs or {}

    def ground(i, a, b, x, y):                                          # height of edge i at (x, y): linear between its nodes
        za, zb = zs.get(a, 0.0), zs.get(b, 0.0)
        if za == zb:
            return za
        (ax_, ay_), (bx_, by_) = nodes[a], nodes[b]
        t = ((x - ax_) * (bx_ - ax_) + (y - ay_) * (by_ - ay_)) / max((bx_ - ax_) ** 2 + (by_ - ay_) ** 2, 1e-12)
        return za + (zb - za) * min(max(t, 0.0), 1.0)
    for i, (a, b, w) in enumerate(edges):
        z = 0.03 + 0.0006 * (i % 40)
        quad = [(x, y, z + ground(i, a, b, x, y)) for x, y in ribbons[i]]
        soup.poly('road', quad, [(q[0] / tile, q[1] / tile) for q in quad], (0.0, 0.0, 1.0), 1)
    for n, kind in rounded.items():
        lst = incident[n]
        r = max(w for _i, _o, w in lst) / 2.0
        z = 0.03 + 0.0006 * (max(i for i, _o, _w in lst) % 40) + 0.0003 + zs.get(n, 0.0)
        ring = [(nodes[n][0] + r * math.cos(2 * math.pi * k / 20), nodes[n][1] + r * math.sin(2 * math.pi * k / 20), z) for k in range(20)]
        soup.poly('roadcap', ring, [(q[0] / tile, q[1] / tile) for q in ring], (0.0, 0.0, 1.0), 1)
        if any(abs(zs.get(o, 0.0) - zs.get(n, 0.0)) > 0.05 for _i, o, _w in lst):
            continue
        kr = r - 0.1
        outward = [(nodes[n][0] - nodes[o][0], nodes[n][1] - nodes[o][1]) for _i, o, _w in lst]      # direction away from each neighbour
        if kind == "end":
            ux, uy = outward[0]
            ln = math.hypot(ux, uy)
            a1 = math.atan2(ux / ln, -uy / ln)                             # the +side normal, swept clockwise round the tip to the -side normal
            sweep = -math.pi
        else:
            (u1x, u1y), (u2x, u2y) = outward[0], (-(nodes[lst[1][1]][0] - nodes[n][0]), -(nodes[lst[1][1]][1] - nodes[n][1]))
            # lst[0] is the road coming in; its far end direction is u1, the other road leaves along -u2'
            l1, l2 = math.hypot(u1x, u1y), math.hypot(u2x, u2y)
            d1 = (u1x / l1, u1y / l1)
            d2 = (-u2x / l2, -u2y / l2)                                       # direction of the road leaving the node
            cross = d1[0] * d2[1] - d1[1] * d2[0]
            side = -1.0 if cross > 0 else 1.0                                 # the outside of the bend
            a1 = math.atan2(d1[0] * side, -d1[1] * side)
            a2 = math.atan2(d2[0] * side, -d2[1] * side)
            sweep = (a2 - a1 + math.pi) % (2 * math.pi) - math.pi
        steps = max(2, int(abs(sweep) / math.radians(15.0) + 0.999))
        for k in range(steps):
            t0, t1 = a1 + sweep * k / steps, a1 + sweep * (k + 1) / steps
            p0 = (nodes[n][0] + kr * math.cos(t0), nodes[n][1] + kr * math.sin(t0))
            p1 = (nodes[n][0] + kr * math.cos(t1), nodes[n][1] + kr * math.sin(t1))
            seg = math.hypot(p1[0] - p0[0], p1[1] - p0[1]) + 0.04
            local = _TowerMesh()
            _soup_box(local, seg / 2.0, 0.0, 0.03, seg, 0.24, 0.13, 1)
            soup.append(local, rot=math.atan2(p1[1] - p0[1], p1[0] - p0[0]), offset=(p0[0] - 0.02 * math.cos(math.atan2(p1[1] - p0[1], p1[0] - p0[0])),
                                                                                    p0[1] - 0.02 * math.sin(math.atan2(p1[1] - p0[1], p1[0] - p0[0])), zs.get(n, 0.0)))
    for i, (a, b, w) in enumerate(edges):
        if abs(zs.get(a, 0.0) - zs.get(b, 0.0)) > 0.05:                 # no kerbs on a sloping path
            continue
        ax, ay = nodes[a]
        bx, by = nodes[b]
        L = math.hypot(bx - ax, by - ay)
        ux, uy = (bx - ax) / L, (by - ay) / L
        for side in (1.0, -1.0):
            nx, ny = -uy * side, ux * side
            off = w / 2.0 - 0.1
            p0 = (ax + nx * off, ay + ny * off)
            q0 = (bx + nx * off, by + ny * off)
            cuts = []
            for j, rect in enumerate(rects):
                if j == i:
                    continue
                if {a, b} & {edges[j][0], edges[j][1]}:                  # shares a node: skip a straight continuation
                    cx_, cy_ = nodes[edges[j][1]][0] - nodes[edges[j][0]][0], nodes[edges[j][1]][1] - nodes[edges[j][0]][1]
                    cl = math.hypot(cx_, cy_)
                    if abs((ux * cy_ - uy * cx_) / cl) < 1e-6:
                        continue
                hull = _convex_hull(rect)
                clip = _clip_segment_to_convex(p0, q0, hull)
                if clip is not None:
                    cuts.append(clip)
            cuts.sort()
            keep, cursor = [], 0.0
            for c0, c1 in cuts:
                if c0 > cursor:
                    keep.append((cursor, c0))
                cursor = max(cursor, c1)
            if cursor < 1.0:
                keep.append((cursor, 1.0))
            for t0, t1 in keep:
                seg = (t1 - t0) * L
                if seg < 0.4:
                    continue
                local = _TowerMesh()
                _soup_box(local, seg / 2.0, 0.0, 0.03, seg, 0.24, 0.13, 1)
                start = (p0[0] + (q0[0] - p0[0]) * t0, p0[1] + (q0[1] - p0[1]) * t0)
                soup.append(local, rot=math.atan2(uy, ux), offset=(start[0], start[1], zs.get(a, 0.0)))
    return soup


def _plan_build_block(context, node, world, seed, path):
    """The road surface of a block (its buildings are separate child plans)."""
    nodes, edges = plan_block_graph(node)
    if not edges:
        return []
    zs = ((node.get("params") or {}).get("road_graph") or {}).get("z")
    return [_plan_add_mesh_object(context, _build_road_mesh(nodes, edges, zs), "Road_" + node["id"], 'PLAIN', path, world,
                                  style=node.get("style"))]


PLAN_KEEP_DEFAULTS = dict(size=8.0, wall_height=5.0, wall_thickness=1.0, ruin=0.0, brick_color='PLAIN', detail='MEDIUM')


PLAN_KEEP_RANGES = {"size": (6.0, 30.0), "wall_height": (3.0, 12.0), "wall_thickness": (0.5, 2.0), "ruin": (0.0, 1.0)}


PLAN_DEFAULT_FOOTPRINTS["keep"] = lambda params: _footprint_rect(
    {"width": float(params.get("size", 8.0)) + float(params.get("wall_thickness", 1.0)),
     "depth": float(params.get("size", 8.0)) + float(params.get("wall_thickness", 1.0))})


def _plan_build_keep(context, node, world, seed, path):
    """A free-standing keep: the castle builder's keep without towers, curtain walls or courtyard."""
    try:
        p = _plan_checked({**PLAN_KEEP_DEFAULTS, **(node.get("params") or {})}, PLAN_KEEP_RANGES,
                          {"detail": ('LOW', 'MEDIUM', 'HIGH')})
    except PlanError as exc:
        raise PlanError("%s: %s" % ("/".join(path), exc))
    span = p["size"] / 0.38                       # the castle builder sizes its keep as 38 % of the smaller side
    soup = _build_castle_mesh(span, span, p["wall_height"], p["wall_thickness"], 2.0, p["wall_height"] + 3.0, False, True,
                              p["ruin"], p["detail"], int(seed) % 1_000_000,
                              brick_color=p["brick_color"] if plan_style_name(node.get("style")) == 'medieval' else 'PLAIN', keep_only=True)
    style = plan_style_name(node.get("style"))
    return [_plan_add_mesh_object(context, soup, "Keep_" + node["id"], p["brick_color"] if style == 'medieval' else 'PLAIN', path, world,
                                  style=style)]


# ------------------------------------------------------------------------------
# Trees and small props (barrel, crate, haystack): simple low-poly shapes placed like any building.
# ------------------------------------------------------------------------------
LEAF_SOURCE_SLOT = 4


LEAF_COLORS = {'GREEN': (0.17, 0.34, 0.11), 'AUTUMN': (0.62, 0.30, 0.07), 'DARK': (0.09, 0.22, 0.12), 'DRY': (0.45, 0.42, 0.18)}


PLAN_TREE_DEFAULTS = dict(height=6.0, crown='CONE', leaf='GREEN')


PLAN_TREE_RANGES = {"height": (2.0, 20.0)}


PLAN_DEFAULT_FOOTPRINTS["tree"] = lambda params: _footprint_rect(
    {"width": max(1.6, 0.45 * float(params.get("height", 6.0))), "depth": max(1.6, 0.45 * float(params.get("height", 6.0)))})


def get_or_create_leaf_material(color='GREEN'):
    if _skin_ink():
        return _ink_material("leaf")
    name = "LA_Leaf_" + color.title()
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = next((n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    rgb = LEAF_COLORS[color]
    if bsdf is not None:
        _set_input(bsdf, 'Base Color', (*rgb, 1.0))
        _set_input(bsdf, 'Roughness', 0.9)
    mat.diffuse_color = (*rgb, 1.0)
    return mat


def _cone(mesh, cx, cy, z0, radius, height, sides, mat):
    ring = [(cx + radius * math.cos(2 * math.pi * i / sides), cy + radius * math.sin(2 * math.pi * i / sides)) for i in range(sides)]
    apex = (cx, cy, z0 + height)
    for i in range(sides):
        a, b = ring[i], ring[(i + 1) % sides]
        mid = ((a[0] + b[0]) / 2.0 - cx, (a[1] + b[1]) / 2.0 - cy)
        mesh.poly('cone', [(a[0], a[1], z0), (b[0], b[1], z0), apex], [(0.0, 0.0), (1.0, 0.0), (0.5, 1.0)], (mid[0], mid[1], radius / max(height, 1e-3)), mat)
    mesh.poly('conebase', [(p[0], p[1], z0) for p in ring], [(p[0] - cx, p[1] - cy) for p in ring], (0.0, 0.0, -1.0), mat)


def _build_tree_mesh(p, seed):
    soup = _TowerMesh()
    rng = random.Random(seed)
    h = p["height"]
    trunk_h = h * (0.35 if p["crown"] == 'CONE' else 0.45)
    _soup_box(soup, 0.0, 0.0, 0.0, 0.34 + h * 0.015, 0.34 + h * 0.015, trunk_h, WOOD_SOURCE_SLOT)
    if p["crown"] == 'ROUND':
        rows, sides = 5, 9
        r = h * 0.28
        zc = trunk_h + r * 0.75
        lim = 0.47 * math.pi                                    # stop just short of the poles; a flat cap closes each end (no zero-width quads)
        for ri in range(rows):
            a0, a1 = -lim + 2 * lim * ri / rows, -lim + 2 * lim * (ri + 1) / rows
            for i in range(sides):
                t0, t1 = 2 * math.pi * i / sides, 2 * math.pi * (i + 1) / sides
                pts = [(r * math.cos(a) * math.cos(t), r * math.cos(a) * math.sin(t), zc + r * 0.85 * math.sin(a))
                       for a, t in ((a0, t0), (a0, t1), (a1, t1), (a1, t0))]
                nrm = (sum(q[0] for q in pts), sum(q[1] for q in pts), sum(q[2] - zc for q in pts))
                soup.poly('crown', pts, [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)], nrm, LEAF_SOURCE_SLOT)
        for sign, a_ in ((1.0, lim), (-1.0, -lim)):
            ring = [(r * math.cos(a_) * math.cos(2 * math.pi * i / sides), r * math.cos(a_) * math.sin(2 * math.pi * i / sides), zc + r * 0.85 * math.sin(a_))
                    for i in range(sides)]
            if sign > 0:
                soup.poly('crown', ring, [(0.5 + 0.5 * math.cos(2 * math.pi * i / sides), 0.5 + 0.5 * math.sin(2 * math.pi * i / sides)) for i in range(sides)], (0.0, 0.0, 1.0), LEAF_SOURCE_SLOT)
            else:
                soup.poly('crown', ring[::-1], [(0.5 + 0.5 * math.cos(2 * math.pi * i / sides), 0.5 + 0.5 * math.sin(2 * math.pi * i / sides)) for i in range(sides)][::-1], (0.0, 0.0, -1.0), LEAF_SOURCE_SLOT)
    else:
        tiers = 3
        for ti in range(tiers):
            z0 = trunk_h * 0.8 + ti * (h - trunk_h) * 0.27
            radius = h * (0.27 - 0.06 * ti) * rng.uniform(0.92, 1.08)
            _cone(soup, 0.0, 0.0, z0, radius, (h - z0) * (0.55 if ti < tiers - 1 else 1.0), 8, LEAF_SOURCE_SLOT)
    return soup


def _build_prop_mesh(kind, seed):
    soup = _TowerMesh()
    if kind == 'crate':
        _soup_box(soup, 0.0, 0.0, 0.0, 0.8, 0.8, 0.8, WOOD_SOURCE_SLOT)
    elif kind == 'barrel':
        sides, r, hh = 10, 0.38, 0.95
        ring = lambda z, rr: [(rr * math.cos(2 * math.pi * i / sides), rr * math.sin(2 * math.pi * i / sides), z) for i in range(sides)]
        levels = [ring(0.0, r * 0.85), ring(hh * 0.5, r), ring(hh, r * 0.85)]
        for lv in range(2):
            for i in range(sides):
                a, b = levels[lv][i], levels[lv][(i + 1) % sides]
                c, d = levels[lv + 1][(i + 1) % sides], levels[lv + 1][i]
                soup.poly('barrel', [a, b, c, d], [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)], ((a[0] + b[0]), (a[1] + b[1]), 0.0), WOOD_SOURCE_SLOT)
        soup.poly('lid', levels[2], [(q[0], q[1]) for q in levels[2]], (0.0, 0.0, 1.0), WOOD_SOURCE_SLOT)
    else:                                                  # haystack: a squat cone with a rounded shoulder
        sides = 10
        _cone(soup, 0.0, 0.0, 0.0, 1.2, 0.7, sides, ROOF_SOURCE_SLOT)
        _cone(soup, 0.0, 0.0, 0.7, 0.95, 1.1, sides, ROOF_SOURCE_SLOT)
    return soup


def _plan_build_prop(context, node, world, seed, path):
    where = "/".join(path)
    kind = node["kind"]
    params = node.get("params") or {}
    style = plan_style_name(node.get("style"))
    if kind == 'tree':
        try:
            p = _plan_checked({**PLAN_TREE_DEFAULTS, "brick_color": 'PLAIN', **params}, PLAN_TREE_RANGES,
                              {"crown": ('CONE', 'ROUND'), "leaf": tuple(LEAF_COLORS)})
        except PlanError as exc:
            raise PlanError("%s: %s" % (where, exc))
        soup = _build_tree_mesh(p, int(seed) % 1_000_000)
        leaf = p["leaf"]
    else:
        soup = _build_prop_mesh(kind, int(seed) % 1_000_000)
        leaf = None
    mesh = soup.to_mesh("%s_%s" % (kind.capitalize(), node["id"]))
    obj = bpy.data.objects.new(mesh.name, mesh)
    context.scene.collection.objects.link(obj)
    for mat_ in plan_material_slots(style, 'PLAIN', params.get("roof_color", 'THATCH') if kind == 'haystack' else None, True):
        mesh.materials.append(mat_)
    if leaf:
        mesh.materials.append(get_or_create_leaf_material(leaf))
    _add_viewport_color_attribute(mesh)
    _plan_adopt_objects(context.scene, path, world, [obj])
    return [obj]


# ------------------------------------------------------------------------------
# Huts: small modular buildings (3-5 m x 4-8 m) in a construction method (straw bale, woven branches,
# timber, cob, earthbag, aircrete) and a form (BOX, DOME, TUNNEL, SILO, AFRAME), from a basement up to the attic,
# optionally on stilts, as a dwelling or storage. `near: "attach"` in a layout rule joins huts wall to wall
# (with a passage through the shared wall) so they can grow into bigger structures.
# ------------------------------------------------------------------------------
PLAN_HUT_FORMS = ('BOX', 'DOME', 'TUNNEL', 'SILO', 'AFRAME')


PLAN_HUT_ONLY = ("construction", "form", "levels", "level_height")


PLAN_HUT_RANGES = {"width": (2.5, 12.0), "depth": (2.5, 14.0), "levels": (1, 3), "level_height": (2.2, 3.5)}


PLAN_DEFAULT_FOOTPRINTS["hut"] = lambda params: _footprint_rect(
    {"width": float(params.get("width", 4.0)), "depth": float(params.get("depth", 6.0))})


def plan_hut_params(params, style=None):
    """Hut defaults + validation; returns (hut_params, house_params) where house_params feeds the BOX builder."""
    params = dict(params or {})
    construction = params.get("construction") or {"alpine": "timber", "inca": "earth", "egyptian": "earth", "mexican": "earth",
                                                  "chinese": "timber", "futuristic": "aircrete"}.get(style or "", "timber")
    if construction not in PLAN_CONSTRUCTIONS:
        raise PlanError("params.construction = %r is not one of %s" % (construction, ", ".join(PLAN_CONSTRUCTIONS)))
    hut = {**PLAN_HUT_DEFAULTS, **{k: v for k, v in params.items() if k in PLAN_HUT_ONLY}, "construction": construction}
    if hut["form"] not in PLAN_HUT_FORMS:
        raise PlanError("params.form = %r is not one of %s" % (hut["form"], ", ".join(PLAN_HUT_FORMS)))
    hut["width"] = params.get("width", PLAN_HUT_DEFAULTS["width"])
    hut["depth"] = params.get("depth", PLAN_HUT_DEFAULTS["depth"])
    for key, (lo, hi) in PLAN_HUT_RANGES.items():
        v = hut[key]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < lo or v > hi:
            raise PlanError("params.%s = %r is outside %s..%s" % (key, v, lo, hi))
    house_in = {k: v for k, v in params.items() if k not in PLAN_HUT_ONLY}
    house_in.update(width=hut["width"], depth=hut["depth"], floors=int(hut["levels"]), wall_height=hut["level_height"])
    house = plan_house_params('house', house_in, construction)
    if hut["form"] != 'BOX' and house["basement"] > 0:
        raise PlanError("a basement is only available for the BOX form")
    if hut["form"] in ('DOME', 'TUNNEL', 'AFRAME') and hut["levels"] > 1:
        raise PlanError("the %s form has a single level (use BOX or SILO for several)" % hut["form"])
    return hut, house


def _grid_shell(mesh, O, I, wrap, inside_fn, skip, slot, jamb_slot, cap_slot=None):
    """A thick shell from an outer and an inner point grid (O[i][j], I[i][j]); faces for which skip(i, j, centroid)
    is true are left open (a doorway) and get jamb faces joining the two skins. Returns the set of skipped faces."""
    nu = len(O) if wrap else len(O) - 1
    nv = len(O[0]) - 1
    tile, th = TOWER_TILE_W, TOWER_ROWS * TOWER_ROW_H

    def ix(i):
        return i % len(O) if wrap else i

    def uv(pts):
        return [(q[0] / tile + q[1] / tile, q[2] / th) for q in pts]
    if wrap:
        # round shells (domes, silos): u runs around each ring in a whole number of tiles (no seam), v along the meridian
        ring_k = []
        for j in range(nv + 1):
            ln = sum(math.dist(O[i][j], O[(i + 1) % len(O)][j]) for i in range(len(O)))
            ring_k.append(max(1, int(round(ln / tile))))
        arc = [0.0]
        for j in range(nv):
            arc.append(arc[-1] + math.dist(O[0][j], O[0][j + 1]))

        def uv_cell(i, j):
            return [(i / nu * ring_k[j], arc[j] / th), ((i + 1) / nu * ring_k[j], arc[j] / th),
                    ((i + 1) / nu * ring_k[j + 1], arc[j + 1] / th), (i / nu * ring_k[j + 1], arc[j + 1] / th)]
    else:
        uv_cell = None
    skipped = set()
    for i in range(nu):
        for j in range(nv):
            o = [O[i][j], O[ix(i + 1)][j], O[ix(i + 1)][j + 1], O[i][j + 1]]
            c = tuple(sum(q[k] for q in o) / 4.0 for k in range(3))
            if skip(i, j, c):
                skipped.add((i, j))
                continue
            ins = inside_fn(c)
            n_out = (c[0] - ins[0], c[1] - ins[1], c[2] - ins[2])
            uvs_o = uv_cell(i, j) if uv_cell else uv(o)
            mesh.poly('shell', o, uvs_o, n_out, slot)
            inn = [I[i][j], I[ix(i + 1)][j], I[ix(i + 1)][j + 1], I[i][j + 1]]
            mesh.poly('shellin', inn, uvs_o if uv_cell else uv(inn), (-n_out[0], -n_out[1], -n_out[2]), slot)
    for (i, j) in skipped:
        o = [O[i][j], O[ix(i + 1)][j], O[ix(i + 1)][j + 1], O[i][j + 1]]
        c = tuple(sum(q[k] for q in o) / 4.0 for k in range(3))
        for (di, dj), (a, b) in (((-1, 0), ((i, j), (i, j + 1))), ((1, 0), ((i + 1, j), (i + 1, j + 1))),
                                 ((0, 1), ((i, j + 1), (i + 1, j + 1))), ((0, -1), ((i, j), (i + 1, j)))):
            ni, nj = i + di, j + dj
            if nj < 0 or nj >= nv or (not wrap and (ni < 0 or ni >= nu)):
                continue
            if (ix(ni), nj) in skipped:
                continue
            pa, pb = (ix(a[0]), a[1]), (ix(b[0]), b[1])
            quad = [O[pa[0]][pa[1]], O[pb[0]][pb[1]], I[pb[0]][pb[1]], I[pa[0]][pa[1]]]
            mid = tuple((quad[0][k] + quad[1][k]) / 2.0 for k in range(3))
            mesh.poly('jamb', quad, [(0.0, 0.0), (0.5, 0.0), (0.5, 0.2), (0.0, 0.2)], (c[0] - mid[0], c[1] - mid[1], c[2] - mid[2]), jamb_slot)
    return skipped


def _fan(mesh, pts, z, up, slot):
    """A flat polygon (list of (x, y)) at height z facing up or down."""
    poly = [(q[0], q[1], z) for q in pts]
    mesh.poly('fan', poly, [(q[0] / TOWER_TILE_W, q[1] / TOWER_TILE_W) for q in poly], (0.0, 0.0, 1.0 if up else -1.0), slot)


def _build_hut_round(hut, house, seed):
    """DOME, TUNNEL, SILO and AFRAME huts. Slots: 0 wall, 1 trim (jambs), 2 roof, 3 wood."""
    form, W, D = hut["form"], float(hut["width"]), float(hut["depth"])
    t = house["wall_thickness"]
    st = float(house.get("stilts", 0.0))
    if int(house.get("basement", 0)) > 0:
        raise PlanError("a basement is only available for the BOX form")
    dw, dh_req = house["door_width"], house["door_height"]
    mesh = _TowerMesh()
    door_az = -math.pi / 2.0                            # the door faces south, like the box huts
    if form == 'AFRAME':
        Hh = max(2.4, W * 1.0)
        hw = W / 2.0
        dh = min(dh_req, Hh * 0.6)
        for sgn in (-1.0, 1.0):
            ln = math.hypot(hw, Hh)
            nrm = (sgn * Hh / ln, 0.0, hw / ln)
            top = [(sgn * hw, -D / 2, 0.0), (sgn * hw, D / 2, 0.0), (0.0, D / 2, Hh), (0.0, -D / 2, Hh)]
            uvs = [(q[1] / TOWER_TILE_W, math.hypot(q[0], q[2]) / (TOWER_ROWS * TOWER_ROW_H)) for q in top]
            mesh.poly('slope', top, uvs, nrm, ROOF_SOURCE_SLOT)
            inn = [(q[0] - nrm[0] * t, q[1], q[2] - nrm[2] * t) for q in top]
            mesh.poly('slopein', inn, uvs, (-nrm[0], 0.0, -nrm[2]), ROOF_SOURCE_SLOT)
        tile = TOWER_TILE_W
        # gables: the back one closed, the front one with a doorway
        for y, face in ((D / 2, 1.0), (-D / 2, -1.0)):
            xh = hw * (1.0 - dh / Hh)
            if face > 0:
                pieces = [[(-hw, 0.0), (hw, 0.0), (0.0, Hh)]]
            else:
                pieces = [[(-hw, 0.0), (-dw / 2, 0.0), (-dw / 2, dh), (-xh, dh)], [(dw / 2, 0.0), (hw, 0.0), (xh, dh), (dw / 2, dh)],
                          [(-xh, dh), (xh, dh), (0.0, Hh)]]
            for pc in pieces:
                pts = [(q[0], y, q[1]) for q in pc]
                mesh.poly('gable', pts, [(q[0] / tile, q[2] / tile) for q in pts], (0.0, face, 0.0), 0)
                pin = [(q[0] * (1 - t / hw), y - face * t, q[2]) for q in pts]
                mesh.poly('gablein', pin, [(q[0] / tile, q[2] / tile) for q in pin], (0.0, -face, 0.0), 0)
        for sx in (-1.0, 1.0):                           # door reveal
            quad = [(sx * dw / 2, -D / 2, 0.0), (sx * dw / 2, -D / 2 + t, 0.0), (sx * dw / 2, -D / 2 + t, dh), (sx * dw / 2, -D / 2, dh)]
            mesh.poly('reveal', quad, [(0.0, 0.0), (0.2, 0.0), (0.2, 0.5), (0.0, 0.5)], (-sx, 0.0, 0.0), 1)
        lintel = [(-dw / 2, -D / 2, dh), (dw / 2, -D / 2, dh), (dw / 2, -D / 2 + t, dh), (-dw / 2, -D / 2 + t, dh)]
        mesh.poly('lintel', lintel, [(0.0, 0.0), (1.0, 0.0), (1.0, 0.2), (0.0, 0.2)], (0.0, 0.0, -1.0), 1)
        _fan(mesh, [(-hw + t, -D / 2 + t), (hw - t, -D / 2 + t), (hw - t, D / 2 - t), (-hw + t, D / 2 - t)], 0.0, True, 1)
        footprint = (hw, D / 2)
    elif form == 'TUNNEL':
        Lx = max(W, D)
        b = min(W, D) / 2.0
        c = b * 1.05
        nu, nv = 10, 12
        angs = [math.pi * j / nv for j in range(nv + 1)]
        O = [[(-Lx / 2 + Lx * i / nu, -b * math.cos(v), c * math.sin(v)) for v in angs] for i in range(nu + 1)]
        fl = 1.0 - t / (Lx / 2)
        I = [[(-(Lx / 2 - t) + (Lx - 2 * t) * i / nu, -(b - t) * math.cos(v), (c - t) * math.sin(v)) for v in angs] for i in range(nu + 1)]

        def skip(i, j, ctr):
            return abs(ctr[0]) < dw / 2 + 0.2 and ctr[1] < 0.0 and ctr[2] < dh_req
        _grid_shell(mesh, O, I, False, lambda ctr: (ctr[0], 0.0, ctr[2] * 0.2), skip, 0, 1)
        for sx in (-1.0, 1.0):                           # closed ends
            rim_o = [O[0 if sx < 0 else nu][j] for j in range(nv + 1)]
            rim_i = [I[0 if sx < 0 else nu][j] for j in range(nv + 1)]
            mesh.poly('cap', [(sx * Lx / 2, q[1], q[2]) for q in rim_o], [(q[1] / TOWER_TILE_W, q[2] / TOWER_TILE_W) for q in rim_o], (sx, 0.0, 0.0), 0)
            mesh.poly('capin', [(sx * (Lx / 2 - t), q[1], q[2]) for q in rim_i], [(q[1] / TOWER_TILE_W, q[2] / TOWER_TILE_W) for q in rim_i], (-sx, 0.0, 0.0), 0)
        _fan(mesh, [(-Lx / 2 + t, -(b - t)), (Lx / 2 - t, -(b - t)), (Lx / 2 - t, b - t), (-Lx / 2 + t, b - t)], 0.0, True, 1)
        footprint = (Lx / 2, b)
    else:                                               # DOME and SILO: surfaces of revolution
        nu = 24
        a, b = W / 2.0, D / 2.0
        if form == 'SILO':
            a = b = min(W, D) / 2.0
            hlev = float(hut["level_height"])
            levels = int(hut["levels"])
            Hc = hlev * levels
            prof = [(1.0, 0.5 * k) for k in range(int(Hc / 0.5))] + [(1.0, Hc)]
            cap_h = a * 0.75
            prof += [(math.cos(math.pi / 2 * k / 5), Hc + cap_h * math.sin(math.pi / 2 * k / 5)) for k in range(1, 6)]
            ztop = Hc + cap_h
        else:
            ch = max(2.4, min(W, D) * 0.7)
            prof = [(math.cos(math.pi / 2 * k / 8), ch * math.sin(math.pi / 2 * k / 8)) for k in range(9)]
            ztop = ch
        ths = [2 * math.pi * i / nu for i in range(nu)]
        fxy_a, fxy_b = 1.0 - t / a, 1.0 - t / b
        fz = 1.0 - t / ztop
        O = [[(a * r * math.cos(th), b * r * math.sin(th), z) for (r, z) in prof] for th in ths]
        I = [[(a * r * fxy_a * math.cos(th), b * r * fxy_b * math.sin(th), z * fz) for (r, z) in prof] for th in ths]
        half = max(dw / (2.0 * max(a, b)), 0.55 * 2 * math.pi / nu)

        def skip(i, j, ctr):
            az = math.atan2(ctr[1] / b, ctr[0] / a)
            diff = abs((az - door_az + math.pi) % (2 * math.pi) - math.pi)
            return diff < half and ctr[2] < dh_req
        _grid_shell(mesh, O, I, True, lambda ctr: (0.0, 0.0, ctr[2] * 0.3), skip, 0, 1)
        if form == 'SILO':
            inner = [(a * fxy_a * math.cos(th), b * fxy_b * math.sin(th)) for th in ths]
            _fan(mesh, inner, 0.0, True, 1)
            n_steps = int(math.ceil(hlev / 0.2))
            rho = a * fxy_a - 0.5
            theta0 = door_az + math.pi / 2.0
            sweep = math.radians(270.0)
            for k in range(levels - 1):
                for i in range(n_steps):
                    th = theta0 + sweep * i / n_steps
                    stp = _TowerMesh()
                    _soup_box(stp, 0.0, 0.0, k * hlev, 0.9, 0.5, (i + 1) * hlev / n_steps, 1)
                    mesh.append(stp, rot=th, offset=(rho * math.cos(th), rho * math.sin(th), 0.0))
            for k in range(1, levels):
                z = k * hlev
                r_c = max(0.3, a * fxy_a - 1.0)
                disc = [(r_c * math.cos(th), r_c * math.sin(th)) for th in ths]
                _fan(mesh, disc, z, True, 1)
                _fan(mesh, disc, z - 0.2, False, 1)
                open0, open1 = theta0 + math.radians(72.0), theta0 + math.radians(300.0)
                for i2 in range(nu):
                    ang = (ths[i2] + math.pi / nu - open0) % (2 * math.pi)
                    if ang < (open1 - open0):
                        continue
                    t0, t1 = ths[i2], ths[(i2 + 1) % nu] if i2 + 1 < nu else ths[0] + 2 * math.pi
                    ring = [(a * fxy_a * math.cos(t0), b * fxy_b * math.sin(t0)), (a * fxy_a * math.cos(t1), b * fxy_b * math.sin(t1)),
                            (r_c * math.cos(t1), r_c * math.sin(t1)), (r_c * math.cos(t0), r_c * math.sin(t0))]
                    _fan(mesh, ring, z, True, 1)
                    _fan(mesh, ring, z - 0.2, False, 1)
        else:
            _fan(mesh, [(a * fxy_a * math.cos(th), b * fxy_b * math.sin(th)) for th in ths], 0.0, True, 1)
        footprint = (a, b)
    if st > 0.0:
        hx, hy = footprint
        res = _TowerMesh()
        res.append(mesh, offset=(0.0, 0.0, st))
        for k in range(8):
            ang = 2 * math.pi * k / 8
            _soup_box(res, 0.8 * hx * math.cos(ang), 0.8 * hy * math.sin(ang), 0.0, 0.26, 0.26, st, WOOD_SOURCE_SLOT)
        under = [(hx * math.cos(2 * math.pi * k / 16), hy * math.sin(2 * math.pi * k / 16)) for k in range(16)]
        _fan(res, under, st, False, WOOD_SOURCE_SLOT)
        n = int(math.ceil(st / 0.2))
        for i in range(n):
            _soup_box(res, 0.0, -hy - (i + 0.5) * 0.3, 0.0, dw + 0.5, 0.3, max(0.1, st - i * (st / n) - 0.05), WOOD_SOURCE_SLOT)
        return res
    return mesh


def _plan_build_hut(context, node, world, seed, path):
    where = "/".join(path)
    try:
        hut, house = plan_hut_params(node.get("params"), node.get("style"))
    except PlanError as exc:
        raise PlanError("%s: %s" % (where, exc))
    hut, house = _plan_instance_params(hut), _plan_instance_params(house)
    seed, shared = _plan_instance_key(("hut", json.dumps([hut, house], sort_keys=True, default=str)), seed)
    if shared is not None and shared.get("mesh") is not None:
        return [_plan_add_instance(context, shared["mesh"], "Hut_" + node["id"], path, world)]
    if hut["form"] == 'BOX':
        soup = _build_house_mesh('house', house, int(seed) % 1_000_000)
    else:
        soup = _build_hut_round(hut, house, int(seed) % 1_000_000)
    obj = _plan_add_mesh_object(context, soup, "Hut_" + node["id"], 'PLAIN', path, world, house["roof_color"], wood=True,
                                style=hut["construction"])
    if shared is not None:
        shared["mesh"] = obj.data
    return [obj]


def _plan_build_house(context, node, world, seed, path):
    where = "/".join(path)
    try:
        params = plan_house_params(node["kind"], node.get("params"), node.get("style"))
    except PlanError as exc:
        raise PlanError("%s: %s" % (where, exc))
    name = "%s_%s" % (node["kind"].capitalize(), node["id"])
    params = _plan_instance_params(params)
    seed, shared = _plan_instance_key(("house", node["kind"], json.dumps(params, sort_keys=True, default=str)), seed)
    if shared is not None and shared.get("mesh") is not None:
        return [_plan_add_instance(context, shared["mesh"], name, path, world)]
    soup = _build_house_mesh(node["kind"], params, int(seed) % 1_000_000)
    obj = _plan_add_mesh_object(context, soup, name, params["brick_color"], path, world, params["roof_color"],
                                wood=True, style=params["style"])
    if shared is not None:
        shared["mesh"] = obj.data
    return [obj]
