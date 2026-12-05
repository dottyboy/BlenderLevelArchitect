# ==============================================================================
# Cave floor-shape mode -- solver-only connectivity regression
# ==============================================================================
# Full-reachability BFS across a handful of seeds/sizes, run directly
# against WFC_Level_Solver (no operator/GN pipeline involved -- this is a
# pure grid-logic check, same as the stub_bpy version used during
# development). Guards two real bugs found only by this kind of check
# (neither showed up in any geometry/overlap check, since both produced
# perfectly valid, non-crashing meshes -- just with an unreachable pocket
# of floor): a random walk that got permanently trapped outside a
# chamber's own margin near a map edge, and the entrance/exit corners
# being unreachable from the cave network entirely (silently "fixed" by
# _ensure_connectivity with one dead-straight corridor spanning most of
# the empty map -- connectivity was never actually broken, but the result
# didn't look remotely like a cave).
import random as _random
from collections import deque as _deque

_cave_bad = 0
_stair_cells_total = 0
_stair_cells_exposed = 0
for _trial in range(20):
    _random.seed(90000 + _trial)
    _w = _random.choice([20, 30, 40])
    _l = _random.choice([20, 30, 40])
    _h = _random.choice([1, 2, 3])
    _solver = addon.WFC_Level_Solver(
        width=_w, length=_l, height=_h, room_count=_random.randint(6, 16),
        room_size_min=3, room_size_max=_random.choice([5, 8]),
        room_shape='CAVE',
        stairs_per_level=2, stair_room_width=3, stair_room_length=4,
        corridor_stairs=_random.choice([True, False]),
        sub_levels_per_floor=1, split_level_chance=0.0,
        elevation_chance=0.0, elevation_range=0.0, max_ramp_slope_deg=30.0,
    )
    _solver.solve()
    for _z in range(_solver.h):
        _cells = {
            (x, y) for x in range(_solver.w) for y in range(_solver.l)
            if _solver.grid[x][y][_z] in addon.WALKABLE
        }
        if not _cells:
            continue
        _start = next(iter(_cells))
        _seen = {_start}
        _q = _deque([_start])
        while _q:
            _cx, _cy = _q.popleft()
            for _dx, _dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                _n = (_cx + _dx, _cy + _dy)
                if _n in _cells and _n not in _seen:
                    _seen.add(_n)
                    _q.append(_n)
        if len(_seen) != len(_cells):
            _cave_bad += 1
    # A Corridor Stairs run (1-wide, no walkway by design) must never have
    # open walkable floor on its PERPENDICULAR side -- that's the wall that's
    # supposed to enclose it; only its travel-axis front/back are meant to
    # be open (that's where a corridor legitimately attaches). Found via
    # exactly this check during development: 48% of stair cells across a
    # 40-trial stress run had an open side before _corridor_stair_fits +
    # _would_expose_stair_side (see their docstrings) -- down to ~10%
    # after, which is why this asserts "well below the old baseline," not
    # zero: a rare residual (two independently-placed stairwells landing
    # adjacent to each other, or the short unguarded _carve_corridor
    # bridge that must win over leaving a real gap) is a known tradeoff,
    # not a regression.
    for x in range(_solver.w):
        for y in range(_solver.l):
            for z in range(_solver.h):
                if _solver.grid[x][y][z] != addon.TILE_STAIR or not _solver.corridor_stairs:
                    continue
                _stair_cells_total += 1
                _tdx, _tdy = addon.DIRECTION_FOR_ROTATION.get(_solver.rotations[x][y][z], (0, 1))
                for _dx, _dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    _nx, _ny = x + _dx, y + _dy
                    if (_nx, _ny) in ((x + _tdx, y + _tdy), (x - _tdx, y - _tdy)):
                        continue  # travel-axis neighbor -- legitimate
                    if _solver.in_bounds(_nx, _ny, z) and _solver.grid[_nx][_ny][z] in addon.WALKABLE:
                        _stair_cells_exposed += 1
                        break
