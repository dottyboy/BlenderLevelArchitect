"""Walls, round rooms, windows, doors and stairs meshes."""

import math
import random

import bpy

from .common import (
    HORIZONTAL_NEIGHBORS, TILE_STAIR, TOWER_TAU, TOWER_TILE_W, WALKABLE, _direction_for_rotation,
    _set_input, _set_prop,
)
from .materials import _get_or_create_named_material, _new_textured_material
from .styles import BRICK_TINTS, brick_tint_slot
from .masonry import _TowerBuilder, _TowerMesh, _WallRunBuilder
from .scene import _add_planar_uv_map, _prop_local_bounds


def _add_viewport_color_attribute(mesh):
    """Fills a "viewport_color" Color Attribute (FLOAT_COLOR, per-corner)
    from each face's already-resolved material's diffuse_color, and marks
    it active. Solid Shading's "Attribute" color mode reads this directly --
    unlike "Material" mode it needs no diffuse_color-carrying material at
    all beyond what we already copy here, and unlike "Texture" mode it
    needs no UV map either, so it's immune to both classes of gap this
    addon hit before (UV data missing entirely, and mesh.materials.clear()
    silently resetting material_index -- see Separate by Floor/Room's
    fix). Call this only after every material the mesh needs is already
    appended to mesh.materials and each polygon's material_index is set,
    so the color read here is correct."""
    fallback = (0.8, 0.8, 0.8, 1.0)
    color_layer = mesh.color_attributes.new(name="viewport_color", type='FLOAT_COLOR', domain='CORNER')
    for poly in mesh.polygons:
        mat = mesh.materials[poly.material_index] if 0 <= poly.material_index < len(mesh.materials) else None
        color = tuple(mat.diffuse_color) if mat is not None else fallback
        for loop_index in poly.loop_indices:
            color_layer.data[loop_index].color = color
    mesh.color_attributes.active_color_index = len(mesh.color_attributes) - 1


def _add_corner_rounding_modifier(obj, radius):
    """Adds a live Bevel modifier to `obj`, angle-limited so it only
    rounds genuinely sharp edges (real ~90-degree wall corners, and --
    if Cap Top is on -- the top rim where a wall's side meets its cap)
    rather than the near-flat edges running along a straight wall run.

    Deliberately a Bevel modifier and not hand-derived fillet geometry:
    _build_wall_mesh emits one merged box per straight run (see its own
    docstring), so a real per-corner quarter-cylinder fillet would need
    each run's two endpoints classified as an actual building corner
    (another run starting at the identical point) vs. a doorway/opening
    jamb (the wall just stops, nothing perpendicular meets it there) --
    real, doable, but enough extra geometry logic to be its own follow-up,
    not blindly added on top of an already-working mesh builder without a
    real Blender session to verify it against. The Bevel modifier is a
    long-stable, ordinary mesh modifier (not Geometry Nodes -- this file's
    documented reason for baking walls/stairs as plain Python meshes in
    the first place was specifically GN's uncertain live-API behavior, a
    risk this doesn't carry), so it's the lower-risk way to ship real
    rounded corners today.

    Honest limitation, not a bug: 'ANGLE' limit mode rounds every sharp
    edge uniformly, so it also rounds doorway/opening jambs (a wall run
    simply ending in open air) alongside true building corners, and the
    top rim too whenever Cap Top is on -- there's no way to tell those
    apart from edge angle alone (a jamb and a corner both meet at ~90
    degrees). All of that reads as a reasonable, if slightly broader than
    strictly "room corners," softened look; a future WEIGHT-based version
    that marks only genuine corner edges (see the class docstring's
    Ideas-for-future-work entry) would need each edge's exact bevel-weight
    attribute name/API verified live first -- Blender 4.0 moved Bevel
    Weight onto the generic attribute system, another exact detail not
    worth guessing blind.

    Boundary (single-face) edges -- every wall box's dropped bottom face,
    see add_box's own comment -- have no second face to measure an angle
    against, so 'ANGLE' limit mode leaves them alone by construction; no
    special-casing needed here for that.

    `radius` is the Bevel modifier's Width; Blender's own Clamp Overlap
    (left at its default True) already prevents an oversized radius from
    self-intersecting on a thin wall, so this doesn't need to duplicate
    that clamp against wall_thickness itself."""
    mod = obj.modifiers.new(name="Corner Rounding", type='BEVEL')
    _set_prop(mod, 'width', radius)
    _set_prop(mod, 'segments', 6)
    _set_prop(mod, 'limit_method', 'ANGLE')
    _set_prop(mod, 'angle_limit', math.radians(35.0))
    _set_prop(mod, 'harden_normals', True)
    return mod


