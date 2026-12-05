"""Tower and castle operators."""

import json
import math
import random

import bpy

from .common import (
    CASTLE_OBJECT_NAME, HALL_PROPS_OBJECT_NAME, INTERIOR_PROPS_OBJECT_NAME, TOWER_LIGHT_PREFIX,
    TOWER_OBJECT_NAME, TOWER_TILE_W,
)
from .materials import get_or_create_prop_material
from .styles import BRICK_COLOR_INDEX, BRICK_TINTS, masonry_material_list
from .masonry import _TowerBuilder, _TowerMesh, _WallRunBuilder
from .scene import _build_decoration_mesh, _prop_local_bounds, _remove_objects_by_prefix
from .meshes import _add_viewport_color_attribute, _update_debug_snapshot


def _remap_soup_materials(soup, brick_slot):
    """Point a finished soup's brick faces (slot 0) at BRICK tint slot `brick_slot` and its stone faces (slot 1)
    at the stone slot of masonry_material_list(True)."""
    stone = len(BRICK_TINTS)
    soup.mats = [brick_slot if m == 0 else stone for m in soup.mats]


def _prop_bounds_fit(kind, rot, cx, cy, check):
    """True when `check(x, y)` holds for the four corners of a prop's rotated footprint (tile size 2 = scale 1)."""
    xmin, xmax, ymin, ymax = _prop_local_bounds(kind, 2.0)
    c, s_ = math.cos(rot), math.sin(rot)
    return all(check(cx + lx * c - ly * s_, cy + lx * s_ + ly * c) for lx in (xmin, xmax) for ly in (ymin, ymax))


def _tower_interior_props(builder, seed):
    """Furniture for a tower's interior, in the tower's own frame: a few pieces on every floor slab (and the roof
    platform), kept inside the disc the stair lane leaves free. [(x, y, z0, kind, rot), ...]"""
    if not builder.interior:
        return []
    rng = random.Random(seed * 977 + 5)
    free_r = builder.R - builder.wall - builder.stair_w - 0.25
    if free_r < 0.7:
        return []
    kinds = ('CHEST', 'BARREL', 'CRATE', 'TABLE', 'CHAIR', 'CANDLESTAND')
    tmin = min((c['top'] for c in builder.columns if c['gap'] is None), default=builder.Hs) if builder.columns else builder.Hs
    out = []
    for k in range(builder.n_storeys + 1):
        z0 = builder.levels[k]
        if k > 0 and builder.ruin > 0.0 and z0 > tmin + 0.3:
            break
        base = rng.uniform(0.0, math.tau)
        count = 2 if free_r > 1.0 else 1
        for i in range(count):
            for _try in range(12):
                kind = rng.choice(kinds)
                ang = base + math.pi * i + rng.uniform(-0.5, 0.5)
                rad = rng.uniform(0.45, max(0.5, free_r - 0.5))
                px, py = rad * math.cos(ang), rad * math.sin(ang)
                rot = ang + math.pi   # facing the axis
                if _prop_bounds_fit(kind, rot, px, py, lambda x, y: math.hypot(x, y) <= free_r):
                    out.append((px, py, z0, kind, rot))
                    break
    return out