check("Cave: every floor fully connected across 20 seeded trials", _cave_bad == 0, f"{_cave_bad} disconnected floor-instances")
_exposed_rate = _stair_cells_exposed / _stair_cells_total if _stair_cells_total else 0.0
check(
    "Cave: Corridor Stairs perpendicular-side exposure stays well below the pre-fix 48% baseline",
    _exposed_rate < 0.25,
    f"{_stair_cells_exposed}/{_stair_cells_total} stair cells ({_exposed_rate:.0%}) exposed",
)

# ==============================================================================
# Bent stairwells -- solver-only connectivity regression
# ==============================================================================
# stair_bend_chance forced to 1.0 (every eligible stairwell tries to bend)
# across a spread of seeds/sizes/styles, checking the one guarantee that
# actually matters: _ensure_connectivity's own acceptance test
# (start->end BFS reachability) still holds. _carve_bent_stair_path is
# designed to be all-or-nothing (falls back to an ordinary straight run
# if the bent path doesn't fit its footprint, never leaves a half-carved
# gap), so this is really checking that fallback discipline held under
# stress, not just that bending "works" in isolation.
_bent_bfs_bad = 0
_bent_landing_bad = 0
_bent_stairwells_seen = 0
for _trial in range(20):
    _random.seed(91000 + _trial)
    _w = _random.choice([20, 30, 40])
    _l = _random.choice([20, 30, 40])
    _h = _random.choice([2, 3])
    _style = _random.choice(['RANDOM', 'L', 'U'])
    _solver = addon.WFC_Level_Solver(
        width=_w, length=_l, height=_h, room_count=_random.randint(8, 16),
        room_size_min=3, room_size_max=_random.choice([5, 8]),
        room_shape=_random.choice(['RECT', 'ROUND', 'MIXED']),
        stairs_per_level=_random.randint(2, 4), stair_room_width=3, stair_room_length=4,
        corridor_stairs=False,  # bending is never offered for Corridor Stairs -- see _pick_stair_bend
        sub_levels_per_floor=1, split_level_chance=0.0,
        elevation_chance=0.0, elevation_range=0.0, max_ramp_slope_deg=30.0,
        level_height=3.0, stair_bend_chance=1.0, stair_bend_style=_style,
    )
    _solver.solve()
    if not _solver._bfs_reachable(_solver.start, _solver.end):
        _bent_bfs_bad += 1

    # Landing tiles are wherever a stair cell's segment index is 1 (a
    # bent run's second segment) -- the cell immediately behind its own
    # start, on segment 1's own travel axis, is the landing. Simpler and
    # just as direct: any cell_z_offset strictly between 0 and the full
    # level_height that ISN'T itself a TILE_STAIR cell is a landing (see
    # _carve_bent_stair_path -- nothing else in the solver ever writes a
    # z_offset before this feature existed, since _apply_continuous_
    # elevation is disabled in this trial).
    for x in range(_solver.w):
        for y in range(_solver.l):
            for z in range(_solver.h):
                off = _solver.cell_z_offset[x][y][z]
                if off <= 0.0 or _solver.grid[x][y][z] == addon.TILE_STAIR:
                    continue
                _bent_stairwells_seen += 1
                if not (0.0 < off < _solver.level_height):
                    _bent_landing_bad += 1
check(
    "Bent stairs: start->end still reachable across 20 seeded trials with bending forced on",
    _bent_bfs_bad == 0, f"{_bent_bfs_bad}/20 trials disconnected",
)
check(
    "Bent stairs: the stress trials actually exercised bending (not a trivially-passing no-op)",
    _bent_stairwells_seen > 0, f"landing tiles seen={_bent_stairwells_seen}",
)
check(
    "Bent stairs: every landing tile's world-Z offset stays strictly between the floor and the next",
    _bent_landing_bad == 0, f"{_bent_landing_bad}/{_bent_stairwells_seen} landings out of range",
)