def _build_round_room_floor_mesh(solver, tile_size, fine_level_height, room_shape_sides, epsilon=0.003, thickness=0.0):
    """A single flat n-gon face per Round room, sitting a hair above the
    existing per-tile floor cubes the Blueprint's own Geometry Nodes
    pipeline still instances underneath -- deliberately left untouched
    (see DEVELOPMENT.md's note on why touching the Blueprint's own point
    cloud/GN graph is the riskier path; every OTHER step -- Doors,
    Torches, Decoration, floor-by-story separation -- still reads that
    point cloud as its ground truth, unmodified). Purely a visual
    topper, not new collision geometry: one face, no sides/bottom.

    The n-gon's radius (rx=rw/2, ry=rl/2, the room's FULL bounding-box
    ellipse) is always larger than the <=0.8-threshold ellipse
    _carve_room actually carves cells with, so it fully covers every
    carved tile underneath with no visible gap at the edge -- the same
    relationship BrickSpitter's own disc already relies on.

    Returns (verts, faces, material_indices, room_ids_in_order) --
    room_ids_in_order[k] is which solver.rooms index produced the k-th
    face/material slot, so the caller can build a matching per-face
    material list (room_materials[room_ids_in_order[k]])."""
    verts, faces, material_indices = [], [], []
    room_ids_in_order = []
    for room_id, room in enumerate(solver.rooms):
        if solver.room_shapes.get(room_id) != 'ROUND':
            continue
        cells = solver.room_cells.get(room_id)
        if not cells:
            continue
        # The room's own carved cell nearest its true centroid -- not the
        # naive box center, which isn't guaranteed to have survived
        # _largest_connected_group's cleanup -- so the z_offset lookup
        # below always reads a cell that's actually part of this room.
        cx_cell = sum(c[0] for c in cells) / len(cells)
        cy_cell = sum(c[1] for c in cells) / len(cells)
        nearest = min(cells, key=lambda c: (c[0] - cx_cell) ** 2 + (c[1] - cy_cell) ** 2)
        z_offset = solver.cell_z_offset[nearest[0]][nearest[1]][room['z']]
        world_z = room['z'] * fine_level_height + z_offset + epsilon

        x, y, rw, rl = room['x'], room['y'], room['w'], room['l']
        # A grid cell xi is world-positioned/centered at xi*tile_size (see
        # _build_wall_mesh's left/right = (x -+ 0.5)*tile_size), so the rw
        # cells x..x+rw-1 have their TRUE world-space center at
        # (x + (rw-1)/2.0)*tile_size -- matching _carve_room's own
        # grid-space ellipse-membership test exactly (its cx is the same
        # (rw-1)/2.0 average). The previous +rw/2.0 (no -1) put the world
        # center half a tile off in both X and Y, which is small enough to
        # go unnoticed most of the time but is a real, confirmed bug: it
        # can leave a genuinely-carved corner cell just outside the disc's
        # rim on one side while the ring/disc overreaches empty space by a
        # whole half-tile on the opposite side -- the latter is what let a
        # legitimately-placed stairwell (that never violates the room's
        # own reserved rectangle) still get clipped by the ring.
        cx = (x + (rw - 1) / 2.0) * tile_size
        cy = (y + (rl - 1) / 2.0) * tile_size
        rx = (rw / 2.0) * tile_size
        ry = (rl / 2.0) * tile_size

        if room_id in solver.ported_rooms:
            # the only floor of the room: a smooth slab out to the rim, plus a strip under each doorway out to the rectangle's edge
            z0 = world_z + 0.002                     # above the doorway sills of the ring, which lie at floor height
            outline = [[(cx + rx * math.cos(TOWER_TAU * s / 64), cy + ry * math.sin(TOWER_TAU * s / 64)) for s in range(64)]]
            half = tile_size / 2.0
            for dx, dy in HORIZONTAL_NEIGHBORS:
                if not solver.in_bounds(room['cx'] + dx * (rw // 2 + 1), room['cy'] + dy * (rl // 2 + 1), room['z']) or \
                        solver.grid[room['cx'] + dx * (rw // 2 + 1)][room['cy'] + dy * (rl // 2 + 1)][room['z']] not in WALKABLE:
                    continue
                reach, across = (rx, ry) if dx else (ry, rx)
                near = reach * math.sqrt(max(0.0, 1.0 - (half / across) ** 2)) - 0.15
                quad = [(near, -half), (reach, -half), (reach, half), (near, half)]
                outline.append([(cx + u * dx - v * dy, cy + u * dy + v * dx) for u, v in quad])
            for k, ring in enumerate(outline):
                i, m = len(verts), len(ring)
                top = z0 - 0.0005 * k                    # strips a hair under the disc: no coincident faces
                verts.extend((px, py, top) for px, py in ring)
                verts.extend((px, py, top - max(thickness, 0.05)) for px, py in ring)
                new = [tuple(range(i, i + m))] + [(i + s, i + m + s, i + m + (s + 1) % m, i + (s + 1) % m) for s in range(m)]
                faces.extend(new)
                material_indices.extend([len(room_ids_in_order)] * len(new))
            room_ids_in_order.append(room_id)
            continue

        i = len(verts)
        for s in range(room_shape_sides):
            angle = 2.0 * math.pi * s / room_shape_sides
            verts.append((cx + rx * math.cos(angle), cy + ry * math.sin(angle), world_z))
        faces.append(tuple(i + s for s in range(room_shape_sides)))
        material_indices.append(len(room_ids_in_order))
        room_ids_in_order.append(room_id)
    return verts, faces, material_indices, room_ids_in_order


def _room_shape_sides_wall_positions(cx, cy, rx, ry, sides):
    return [
        (cx + rx * math.cos(2.0 * math.pi * s / sides), cy + ry * math.sin(2.0 * math.pi * s / sides))
        for s in range(sides)
    ]


ROUND_RING_INSET = 0.1  # metres the masonry ring (incl. its proud stones/frames) stays inside the room's rim


def _round_room_opening_ranges(room, room_id, room_id_grid, walkable, tile_size, min_width_m=1.4):
    """Parameter-angle ranges [(t0, t1), ...] (t1 > t0, possibly beyond 2*pi
    after merging) where a Round room's rim ellipse passes through a walkable
    cell that is NOT one of the room's own floor cells -- i.e. every place a
    corridor or a neighbouring room actually meets the ring, including the
    dead corner of the bounding rectangle a corridor may legitimately cross
    (see _build_round_room_walls_mesh for why that happens). The ring is
    sampled densely and tested against the cell grid (centered convention:
    cell i spans (i-0.5)..(i+0.5) tiles) with a small pad so a corridor that
    only touches the rim is still opened. Each run is widened to at least
    min_width_m (arc length) and runs closer than a frame's width are
    merged, so openings never overlap."""
    x, y, rw, rl, z = room['x'], room['y'], room['w'], room['l'], room['z']
    cx, cy = (x + (rw - 1) / 2.0) * tile_size, (y + (rl - 1) / 2.0) * tile_size
    rx, ry = (rw / 2.0) * tile_size - ROUND_RING_INSET, (rl / 2.0) * tile_size - ROUND_RING_INSET
    if room.get('ports'):
        out = []
        for k, (dx, dy) in enumerate(((1, 0), (0, 1), (-1, 0), (0, -1))):
            if (x + rw // 2 + dx * (rw // 2 + 1), y + rl // 2 + dy * (rl // 2 + 1), z) in walkable:
                half = math.asin(min(0.9, (tile_size / 2.0) / (ry if dx else rx)))
                out.append((k * math.pi / 2.0 - half, k * math.pi / 2.0 + half))
        return out
    n = 1440
    pad = 0.05
    marked = [False] * n
    for k in range(n):
        t = TOWER_TAU * k / n
        px, py = cx + rx * math.cos(t), cy + ry * math.sin(t)
        for ox, oy in ((0.0, 0.0), (pad, 0.0), (-pad, 0.0), (0.0, pad), (0.0, -pad)):
            cell = (math.floor((px + ox) / tile_size + 0.5), math.floor((py + oy) / tile_size + 0.5), z)
            if cell in walkable and room_id_grid.get(cell) != room_id:
                marked[k] = True
                break
            if room_id_grid.get(cell) == room_id:
                # the ring crosses one of the room's own cells: open it if the half of
                # that cell nearest the ring leads straight out into a walkable neighbour
                lx, ly = (px + ox) - cell[0] * tile_size, (py + oy) - cell[1] * tile_size
                for ddx, ddy in HORIZONTAL_NEIGHBORS:
                    nb = (cell[0] + ddx, cell[1] + ddy, z)
                    if nb in walkable and room_id_grid.get(nb) != room_id and lx * ddx + ly * ddy >= 0.0:
                        marked[k] = True
                        break
                if marked[k]:
                    break
    if not any(marked):
        return []
    if all(marked):
        return [(0.0, TOWER_TAU)]
    start = next(k for k in range(n) if marked[k] and not marked[k - 1])
    runs, k, count = [], start, 0
    while count < n:
        if marked[k % n]:
            j = k
            while marked[(j + 1) % n] and (j + 1 - k) < n:
                j += 1
            runs.append([TOWER_TAU * k / n, TOWER_TAU * (j + 1) / n])
            count += j + 1 - k
            k = j + 1
        else:
            k += 1
            count += 1
    # perimeter (Ramanujan) -> metres per radian, to widen narrow runs
    per = math.pi * (3 * (rx + ry) - math.sqrt((3 * rx + ry) * (rx + 3 * ry)))
    m_per_rad = per / TOWER_TAU
    gap_merge = 1.0 / m_per_rad
    min_w = min_width_m / m_per_rad
    for r in runs:
        w = r[1] - r[0]
        if w < min_w:
            mid = (r[0] + r[1]) / 2.0
            r[0], r[1] = mid - min_w / 2.0, mid + min_w / 2.0
    runs.sort()
    merged = [runs[0]]
    for r in runs[1:]:
        if r[0] - merged[-1][1] < gap_merge:
            merged[-1][1] = max(merged[-1][1], r[1])
        else:
            merged.append(r)
    if len(merged) > 1 and merged[0][0] + TOWER_TAU - merged[-1][1] < gap_merge:
        merged[0][0] = merged[-1][0] - TOWER_TAU
        merged.pop()
    return [(a, b) for a, b in merged]


def _round_port_jambs(room, ranges, tile_size):
    """The short side walls of a doorway into a ported Round room: from the ring (where the opening ends) out to the edge of the room's
    rectangle, where the corridor's own walls start. [(x0, y0, x1, y1)] in world metres."""
    rx, ry = (room['w'] / 2.0) * tile_size, (room['l'] / 2.0) * tile_size
    cx, cy = (room['x'] + (room['w'] - 1) / 2.0) * tile_size, (room['y'] + (room['l'] - 1) / 2.0) * tile_size
    out = []
    for t0, t1 in ranges:
        mid = (t0 + t1) / 2.0
        dx, dy = round(math.cos(mid)), round(math.sin(mid))
        reach = rx if dx else ry
        for t in (t0, t1):
            px, py = cx + (rx - ROUND_RING_INSET) * math.cos(t), cy + (ry - ROUND_RING_INSET) * math.sin(t)
            qx, qy = (cx + dx * reach, py) if dx else (px, cy + dy * reach)
            if math.hypot(qx - px, qy - py) > 0.02:
                out.append((px, py, qx, qy))
    return out


def _round_ring_inner_ellipse(room, tile_size, wall_thickness):
    """(cx, cy, rx, ry) of the INNER skin of a Round room's masonry ring --
    exactly the ellipse _build_round_room_masonry_mesh builds, so torches and
    props can sit against the wall instead of floating in the room."""
    x, y, rw, rl = room['x'], room['y'], room['w'], room['l']
    cx, cy = (x + (rw - 1) / 2.0) * tile_size, (y + (rl - 1) / 2.0) * tile_size
    rx, ry = (rw / 2.0) * tile_size - ROUND_RING_INSET, (rl / 2.0) * tile_size - ROUND_RING_INSET
    R = max(rx, ry)
    wall_c = min(wall_thickness, R * 0.4)
    return cx, cy, rx / R * (R - wall_c), ry / R * (R - wall_c)


def _ring_torch_mount(cell, geo, ranges, tile_size):
    """Where a torch for `cell` hangs on a Round room's ring: (wall_x, wall_y,
    dir_x, dir_y) with dir pointing from the room toward the wall, or None when
    that stretch of wall is a doorway."""
    cx, cy, rx, ry = geo
    px, py = cell[0] * tile_size, cell[1] * tile_size
    t = math.atan2((py - cy) / ry, (px - cx) / rx)
    for t0, t1 in ranges:
        if ((t - t0 + 0.14) % TOWER_TAU) <= (t1 - t0) + 0.28:
            return None
    nx, ny = math.cos(t) / rx, math.sin(t) / ry
    ln = math.hypot(nx, ny)
    return cx + rx * math.cos(t), cy + ry * math.sin(t), nx / ln, ny / ln


def _prop_inside_ring(kind, rot, px, py, geo, tile_size, margin=0.97):
    """True when a prop's rotated footprint stays inside a Round room's inner ellipse."""
    cx, cy, rx, ry = geo
    xmin, xmax, ymin, ymax = _prop_local_bounds(kind, tile_size)
    c, s_ = math.cos(rot), math.sin(rot)
    for lx in (xmin, xmax):
        for ly in (ymin, ymax):
            wx, wy = px + lx * c - ly * s_, py + lx * s_ + ly * c
            if ((wx - cx) / rx) ** 2 + ((wy - cy) / ry) ** 2 > margin * margin:
                return False
    return True


def _build_round_room_masonry_mesh(
    room_meta, room_id_grid, walkable_cells, tile_size, fine_level_height, wall_height,
    wall_thickness, z_offsets, door_style, door_height, cap_top, seed, name, ruin=0.0, room_colors=False,
    tint_map=None,
):
    """Round room walls as brick-textured masonry (the Round Tower's shell
    method, see _TowerBuilder) instead of the n-gon ring of plain boxes: a
    smooth textured ring around the room's rim ellipse, real arched/pointed/
    flat openings cut exactly where a corridor or room meets the ring (see
    _round_room_opening_ranges), dressed-stone frames, scattered proud
    stones, and an optional flat stone cap. The shell is built as a circle
    and stretched to the room's ellipse (a positive-determinant map, so
    face orientation survives); the outer skin sits ROUND_RING_INSET inside
    the rim and the wall grows inward, so the ring and everything proud of
    it stays inside the room's reserved rectangle.
    Material slots: 0 = brick, 1 = dressed stone."""
    walkable = set(walkable_cells)
    big = _TowerMesh()
    kind_for_style = {'FLAT': 'rect', 'ROUND': 'arch', 'POINTED': 'pointed'}
    for room_id, room in enumerate(room_meta):
        if room['shape'] != 'ROUND':
            continue
        x, y, rw, rl, z = room['x'], room['y'], room['w'], room['l'], room['z']
        cells_here = [c for c, rid in room_id_grid.items() if rid == room_id and c[2] == z]
        if not cells_here:
            continue
        cxc = sum(c[0] for c in cells_here) / len(cells_here)
        cyc = sum(c[1] for c in cells_here) / len(cells_here)
        nearest = min(cells_here, key=lambda c: (c[0] - cxc) ** 2 + (c[1] - cyc) ** 2)
        cx, cy = (x + (rw - 1) / 2.0) * tile_size, (y + (rl - 1) / 2.0) * tile_size
        # Inset: the proud stones and frames stand ~0.06 m outside the shell, and a ring exactly ON
        # the rim would push them into the neighbouring cell (a stair run or corridor wall right
        # outside the room's reserved rectangle). Keeping the whole ring inside it removes that.
        rx, ry = (rw / 2.0) * tile_size - ROUND_RING_INSET, (rl / 2.0) * tile_size - ROUND_RING_INSET
        R = max(rx, ry)
        wall_c = min(wall_thickness, R * 0.4)
        if R - wall_c < 0.5:
            continue
        sx, sy = rx / R, ry / R
        per = math.pi * (3 * (rx + ry) - math.sqrt((3 * rx + ry) * (rx + 3 * ry)))
        ranges = _round_room_opening_ranges(room, room_id, room_id_grid, walkable, tile_size)
        # seam in the middle of the largest stretch of solid wall
        seam = 0.0
        if ranges:
            ordered = sorted(ranges)
            best = -1.0
            for i, (a0, b0) in enumerate(ordered):
                nxt = ordered[(i + 1) % len(ordered)][0] + (TOWER_TAU if i + 1 == len(ordered) else 0.0)
                if nxt - b0 > best:
                    best, seam = nxt - b0, (b0 + nxt) / 2.0
        if len(ranges) == 1 and ranges[0][1] - ranges[0][0] >= TOWER_TAU - 1e-6:
            continue  # ring would be nothing but an opening
        stones = int(per * wall_height * 0.35)
        builder = _TowerBuilder(
            R, wall_height, wall_c, battlements=False, detail='MEDIUM', seed=seed + room_id,
            plinth=False, cap_top=cap_top, brick_cols=max(1, round(per / TOWER_TILE_W)),
            stones=stones, seam=seam, ruin=ruin, rubble_outside=False,
        )
        skip_room = False
        for t0, t1 in ranges:
            placed = False
            tries = [(kind_for_style.get(door_style, 'rect'), door_height),
                     ('rect', min(door_height, builder.Hs - 0.5)), ('gap', 0.0)]
            if builder.Hs < 1.4:
                tries = [('gap', 0.0)]
            for kind, h in tries:
                if builder.add_opening_range(t0, t1, 0.0, h, kind):
                    placed = True
                    break
            if not placed:
                skip_room = True  # opening wider than the ring allows: leave this room's wall out, never seal a corridor
                break
        if skip_room:
            continue
        builder.geometry(ground=False)
        z0 = z * fine_level_height + z_offsets.get(nearest, 0.0)
        mat_map = {0: (tint_map or {}).get(room_id, brick_tint_slot(room_id)), 1: len(BRICK_TINTS)} if room_colors else None
        big.append(builder.mb, rot=seam, sx=sx, sy=sy, offset=(cx, cy, z0), mat_map=mat_map)
        if room.get('ports'):
            for k, (ax, ay, bx, by) in enumerate(_round_port_jambs(room, ranges, tile_size)):
                length = math.hypot(bx - ax, by - ay) - 0.05      # from just inside the ring to short of the edge, so caps stay in the room
                if length < 0.1:
                    continue
                jamb = _WallRunBuilder(length, wall_height, wall_thickness, battlements=False, seed=seed + room_id + k,
                                       stones=0, ruin=0.0, plinth=False, rubble=False, end_caps=(True, True))
                jamb.geometry()
                rot = math.atan2(by - ay, bx - ax)
                big.append(jamb.mb, rot=rot, offset=(ax - 0.03 * math.cos(rot), ay - 0.03 * math.sin(rot), z0), mat_map=mat_map)
    return big.to_mesh(name)


def _build_round_room_walls_mesh(
    room_meta, room_id_grid, walkable_cells, tile_size, fine_level_height, wall_height,
    wall_thickness, room_shape_sides, z_offsets, name,
):
    """A real perimeter ring for every Round room, hugging its actual
    n-gon rim -- one thin oriented wall segment per polygon edge, ported
    from BrickSpitter's own add_wall_segment/_build_round_room_walls_mesh
    (brickspitter.py). Rect rooms don't need this: their existing
    per-cell wall from _build_wall_mesh already traces their (already
    straight) boundary exactly.

    Skips whichever ring edge(s) sit where a corridor/doorway actually
    connects -- every one of this room's own cells that borders a
    walkable cell belonging to a DIFFERENT room (or no room at all) is a
    real doorway; its angle around the room's own ellipse (same
    parametrization the ring's vertices use) picks which edge to open,
    so the gap lines up with where the corridor actually meets the
    floor instead of sealing every room shut.

    room_meta: [{'x','y','w','l','z','shape'}, ...] as baked onto the
    Blueprint object (see OBJECT_OT_GenerateGameBlueprint). room_id_grid:
    {(x,y,z): room_id} read back from the Blueprint's own room_id point
    attribute. walkable_cells/z_offsets: same shape _build_wall_mesh
    itself already takes."""
    walkable = set(walkable_cells)
    half_t = wall_thickness / 2.0
    verts, faces, material_indices = [], [], []

    def add_wall_segment(x0, y0, x1, y1, z0, z1):
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy)
        if length < 1e-9:
            return
        nx, ny = -dy / length * half_t, dx / length * half_t
        corners = ((x0 - nx, y0 - ny), (x1 - nx, y1 - ny), (x1 + nx, y1 + ny), (x0 + nx, y0 + ny))
        i = len(verts)
        verts.extend((cx, cy, z0) for cx, cy in corners)
        verts.extend((cx, cy, z1) for cx, cy in corners)
        faces.append((i + 4, i + 5, i + 6, i + 7))  # top
        faces.append((i + 5, i + 4, i + 0, i + 1))
        faces.append((i + 6, i + 5, i + 1, i + 2))
        faces.append((i + 7, i + 6, i + 2, i + 3))
        faces.append((i + 4, i + 7, i + 3, i + 0))
        material_indices.extend([0] * 5)

    for room_id, room in enumerate(room_meta):
        if room['shape'] != 'ROUND':
            continue
        x, y, rw, rl, z = room['x'], room['y'], room['w'], room['l'], room['z']
        # See _build_round_room_floor_mesh's matching comment: a grid cell
        # xi is world-centered at xi*tile_size, so the room's true
        # world-space center uses (rw-1)/2.0, matching _carve_room's own
        # grid-space ellipse test -- not +rw/2.0 (no -1), which is half a
        # tile off and was letting the ring clip things just outside the
        # room's actual reserved rectangle.
        cx, cy = (x + (rw - 1) / 2.0) * tile_size, (y + (rl - 1) / 2.0) * tile_size
        rx, ry = (rw / 2.0) * tile_size, (rl / 2.0) * tile_size

        room_cells_here = [c for c, rid in room_id_grid.items() if rid == room_id and c[2] == z]
        if not room_cells_here:
            continue
        # The room's own carved cell nearest its true (grid-space) centroid
        # -- not the naive box center, which isn't guaranteed to have
        # survived _largest_connected_group's cleanup -- so the z_offset
        # lookup below always reads a cell that's actually part of this room.
        centroid_x = sum(c[0] for c in room_cells_here) / len(room_cells_here)
        centroid_y = sum(c[1] for c in room_cells_here) / len(room_cells_here)
        nearest_cell = min(
            room_cells_here, key=lambda c: (c[0] - centroid_x) ** 2 + (c[1] - centroid_y) ** 2
        )

        open_edges = set()
        for (cellx, celly, cellz) in room_cells_here:
            exposed = False
            for dx, dy in HORIZONTAL_NEIGHBORS:
                neighbor = (cellx + dx, celly + dy, cellz)
                if neighbor in walkable and room_id_grid.get(neighbor) != room_id:
                    exposed = True
                    break
            if not exposed:
                continue
            px = (cellx + 0.5) * tile_size
            py = (celly + 0.5) * tile_size
            angle = math.atan2((py - cy) / ry, (px - cx) / rx) % (2.0 * math.pi)
            open_edges.add(int(angle / (2.0 * math.pi / room_shape_sides)) % room_shape_sides)

        # A Round room only carves cells inside its inscribed ellipse (see
        # _carve_room), leaving its own bounding-box corners TILE_AIR --
        # _room_fits now blocks a NEW room/stairwell from being placed
        # there, but a straight-line corridor (_carve_corridor, no
        # alternate routing, must never fail to connect) can still carve
        # through that "empty" corner on its way somewhere else. The loop
        # above never sees that cell (it's not one of this room's own
        # carved cells), so without this second pass the ring would seal
        # a real, walkable corridor behind a low wall the player would
        # have to jump rather than walk through. Any walkable cell
        # anywhere in the room's full rectangle that ISN'T this room's own
        # floor forces its ring edge open, regardless of 4-connected
        # adjacency to the carved ellipse.
        dead_corner_positions = _room_shape_sides_wall_positions(cx, cy, rx, ry, room_shape_sides)
        for cellx in range(x, x + rw):
            for celly in range(y, y + rl):
                cell = (cellx, celly, z)
                if room_id_grid.get(cell) == room_id or cell not in walkable:
                    continue
                px0, py0 = cellx * tile_size, celly * tile_size
                px1, py1 = px0 + tile_size, py0 + tile_size
                # A tile-sized cell can be wide relative to the room's own
                # radius (a small Round room's corner cell can span a large
                # angular slice) -- sampling only the cell's center angle
                # can land in a DIFFERENT bucket than the one its footprint
                # actually crosses, leaving a neighboring closed edge still
                # cutting through it (confirmed via a real repro). Sampling
                # all 4 corners and opening every bucket any of them falls
                # in is a safe over-approximation -- occasionally opens one
                # extra edge, never leaves a real collision.
                for px, py in ((px0, py0), (px1, py0), (px1, py1), (px0, py1)):
                    angle = math.atan2((py - cy) / ry, (px - cx) / rx) % (2.0 * math.pi)
                    open_edges.add(int(angle / (2.0 * math.pi / room_shape_sides)) % room_shape_sides)
                # The reverse size mismatch: on a MINIMUM-size (3x3) Round
                # room the radius can be small enough that a whole polygon
                # edge -- both its rim vertices -- lies entirely INSIDE one
                # grid cell's footprint, touching none of that cell's own
                # corners either (confirmed via the same real repro). Catch
                # that by opening both edges touching any rim vertex that
                # falls inside this cell's rectangle.
                for s in range(room_shape_sides):
                    vx, vy = dead_corner_positions[s]
                    if px0 <= vx <= px1 and py0 <= vy <= py1:
                        open_edges.add(s)
                        open_edges.add((s - 1) % room_shape_sides)

        z0 = z * fine_level_height + z_offsets.get(nearest_cell, 0.0)
        z1 = z0 + wall_height
        if room.get('ports'):
            irx, iry = rx - ROUND_RING_INSET, ry - ROUND_RING_INSET
            ranges = _round_room_opening_ranges(room, room_id, room_id_grid, walkable, tile_size)
            spans = [(b, ranges[(i + 1) % len(ranges)][0]) for i, (_a, b) in enumerate(ranges)] or [(0.0, TOWER_TAU)]
            for t0, t1 in spans:
                sweep = (t1 - t0) % TOWER_TAU or TOWER_TAU
                steps = max(1, int(math.ceil(sweep / (TOWER_TAU / max(room_shape_sides * 3, 24)))))
                pts = [(cx + irx * math.cos(t0 + sweep * k / steps), cy + iry * math.sin(t0 + sweep * k / steps)) for k in range(steps + 1)]
                for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                    add_wall_segment(ax, ay, bx, by, z0, z1)
            for ax, ay, bx, by in _round_port_jambs(room, ranges, tile_size):
                add_wall_segment(ax, ay, bx, by, z0, z1)
            continue
        positions = _room_shape_sides_wall_positions(cx, cy, rx, ry, room_shape_sides)
        for s in range(room_shape_sides):
            if s in open_edges:
                continue
            x0, y0 = positions[s]
            x1, y1 = positions[(s + 1) % room_shape_sides]
            add_wall_segment(x0, y0, x1, y1, z0, z1)

    mesh_data = bpy.data.meshes.new(name + "_Mesh")
    mesh_data.from_pydata(verts, [], faces)
    mesh_data.update()
    for poly, mat_idx in zip(mesh_data.polygons, material_indices):
        poly.material_index = mat_idx
    return mesh_data


def _build_masonry_wall_mesh(
    walkable_cells, tile_size, level_height, wall_height, wall_thickness, z_offsets=None,
    forced_wall_edges=None, skip_cells=None, window_edges=None, window_width=1.0, window_sill=1.0,
    window_height=1.0, ruin=0.0, seed=1, name="Walls", room_ids=None, room_colors=False, tint_map=None,
):
    """Ordinary level walls (the exposed edges of rooms and corridors) as
    brick-textured masonry: every straight run of exposed edges becomes one
    _WallRunBuilder wall (smooth textured skins, dressed-stone caps, proud
    stones, stone frames around windows, optional ruin). Same run merging as
    _build_wall_mesh's merged path (a run ends where the exposed edge ends or
    the cell elevation changes). Corners: a run end that meets a perpendicular
    exposed edge is extended by half the thickness and left open (the two
    runs overlap and close the corner); any other end is a doorway jamb and
    gets an end cap. Returns (mesh, accepted_window_edges) -- a window whose
    opening the builder could not fit (too tall for the wall) is dropped, so
    the caller builds frames/glass only for the accepted ones. Material slots:
    0 brick, 1 dressed stone; with room_colors the slots are
    masonry_material_list(True): per-room brick tints (a run is split where
    the room changes, so a wall belongs to the room on its inner side) then stone."""
    walkable = set(walkable_cells)
    z_offsets = z_offsets or {}
    forced = forced_wall_edges or set()
    skip = skip_cells or set()
    window_edges = window_edges or set()
    room_ids = room_ids or {}
    n_tints = len(BRICK_TINTS)
    ht = wall_thickness / 2.0
    edges = []
    for cell in sorted(walkable):
        if cell in skip:
            continue
        x, y, z = cell
        for d in HORIZONTAL_NEIGHBORS:
            if (x + d[0], y + d[1], z) not in walkable or (cell, d) in forced:
                edges.append((cell, d))
    # which wall axes touch each corner point (in half-tile units)
    axes = {}
    for (x, y, z), (dx, dy) in edges:
        if dx != 0:
            for sy in (-1, 1):
                axes.setdefault((2 * x + dx, 2 * y + sy, z), set()).add('v')
        else:
            for sx in (-1, 1):
                axes.setdefault((2 * x + sx, 2 * y + dy, z), set()).add('h')
    # merge into runs
    lines = {}
    for (x, y, z), d in edges:
        key = ('h', y * 2 + d[1], d, z) if d[0] == 0 else ('v', x * 2 + d[0], d, z)
        lines.setdefault(key, []).append((x if d[0] == 0 else y, z_offsets.get((x, y, z), 0.0), (x, y, z)))
    big = _TowerMesh()
    accepted = set()
    seq = 0
    for key, items in lines.items():
        axis, line2, d, z = key
        items.sort()
        i = 0
        while i < len(items):
            j = i
            while (j + 1 < len(items) and items[j + 1][0] == items[j][0] + 1 and items[j + 1][1] == items[i][1]
                   and (not room_colors or room_ids.get(items[j + 1][2], -1) == room_ids.get(items[i][2], -1))):
                j += 1
            run = items[i:j + 1]
            i = j + 1
            p0, p1, off = run[0][0], run[-1][0], run[0][1]
            length = (p1 - p0 + 1) * tile_size
            theta = math.atan2(d[0], -d[1])  # local -y must point along d (outward)
            ux, uy = math.cos(theta), math.sin(theta)
            if axis == 'h':
                line = line2 * 0.5 * tile_size
                start = ((p0 - 0.5) * tile_size, line) if ux > 0 else ((p1 + 0.5) * tile_size, line)
                s_key = (2 * p0 - 1, line2, z) if ux > 0 else (2 * p1 + 1, line2, z)
                e_key = (2 * p1 + 1, line2, z) if ux > 0 else (2 * p0 - 1, line2, z)
                perp = 'v'
            else:
                line = line2 * 0.5 * tile_size
                start = (line, (p0 - 0.5) * tile_size) if uy > 0 else (line, (p1 + 0.5) * tile_size)
                s_key = (line2, 2 * p0 - 1, z) if uy > 0 else (line2, 2 * p1 + 1, z)
                e_key = (line2, 2 * p1 + 1, z) if uy > 0 else (line2, 2 * p0 - 1, z)
                perp = 'h'
            corner_s = perp in axes.get(s_key, ())
            corner_e = perp in axes.get(e_key, ())
            # At a corner the horizontal-axis run reaches half a thickness past the corner point (covering the
            # corner square) and the vertical-axis run stops half a thickness short (abutting the other's
            # skin), so no two caps ever overlap (coincident faces would also self-shadow in a renderer).
            sgn = 1.0 if axis == 'h' else -1.0
            ext_s = sgn * ht if corner_s else 0.0
            ext_e = sgn * ht if corner_e else 0.0
            wb = _WallRunBuilder(
                length + ext_s + ext_e, wall_height, wall_thickness, battlements=False, seed=seed + seq,
                stones=int(length * wall_height * 0.2), ruin=ruin, plinth=False, rubble=False,
                end_caps=(not corner_s or axis == 'h', not corner_e or axis == 'h'),      # the horizontal run's extended end is the outer face of the corner: it must be closed
            )
            seq += 1
            for _, _, cell in run:
                if (cell, d) in window_edges:
                    pos = (cell[0] if axis == 'h' else cell[1])
                    local = (pos - p0 + 0.5) * tile_size if (ux > 0 if axis == 'h' else uy > 0) else (p1 - pos + 0.5) * tile_size
                    w = min(window_width, tile_size - 0.2)
                    sill = max(0.0, min(window_sill, wall_height - 0.2))
                    top = min(sill + window_height, wall_height - 0.1)
                    if wb.add_opening(local + ext_s, w, sill, top - sill, 'rect'):
                        accepted.add((cell, d))
            wb.geometry()
            sx, sy = start[0] - ux * ext_s, start[1] - uy * ext_s
            rid_run = room_ids.get(run[0][2], -1)
            mat_map = {0: (tint_map or {}).get(rid_run, brick_tint_slot(rid_run)), 1: n_tints} if room_colors else None
            big.append(wb.mb, rot=theta, offset=(sx, sy, z * level_height + off), mat_map=mat_map)
    return big.to_mesh(name), accepted


def _build_wall_mesh(
    walkable_cells, tile_size, level_height, wall_height, wall_thickness, cap_top, name,
    organic_amount=0.0, z_offsets=None, forced_wall_edges=None, uv_tile_size=1.0, skip_cells=None,
    window_edges=None, window_width=1.0, window_sill=1.0, window_height=1.0,
):
    """Fully-baked wall geometry, computed in plain Python rather than a
    Geometry Nodes region-extrude (whose exact Selection/mode defaults proved
    too uncertain to get right blind, across two attempts, without a real
    Blender to test against). For every side of every walkable cell that
    borders a non-walkable cell -- i.e. every exposed edge of that level's
    silhouette -- this emits one solid box spanning that edge, wall_thickness
    deep (centered on the edge) and wall_height tall. Adjacent boxes along a
    straight run sit exactly edge-to-edge (though as separate, non-shared
    vertices), so the result reads as one continuous wall with automatic
    doorway-sized gaps wherever a corridor enters a room -- same visual
    result as a merged silhouette, far simpler to get right.

    Every stairwell is a fully enclosed room reserved identically on the
    level it starts on and the level above it (see
    WFC_Level_Solver._carve_stair_room), so the far end of a stair run is
    just another walkable cell inside that same room, never a boundary edge
    -- no special-case exemption needed here anymore.

    organic_amount (meters, 0 = off) jitters each wall segment's top height
    and thickness independently for a hand-built/crumbling look, purely
    cosmetic -- it never touches which cells get walled, so it can't affect
    connectivity or doorway placement.

    z_offsets (optional {(x,y,z): meters}) follows a cell's own continuous
    elevation offset (see WFC_Level_Solver._apply_continuous_elevation) --
    a wall box's z0 uses the WALKABLE cell it's attached to, so it rises
    with that cell's floor and never floats above or clips below it.

    forced_wall_edges (optional {((x,y,z), (ddx,ddy)), ...}) adds a wall on
    that specific cell+direction even when the neighbor IS walkable --
    Corridor Stairs' perpendicular sides (see
    WFC_Level_Solver._corridor_stair_fits) are only ever checked for a
    clear neighbor AT THE TIME that stairwell is placed; a corridor
    pathfound afterward can still end up running directly alongside one
    (residual ~7-10% of stair cells, see DEVELOPMENT.md), and a 1-wide
    Corridor Stairs run has no side walkway by design -- unlike a
    room-based stairwell, where that same neighbor cell IS the intended
    walkway and must stay open. The caller is responsible for only ever
    populating this for actual Corridor Stairs cells (Generate Level Walls
    only does when wfc_corridor_stairs is on), never room-based ones.

    skip_cells (optional set of (x,y,z)) -- cells that still count as
    walkable for is_exposed's neighbor test (so a Rect room right next to
    a Round one still gets a correct boundary wall against it), but never
    get their own box emitted. Used for Round rooms, which get a real
    perimeter ring instead (see _build_round_room_walls_mesh) -- their
    per-cell blocky wall would otherwise still render underneath it.

    window_edges (optional {((x,y,z), (ddx,ddy)), ...}, see
    _pick_window_edges) -- exposed edges that get a real rectangular
    opening (window_width wide, centered on the tile edge, sill at
    window_sill and window_height tall) instead of a solid box: two
    full-height piers plus a sill box below and a lintel box above, so the
    hole is genuine geometry (visible through, walkable-collision-correct).
    A window edge never takes part in a merged run, so runs split around
    it. Opening is clamped so a pier of at least 0.1 m and a lintel of at
    least 0.1 m always remain.

    Polycount: with Organic Irregularity off, every box along a straight
    run has identical thickness/height, so adjacent per-tile boxes are
    already perfectly flush/coplanar at their shared seam -- merging them
    into one longer box changes nothing about the visible surface, only
    removes vertices and the (already-invisible, coincident/internal)
    duplicate faces at each seam. That's only true when nothing varies
    tile-to-tile, so this path is skipped -- falling back to the original
    one-box-per-edge behavior -- whenever organic_amount > 0 (jitter needs
    per-tile granularity to read as hand-built) or two adjacent cells in a
    run carry different z_offset (a sloped run genuinely can't be one
    flat box without slanting it, which is out of scope here)."""
    walkable = set(walkable_cells)
    half_thick = wall_thickness / 2.0
    z_offsets = z_offsets or {}
    forced_wall_edges = forced_wall_edges or set()
    skip_cells = skip_cells or set()
    window_edges = window_edges or set()
    win_w = min(window_width, tile_size - 0.2)
    win_sill = max(0.0, min(window_sill, wall_height - 0.2))
    win_top = min(win_sill + window_height, wall_height - 0.1)

    def is_exposed(x, y, z, ddx, ddy):
        return (x + ddx, y + ddy, z) not in walkable or ((x, y, z), (ddx, ddy)) in forced_wall_edges

    verts = []
    faces = []

    def jitter(amount):
        return random.uniform(-amount, amount) if amount > 0 else 0.0

    def add_box(cx0, cy0, cx1, cy1, z0, z1, top=None, bottom=False):
        # top/bottom override the default face culling: a window sill needs
        # its top face and a lintel its underside, both genuinely visible.
        # Winding: vertex order reversed from the "obvious" per-corner
        # sweep -- verified against a real evaluated mesh in Blender
        # (tests/blender_headless_test.py) that the naive order pointed
        # every face's normal inward (invisible in Solid shading, which
        # doesn't cull backfaces by default, but genuinely inside-out for
        # any renderer/engine that does). This order is confirmed correct;
        # every other add_box-style helper in this file mirrors it exactly.
        # No bottom face: every wall box's z0 sits exactly at the walkable
        # cell's own floor level, so the bottom face is always coincident
        # with (and hidden behind) that floor tile's own top surface --
        # never visible in any normal view. Dropping it is pure polycount
        # reduction (a wall-heavy level's walls are usually the single
        # biggest geometry contributor), not a visual change; see
        # DEVELOPMENT.md "Delete interior/hidden faces for faster
        # rendering."
        i = len(verts)
        verts.extend([
            (cx0, cy0, z0), (cx1, cy0, z0), (cx1, cy1, z0), (cx0, cy1, z0),
            (cx0, cy0, z1), (cx1, cy0, z1), (cx1, cy1, z1), (cx0, cy1, z1),
        ])
        if cap_top if top is None else top:
            faces.append((i + 4, i + 5, i + 6, i + 7))  # top
        if bottom:
            faces.append((i + 3, i + 2, i + 1, i + 0))  # bottom
        faces.append((i + 5, i + 4, i + 0, i + 1))  # -Y side
        faces.append((i + 6, i + 5, i + 1, i + 2))  # +X side
        faces.append((i + 7, i + 6, i + 2, i + 3))  # +Y side
        faces.append((i + 4, i + 7, i + 3, i + 0))  # -X side

    def add_window_wall(axis, fixed, lo, hi, z0, ht, wall_top):
        """One tile-wide wall segment with a window opening. axis 'x' means
        the wall extends along X at Y=fixed; 'y' along Y at X=fixed."""
        mid = (lo + hi) / 2.0
        w0, w1 = mid - win_w / 2.0, mid + win_w / 2.0

        def box(a0, a1, zz0, zz1, **kw):
            if axis == 'x':
                add_box(a0, fixed - ht, a1, fixed + ht, zz0, zz1, **kw)
            else:
                add_box(fixed - ht, a0, fixed + ht, a1, zz0, zz1, **kw)

        box(lo, w0, z0, wall_top)
        box(w1, hi, z0, wall_top)
        if win_sill > 0.0:
            box(w0, w1, z0, z0 + win_sill, top=True)
        box(w0, w1, z0 + win_top, wall_top, bottom=True)

    if organic_amount > 0:
        for x, y, z in walkable_cells:
            if (x, y, z) in skip_cells:
                continue
            z0 = z * level_height + z_offsets.get((x, y, z), 0.0)
            left = (x - 0.5) * tile_size
            right = (x + 0.5) * tile_size
            bottom = (y - 0.5) * tile_size
            top = (y + 0.5) * tile_size

            if is_exposed(x, y, z, -1, 0):
                ht = max(0.02, half_thick + jitter(organic_amount * 0.3))
                wt = z0 + wall_height + jitter(organic_amount)
                if ((x, y, z), (-1, 0)) in window_edges:
                    add_window_wall('y', left, bottom, top, z0, ht, wt)
                else:
                    add_box(left - ht, bottom, left + ht, top, z0, wt)
            if is_exposed(x, y, z, 1, 0):
                ht = max(0.02, half_thick + jitter(organic_amount * 0.3))
                wt = z0 + wall_height + jitter(organic_amount)
                if ((x, y, z), (1, 0)) in window_edges:
                    add_window_wall('y', right, bottom, top, z0, ht, wt)
                else:
                    add_box(right - ht, bottom, right + ht, top, z0, wt)
            if is_exposed(x, y, z, 0, -1):
                ht = max(0.02, half_thick + jitter(organic_amount * 0.3))
                wt = z0 + wall_height + jitter(organic_amount)
                if ((x, y, z), (0, -1)) in window_edges:
                    add_window_wall('x', bottom, left, right, z0, ht, wt)
                else:
                    add_box(left, bottom - ht, right, bottom + ht, z0, wt)
            if is_exposed(x, y, z, 0, 1):
                ht = max(0.02, half_thick + jitter(organic_amount * 0.3))
                wt = z0 + wall_height + jitter(organic_amount)
                if ((x, y, z), (0, 1)) in window_edges:
                    add_window_wall('x', top, left, right, z0, ht, wt)
                else:
                    add_box(left, top - ht, right, top + ht, z0, wt)
    else:
        z1_top = wall_height  # relative rise, added to each run's own z0 below

        # -X / +X facing runs extend along Y at a fixed X boundary;
        # -Y / +Y facing runs extend along X at a fixed Y boundary. Each
        # direction is grouped independently -- a cell can start a run in
        # more than one direction at once (e.g. an outward corner).
        for dx in (-1, 1):
            lines = {}  # (x, z) -> sorted [(y, z_offset), ...]
            for (x, y, z) in walkable_cells:
                if (x, y, z) in skip_cells:
                    continue
                if is_exposed(x, y, z, dx, 0):
                    if ((x, y, z), (dx, 0)) in window_edges:
                        z0w = z * level_height + z_offsets.get((x, y, z), 0.0)
                        add_window_wall(
                            'y', (x + 0.5 * dx) * tile_size, (y - 0.5) * tile_size,
                            (y + 0.5) * tile_size, z0w, half_thick, z0w + z1_top,
                        )
                        continue
                    lines.setdefault((x, z), []).append((y, z_offsets.get((x, y, z), 0.0)))
            for (x, z), items in lines.items():
                items.sort()
                wall_x = (x + 0.5 * dx) * tile_size
                i = 0
                n = len(items)
                while i < n:
                    j = i
                    y0, off0 = items[i]
                    while j + 1 < n and items[j + 1][0] == items[j][0] + 1 and items[j + 1][1] == off0:
                        j += 1
                    y1 = items[j][0]
                    z0 = z * level_height + off0
                    bottom = (y0 - 0.5) * tile_size
                    top = (y1 + 0.5) * tile_size
                    add_box(wall_x - half_thick, bottom, wall_x + half_thick, top, z0, z0 + z1_top)
                    i = j + 1

        for dy in (-1, 1):
            lines = {}  # (y, z) -> sorted [(x, z_offset), ...]
            for (x, y, z) in walkable_cells:
                if (x, y, z) in skip_cells:
                    continue
                if is_exposed(x, y, z, 0, dy):
                    if ((x, y, z), (0, dy)) in window_edges:
                        z0w = z * level_height + z_offsets.get((x, y, z), 0.0)
                        add_window_wall(
                            'x', (y + 0.5 * dy) * tile_size, (x - 0.5) * tile_size,
                            (x + 0.5) * tile_size, z0w, half_thick, z0w + z1_top,
                        )
                        continue
                    lines.setdefault((y, z), []).append((x, z_offsets.get((x, y, z), 0.0)))
            for (y, z), items in lines.items():
                items.sort()
                wall_y = (y + 0.5 * dy) * tile_size
                i = 0
                n = len(items)
                while i < n:
                    j = i
                    x0, off0 = items[i]
                    while j + 1 < n and items[j + 1][0] == items[j][0] + 1 and items[j + 1][1] == off0:
                        j += 1
                    x1 = items[j][0]
                    z0 = z * level_height + off0
                    left = (x0 - 0.5) * tile_size
                    right = (x1 + 0.5) * tile_size
                    add_box(left, wall_y - half_thick, right, wall_y + half_thick, z0, z0 + z1_top)
                    i = j + 1

    mesh = bpy.data.meshes.new(name + "_Mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    _add_planar_uv_map(mesh, uv_tile_size)
    return mesh


def _pick_window_edges(
    walkable_cells, room_ids, tile_size, wall_height, window_sill, window_height,
    chance, seed, skip_cells=None, forced_wall_edges=None, min_gap=2,
):
    """Deterministically chooses which exposed room-wall edges get a window.
    Returns {((x,y,z), (dx,dy)), ...}, shared by the wall builder (cuts the
    opening) and the window builder (fills it) so the two always agree.

    Only edges of ROOM cells qualify (never corridors, so a corridor's
    solid walls stay solid), never Round rooms (skip_cells -- their ring
    wall is a different mesh) and never a forced Corridor-Stairs side.
    Two windows on the same wall line are at least min_gap tiles apart so
    a long wall reads as rhythm, not a perforated strip. The wall must be
    tall enough to keep a sill and a lintel, else nothing is picked."""
    if chance <= 0.0 or tile_size < 0.6 or wall_height < window_sill + 0.3:
        return set()
    skip_cells = skip_cells or set()
    forced_wall_edges = forced_wall_edges or set()
    walkable = set(walkable_cells)
    rng = random.Random(seed * 7919 + 31)
    picked = set()
    taken = {}  # (axis_kind, line, z) -> [positions]
    for cell in sorted(walkable):
        x, y, z = cell
        if room_ids.get(cell, -1) < 0 or cell in skip_cells:
            continue
        for dx, dy in HORIZONTAL_NEIGHBORS:
            if (x + dx, y + dy, z) in walkable or (cell, (dx, dy)) in forced_wall_edges:
                continue
            if rng.random() >= chance:
                continue
            key = ('x', x + 0.5 * dx, z) if dx != 0 else ('y', y + 0.5 * dy, z)
            pos = y if dx != 0 else x
            if any(abs(pos - other) < min_gap for other in taken.get(key, [])):
                continue
            taken.setdefault(key, []).append(pos)
            picked.add((cell, (dx, dy)))
    return picked


def _build_window_mesh(
    window_edges, tile_size, level_height, wall_thickness, window_width, window_sill,
    window_height, wall_height, z_offsets, name, uv_tile_size=1.0,
):
    """Frame + mullion cross + a thin glass pane for each window edge picked
    by _pick_window_edges. Material slot 0 = frame, 1 = glass. The frame
    bars sit inside the opening cut by _build_wall_mesh (same clamped
    width/sill/top maths), so nothing overlaps the wall's own faces."""
    win_w = min(window_width, tile_size - 0.2)
    sill = max(0.0, min(window_sill, wall_height - 0.2))
    top = min(sill + window_height, wall_height - 0.1)
    depth = max(0.04, wall_thickness * 0.5)
    bar = 0.05
    verts, faces, mats = [], [], []

    def add_box(x0, y0, x1, y1, z0, z1, mat):
        i = len(verts)
        verts.extend([
            (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
            (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
        ])
        for f in ((3, 2, 1, 0), (4, 5, 6, 7), (5, 4, 0, 1), (6, 5, 1, 2), (7, 6, 2, 3), (4, 7, 3, 0)):
            faces.append(tuple(i + k for k in f))
            mats.append(mat)

    for (x, y, z), (dx, dy) in sorted(window_edges):
        z0 = z * level_height + z_offsets.get((x, y, z), 0.0)
        zb, zt = z0 + sill, z0 + top
        zm = (zb + zt) / 2.0
        if dx != 0:
            fixed, mid = (x + 0.5 * dx) * tile_size, y * tile_size

            def box(a0, a1, b0, b1, mat, thick=depth):
                add_box(fixed - thick, mid + a0, fixed + thick, mid + a1, b0, b1, mat)
        else:
            fixed, mid = (y + 0.5 * dy) * tile_size, x * tile_size

            def box(a0, a1, b0, b1, mat, thick=depth):
                add_box(mid + a0, fixed - thick, mid + a1, fixed + thick, b0, b1, mat)
        hw = win_w / 2.0
        box(-hw, -hw + bar, zb, zt, 0)           # left jamb
        box(hw - bar, hw, zb, zt, 0)             # right jamb
        box(-hw, hw, zb, zb + bar, 0)            # bottom rail
        box(-hw, hw, zt - bar, zt, 0)            # top rail
        box(-bar / 2.0, bar / 2.0, zb, zt, 0, depth * 0.7)   # vertical mullion
        box(-hw, hw, zm - bar / 2.0, zm + bar / 2.0, 0, depth * 0.7)  # transom
        box(-hw + bar, hw - bar, zb + bar, zt - bar, 1, 0.008)  # glass

    mesh = bpy.data.meshes.new(name + "_Mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    _add_planar_uv_map(mesh, uv_tile_size)
    for poly, m in zip(mesh.polygons, mats):
        poly.material_index = m
    return mesh


def get_or_create_window_frame_material():
    return _get_or_create_named_material("LA_Window_Frame", "WindowFrame.png", "4a3524")


def get_or_create_window_glass_material():
    existing = bpy.data.materials.get("LA_Window_Glass")
    if existing is not None:
        return existing
    mat = _new_textured_material("LA_Window_Glass", "WindowGlass.png", "9fc8e0")
    # Translucent pane: alpha lives on the Principled node when it exists.
    bsdf = next((n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is not None:
        _set_input(bsdf, 'Alpha', 0.35)
    _set_prop(mat, 'blend_method', 'BLEND')
    return mat


def _cluster_nearby_points(points, merge_distance):
    """Groups points (line, b) -- both grid-space ints -- into clusters
    where every point is within merge_distance (Chebyshev, in tiles) of at
    least one other member of its cluster, then keeps only the smallest
    point (by (line, b) order) from each cluster.

    Doorways on the exact same line (e.g. a 1-tile corridor hitting a room
    at two nearby points) differ only in b -- a plain per-line scan would
    catch that. But a WIDE opening (a 2+-tile corridor, or two rooms
    sharing a long edge) produces boundary detections on ADJACENT lines
    too, one tile apart -- those never share a line, so a per-line-only
    merge leaves every one of them as its own door, which is exactly the
    "multiple doors in the same room next to each other" symptom. Checking
    both axes together (line AND b) catches that case as well."""
    n = len(points)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[ri] = rj

    for i in range(n):
        li, bi = points[i]
        for j in range(i + 1, n):
            lj, bj = points[j]
            if abs(li - lj) <= merge_distance and abs(bi - bj) <= merge_distance:
                union(i, j)

    clusters = {}
    for i in range(n):
        clusters.setdefault(find(i), []).append(points[i])

    return [min(members) for members in clusters.values()]


# How many stepped boxes approximate one arch's curved silhouette --
# matches the scale of every other curve-via-N-segments primitive already
# in this file (barrel/cone use sides=10, Round Corners' Bevel modifier
# uses segments=6).
DOOR_ARCH_SEGMENTS = 8


# Entrance/Exit get a fixed, always-arched "Gate" treatment regardless of
# the ordinary Door Style setting, scaled up from a regular doorway's own
# dimensions -- the whole point is that these two fixed, always-present
# landmarks read as visually distinct from every ordinary room doorway in
# every Door Style configuration, including when ordinary doors are FLAT.
GATE_STYLE = 'ROUND'


GATE_HEIGHT_SCALE = 1.35


GATE_FRAME_THICKNESS_SCALE = 1.6


GATE_ARCH_HEIGHT_SCALE = 1.6


def _round_arch_profile(half_span, rise, segments):
    """(y, z) points, y relative to the doorway's own center and z above
    the springline, tracing a half-ELLIPSE (not a true circle unless
    rise == half_span -- deliberately independently adjustable instead,
    the same "close enough, not literally the named shape" tradeoff
    already used for Round rooms' ellipse carve) from the left spring
    point (-half_span, 0) up over the apex (0, rise) to the right spring
    point (half_span, 0)."""
    return [
        (-half_span * math.cos(math.pi * i / segments), rise * math.sin(math.pi * i / segments))
        for i in range(segments + 1)
    ]


def _pointed_arch_profile(half_span, rise, segments):
    """(y, z) points tracing a two-centered ("Gothic"/lancet) arch: two
    circular arcs, each centered on the springline, meeting at a shared
    apex point (0, rise) directly above center. The sharp apex -- a real
    tangent discontinuity between the two arcs, not a smooth curve
    through it -- is what reads as "pointed" rather than "round".

    The classic hand-drafted construction centers each arc at the
    OPPOSITE spring point (radius == full span), which locks rise to a
    fixed proportion of half_span (an equilateral arch) -- generalized
    here to solve for a center position c (on the springline) and radius
    r = half_span + c such that the arc still passes through both its own
    spring point and the shared apex for ANY requested rise, so `rise`
    controls a POINTED arch exactly the same way it controls a ROUND one:
        c = (rise^2 - half_span^2) / (2 * half_span)
    Positive c (rise < half_span) places both centers OUTSIDE the span --
    a shallow "drop arch". Negative c (rise > half_span) places them
    INSIDE -- a tall "lancet". Both remain valid, correctly-meeting arcs;
    only the equilateral case (rise == half_span, c == 0, centers exactly
    at the opposite spring points) matches the traditional construction
    exactly."""
    if half_span <= 1e-6:
        return [(-half_span, 0.0), (half_span, 0.0)]
    c = (rise * rise - half_span * half_span) / (2.0 * half_span)
    r = half_span + c
    if r <= 1e-6:
        return [(-half_span, 0.0), (0.0, rise), (half_span, 0.0)]
    half_segments = max(1, segments // 2)
    start_angle = math.atan2(0.0, -half_span - c)
    apex_angle = math.atan2(rise, -c)
    left = [
        (
            c + r * math.cos(start_angle + (apex_angle - start_angle) * (i / half_segments)),
            r * math.sin(start_angle + (apex_angle - start_angle) * (i / half_segments)),
        )
        for i in range(half_segments + 1)
    ]
    right = [(-y, z) for y, z in reversed(left[:-1])]
    return left + right


def _find_ordinary_doorways(
    walkable_cells, room_ids, tile_size, level_height, merge_distance,
    z_offsets=None, stair_cells=None, skip_room_ids=None,
):
    """Every ordinary doorway (a same-Z boundary between two walkable cells
    whose room_id differs, excluding stairs and any room in skip_room_ids)
    as a resolved world-space record: {'axis', 'z0', 'center', 'span_min',
    'span_max'}. 'axis' 'X' means the opening spans Y (walked through
    east-west, matches add_frame_facing_x in _build_door_mesh); 'axis' 'Y'
    spans X (matches add_frame_facing_y).

    Extracted from _build_door_mesh's own former Pass 1/2 so both the door
    FRAME and the door PANEL (see _build_door_panels) build from the exact
    same doorway set, with no risk of the two drifting apart. See
    _build_door_mesh's docstring for the full reasoning behind the
    boundary-detection/clustering approach -- this is that same logic with
    geometry-building removed, kept behaviorally identical (same groups
    dict construction and iteration order) so extracting it here changed
    nothing about what _build_door_mesh actually draws."""
    walkable = set(walkable_cells)
    z_offsets = z_offsets or {}
    stair_cells = stair_cells or set()
    skip_room_ids = skip_room_ids or set()

    groups = {}
    for x, y, z in walkable_cells:
        if (x, y, z) in stair_cells:
            continue
        rid = room_ids.get((x, y, z), -1)

        east = (x + 1, y, z)
        east_rid = room_ids.get(east, -1)
        if (
            east in walkable and east not in stair_cells and east_rid != rid
            and rid not in skip_room_ids and east_rid not in skip_room_ids
        ):
            groups.setdefault(('X', z), []).append((y, x))

        north = (x, y + 1, z)
        north_rid = room_ids.get(north, -1)
        if (
            north in walkable and north not in stair_cells and north_rid != rid
            and rid not in skip_room_ids and north_rid not in skip_room_ids
        ):
            groups.setdefault(('Y', z), []).append((x, y))

    records = []
    for (axis, z), points in groups.items():
        kept = _cluster_nearby_points(points, merge_distance)
        for line, b in kept:
            if axis == 'X':
                offset = (z_offsets.get((b, line, z), 0.0) + z_offsets.get((b + 1, line, z), 0.0)) / 2.0
                records.append({
                    'axis': 'X',
                    'z0': z * level_height + offset,
                    'center': (b + 0.5) * tile_size,
                    'span_min': (line - 0.5) * tile_size,
                    'span_max': (line + 0.5) * tile_size,
                })
            else:
                offset = (z_offsets.get((line, b, z), 0.0) + z_offsets.get((line, b + 1, z), 0.0)) / 2.0
                records.append({
                    'axis': 'Y',
                    'z0': z * level_height + offset,
                    'center': (b + 0.5) * tile_size,
                    'span_min': (line - 0.5) * tile_size,
                    'span_max': (line + 0.5) * tile_size,
                })
    return records


def _build_door_mesh(
    walkable_cells, room_ids, tile_size, level_height, door_height, frame_thickness, name,
    merge_distance=2, z_offsets=None, stair_cells=None, uv_tile_size=1.0,
    door_style='FLAT', arch_height=0.6, entrance_cells=None, exit_cells=None, skip_room_ids=None,
):
    """A walk-through frame (two side posts + a top, deliberately no panel
    filling the gap) at every same-Z boundary between two walkable cells
    whose room_id differs -- i.e. every point a corridor enters a room, or
    two rooms directly meet. That's exactly where _build_wall_mesh already
    leaves a gap (both cells are walkable, so no wall forms), so this
    never needs to reason about walls directly -- it can't place a frame
    anywhere a wall would actually be, and can't miss a real doorway
    either, since it's reading the identical walkable_cells silhouette off
    the same baked blueprint data.

    room_ids maps (x, y, z) -> room_id (-1 for corridor/stair, else the
    room's index -- see WFC_Level_Solver.room_id). Checking only the +X and
    +Y neighbor of each cell (never -X/-Y) visits every boundary edge
    exactly once, so no doorway gets double-framed.

    Two rooms connected by a short corridor otherwise get a doorway at
    EACH end -- fine for a long hallway, but for a 1-2 tile connector that
    reads as two frames standing right on top of each other. A wide
    corridor or shared room edge causes the same problem sideways: several
    boundary cells in a row each produce their own doorway, side by side.
    merge_distance (in tiles, Chebyshev) collapses any cluster of
    same-axis, same-z doorways that are that close or closer -- on either
    the along-corridor axis or the side-by-side axis -- down to a single
    frame, via a first pass that only collects boundary positions and a
    second pass (_cluster_nearby_points) that builds geometry for one
    survivor per cluster.

    z_offsets (optional {(x,y,z): meters}) follows continuous room
    elevation (see WFC_Level_Solver._apply_continuous_elevation) -- a
    frame's z0 averages the offset of the two cells it sits between (by
    construction they match exactly wherever this pass can place a door at
    all, since a room's floor and the corridor cell right outside its one
    doorway always carry the same offset; averaging is just cheap
    insurance against a future edge case, not something expected to ever
    matter today).

    stair_cells (optional set of (x,y,z)) excludes any boundary touching a
    TILE_STAIR tile. A stairwell room's walkway and its climb column share
    the same room_id == -1 room_id (climb cells get reset to -1 just like
    an ordinary corridor cell, so BFS/connectivity treats them uniformly)
    -- without this exclusion, that internal walkway-to-climb-column
    boundary reads as "a corridor entering a room" exactly like a real
    doorway, and gets a frame plastered onto the stairs themselves. A
    stairwell's real, legitimate doorway (where an outside corridor
    enters its walkway) is unaffected, since that boundary never touches
    a stair tile on either side.

    door_style ('FLAT' / 'ROUND' / 'POINTED') controls every ORDINARY
    doorway found by the room_id-boundary passes below; arch_height is
    that arch's rise above the springline (ignored for FLAT). Entrance and
    Exit each get their OWN fixed, always-arched "Gate" treatment (see
    GATE_STYLE/GATE_*_SCALE) regardless of door_style, so the two are
    always visually distinct from ordinary room doorways in every
    configuration -- entrance_cells/exit_cells (each an optional set of
    (x,y,z), normally exactly one cell) are placed via a SEPARATE pass
    keyed off the exposed side(s) of the cell itself (same 4-neighbor
    exposure check _build_wall_mesh's own wall pass uses), not the
    room_id-boundary logic below -- the entrance/exit cell's own room_id
    is -1, same as any corridor cell, so it usually wouldn't produce an
    ordinary doorway there at all, and even where it would, "flush against
    the fixed map corner" is a more reliable anchor than "wherever the
    nearest room_id boundary happens to be."

    Three material slots throughout, always: 0 = ordinary door, 1 =
    Entrance gate, 2 = Exit gate (matching the order the caller is
    expected to append door/entrance/exit materials in).

    skip_room_ids (optional set of room_index) -- a boundary touching a
    room in this set on EITHER side is skipped entirely here, even though
    it's a real doorway. Used for Round rooms, which get their own
    angled frame instead (see _build_round_room_doors_mesh) that actually
    follows the curved wall instead of standing at a mismatched straight
    angle against it."""
    walkable = set(walkable_cells)
    verts = []
    faces = []
    material_indices = []
    half_frame = frame_thickness / 2.0
    z_offsets = z_offsets or {}
    stair_cells = stair_cells or set()
    entrance_cells = entrance_cells or set()
    exit_cells = exit_cells or set()
    skip_room_ids = skip_room_ids or set()

    def add_box(cx0, cy0, cx1, cy1, z0, z1, floor_touching=True, mat_idx=0):
        # See the matching comment in _build_wall_mesh's add_box -- this
        # winding was verified correct against real evaluated Blender
        # geometry; the naive per-corner order pointed every normal inward.
        #
        # floor_touching (default True, matches every post box) drops the
        # bottom face -- always coincident with/hidden behind the floor
        # tile it stands on, same reasoning as walls. A FLAT door's LINTEL
        # (and every arch-silhouette box, see add_arch_silhouette) is
        # suspended above the posts; its underside IS genuinely visible to
        # anyone standing underneath it, so those calls pass
        # floor_touching=False specifically to keep it.
        i = len(verts)
        verts.extend([
            (cx0, cy0, z0), (cx1, cy0, z0), (cx1, cy1, z0), (cx0, cy1, z0),
            (cx0, cy0, z1), (cx1, cy0, z1), (cx1, cy1, z1), (cx0, cy1, z1),
        ])
        added = 5 if floor_touching else 6
        if not floor_touching:
            faces.append((i + 3, i + 2, i + 1, i + 0))  # bottom
        faces.append((i + 4, i + 5, i + 6, i + 7))  # top
        faces.append((i + 5, i + 4, i + 0, i + 1))
        faces.append((i + 6, i + 5, i + 1, i + 2))
        faces.append((i + 7, i + 6, i + 2, i + 3))
        faces.append((i + 4, i + 7, i + 3, i + 0))
        material_indices.extend([mat_idx] * added)

    def add_arch_silhouette(axis, center_a, half_frame_a, span_min, span_max, z_spring, rise, style, mat_idx):
        """Replaces a flat lintel with a stepped approximation of an
        arch's outer silhouette -- DOOR_ARCH_SEGMENTS small boxes whose
        top height follows the arch profile at that slice, built entirely
        from the same add_box already verified correct above rather than
        hand-deriving new winding for a smoothly curved surface. Solid
        from the springline up to the curve at each slice (not a separate
        thin inner/outer band tracing a true hollow arch ring) -- at the
        depth (frame_thickness) a door frame actually has, this reads
        visually the same as a true arch from either side of the
        doorway, and is far lower-risk to get right without a live
        Blender session to check surface winding against."""
        profile_fn = _round_arch_profile if style == 'ROUND' else _pointed_arch_profile
        center_b = (span_min + span_max) / 2.0
        half_span = (span_max - span_min) / 2.0
        profile = profile_fn(half_span, rise, DOOR_ARCH_SEGMENTS)
        a0, a1 = center_a - half_frame_a, center_a + half_frame_a
        for i in range(DOOR_ARCH_SEGMENTS):
            b0, h0 = profile[i]
            b1, h1 = profile[i + 1]
            seg_b0, seg_b1 = sorted((center_b + b0, center_b + b1))
            seg_top = z_spring + max(h0, h1)
            if seg_top <= z_spring:
                continue  # degenerate sliver right at a spring point -- skip
            if axis == 'X':
                add_box(a0, seg_b0, a1, seg_b1, z_spring, seg_top, floor_touching=False, mat_idx=mat_idx)
            else:
                add_box(seg_b0, a0, seg_b1, a1, z_spring, seg_top, floor_touching=False, mat_idx=mat_idx)

    def add_frame_facing_x(center_x, y_min, y_max, z0, style='FLAT', rise=0.0, mat_idx=0):
        """Doorway replacing a north-south wall (found via a +X neighbor
        check) -- opening spans Y, walked through east-west. Posts at the
        Y ends; FLAT caps with a flat lintel spanning the full Y width,
        ROUND/POINTED cap with a stepped arch silhouette instead."""
        z1 = z0 + door_height
        add_box(center_x - half_frame, y_min, center_x + half_frame, y_min + frame_thickness, z0, z1, mat_idx=mat_idx)
        add_box(center_x - half_frame, y_max - frame_thickness, center_x + half_frame, y_max, z0, z1, mat_idx=mat_idx)
        if style == 'FLAT':
            add_box(
                center_x - half_frame, y_min, center_x + half_frame, y_max, z1, z1 + frame_thickness,
                floor_touching=False, mat_idx=mat_idx,
            )
        else:
            add_arch_silhouette('X', center_x, half_frame, y_min, y_max, z1, rise, style, mat_idx)

    def add_frame_facing_y(center_y, x_min, x_max, z0, style='FLAT', rise=0.0, mat_idx=0):
        """Doorway replacing an east-west wall (found via a +Y neighbor
        check) -- opening spans X, walked through north-south."""
        z1 = z0 + door_height
        add_box(x_min, center_y - half_frame, x_min + frame_thickness, center_y + half_frame, z0, z1, mat_idx=mat_idx)
        add_box(x_max - frame_thickness, center_y - half_frame, x_max, center_y + half_frame, z0, z1, mat_idx=mat_idx)
        if style == 'FLAT':
            add_box(
                x_min, center_y - half_frame, x_max, center_y + half_frame, z1, z1 + frame_thickness,
                floor_touching=False, mat_idx=mat_idx,
            )
        else:
            add_arch_silhouette('Y', center_y, half_frame, x_min, x_max, z1, rise, style, mat_idx)

    # Pass 1/2: find every ordinary doorway (see _find_ordinary_doorways,
    # which is this exact former inline logic extracted so the door PANEL
    # builder can reuse the identical doorway set -- unchanged behavior).
    for rec in _find_ordinary_doorways(
        walkable_cells, room_ids, tile_size, level_height, merge_distance,
        z_offsets=z_offsets, stair_cells=stair_cells, skip_room_ids=skip_room_ids,
    ):
        if rec['axis'] == 'X':
            add_frame_facing_x(rec['center'], rec['span_min'], rec['span_max'], rec['z0'], style=door_style, rise=arch_height)
        else:
            add_frame_facing_y(rec['center'], rec['span_min'], rec['span_max'], rec['z0'], style=door_style, rise=arch_height)

    # Pass 3: Entrance/Exit gates -- see this function's own docstring for
    # why this is a separate pass instead of extending Pass 1/2.
    gate_frame_thickness = frame_thickness * GATE_FRAME_THICKNESS_SCALE
    gate_half_frame = gate_frame_thickness / 2.0
    gate_height = door_height * GATE_HEIGHT_SCALE
    gate_arch_height = arch_height * GATE_ARCH_HEIGHT_SCALE

    def add_gate_facing_x(center_x, y_min, y_max, z0, mat_idx):
        z1 = z0 + gate_height
        add_box(
            center_x - gate_half_frame, y_min, center_x + gate_half_frame, y_min + gate_frame_thickness,
            z0, z1, mat_idx=mat_idx,
        )
        add_box(
            center_x - gate_half_frame, y_max - gate_frame_thickness, center_x + gate_half_frame, y_max,
            z0, z1, mat_idx=mat_idx,
        )
        add_arch_silhouette('X', center_x, gate_half_frame, y_min, y_max, z1, gate_arch_height, GATE_STYLE, mat_idx)

    def add_gate_facing_y(center_y, x_min, x_max, z0, mat_idx):
        z1 = z0 + gate_height
        add_box(
            x_min, center_y - gate_half_frame, x_min + gate_frame_thickness, center_y + gate_half_frame,
            z0, z1, mat_idx=mat_idx,
        )
        add_box(
            x_max - gate_frame_thickness, center_y - gate_half_frame, x_max, center_y + gate_half_frame,
            z0, z1, mat_idx=mat_idx,
        )
        add_arch_silhouette('Y', center_y, gate_half_frame, x_min, x_max, z1, gate_arch_height, GATE_STYLE, mat_idx)

    def add_gate(cell, mat_idx):
        x, y, z = cell
        z0 = z * level_height + z_offsets.get(cell, 0.0)
        for dx, dy in HORIZONTAL_NEIGHBORS:
            neighbor = (x + dx, y + dy, z)
            if neighbor not in walkable or neighbor in stair_cells:
                continue
            if dx == 1:
                add_gate_facing_x((x + 0.5) * tile_size, (y - 0.5) * tile_size, (y + 0.5) * tile_size, z0, mat_idx)
            elif dx == -1:
                add_gate_facing_x((x - 0.5) * tile_size, (y - 0.5) * tile_size, (y + 0.5) * tile_size, z0, mat_idx)
            elif dy == 1:
                add_gate_facing_y((y + 0.5) * tile_size, (x - 0.5) * tile_size, (x + 0.5) * tile_size, z0, mat_idx)
            else:
                add_gate_facing_y((y - 0.5) * tile_size, (x - 0.5) * tile_size, (x + 0.5) * tile_size, z0, mat_idx)

    for cell in entrance_cells:
        add_gate(cell, 1)
    for cell in exit_cells:
        add_gate(cell, 2)

    mesh = bpy.data.meshes.new(name + "_Mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    for poly, mat_idx in zip(mesh.polygons, material_indices):
        poly.material_index = mat_idx
    _add_planar_uv_map(mesh, uv_tile_size)
    return mesh


def _build_door_panels(
    doorway_records, door_height, frame_thickness, door_material, name_prefix,
    panel_clearance=0.04, panel_thickness_scale=0.4, uv_tile_size=1.0,
):
    """One separate mesh Object per doorway record from
    _find_ordinary_doorways -- unlike every other mesh category in this
    file, panels are NOT merged into one shared mesh, because a hinge is
    inherently object-level (its own origin, its own transform, its own
    physics/constraint data). Each panel is built in LOCAL space with its
    hinge edge at local (0,0,0); the caller sets obj.location to that
    edge's world position, so obj IS the hinge pivot -- no Empty or driver
    needed to fake one.

    Always hinges on the doorway's span_min side, for a predictable,
    level-wide-consistent swing direction. If the opening is too narrow to
    fit a panel plus clearance inside the frame posts, that doorway is
    skipped (frame-only, matching how it already looks today) rather than
    emitting a degenerate sliver.

    Local-to-world orientation (derived from add_frame_facing_x/y's own
    post placement, not guessed): an 'X' doorway's span runs along world Y
    with post thickness along world X, so the panel (local width along
    local +X) gets rotated 90 deg around Z; a 'Y' doorway's span already
    runs along world X with thickness along world Y, matching the panel's
    local axes directly, so no added rotation. Verified against real
    evaluated mesh bounds in tests/blender_headless_test.py, not just
    reasoned about on paper -- see the "Doors: panel" checks there.

    Returns a list of the created Objects (not yet linked into any
    collection or scene -- see OBJECT_OT_GenerateLevelDoors, which also
    calls _try_setup_hinge_physics on each one only after linking, since
    UPBGE's rigid body operators need the object to already be in the
    view layer)."""
    created = []
    for i, rec in enumerate(doorway_records):
        span = rec['span_max'] - rec['span_min']
        panel_width = span - 2.0 * (frame_thickness + panel_clearance)
        if panel_width <= 0.01:
            continue
        panel_height = max(0.01, door_height - panel_clearance)
        panel_thickness = frame_thickness * panel_thickness_scale
        half_t = panel_thickness / 2.0

        # Same 8-vert/face winding as this file's other add_box helpers
        # (verified correct against real evaluated geometry there; reused
        # verbatim here rather than re-derived), just written out directly
        # since this is a single standalone box per call, not accumulated
        # into a shared verts/faces list like the frame builders use.
        verts = [
            (0.0, -half_t, 0.0), (panel_width, -half_t, 0.0), (panel_width, half_t, 0.0), (0.0, half_t, 0.0),
            (0.0, -half_t, panel_height), (panel_width, -half_t, panel_height),
            (panel_width, half_t, panel_height), (0.0, half_t, panel_height),
        ]
        faces = [
            (3, 2, 1, 0),  # bottom -- always visible on a panel, unlike a floor-touching post
            (4, 5, 6, 7),  # top
            (5, 4, 0, 1),
            (6, 5, 1, 2),
            (7, 6, 2, 3),
            (4, 7, 3, 0),
        ]

        mesh = bpy.data.meshes.new(f"{name_prefix}_{i:03d}_Mesh")
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        mesh.materials.append(door_material)
        _add_planar_uv_map(mesh, uv_tile_size)

        obj = bpy.data.objects.new(f"{name_prefix}_{i:03d}", mesh)
        if rec['axis'] == 'X':
            obj.location = (rec['center'], rec['span_min'], rec['z0'])
            obj.rotation_euler = (0.0, 0.0, math.radians(90.0))
        else:
            obj.location = (rec['span_min'], rec['center'], rec['z0'])
            obj.rotation_euler = (0.0, 0.0, 0.0)

        created.append(obj)
    return created


def _try_setup_hinge_physics(context, obj):
    """Best-effort, EXPERIMENTAL only -- off by default (see
    wfc_upbge_hinge_physics) for a concrete, demonstrated reason, not just
    caution: `context.temp_override(object=obj, active_object=obj)`
    reliably targets `obj` on UPBGE 0.53-alpha/Blender 5.3.0, but on UPBGE
    0.50/Blender 5.0.1 it does NOT -- confirmed directly, the rigid body
    operators silently acted on a stale, unrelated, already-selected
    object from an earlier generation step instead (a Stairs object
    repeatedly, uselessly re-targeted, while every door panel got no
    constraint at all), and running that misdirected path through this
    addon's full repeated-regeneration test suite crashed Blender outright
    (segfault) on that same older version. Selection state (select_set +
    view_layer.objects.active) is used here instead of temp_override,
    since it's the older, more broadly-compatible way to give an operator
    an unambiguous target -- confirmed by direct inspection to correctly
    target `obj` on both tested Blender/UPBGE versions where temp_override
    alone did not -- but given temp_override itself already looked correct
    in isolated testing before the version-dependent failure surfaced, no
    single fix here should be trusted without the SAME kind of direct
    re-verification (not just "it didn't raise") before ever defaulting
    this back on.

    If running on UPBGE (object.game exists -- absent on stock Blender,
    confirmed empirically), sets obj up as a RIGID_BODY and adds a HINGE
    RigidBodyConstraint clamped to swing roughly closed-to-open (0 to
    ~100 degrees), not spin freely. Whether UPBGE's LIVE game runtime
    actually simulates this constraint during real-time play, versus it
    only being used for Blender's own pre-baked physics animation, ALSO
    could not be verified headlessly -- that needs an actual interactive
    UPBGE session (Start Game, push the door).

    Never raises: any failure -- including the constraint ending up
    missing or misdirected, checked explicitly below rather than just
    trusting the operators didn't error -- is returned as a message string
    for the caller to report as a warning, not an exception. `obj` must
    already be linked into the scene/view layer before calling this."""
    if not hasattr(obj, 'game'):
        return None
    try:
        obj.game.physics_type = 'RIGID_BODY'

        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        context.view_layer.objects.active = obj

        bpy.ops.rigidbody.object_add(type='ACTIVE')
        bpy.ops.rigidbody.constraint_add(type='HINGE')

        rbc = obj.rigid_body_constraint
        if rbc is None:
            return "rigidbody.constraint_add reported success but obj.rigid_body_constraint is still None"

        # object_add/constraint_add with a single object selected creates
        # the constraint DATA on obj but leaves object1/object2 both None
        # -- an unconnected constraint, confirmed by direct inspection to
        # do nothing. Setting object1 = obj is what actually anchors the
        # panel's rigid body to this constraint; object2 stays None
        # deliberately, since there's no separate rigid body for "the
        # wall" to hinge against -- that anchors the hinge to a fixed
        # point in world space instead (the constraint object's own
        # transform, i.e. obj's), which is exactly what a
        # door-hinged-to-a-fixed-frame needs.
        rbc.object1 = obj
        rbc.use_limit_ang_z = True
        rbc.limit_ang_z_lower = 0.0
        rbc.limit_ang_z_upper = math.radians(100.0)

        if rbc.object1 is not obj:
            return f"rigid_body_constraint.object1 did not end up as {obj.name!r} after setting it"
        return None
    except Exception as exc:
        return str(exc)


def _build_round_room_doors_mesh(
    room_meta, room_id_grid, walkable_cells, tile_size, level_height, door_height,
    frame_thickness, room_shape_sides, z_offsets, door_style, arch_height, name,
    uv_tile_size=1.0,
):
    """A door frame for every Round room's real doorway opening, oriented
    along that opening's own actual rim edge instead of forced to a
    straight X/Y axis -- so the frame actually matches the curved wall
    ring (_build_round_room_walls_mesh) instead of standing at a
    mismatched straight angle against it. Rect rooms keep their existing
    straight, axis-aligned doors from _build_door_mesh -- unchanged,
    nothing to fix there. Only material slot 0 (ordinary door) is used
    here; Entrance/Exit gates are always axis-aligned map-corner
    landmarks (see _build_door_mesh's own docstring), untouched by this.

    Recomputes each Round room's open rim edges the same way
    _build_round_room_walls_mesh does (a room cell bordering a walkable
    cell belonging to a DIFFERENT room is a real doorway; its angle
    around the room's own ellipse picks which polygon edge it's on) --
    so a door here always lands exactly where the wall ring's own gap
    is, by construction, not by coincidence."""
    walkable = set(walkable_cells)
    half_frame = frame_thickness / 2.0
    verts, faces, material_indices = [], [], []

    def add_oriented_box(x0, y0, x1, y1, half_thickness, z0, z1, floor_touching, mat_idx=0):
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy)
        if length < 1e-9:
            return
        nx, ny = -dy / length * half_thickness, dx / length * half_thickness
        corners = ((x0 - nx, y0 - ny), (x1 - nx, y1 - ny), (x1 + nx, y1 + ny), (x0 + nx, y0 + ny))
        i = len(verts)
        verts.extend((cx, cy, z0) for cx, cy in corners)
        verts.extend((cx, cy, z1) for cx, cy in corners)
        added = 5 if floor_touching else 6
        if not floor_touching:
            faces.append((i + 3, i + 2, i + 1, i + 0))  # bottom
        faces.append((i + 4, i + 5, i + 6, i + 7))  # top
        faces.append((i + 5, i + 4, i + 0, i + 1))
        faces.append((i + 6, i + 5, i + 1, i + 2))
        faces.append((i + 7, i + 6, i + 2, i + 3))
        faces.append((i + 4, i + 7, i + 3, i + 0))
        material_indices.extend([mat_idx] * added)

    def add_arch_silhouette_oriented(cx, cy, tx, ty, half_span, half_frame_a, z_spring, rise, style):
        """Same stepped-arch-silhouette technique _build_door_mesh's own
        add_arch_silhouette already uses (DOOR_ARCH_SEGMENTS boxes along
        the profile), expressed in the doorway's own local (tangent,
        normal) basis instead of a hardcoded world X/Y axis --
        add_oriented_box already derives the perpendicular (normal) from
        whatever two tangent-direction points it's given, so no separate
        normal vector needs computing here."""
        profile_fn = _round_arch_profile if style == 'ROUND' else _pointed_arch_profile
        profile = profile_fn(half_span, rise, DOOR_ARCH_SEGMENTS)
        for i in range(DOOR_ARCH_SEGMENTS):
            b0, h0 = profile[i]
            b1, h1 = profile[i + 1]
            seg_top = z_spring + max(h0, h1)
            if seg_top <= z_spring:
                continue
            x0, y0 = cx + tx * b0, cy + ty * b0
            x1, y1 = cx + tx * b1, cy + ty * b1
            add_oriented_box(x0, y0, x1, y1, half_frame_a, z_spring, seg_top, floor_touching=False)

    for room_id, room in enumerate(room_meta):
        if room['shape'] != 'ROUND':
            continue
        x, y, rw, rl, z = room['x'], room['y'], room['w'], room['l'], room['z']
        # See _build_round_room_floor_mesh's matching comment: a grid cell
        # xi is world-centered at xi*tile_size, so the room's true
        # world-space center uses (rw-1)/2.0, matching _carve_room's own
        # grid-space ellipse test -- not +rw/2.0 (no -1), which is half a
        # tile off and was letting the ring clip things just outside the
        # room's actual reserved rectangle.
        cx, cy = (x + (rw - 1) / 2.0) * tile_size, (y + (rl - 1) / 2.0) * tile_size
        rx, ry = (rw / 2.0) * tile_size, (rl / 2.0) * tile_size

        room_cells_here = [c for c, rid in room_id_grid.items() if rid == room_id and c[2] == z]
        if not room_cells_here:
            continue
        centroid_x = sum(c[0] for c in room_cells_here) / len(room_cells_here)
        centroid_y = sum(c[1] for c in room_cells_here) / len(room_cells_here)
        nearest_cell = min(
            room_cells_here, key=lambda c: (c[0] - centroid_x) ** 2 + (c[1] - centroid_y) ** 2
        )

        port_chords = None
        if room.get('ports'):
            irx, iry = rx - ROUND_RING_INSET, ry - ROUND_RING_INSET
            port_chords = [((cx + irx * math.cos(a), cy + iry * math.sin(a)), (cx + irx * math.cos(b), cy + iry * math.sin(b)))
                           for a, b in _round_room_opening_ranges(room, room_id, room_id_grid, walkable, tile_size)]

        open_edges = set()
        for (cellx, celly, cellz) in room_cells_here:
            exposed = False
            for dx, dy in HORIZONTAL_NEIGHBORS:
                neighbor = (cellx + dx, celly + dy, cellz)
                if neighbor in walkable and room_id_grid.get(neighbor) != room_id:
                    exposed = True
                    break
            if not exposed:
                continue
            px = (cellx + 0.5) * tile_size
            py = (celly + 0.5) * tile_size
            angle = math.atan2((py - cy) / ry, (px - cx) / rx) % (2.0 * math.pi)
            open_edges.add(int(angle / (2.0 * math.pi / room_shape_sides)) % room_shape_sides)

        # Same dead-corner fix as _build_round_room_walls_mesh -- a
        # corridor that got carved into this room's own uncarved
        # bounding-box corner (see _room_fits's docstring) is invisible to
        # the loop above (it's not one of this room's own carved cells),
        # so without this a doorway could be missing exactly where the
        # wall ring now opens for that corridor.
        dead_corner_positions = _room_shape_sides_wall_positions(cx, cy, rx, ry, room_shape_sides)
        for cellx in range(x, x + rw):
            for celly in range(y, y + rl):
                cell = (cellx, celly, z)
                if room_id_grid.get(cell) == room_id or cell not in walkable:
                    continue
                px0, py0 = cellx * tile_size, celly * tile_size
                px1, py1 = px0 + tile_size, py0 + tile_size
                # A tile-sized cell can be wide relative to the room's own
                # radius (a small Round room's corner cell can span a large
                # angular slice) -- sampling only the cell's center angle
                # can land in a DIFFERENT bucket than the one its footprint
                # actually crosses, leaving a neighboring closed edge still
                # cutting through it (confirmed via a real repro). Sampling
                # all 4 corners and opening every bucket any of them falls
                # in is a safe over-approximation -- occasionally opens one
                # extra edge, never leaves a real collision.
                for px, py in ((px0, py0), (px1, py0), (px1, py1), (px0, py1)):
                    angle = math.atan2((py - cy) / ry, (px - cx) / rx) % (2.0 * math.pi)
                    open_edges.add(int(angle / (2.0 * math.pi / room_shape_sides)) % room_shape_sides)
                # The reverse size mismatch: on a MINIMUM-size (3x3) Round
                # room the radius can be small enough that a whole polygon
                # edge -- both its rim vertices -- lies entirely INSIDE one
                # grid cell's footprint, touching none of that cell's own
                # corners either (confirmed via the same real repro). Catch
                # that by opening both edges touching any rim vertex that
                # falls inside this cell's rectangle.
                for s in range(room_shape_sides):
                    vx, vy = dead_corner_positions[s]
                    if px0 <= vx <= px1 and py0 <= vy <= py1:
                        open_edges.add(s)
                        open_edges.add((s - 1) % room_shape_sides)

        z0 = z * level_height + z_offsets.get(nearest_cell, 0.0)
        z1 = z0 + door_height
        positions = [
            (
                cx + rx * math.cos(2.0 * math.pi * s / room_shape_sides),
                cy + ry * math.sin(2.0 * math.pi * s / room_shape_sides),
            )
            for s in range(room_shape_sides)
        ]
        chords = port_chords if port_chords is not None else [(positions[s], positions[(s + 1) % room_shape_sides]) for s in open_edges]
        for (x0e, y0e), (x1e, y1e) in chords:
            length = math.hypot(x1e - x0e, y1e - y0e)
            if length < 1e-6 or length <= 2 * frame_thickness:
                continue  # opening too narrow for two inset posts to fit without overlapping
            tx, ty = (x1e - x0e) / length, (y1e - y0e) / length
            ecx, ecy = (x0e + x1e) / 2.0, (y0e + y1e) / 2.0
            half_span = length / 2.0

            near_a, near_b = -half_span, -half_span + frame_thickness
            far_b, far_a = half_span, half_span - frame_thickness
            add_oriented_box(
                ecx + tx * near_a, ecy + ty * near_a, ecx + tx * near_b, ecy + ty * near_b,
                half_frame, z0, z1, floor_touching=True,
            )
            add_oriented_box(
                ecx + tx * far_a, ecy + ty * far_a, ecx + tx * far_b, ecy + ty * far_b,
                half_frame, z0, z1, floor_touching=True,
            )
            if door_style == 'FLAT':
                add_oriented_box(
                    ecx + tx * near_a, ecy + ty * near_a, ecx + tx * far_b, ecy + ty * far_b,
                    half_frame, z1, z1 + frame_thickness, floor_touching=False,
                )
            else:
                add_arch_silhouette_oriented(ecx, ecy, tx, ty, half_span, half_frame, z1, arch_height, door_style)

    mesh = bpy.data.meshes.new(name + "_Mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    for poly, mat_idx in zip(mesh.polygons, material_indices):
        poly.material_index = mat_idx
    _add_planar_uv_map(mesh, uv_tile_size)
    return mesh


def _build_stair_mesh(
    stair_runs, tile_size, level_height, steps_per_tile, name, organic_amount=0.0, uv_tile_size=1.0,
):
    """Fully-baked ascending stair geometry, same reasoning as
    _build_wall_mesh: plain Python boxes rather than a Geometry Nodes
    instancing pass. stair_runs is a list of {'z': z, 'segments': [(x, y,
    rotation, length), ...]} dicts (see _read_stair_runs) -- (x, y) is a
    segment's own lowest/starting tile, rotation is one of the four
    cardinal values baked into tile_rotation, and length is how many
    tiles long that segment is. 'segments' has one entry for an ordinary
    straight run, two for a bent one (see WFC_Level_Solver.
    stair_bend_chance) with a flat landing between them. The climb is
    spread across the WHOLE run (every segment combined) -- steps_per_tile
    * total_tiles boxes total, each one step taller than the last -- rather
    than always cramming a full level's rise into a single tile, which is
    what made stairs steep. A bent run's second segment continues the
    SAME cumulative step/height progression its first segment left off at
    (exactly matching the landing tile's own baked z_offset -- both derive
    the split point from the same climb1_len/total_tiles proportion), not
    a fresh climb starting over from the floor.

    organic_amount (meters, 0 = off) jitters each tread's WIDTH only
    (worn-stone edges), never its depth or height -- the run's cumulative
    depth and rise have to land exactly on the room's far buffer tile and
    the upper floor's height (already relied on for the hole/wall
    placement), so only the axis that can't break that stays untouched."""
    half = tile_size / 2.0

    verts = []
    faces = []

    def add_box(local_xy, z0, z1, cx, cy, angle):
        # Same winding fix as _build_wall_mesh's add_box (rotation doesn't
        # change the winding/normal relationship -- it's a proper rotation
        # applied uniformly to every vertex).
        #
        # No bottom face: every step's z0 is the SAME as the run's entry
        # floor level regardless of how far along the run it is (see the
        # loop below), and the room floor under a stair run sits at that
        # exact same level -- so every step's bottom is always coincident
        # with, and hidden behind, real floor geometry underneath it. Same
        # reasoning/fix as _build_wall_mesh's add_box.
        c, s = math.cos(angle), math.sin(angle)
        i = len(verts)
        for lx, ly in local_xy:
            verts.append((cx + lx * c - ly * s, cy + lx * s + ly * c, z0))
        for lx, ly in local_xy:
            verts.append((cx + lx * c - ly * s, cy + lx * s + ly * c, z1))
        faces.append((i + 4, i + 5, i + 6, i + 7))  # top (tread)
        faces.append((i + 5, i + 4, i + 0, i + 1))
        faces.append((i + 6, i + 5, i + 1, i + 2))
        faces.append((i + 7, i + 6, i + 2, i + 3))
        faces.append((i + 4, i + 7, i + 3, i + 0))

    for run in stair_runs:
        z = run['z']
        segments = run['segments']
        total_tiles = sum(seg[3] for seg in segments)
        total_steps = max(1, steps_per_tile * total_tiles)
        step_depth = tile_size / steps_per_tile
        step_height = level_height / total_steps
        z0 = z * level_height
        step_offset = 0  # cumulative step count from any earlier segment in this same run
        for x, y, rot, length in segments:
            cx = x * tile_size
            cy = y * tile_size
            seg_steps = steps_per_tile * length
            for i in range(seg_steps):
                rise = step_height * (step_offset + i + 1)
                y0 = -half + step_depth * i
                y1 = y0 + step_depth
                hw = half + (random.uniform(-organic_amount, organic_amount) if organic_amount > 0 else 0.0)
                corners = [(-hw, y0), (hw, y0), (hw, y1), (-hw, y1)]
                add_box(corners, z0, z0 + rise, cx, cy, rot)
            step_offset += seg_steps

    mesh = bpy.data.meshes.new(name + "_Mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    _add_planar_uv_map(mesh, uv_tile_size)
    return mesh


def _build_ramp_mesh(stair_runs, tile_size, level_height, name, organic_amount=0.0, uv_tile_size=1.0):
    """One continuous sloped ramp per run instead of discrete steps -- same
    stair_runs data as _build_stair_mesh (same rooms, same buffer, same
    orientation fix, same segment-list shape for a bent run; this only
    swaps the mesh representation), better suited to caves/open terrain
    than a boxy staircase. The ramp tapers to a flush zero-height edge at
    the entry (matching the lower floor exactly, no lip to trip on) and
    reaches full level_height at the exit edge (matching the upper floor)
    -- for a bent run, a second segment's own ramp continues smoothly from
    the height its first segment's ramp already reached (matching the
    landing tile's own baked z_offset), rather than tapering back to zero
    at the landing.

    With organic_amount == 0 (the default), the whole run is a single
    smooth-sided wedge. With organic_amount > 0 it's built from several
    segments instead, each boundary's width independently jittered for a
    hand-carved edge -- except the very first and last boundaries, which
    stay exactly tile-width so the ramp still joins cleanly with the floor
    tiles on either end (no gap or overlap where it meets real floor
    geometry). Every segment shares the same flat z0 base and reuses
    _build_stair_mesh's add_box vertex/face ordering (just with the near
    face's height allowed to be 0, degenerating cleanly into the same
    triangle-based wedge used for the single-segment case)."""
    half = tile_size / 2.0
    segments = 6 if organic_amount > 0 else 1

    verts = []
    faces = []

    def add_segment(cx, cy, angle, y0, y1, h0, h1, w0, w1, z0):
        c, s = math.cos(angle), math.sin(angle)

        def to_world(lx, ly):
            return (cx + lx * c - ly * s, cy + lx * s + ly * c)

        i = len(verts)
        blx, bly = to_world(-w0, y0)
        brx, bry = to_world(w0, y0)
        frx, fry = to_world(w1, y1)
        flx, fly = to_world(-w1, y1)

        verts.append((blx, bly, z0))        # 0 near-bottom-left
        verts.append((brx, bry, z0))        # 1 near-bottom-right
        verts.append((frx, fry, z0))        # 2 far-bottom-right
        verts.append((flx, fly, z0))        # 3 far-bottom-left
        verts.append((blx, bly, z0 + h0))   # 4 near-top-left  (== vert 0 when h0 == 0)
        verts.append((brx, bry, z0 + h0))   # 5 near-top-right (== vert 1 when h0 == 0)
        verts.append((frx, fry, z0 + h1))   # 6 far-top-right
        verts.append((flx, fly, z0 + h1))   # 7 far-top-left

        # Same winding fix as _build_wall_mesh's add_box -- see its comment.
        # No bottom face: z0 is the run's entry floor level for every
        # segment along the run, same as _build_stair_mesh's add_box, and
        # for the identical reason -- always coincident with the real
        # floor underneath.
        faces.append((i + 4, i + 5, i + 6, i + 7))  # sloped top (the walkable surface)
        faces.append((i + 5, i + 4, i + 0, i + 1))  # near wall (degenerate when h0 == 0)
        faces.append((i + 6, i + 5, i + 1, i + 2))  # right wall
        faces.append((i + 7, i + 6, i + 2, i + 3))  # far wall
        faces.append((i + 4, i + 7, i + 3, i + 0))  # left wall

    for run in stair_runs:
        z = run['z']
        run_segments = run['segments']
        total_tiles = sum(seg[3] for seg in run_segments)
        z0 = z * level_height
        height_offset = 0.0  # cumulative rise from any earlier segment in this same run
        for x, y, rot, length in run_segments:
            cx = x * tile_size
            cy = y * tile_size
            run_span = tile_size * length
            seg_span = run_span / segments
            seg_total_height = level_height * length / total_tiles

            heights = [height_offset + seg_total_height * (k / segments) for k in range(segments + 1)]
            widths = [half for _ in range(segments + 1)]
            for k in range(1, segments):  # leave the two ends at exactly tile width
                widths[k] = half + random.uniform(-organic_amount, organic_amount)

            for k in range(segments):
                y0 = -half + seg_span * k
                y1 = y0 + seg_span
                add_segment(cx, cy, rot, y0, y1, heights[k], heights[k + 1], widths[k], widths[k + 1], z0)
            height_offset += seg_total_height

    mesh = bpy.data.meshes.new(name + "_Mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    _add_planar_uv_map(mesh, uv_tile_size)
    return mesh


def _read_stair_runs(blueprint_obj, tile_size, level_height):
    """Reads tile_id/tile_rotation/stair_run_id/stair_segment_index off the
    blueprint mesh and groups stair cells back into continuous runs, for
    the stairs operator (which needs one run per stairwell instead of one
    per tile, to build a single continuous stair/ramp mesh rather than
    len(run) disconnected single-tile ones).

    Returns a list of {'z': gz, 'segments': [(start_x, start_y, rotation,
    length), ...]} dicts, or None if the blueprint predates these
    attributes. 'segments' has exactly one entry for an ordinary straight
    run (the only shape that existed before bent stairwells -- see
    WFC_Level_Solver.stair_bend_chance) or two for a bent one, ordered
    first-climbed-first via the baked stair_segment_index attribute
    directly rather than inferred from geometry afterward."""
    mesh = blueprint_obj.data
    tile_id_layer = mesh.attributes.get("tile_id")
    tile_rot_layer = mesh.attributes.get("tile_rotation")
    run_id_layer = mesh.attributes.get("stair_run_id")
    segment_layer = mesh.attributes.get("stair_segment_index")
    if tile_id_layer is None or tile_rot_layer is None or run_id_layer is None or segment_layer is None:
        return None

    # Bulk-read via foreach_get instead of per-vertex attribute access --
    # see _read_blueprint_points for why. This function filters to
    # TILE_STAIR specifically (not "any walkable" like that helper), so
    # it stays a standalone bulk read rather than reusing it directly.
    n = len(mesh.vertices)
    coords = [0.0] * (n * 3)
    mesh.vertices.foreach_get("co", coords)
    tile_ids = [0] * n
    tile_id_layer.data.foreach_get("value", tile_ids)
    rotations = [0.0] * n
    tile_rot_layer.data.foreach_get("value", rotations)
    run_ids = [0] * n
    run_id_layer.data.foreach_get("value", run_ids)
    segment_indices = [0] * n
    segment_layer.data.foreach_get("value", segment_indices)

    # Stairwell cells are never continuous-elevation candidates (see
    # WFC_Level_Solver._apply_continuous_elevation), and a bent run's own
    # landing tile is never itself a TILE_STAIR cell (see
    # _carve_bent_stair_path -- it's excluded from this collection
    # entirely, same as it's excluded from any run's tile COUNT), so
    # every cell collected here has an exact world-Z with no offset to
    # account for -- rounding it back to a grid index stays exact.
    cells_by_run_segment = {}  # (run_id, segment_index) -> [(gx,gy,gz,rot), ...]
    for i in range(n):
        if tile_ids[i] != TILE_STAIR:
            continue
        gx = round(coords[i * 3] / tile_size)
        gy = round(coords[i * 3 + 1] / tile_size)
        gz = round(coords[i * 3 + 2] / level_height)
        key = (run_ids[i], segment_indices[i])
        cells_by_run_segment.setdefault(key, []).append((gx, gy, gz, rotations[i]))

    runs_by_id = {}
    for (run_id, seg_idx), cells in cells_by_run_segment.items():
        _, _, gz0, rot = cells[0]
        dx, dy = _direction_for_rotation(rot)
        if dx or dy:
            start = min(cells, key=lambda c: c[0] * dx + c[1] * dy)
        else:
            start = cells[0]
        run = runs_by_id.setdefault(run_id, {'z': gz0, 'segments': {}})
        run['segments'][seg_idx] = (start[0], start[1], rot, len(cells))

    stair_runs = []
    for run in runs_by_id.values():
        ordered_segments = [run['segments'][i] for i in sorted(run['segments'])]
        stair_runs.append({'z': run['z'], 'segments': ordered_segments})
    return stair_runs


def _format_debug_param_value(value):
    """Renders one scene property value as a Python literal, matching the
    `dict(wfc_foo=..., ...)` override style already used by
    tests/generate_test_blends.py's SCENARIOS list -- so a pasted snapshot
    is directly reusable there too, not just readable. Bool must be
    checked before int (bool is an int subclass in Python); floats are
    rounded since Blender's UI sliders carry more float noise than anyone
    debugging a layout needs to see."""
    if isinstance(value, bool):
        return repr(value)
    if isinstance(value, float):
        return repr(round(value, 4))
    if isinstance(value, (int, str)):
        return repr(value)
    try:
        return repr(tuple(round(v, 4) if isinstance(v, float) else v for v in value))
    except TypeError:
        return repr(value)


def _update_debug_snapshot(context, step_label):
    """Records every current wfc_* scene setting into wfc_debug_params,
    purely for human debugging -- lets the user paste the exact settings
    behind a specific generated level back into a bug report instead of
    re-describing slider positions from memory. Property names are
    discovered from the Scene type's own bl_rna rather than hardcoded here,
    so this never drifts out of sync as properties are added/removed in
    register(). Called at the end of every Step operator (not just
    Blueprint), always snapshotting the full settings set, since a bug
    report might hinge on a Walls/Doors/Props-only setting just as easily
    as a layout one."""
    scene = context.scene
    names = sorted(
        p.identifier for p in scene.bl_rna.properties
        if p.identifier.startswith("wfc_") and p.identifier != "wfc_debug_params"
    )
    lines = [f"    {name}={_format_debug_param_value(getattr(scene, name))}," for name in names]
    scene.wfc_debug_params = (
        f"# Level Architect debug snapshot -- captured after '{step_label}'\n"
        "dict(\n" + "\n".join(lines) + "\n)"
    )