def _keep_hall_layout(ks, kt, kcx, kcy):
    """Furniture of the castle keep's hall in castle-local coordinates: a long table with chairs, bookshelves along the
    north wall, chests along the west wall, a bed against the east wall and candle stands in the corners. The south
    door lane (|x - kcx| < 0.8) stays clear. [(x, y, z0, kind, rot), ...]"""
    inner = ks / 2.0 - kt / 2.0
    tx, ty = kcx, kcy + 0.4
    out = [
        (tx - 0.6, ty, 0.0, 'TABLE', 0.0), (tx + 0.6, ty, 0.0, 'TABLE', 0.0),
        (tx - 1.0, ty + 0.95, 0.0, 'CHAIR', -math.pi / 2), (tx + 1.0, ty + 0.95, 0.0, 'CHAIR', -math.pi / 2),
        (tx - 1.0, ty - 0.95, 0.0, 'CHAIR', math.pi / 2), (tx + 1.0, ty - 0.95, 0.0, 'CHAIR', math.pi / 2),
        (tx + 1.75, ty, 0.0, 'CHAIR', math.pi),
        (kcx - 1.3, kcy + inner - 0.25, 0.0, 'BOOKSHELF', -math.pi / 2), (kcx + 1.3, kcy + inner - 0.25, 0.0, 'BOOKSHELF', -math.pi / 2),
        (kcx - inner + 0.5, kcy - 1.2, 0.0, 'CHEST', 0.0), (kcx - inner + 0.5, kcy + 0.1, 0.0, 'CHEST', 0.0),
        (kcx + inner - 0.95, kcy - 1.3, 0.0, 'BED', math.pi),
    ]
    for sx in (-1, 1):
        for sy in (-1, 1):
            out.append((kcx + sx * (inner - 0.4), kcy + sy * (inner - 0.4), 0.0, 'CANDLESTAND', 0.0))
    return out


def _tower_openings_from_settings(builder, scene):
    """Door at wfc_tower_door_angle, then wfc_tower_windows slit windows per
    storey (3 m storeys), staggered per storey."""
    if scene.wfc_tower_door:
        builder.add_opening(scene.wfc_tower_door_angle, 1.3, 0.0, min(2.6, builder.Hs - 1.0), 'arch')
    count = scene.wfc_tower_windows
    for k in range(builder.n_storeys):
        if count <= 0:
            break
        sill = builder.levels[k] + 1.2
        for i in range(count):
            deg = scene.wfc_tower_door_angle + 360.0 * (i + 0.25 + 0.5 * (k % 2)) / count
            builder.add_window(deg % 360.0, 0.28, sill, 1.3)


class OBJECT_OT_GenerateLevelTower(bpy.types.Operator):
    """Builds a round tower at the 3D cursor: brick-textured cylindrical
    shell with real arched door and slit windows, dressed-stone frames,
    plinth, cornice and battlements. Standalone -- independent of the
    level blueprint -- and replaces any previous tower made by this
    operator."""
    bl_idname = "object.generate_level_tower"
    bl_label = "Generate Round Tower"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        radius, height, wall = scene.wfc_tower_radius, scene.wfc_tower_height, scene.wfc_tower_wall
        if wall >= radius - 0.3:
            self.report({'ERROR'}, "Wall Thickness must be at least 0.3 m smaller than the Radius.")
            return {'CANCELLED'}
        _remove_objects_by_prefix(TOWER_OBJECT_NAME)
        _remove_objects_by_prefix(TOWER_LIGHT_PREFIX)
        _remove_objects_by_prefix(INTERIOR_PROPS_OBJECT_NAME)
        builder = _TowerBuilder(
            radius, height, wall, battlements=scene.wfc_tower_battlements,
            detail=scene.wfc_tower_detail, seed=scene.wfc_seed,
            ruin=scene.wfc_tower_ruin,
            interior=scene.wfc_tower_interior and radius - wall >= 1.6, stair_rail=scene.wfc_tower_stair_rail,
            lanterns=scene.wfc_tower_lights,
            stair_width=scene.wfc_tower_stair_width,
            stair_start_deg=scene.wfc_tower_door_angle + 60.0,
        )
        _tower_openings_from_settings(builder, scene)
        tint = BRICK_COLOR_INDEX[scene.wfc_tower_brick_color]
        builder.geometry()
        if tint:
            _remap_soup_materials(builder.mb, tint)
        mesh = builder.mb.to_mesh(TOWER_OBJECT_NAME)
        obj = bpy.data.objects.new(TOWER_OBJECT_NAME, mesh)
        context.collection.objects.link(obj)
        obj.location = scene.cursor.location
        for mat_ in masonry_material_list(bool(tint)):
            mesh.materials.append(mat_)
        if scene.wfc_tower_props:
            props_list = _tower_interior_props(builder, scene.wfc_seed)
            if props_list:
                pm = _build_decoration_mesh(props_list, 2.0, INTERIOR_PROPS_OBJECT_NAME, uv_tile_size=scene.wfc_uv_tile_size)
                po = bpy.data.objects.new(INTERIOR_PROPS_OBJECT_NAME, pm)
                context.collection.objects.link(po)
                po.location = obj.location
                pm.materials.append(get_or_create_prop_material())
                _add_viewport_color_attribute(pm)
                po["gla_props"] = json.dumps([[round(c, 4) for c in d[:3]] + [d[3], round(d[4], 4)] for d in props_list])
        if scene.wfc_tower_lights:
            for li, zl in enumerate(builder.lantern_points):
                light_data = bpy.data.lights.new(name=f"{TOWER_LIGHT_PREFIX}_Data", type='POINT')
                light_data.energy = scene.wfc_torch_light_energy
                light_data.color = tuple(scene.wfc_torch_light_color)
                light_data.shadow_soft_size = scene.wfc_torch_light_radius
                light_obj = bpy.data.objects.new(f"{TOWER_LIGHT_PREFIX}_{li:02d}", light_data)
                light_obj.location = (obj.location.x, obj.location.y, obj.location.z + zl)
                context.collection.objects.link(light_obj)
        _add_viewport_color_attribute(mesh)
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        note = ""
        if scene.wfc_tower_interior and not builder.interior:
            note = " (interior skipped: inner radius under 1.6 m)"
        self.report(
            {'INFO'},
            f"Tower generated: {len(mesh.vertices)} vertices, {len(builder.openings)} openings, "
            f"{builder.n_storeys} storeys{note}."
        )
        _update_debug_snapshot(context, "Round Tower")
        return {'FINISHED'}