# One real end-to-end pass through the actual pipeline (Blueprint -> Walls
# -> Stairs -> Doors), to catch anything a pure solver-level check can't:
# GN evaluation, and specifically the mesh-building side of a bent run
# (_read_stair_runs reconstructing segment order from the baked
# stair_segment_index attribute, _build_stair_mesh/_build_ramp_mesh's
# cumulative cross-segment height math).
scene.wfc_stair_bend_chance = 1.0
scene.wfc_stair_bend_style = 'RANDOM'
# Bending is never offered for Corridor Stairs (_pick_stair_bend returns
# None whenever self.corridor_stairs is set -- a 1-wide corridor stair has
# no room for a landing/turn). Corridor Stairs has been on since line 109
# and nothing before this point turned it off, so without this the section
# below would silently test plain corridor stairs instead of an actual
# bent run -- and corridor stairs are SUPPOSED to sit flush against a wall
# by design (see the eps note on the "beyond expected flush contact" check
# above), so the overlap check below would misfire on totally expected
# geometry rather than the bent-specific bug it exists to catch.
scene.wfc_corridor_stairs = False
result = bpy.ops.object.generate_game_blueprint()
check("Bent stairs: Blueprint regenerate FINISHED", result == {'FINISHED'}, str(result))
result = bpy.ops.object.generate_level_walls()
check("Bent stairs: Walls FINISHED", result == {'FINISHED'}, str(result))
result = bpy.ops.object.generate_level_stairs()
check("Bent stairs: Stairs FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))
bent_walls_obj = bpy.data.objects.get(addon.WALLS_OBJECT_NAME)
bent_stair_objs = [
    o for o in bpy.data.objects
    if o.name == addon.STAIRS_OBJECT_NAME or o.name.startswith(addon.STAIRS_OBJECT_NAME + "_")
]
if bent_walls_obj is not None and bent_stair_objs:
    bent_stair_aabbs = [box for o in bent_stair_objs for box in per_box_aabbs(o, 8)]
    bent_wall_aabbs = per_box_aabbs(bent_walls_obj, 8)
    bent_overlap_count = sum(
        1 for sb in bent_stair_aabbs if any(aabb_overlap(sb, wb) for wb in bent_wall_aabbs)
    )
    check(
        "Bent stairs: real-Blender pipeline -- no stair tread box overlaps a wall box",
        bent_overlap_count == 0, f"{bent_overlap_count}/{len(bent_stair_aabbs)} stair boxes overlap a wall",
    )
result = bpy.ops.object.generate_level_doors()
check("Bent stairs: Doors FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))
scene.wfc_stair_bend_chance = 0.0
scene.wfc_stair_bend_style = 'RANDOM'
scene.wfc_corridor_stairs = True

# One real end-to-end pass through the actual pipeline, to catch anything
# a pure solver-level check can't (GN evaluation, wall/door mesh building
# on Cave's chamber/tunnel room_id pattern).
scene.wfc_room_shape = 'CAVE'
scene.wfc_width = 30
scene.wfc_length = 30
scene.wfc_height = 2
result = bpy.ops.object.generate_game_blueprint()
check("Cave: Blueprint regenerate FINISHED", result == {'FINISHED'}, str(result))
blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)
counts = evaluated_counts(blueprint_obj) if blueprint_obj else (0, 0)
check("Cave: GN graph evaluates to non-empty geometry", counts[0] > 0, str(counts))
result = bpy.ops.object.generate_level_walls()
check("Cave: Walls FINISHED", result == {'FINISHED'}, str(result))
result = bpy.ops.object.generate_level_stairs()
check("Cave: Stairs FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))
result = bpy.ops.object.generate_level_doors()
check("Cave: Doors FINISHED or CANCELLED", result in ({'FINISHED'}, {'CANCELLED'}), str(result))

# Restore the file's original scenario settings and regenerate -- the
# Separate-by-Floor section below expects THAT blueprint (3 floors), not
# the 2-floor Cave one just built above.
scene.wfc_room_shape = 'MIXED'
scene.wfc_width = 22
scene.wfc_length = 22
scene.wfc_height = 3
result = bpy.ops.object.generate_game_blueprint()
check("Post-Cave: scenario Blueprint regenerate FINISHED", result == {'FINISHED'}, str(result))
blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)