def _castle_wall_openings(wb, gate, wall_h, kind_gate='arch'):
    """Gate in the middle of the run (when asked) plus arrow slits at a
    regular spacing."""
    if gate and wb.L > 6.0:
        wb.add_opening(wb.L / 2.0, 3.0, 0.0, min(4.0, wb.Hs - 1.2), kind_gate)
    spacing = 4.5
    k = 1
    while k * spacing < wb.L - 1.0:
        wb.add_opening(k * spacing, 0.28, wall_h * 0.42, 1.4, 'rect')
        k += 1


def _build_castle_mesh(width, depth, wall_h, wall_t, tower_r, tower_h, gate, keep, ruin, detail, seed,
                       tower_wall=0.55, interior=True, brick_color='PLAIN', keep_only=False):
    """A walled castle assembled from the Round Tower and straight wall run
    builders: four corner towers, four curtain walls whose ends are buried in
    the tower masonry, a gate arch in the south wall, arrow slits, an
    optional central keep (four more wall runs with a door facing the gate)
    and a stone courtyard slab. Everything is centered on the origin; the
    Ruin amount is shared by all parts (each part gets its own seed)."""
    big = _TowerMesh()
    W, D = width, depth
    # brick colour: one tint for the whole castle, or MIXED = walls, keep and each tower get their own
    mixed = brick_color == 'MIXED'
    base_tint = 0 if mixed else BRICK_COLOR_INDEX.get(brick_color, 0)

    def part_map(kind, i):
        if mixed:
            tint = (2, 3, 4, 6)[i % 4] if kind == 'tower' else (1 if kind == 'wall' else 5)
        else:
            tint = base_tint
        return {0: tint, 1: len(BRICK_TINTS)} if (mixed or base_tint) else None

    stones_scale = {'LOW': 0.0, 'MEDIUM': 1.0, 'HIGH': 3.0}.get(detail, 1.0)
    tower_h = max(tower_h, wall_h + 3.0)
    hy = wall_t / 2.0
    if not keep_only:
        # -- courtyard
        for pts in ([(-W / 2, -D / 2, 0.0), (W / 2, -D / 2, 0.0), (W / 2, D / 2, 0.0), (-W / 2, D / 2, 0.0)],):
            big.poly('yard', pts, [(p[0] / TOWER_TILE_W, p[1] / TOWER_TILE_W) for p in pts], (0.0, 0.0, 1.0),
                     len(BRICK_TINTS) if (mixed or base_tint) else 1)
        # -- corner towers: a floor exactly at the wall-walk height, doors out onto both walls
        hs_wall = wall_h - 1.0
        corners = [(-W / 2, -D / 2), (W / 2, -D / 2), (W / 2, D / 2), (-W / 2, D / 2)]
        for i, (cx, cy) in enumerate(corners):
            m = math.degrees(math.atan2(-math.copysign(1.0, cy), -math.copysign(1.0, cx))) % 360.0   # the courtyard diagonal (wall doors then sit exactly on the wall axes)
            levels = [hs_wall, tower_h - 1.0]
            # stairs arrive at m + 190 deg: the ground door (at m) then sits ~170 deg into the climb, well
            # above head height, and the open stretch of the upper slab stays clear of the wall-walk doors
            tb = _TowerBuilder(
                tower_r, tower_h, tower_wall, battlements=True, detail=detail, seed=seed + 11 * i,
                interior=interior and tower_r - tower_wall >= 1.6, stair_width=1.0,
                stair_start_deg=m + 190.0, ruin=ruin, floor_levels=levels, seam=math.radians(m + 180.0),
            )
            tb.add_opening(m, 1.3, 0.0, min(2.6, tb.Hs - 1.0), 'arch')
            for ang in (m - 45.0, m + 45.0):
                tb.add_opening(ang % 360.0, 1.3, hs_wall, 2.2, 'arch')
            for k in range(tb.n_storeys):
                tb.add_window((m + 180.0 + (40.0 if k % 2 else -40.0)) % 360.0, 0.28, tb.levels[k] + 1.2, 1.3)
            tb.geometry(ground=True)
            big.append(tb.mb, rot=tb.seam, offset=(cx, cy, 0.0), mat_map=part_map('tower', i))
        # -- curtain walls
        xe = math.sqrt(max((tower_r - tower_wall / 2.0) ** 2 - hy * hy, 0.1))
        sides = [
            ((-W / 2 + xe, -D / 2), 0.0, W - 2 * xe, gate),
            ((W / 2, -D / 2 + xe), math.pi / 2, D - 2 * xe, False),
            ((W / 2 - xe, D / 2), math.pi, W - 2 * xe, False),
            ((-W / 2, D / 2 - xe), 3 * math.pi / 2, D - 2 * xe, False),
        ]
        for i, (start, rot, length, has_gate) in enumerate(sides):
            wb = _WallRunBuilder(length, wall_h, wall_t, battlements=True, seed=seed + 101 + i, ruin=ruin,
                                 stones=int(length * wall_h * 0.35 * stones_scale))
            _castle_wall_openings(wb, has_gate, wall_h)
            wb.geometry()
            big.append(wb.mb, rot=rot, offset=(start[0], start[1], 0.0), mat_map=part_map('wall', 0))
    # -- keep
    if keep:
        ks = max(6.0, min(W, D) * 0.38)
        kcx, kcy = 0.0, (0.0 if keep_only else D * 0.12)
        kh = max(wall_h * 1.45, wall_h + 3.0)
        kt = max(wall_t, 1.0)
        corners_k = [(kcx - ks / 2, kcy - ks / 2), (kcx + ks / 2, kcy - ks / 2), (kcx + ks / 2, kcy + ks / 2), (kcx - ks / 2, kcy + ks / 2)]
        dirs = [(1, 0, 0.0), (0, 1, math.pi / 2), (-1, 0, math.pi), (0, -1, 3 * math.pi / 2)]
        for i, ((cx, cy), (dx, dy, rot)) in enumerate(zip(corners_k, dirs)):
            wb = _WallRunBuilder(ks + kt, kh, kt, battlements=True, seed=seed + 301 + i, ruin=ruin,
                                 stones=int(ks * kh * 0.3 * stones_scale))
            if i == 0:
                wb.add_opening(wb.L / 2.0, 2.0, 0.0, 2.8, 'arch')
            else:
                wb.add_opening(wb.L / 2.0, 0.3, kh * 0.45, 1.5, 'rect')
            wb.geometry()
            big.append(wb.mb, rot=rot, offset=(cx - dx * kt / 2.0, cy - dy * kt / 2.0, 0.0), mat_map=part_map('keep', 0))
        # interior hall: stone floor and a ceiling slab at the walkway level (top face = the roof walkway)
        inner = ks / 2.0 - kt / 2.0
        stone_slot = len(BRICK_TINTS) if (mixed or base_tint) else 1
        z_roof = kh - 1.0
        fl = [(kcx - inner, kcy - inner, 0.0), (kcx + inner, kcy - inner, 0.0), (kcx + inner, kcy + inner, 0.0), (kcx - inner, kcy + inner, 0.0)]
        big.poly('keepfloor', fl, [(q[0] / TOWER_TILE_W, q[1] / TOWER_TILE_W) for q in fl], (0.0, 0.0, 1.0), stone_slot)
        for zz, nrm in ((z_roof, (0.0, 0.0, 1.0)), (z_roof - 0.3, (0.0, 0.0, -1.0))):
            rf = [(q[0], q[1], zz) for q in fl]
            big.poly('keeproof', rf, [(q[0] / TOWER_TILE_W, q[1] / TOWER_TILE_W) for q in rf], nrm, stone_slot)
    return big


class OBJECT_OT_GenerateLevelCastle(bpy.types.Operator):
    """Builds a walled castle at the 3D cursor from masonry parts: four
    corner towers (with interiors), curtain walls with battlements, arrow
    slits and a gate, an optional keep, and a courtyard. Ruin breaks the
    whole thing down. Standalone, like the tower, and replaces any
    previous castle made by this operator."""
    bl_idname = "object.generate_level_castle"
    bl_label = "Generate Castle"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        if scene.wfc_castle_tower_radius * 2.0 + 3.0 > min(scene.wfc_castle_width, scene.wfc_castle_depth):
            self.report({'ERROR'}, "Towers are too large for the courtyard: raise Width/Depth or lower the tower radius.")
            return {'CANCELLED'}
        _remove_objects_by_prefix(CASTLE_OBJECT_NAME)
        soup = _build_castle_mesh(
            scene.wfc_castle_width, scene.wfc_castle_depth, scene.wfc_castle_wall_height,
            scene.wfc_castle_wall_thickness, scene.wfc_castle_tower_radius, scene.wfc_castle_tower_height,
            scene.wfc_castle_gate, scene.wfc_castle_keep, scene.wfc_castle_ruin,
            scene.wfc_tower_detail, scene.wfc_seed, brick_color=scene.wfc_castle_brick_color,
        )
        mesh = soup.to_mesh(CASTLE_OBJECT_NAME)
        obj = bpy.data.objects.new(CASTLE_OBJECT_NAME, mesh)
        context.collection.objects.link(obj)
        obj.location = scene.cursor.location
        for mat_ in masonry_material_list(scene.wfc_castle_brick_color != 'PLAIN'):
            mesh.materials.append(mat_)
        _remove_objects_by_prefix(HALL_PROPS_OBJECT_NAME)
        if scene.wfc_castle_keep and scene.wfc_castle_hall_props:
            W_, D_ = scene.wfc_castle_width, scene.wfc_castle_depth
            ks_ = max(6.0, min(W_, D_) * 0.38)
            kt_ = max(scene.wfc_castle_wall_thickness, 1.0)
            hall_list = _keep_hall_layout(ks_, kt_, 0.0, D_ * 0.12)
            hm = _build_decoration_mesh(hall_list, 2.0, HALL_PROPS_OBJECT_NAME, uv_tile_size=scene.wfc_uv_tile_size)
            ho = bpy.data.objects.new(HALL_PROPS_OBJECT_NAME, hm)
            context.collection.objects.link(ho)
            ho.location = obj.location
            hm.materials.append(get_or_create_prop_material())
            _add_viewport_color_attribute(hm)
            ho["gla_props"] = json.dumps([[round(c, 4) for c in d[:3]] + [d[3], round(d[4], 4)] for d in hall_list])
        _add_viewport_color_attribute(mesh)
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        self.report({'INFO'}, f"Castle generated: {len(mesh.vertices)} vertices.")
        _update_debug_snapshot(context, "Castle")
        return {'FINISHED'}
