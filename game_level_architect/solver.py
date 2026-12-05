"""WFC level solver."""

import heapq
import math
import random

from collections import deque

from .common import (
    BENT_STAIR_LANE_OFFSET, CORRIDOR_STAIR_WIDTH, DIRECTION_FOR_ROTATION,
    FALLBACK_STAIR_ROOM_LENGTH, HORIZONTAL_NEIGHBORS, MIN_BENT_STAIR_ROOM_LENGTH,
    MIN_BENT_STAIR_ROOM_WIDTH, MIN_STAIR_ROOM_LENGTH, MIN_STAIR_ROOM_WIDTH, STAIR_EXIT_ROTATION,
    TILE_AIR, TILE_ENTRANCE, TILE_EXIT, TILE_FLOOR, TILE_STAIR, WALKABLE,
)


# ==============================================================================
# 1. CORE LOGIC ENGINE (CONSTRAINT-BASED WFC-STYLE SOLVER)
# ==============================================================================
# NOTE: this is a lightweight, WFC-inspired room/corridor/stair generator with
# explicit adjacency rules and a BFS connectivity guarantee -- not a general
# wave-function-collapse solver over arbitrary tile sets. That is the right
# scope for a game-level blueprint tool: it is fast, deterministic-per-seed,
# and every rule below is one you can reason about and tune by hand.
#
# Generation pipeline (per solve() call):
#   1. Scatter non-overlapping room rectangles across the full grid, spread
#      roughly evenly across every Z level so every story has content.
#   2. Connect same-level rooms with a minimum-spanning-tree of corridors --
#      MST rather than nearest-neighbor-only guarantees every room on a level
#      is reachable from every other room on that level with no extra loops.
#   3. Connect consecutive levels with a stair between their nearest rooms.
#   4. Wire the fixed Entrance/Exit corners into their level's room network.
#   5. Extrude walls around every exposed floor/corridor edge.
#   6. BFS-verify Entrance->Exit reachability; carve a direct repair corridor
#      in the rare case scatter placement left a level under-connected.
#
# Adjacency constraints enforced:
#   - A Stair tile at (x, y, z) MUST have a Floor-like tile at (x, y, z+1)
#     directly above it (the stair's exit vector is always straight up).
#   - A Stair tile itself is walkable, so it also needs a Floor-like or Stair
#     neighbor horizontally to be reachable in the first place.
#   - Any Air cell horizontally adjacent to a Floor/Entrance/Exit/Stair cell
#     becomes a Wall, oriented to face the walkable cell it borders.
#   - Entrance and Exit must be connected by a walkable path (BFS-verified);
#     if generation leaves them isolated, a corridor is carved as a repair
#     pass so no locked/unreachable rooms ever ship.
def can_step(a, b, stairs, holes, landings=()):
    """Can a character walk between the neighbouring cells a and b of one level? stairs: cell -> (dx, dy) it climbs; holes: cells
    without a floor; landings: the flat half-height cells of bent stairwells. A stair is a solid block: it is entered at its foot,
    leads on along its run, and is never crossed sideways. Climbing to the level above is not a step of this kind."""
    if a in holes or b in holes:
        return False
    if a in landings or b in landings:
        return (a in stairs or a in landings) and (b in stairs or b in landings)
    for s, other in ((a, b), (b, a)):
        if s in stairs:
            dx, dy = stairs[s]
            back, ahead = (s[0] - dx, s[1] - dy, s[2]), (s[0] + dx, s[1] + dy, s[2])
            if not (other == back or (other == ahead and other in stairs)):
                return False
    return True


class WFC_Level_Solver:
    def __init__(
        self, width, length, height, room_count,
        room_size_min=2, room_size_max=4, stairs_per_level=3,
        tile_size=4.0, level_height=4.0, room_shape='RECT',
        stair_room_width=3, stair_room_length=4, corridor_stairs=False,
        sub_levels_per_floor=1, split_level_chance=0.3,
        elevation_chance=0.0, elevation_range=0.0, max_ramp_slope_deg=30.0,
        floor_profiles=None, stair_bend_chance=0.0, stair_bend_style='RANDOM',
    ):
        self.w = width
        self.l = length
        # self.h is the FINE Z resolution the rest of the solver works in --
        # every corridor/stair/BFS/connectivity method below already treats
        # "z" as an opaque grid index with no assumption about what it
        # represents, so subdividing each logical floor into
        # sub_levels_per_floor internal slices needed almost no other
        # change here: _rooms_per_level and _scatter_rooms are the only two
        # methods that need to know the difference between a LOGICAL floor
        # (self.height_logical, what stairs_per_level/room distribution/the
        # user's Height field mean) and a fine slice (self.h). Everything
        # else -- corridor MST, inter-slice stairs, BFS reachability, the
        # repair pass -- just sees more Z values to iterate and connects
        # them exactly as it always did, whether a given transition is a
        # split-level step within one floor or a jump to the next floor.
        self.height_logical = height
        self.sub_levels = max(1, sub_levels_per_floor)
        self.split_level_chance = max(0.0, min(1.0, split_level_chance))
        self.h = height * self.sub_levels
        self.target_rooms = room_count
        self.room_size_min = room_size_min
        self.room_size_max = room_size_max
        self.stairs_per_level = stairs_per_level
        self.room_shape = room_shape  # 'RECT', 'ROUND', or 'MIXED' (per-room random choice)
        # Per-floor override breakpoints (see WFC_FloorProfile) -- a list
        # of dicts with 'floor_index'/'room_size_min'/'room_size_max'/
        # 'room_shape' keys, empty by default. Only ever consulted by
        # _room_size_for_floor/_room_shape_for_floor, both of which fall
        # straight back to the flat self.room_size_min/max/room_shape
        # above when this is empty -- so passing nothing here is byte-
        # identical to how every version of this class behaved before
        # this feature existed. Ignored entirely when self.room_shape is
        # 'CAVE' (see _scatter_rooms's early return) -- mixing Cave and
        # non-Cave floors in one generation is a separate, larger,
        # already-tracked limitation, not something this feature attempts.
        self.floor_profiles = floor_profiles or []

        # Every stair now lives inside its own fully enclosed stairwell room
        # of this footprint, reserved identically on the level it starts on
        # AND the level above -- see _carve_stair_room. That guarantees a
        # clean rectangular wall silhouette on both floors (no more organic
        # growth from a room's center with a 1-tile side buffer, which is
        # what produced jagged/incomplete walls around stairs before).
        self.stair_room_width = max(MIN_STAIR_ROOM_WIDTH, stair_room_width)
        self.stair_room_length = max(MIN_STAIR_ROOM_LENGTH, stair_room_length)
        # Corridor Stairs (opt-in, default off): the same _find_stair_footprint
        # / _carve_stair_room machinery, but searching for a flush 1-wide
        # strip (CORRIDOR_STAIR_WIDTH, margin=0) instead of a buffered
        # room -- see _stair_footprint_chain. Much cheaper on space, so it
        # should also mean far fewer bufferless-emergency-fallback stairs
        # in dense layouts; the trade is no walkway beside the climb, since
        # there's no room to put one in.
        self.corridor_stairs = corridor_stairs

        # Bent stairwells (opt-in, default off -- 0.0 is byte-identical to
        # every stairwell staying a single straight run, as before this
        # feature existed): each normal (non-repair, non-Corridor-Stairs)
        # stairwell independently rolls stair_bend_chance to bend through
        # one landing into two straight segments instead of one straight
        # run -- see _carve_bent_stair_path. 'L' turns the second segment
        # 90 degrees (chosen left/right at random each time), 'U' reverses
        # it 180 degrees (a "dog-leg", offset into a second parallel lane
        # so it doesn't walk back through its own first segment), 'RANDOM'
        # picks L or U per stairwell. Only ever attempted on room-based
        # stairwells (Corridor Stairs' 1-wide footprint has no room for a
        # second lane or a landing) and only from normal placement, never
        # from _ensure_connectivity's own repair pass, which stays on the
        # simplest, most reliable path since its whole job is guaranteeing
        # connectivity exists at all. Falls back to an ordinary straight
        # run automatically if the bent path doesn't fit the footprint
        # (_carve_bent_stair_path returning None) -- carving SOME valid
        # stair here is mandatory, bending is only ever a bonus.
        self.stair_bend_chance = max(0.0, min(1.0, stair_bend_chance))
        self.stair_bend_style = stair_bend_style

        # Continuous room elevation (see DEVELOPMENT.md "Middle-ground
        # sketch"): purely a rendering-layer feature on top of the
        # unchanged discrete grid -- elevation_chance/elevation_range
        # default to 0, which is byte-identical to no elevation at all.
        # See _apply_continuous_elevation for the actual logic.
        self.elevation_chance = max(0.0, min(1.0, elevation_chance))
        self.elevation_range = max(0.0, elevation_range)
        self.max_ramp_slope_deg = max(1.0, min(89.0, max_ramp_slope_deg))
        self.tile_size = tile_size
        # Previously accepted but never stored -- every OTHER world-Z
        # computation happens later, at mesh-build time, outside the
        # solver, so nothing needed it before. A bent stairwell's landing
        # needs to bake its own proportional mid-climb height directly
        # into cell_z_offset (below) at SOLVE time instead, the same way
        # every other z_offset value already is, so Walls/Doors pick it up
        # automatically with no changes of their own -- that needs the
        # real meters value here.
        self.level_height = level_height

        self.grid = [[[TILE_AIR for _ in range(self.h)] for _ in range(self.l)] for _ in range(self.w)]
        self.rotations = [[[0.0 for _ in range(self.h)] for _ in range(self.l)] for _ in range(self.w)]
        # World-Z offset (meters) added on top of z * level_height when
        # rendering a cell -- 0.0 everywhere except cells an elevated room
        # and its single connecting ramp corridor claim (see
        # _apply_continuous_elevation). The solver's own reasoning
        # (connectivity, room-fit, corridor carving, stairs) never reads
        # this -- it's applied once, after solving, purely for the meshes
        # that get built from the final grid.
        self.cell_z_offset = [[[0.0 for _ in range(self.h)] for _ in range(self.l)] for _ in range(self.w)]
        # Index into self.rooms for a floor cell that's part of a scattered
        # room, -1 for corridor/stairwell/entrance/exit floor -- lets the GN
        # graph give each room its own material slot.
        self.room_id = [[[-1 for _ in range(self.h)] for _ in range(self.l)] for _ in range(self.w)]
        # Identifies which multi-tile staircase a stair cell belongs to (-1
        # for non-stair cells), so the stairs operator can group them back
        # into one continuous run instead of building len(run) separate
        # single-tile staircases.
        self.stair_run_id = [[[-1 for _ in range(self.h)] for _ in range(self.l)] for _ in range(self.w)]
        self._next_stair_run_id = 0
        # Which straight segment of its (possibly bent) run a stair cell
        # belongs to -- 0 for every cell of an ordinary straight run (the
        # only value that ever existed before bent stairwells), 0/1 for a
        # bent run's first/second segment respectively. _read_stair_runs
        # uses this to split a stair_run_id group back into ORDERED
        # segments directly, rather than trying to infer segment order
        # from geometry after the fact.
        self.stair_segment_index = [[[0 for _ in range(self.h)] for _ in range(self.l)] for _ in range(self.w)]
        # (x, y, z) cells that are a stairwell's ceiling opening -- the floor
        # renderer skips these so climbing a stair doesn't dead-end into a
        # solid slab.
        self.floor_openings = set()
        self.stair_landings = set()
        self.rooms = []  # each: {'x','y','z','w','l','cx','cy'}
        self.room_shapes = {}  # room_index -> 'RECT'/'ROUND', what _carve_room actually carved
        self.ported_rooms = set()  # Round rooms corridors may only enter at the middle of a side (every Round room but Cave chambers)
        self.room_cells = {}  # room_index -> [(x, y), ...] actually-carved cells (RECT: the
                               # whole box; ROUND: only cells inside the inscribed ellipse)
        # Rooms grouped by z, built once at the end of _scatter_rooms() --
        # every later pass needs "rooms on level z" repeatedly, so this
        # trades one grouping pass for the O(h) re-filter-of-self.rooms every
        # caller used to do.
        self._rooms_by_level = {}

        self.start = (1, 1, 0)
        end_z = self.h - 1 if self.h > 1 else 0
        self.end = (self.w - 2, self.l - 2, end_z)

    def in_bounds(self, x, y, z):
        return 0 <= x < self.w and 0 <= y < self.l and 0 <= z < self.h

    def solve(self):
        sx, sy, sz = self.start
        ex, ey, ez = self.end

        self._scatter_rooms()
        self._connect_rooms_per_level()
        self._connect_levels_with_stairs()
        self._wire_entrance_and_exit()
        self._ensure_connectivity()
        self._apply_continuous_elevation()

        # Entrance/Exit markers always win over anything a pass wrote at that
        # cell -- including a room_id, since it's no longer room floor.
        self.grid[sx][sy][sz] = TILE_ENTRANCE
        self.grid[ex][ey][ez] = TILE_EXIT
        self.room_id[sx][sy][sz] = -1
        self.room_id[ex][ey][ez] = -1

    # -- room scattering -------------------------------------------------------
    def _rooms_per_level(self):
        """Distribute room count across every LOGICAL floor (not fine
        Z-slice -- a floor subdivided into split levels still counts as
        ONE floor here), with at least one room per floor so the entrance
        floor and the exit floor are both guaranteed to have a room to
        connect into."""
        counts = [1] * self.height_logical
        leftover = self.target_rooms - self.height_logical
        i = 0
        while leftover > 0:
            counts[i % self.height_logical] += 1
            leftover -= 1
            i += 1
        return counts

    def _room_fits(self, x, y, rw, rl, z, margin=1):
        """A room fits if its footprint plus a 1-cell buffer (so rooms never
        touch and always get a wall between them) is entirely empty and in
        bounds.

        A Round room only carves cells inside its inscribed ellipse (see
        _carve_room), so its own bounding-box corners are never marked
        TILE_FLOOR and read as plain empty TILE_AIR above -- but its wall
        RING (_build_round_room_walls_mesh) is still a real ellipse spanning
        the room's FULL rectangle, cutting diagonally straight through those
        "empty" corners. Without this second check, a new room or stairwell
        could get placed into that dead corner (the grid genuinely has no
        floor there) and later physically collide with the round wall ring
        once it's built -- confirmed via a real user repro (stairs clipping
        into a Round room's wall). So this also rejects any candidate whose
        footprint overlaps an existing ROUND room's full reserved rectangle
        at the same z, not just its actually-carved cells."""
        for xi in range(x - margin, x + rw + margin):
            for yi in range(y - margin, y + rl + margin):
                if not self.in_bounds(xi, yi, z):
                    return False
                if self.grid[xi][yi][z] != TILE_AIR:
                    return False
        for room_index, room in enumerate(self.rooms):
            if room['z'] != z or self.room_shapes.get(room_index) != 'ROUND':
                continue
            gap = 1 if room_index in self.ported_rooms else 0      # nothing sits flush against a ported Round room
            rx0, ry0 = room['x'] - gap, room['y'] - gap
            rx1, ry1 = room['x'] + room['w'] + gap, room['y'] + room['l'] + gap
            if x < rx1 and x + rw > rx0 and y < ry1 and y + rl > ry0:
                return False
        return True

    def _room_size_for_floor(self, logical_floor):
        """(min, max) room size for this logical floor, from
        self.floor_profiles -- linearly interpolated between the two
        nearest breakpoints (rounded to the nearest int), clamped to the
        nearest end's value outside the breakpoints' own range. Falls back
        to the flat self.room_size_min/max when floor_profiles is empty."""
        if not self.floor_profiles:
            return self.room_size_min, self.room_size_max
        points = sorted(self.floor_profiles, key=lambda p: p['floor_index'])
        if logical_floor <= points[0]['floor_index']:
            p = points[0]
            return p['room_size_min'], p['room_size_max']
        if logical_floor >= points[-1]['floor_index']:
            p = points[-1]
            return p['room_size_min'], p['room_size_max']
        for a, b in zip(points, points[1:]):
            if a['floor_index'] <= logical_floor <= b['floor_index']:
                span = b['floor_index'] - a['floor_index']
                t = (logical_floor - a['floor_index']) / span if span > 0 else 0.0
                size_min = round(a['room_size_min'] + (b['room_size_min'] - a['room_size_min']) * t)
                size_max = round(a['room_size_max'] + (b['room_size_max'] - a['room_size_max']) * t)
                return size_min, max(size_max, size_min)
        return self.room_size_min, self.room_size_max  # unreachable, keeps this defensive

    def _room_shape_for_floor(self, logical_floor):
        """Step function (shape isn't numeric, so no interpolation): the
        LAST floor_profiles breakpoint at or before this logical floor
        wins. Falls back to self.room_shape before the first breakpoint or
        when floor_profiles is empty."""
        if not self.floor_profiles:
            return self.room_shape
        chosen = self.room_shape
        for p in sorted(self.floor_profiles, key=lambda p: p['floor_index']):
            if p['floor_index'] <= logical_floor:
                chosen = p['room_shape']
            else:
                break
        return chosen

    def _pick_room_shape(self, logical_floor):
        shape = self._room_shape_for_floor(logical_floor)
        if shape == 'MIXED':
            return 'ROUND' if random.random() < 0.5 else 'RECT'
        return shape

    def _carve_room(self, x, y, rw, rl, z, room_index, shape):
        """Carves one room's floor footprint. 'RECT' fills the whole
        x..x+rw, y..y+rl bounding box (unchanged behavior). 'ROUND' only
        fills cells inside an ellipse inscribed in that same box -- the
        usual voxel/tile-grid approximation of a circular room. Rooms
        smaller than 3 tiles on either side fall back to RECT regardless of
        the requested shape, since the ellipse test would leave too few
        cells to read as a room (or none at all for a 2x2).

        The ellipse is deliberately tightened (<= 0.8, not the mathematical
        circle's <= 1.0) rather than exactly inscribed: at the room sizes
        this generator actually produces (roughly 3-6 tiles), a true
        inscribed circle only ever clips the 4 extreme corner tiles no
        matter how big the room gets within that range -- practically
        indistinguishable from a plain rectangle at a glance, which is why
        'Round' rooms weren't reading as round at all. At 0.8 even a
        minimum-size 3x3 room carves into a visible plus/diamond, and it
        scales up into a proper stepped octagon by 6x6.

        _room_fits still reserves the FULL bounding box (plus margin) for a
        round room, same as a rect one -- simpler than ellipse-aware overlap
        checks, at the cost of leaving the box's unused corners as
        permanently-empty Air rather than lettings another room claim them.

        At extreme aspect ratios (e.g. very wide, short boxes) the ellipse
        threshold can leave a lone corner tile inside the 0.8 cutoff while
        every tile between it and the main blob falls outside it -- one
        room_index ends up carved as two disconnected pieces (confirmed:
        the stray piece is always a single tile, never a larger chunk).
        Only the LARGEST 4-connected group is kept below, so a room is
        always one contiguous blob by construction -- the rare stray tile
        is dropped rather than kept as a disconnected "part of the room" a
        player could never actually notice as connected to anything."""
        if shape == 'ROUND' and rw >= 3 and rl >= 3:
            cx = x + (rw - 1) / 2.0
            cy = y + (rl - 1) / 2.0
            rx = rw / 2.0
            ry = rl / 2.0
            cells = [
                (xi, yi)
                for xi in range(x, x + rw)
                for yi in range(y, y + rl)
                if ((xi - cx) / rx) ** 2 + ((yi - cy) / ry) ** 2 <= 0.8
            ]
            cells = self._largest_connected_group(cells)
            self.room_shapes[room_index] = 'ROUND'
        else:
            cells = [(xi, yi) for xi in range(x, x + rw) for yi in range(y, y + rl)]
            self.room_shapes[room_index] = 'RECT'

        self.room_cells[room_index] = cells
        for xi, yi in cells:
            self.grid[xi][yi][z] = TILE_FLOOR
            self.room_id[xi][yi][z] = room_index

    @staticmethod
    def _largest_connected_group(cells):
        """Keeps only the largest 4-connected group within `cells`, dropping
        any smaller disconnected piece(s). Used so a carved room is always
        one contiguous blob, never the main shape plus a stray isolated
        tile floating in the same bounding box."""
        cell_set = set(cells)
        seen = set()
        best = []
        for start in cells:
            if start in seen:
                continue
            component = []
            stack = [start]
            seen.add(start)
            while stack:
                cx, cy = stack.pop()
                component.append((cx, cy))
                for dx, dy in HORIZONTAL_NEIGHBORS:
                    neighbor = (cx + dx, cy + dy)
                    if neighbor in cell_set and neighbor not in seen:
                        seen.add(neighbor)
                        stack.append(neighbor)
            if len(component) > len(best):
                best = component
        return best

    def _pick_fine_z_for_floor(self, logical_floor):
        """Most rooms sit at their floor's base slice; split_level_chance of
        the time (when sub_levels > 1), a room instead rolls one of the
        floor's OTHER internal slices -- still the same logical floor for
        room-count distribution/stairs-per-level/labeling purposes, just
        physically raised or lowered. Connecting it to the rest of the
        floor needs no new machinery: it's just another fine-Z transition,
        handled the same way as a between-floor one by
        _connect_levels_with_stairs."""
        base = logical_floor * self.sub_levels
        if self.sub_levels <= 1 or random.random() > self.split_level_chance:
            return base
        return base + random.randint(0, self.sub_levels - 1)

    def _carve_cave_tunnel(self, start_x, start_y, z, target=None):
        """One 'drunkard's walk' leg of a Cave floor's network: wanders from
        (start_x, start_y) -- always an already-carved chamber's center --
        carving a 1-tile-wide tunnel (room_id -1, exactly like an ordinary
        corridor cell) as it goes. Returns the final (x, y), where the
        caller carves the next chamber.

        With target=None (the common case), direction has a bias toward
        continuing the same way so the path reads as winding tunnels rather
        than pure noise, and the step count is a fixed random range
        unrelated to distance from anywhere in particular.

        With target=(tx, ty) -- used for the one chamber that must actually
        reach the level's exit corner (see _carve_cave_floors) -- direction
        instead has a bias toward whichever axis closes the most distance
        to the target, and the step budget is sized off the actual Manhattan
        distance plus slack, so the walk reliably gets there while still
        wiggling en route instead of a dead-straight line covering that
        entire distance -- a straight corridor spanning most of the map is
        exactly the un-organic look this mode exists to avoid.

        Bounded by a fixed 1-tile margin -- NOT the next chamber's own
        (much larger) half-size. Using the chamber's margin here looks
        appealing (the chamber would never need reclamping afterward) but
        backfires: (start_x, start_y) is only guaranteed to satisfy some
        EARLIER, usually smaller chamber's margin, and if it already sits
        inside the new, bigger excluded zone near an edge, every step
        toward the interior is rejected by the very same test that was
        supposed to let it out, permanently trapping the walk at its
        (out-of-bounds-for-this-chamber) start. _carve_cave_floors clamps
        the chamber placement itself afterward instead.

        Only ever writes cells that are still TILE_AIR, so wandering back
        over an earlier tunnel or chamber just merges into it -- a real cave
        network is allowed to loop back on itself -- instead of stomping
        whatever room_id was already there."""
        x, y = start_x, start_y
        directions = [(1, 0), (-1, 0), (0, 1), (0, -1)]
        direction = random.choice(directions)
        if target is not None:
            tx, ty = target
            # Generous slack, not just enough for a beeline: every step the
            # walk spends rejecting a stair-side-exposing move (see the
            # bounds check below) is a step that makes no progress at all,
            # and dense Cave floors reject fairly often -- too little slack
            # here means the walk frequently runs out before actually
            # reaching the target, leaving the short unguarded
            # _carve_corridor bridge in _carve_cave_floors/
            # _connect_room_to_point to close the last stretch (which,
            # unlike this walk, has no way to route AROUND a stair's side).
            steps = abs(tx - start_x) + abs(ty - start_y) + random.randint(self.room_size_max, self.room_size_max * 4)
        else:
            steps = random.randint(self.room_size_max, max(self.room_size_max + 1, (self.w + self.l) // 3))
        for _ in range(steps):
            if target is not None and random.random() < 0.6:
                dx, dy = tx - x, ty - y
                if dx == 0 and dy == 0:
                    direction = random.choice(directions)
                elif abs(dx) > abs(dy):
                    direction = (1 if dx > 0 else -1, 0)
                else:
                    direction = (0, 1 if dy > 0 else -1)
            elif random.random() > 0.75:
                direction = random.choice(directions)
            nx, ny = x + direction[0], y + direction[1]
            if not (1 <= nx < self.w - 1 and 1 <= ny < self.l - 1) \
               or (self.grid[nx][ny][z] == TILE_AIR and self._would_expose_stair_side(nx, ny, z)):
                direction = random.choice(directions)
                continue
            x, y = nx, ny
            if self.grid[x][y][z] == TILE_AIR:
                self.grid[x][y][z] = TILE_FLOOR
                self.room_id[x][y][z] = -1
            if target is not None and (x, y) == target:
                # Stop the instant a targeted walk arrives -- the step
                # budget above is sized with slack specifically so the walk
                # doesn't beeline there, but that same slack means it can
                # still have steps left AFTER arriving. Left unchecked, that
                # remaining budget keeps wandering (with its bias now
                # pointing at zero distance, so effectively random) right
                # around the thing it just reached -- for a stairwell
                # that's the wall enclosing it, so a stray extra tunnel
                # cell landing against its side punches an unintended gap
                # in what should be a fully sealed room, wall-optional-only
                # at its one real entry.
                break
        return x, y

    def _carve_cave_floors(self):
        """Cave floor-shape mode: replaces room-scatter + the MST corridor
        pass with one organic connected network per logical floor. A
        handful of 'drunkard's walks' (_carve_cave_tunnel) wander the grid
        carving tunnel; every walk after the first starts from an
        already-placed chamber's center, so the whole network is connected
        by construction -- no separate corridor-connection pass needed (see
        the CAVE early-return in _connect_rooms_per_level).

        Each walk ends by carving a round chamber -- reusing _carve_room's
        existing ROUND ellipse carve verbatim -- that gets a real room_id,
        just like a scattered room. That's what makes every downstream
        system (walls, doors, stairs, entrance/exit wiring, elevation) keep
        working completely unmodified: a door appears wherever a chamber
        meets a tunnel (room_id differs either side of the boundary),
        never between two tunnel cells (room_id -1 on both sides) -- the
        exact same rule that already governs a normal room/corridor
        boundary today. Chamber count per floor reuses _rooms_per_level's
        existing distribution and chamber size reuses room_size_min/max,
        so this needs no new user-facing settings at all.

        Ignores sub_levels_per_floor/split_level_chance -- every cave floor
        sits at its logical floor's base fine-Z slice. Split-level cave
        floors are a possible future refinement, not attempted here.

        The entrance/exit corners ((1, 1) and (w-2, l-2), fixed regardless
        of room_shape -- see __init__) are anchored explicitly rather than
        left to chance: a purely random walk covering only a modest
        fraction of the map routinely misses one or both corners entirely,
        and _ensure_connectivity's last-resort repair for that closes the
        gap with one dead-straight corridor spanning the whole empty map --
        exactly the kind of feature this mode exists to avoid. Chamber 0
        starts AT the entrance directly (free -- nothing to bridge from
        yet). The exit instead gets a target-biased walk (see
        _carve_cave_tunnel) from the last chamber placed before it, so it
        still reads as an organic tunnel that happens to end at the exit,
        not a straight beeline to it."""
        counts = self._rooms_per_level()
        sx, sy, sz = self.start
        ex, ey, ez = self.end
        for logical_floor in range(self.height_logical):
            z = logical_floor * self.sub_levels
            floor_rooms = []
            for i in range(counts[logical_floor]):
                rw = random.randint(self.room_size_min, self.room_size_max)
                rl = random.randint(self.room_size_min, self.room_size_max)
                margin_x = 1 + rw // 2
                margin_y = 1 + rl // 2
                is_last = i == counts[logical_floor] - 1
                connect_from = None  # tunnel's real endpoint, if it ends up != the final chamber center
                if i == 0 and z == sz:
                    cx = max(margin_x, min(self.w - 1 - margin_x, sx))
                    cy = max(margin_y, min(self.l - 1 - margin_y, sy))
                elif i == 0:
                    cx = random.randint(margin_x, max(margin_x, self.w - 1 - margin_x))
                    cy = random.randint(margin_y, max(margin_y, self.l - 1 - margin_y))
                else:
                    target = (ex, ey) if (is_last and z == ez) else None
                    if target is not None:
                        # Walk from whichever existing chamber is actually
                        # closest to the exit -- keeps the biased walk's
                        # distance (and so how much of it reads as
                        # "beelining") as short as the network allows,
                        # rather than risking a long directed walk from an
                        # arbitrary far-away chamber.
                        start_room = min(floor_rooms, key=lambda r: abs(r['cx'] - ex) + abs(r['cy'] - ey))
                    else:
                        start_room = random.choice(floor_rooms)
                    cx, cy = self._carve_cave_tunnel(start_room['cx'], start_room['cy'], z, target=target)
                    connect_from = (cx, cy)

                # Clamping the box in bounds can shift its center away from
                # (cx, cy) -- the tunnel's raw endpoint -- near a map edge.
                # A short corridor from the pre-clamp point closes that gap;
                # skipped whenever nothing actually moved (every cell on
                # that straight-line path would already be Floor).
                x = max(1, min(self.w - 1 - rw, cx - rw // 2))
                y = max(1, min(self.l - 1 - rl, cy - rl // 2))
                final_cx, final_cy = x + rw // 2, y + rl // 2
                if connect_from is not None and connect_from != (final_cx, final_cy):
                    self._carve_corridor(connect_from[0], connect_from[1], final_cx, final_cy, z)

                room_index = len(self.rooms)
                self._carve_room(x, y, rw, rl, z, room_index, 'ROUND')
                room = {
                    'x': x, 'y': y, 'z': z, 'w': rw, 'l': rl,
                    'cx': x + rw // 2, 'cy': y + rl // 2,
                }
                self.rooms.append(room)
                floor_rooms.append(room)

            for room in floor_rooms:
                self._rooms_by_level.setdefault(z, []).append(room)

        self._scattered_room_count = len(self.rooms)

    def _scatter_rooms(self):
        if self.room_shape == 'CAVE':
            self._carve_cave_floors()
            return

        counts = self._rooms_per_level()
        for logical_floor in range(self.height_logical):
            placed = 0
            attempts = 0
            max_attempts = counts[logical_floor] * 40
            size_min, size_max = self._room_size_for_floor(logical_floor)
            while placed < counts[logical_floor] and attempts < max_attempts:
                attempts += 1
                z = self._pick_fine_z_for_floor(logical_floor)
                rw = random.randint(size_min, size_max)
                rl = random.randint(size_min, size_max)
                shape = self._pick_room_shape(logical_floor)
                if shape == 'ROUND':          # odd sides, so every side has a middle cell for its doorway
                    rw, rl = (max(3, v if v % 2 else (v - 1 if v - 1 >= size_min or v >= size_max else v + 1)) for v in (rw, rl))
                x = random.randint(1, max(1, self.w - 1 - rw))
                y = random.randint(1, max(1, self.l - 1 - rl))

                if not self._room_fits(x, y, rw, rl, z):
                    continue
                if shape == 'ROUND' and any(q[2] == z and x - 1 <= q[0] <= x + rw and y - 1 <= q[1] <= y + rl
                                                and not (q[0] == x + rw // 2 or q[1] == y + rl // 2) for q in (self.start, self.end)):
                    continue

                room_index = len(self.rooms)
                self._carve_room(x, y, rw, rl, z, room_index, shape)
                if self.room_shapes[room_index] == 'ROUND':
                    self.ported_rooms.add(room_index)

                self.rooms.append({
                    'x': x, 'y': y, 'z': z, 'w': rw, 'l': rl,
                    'cx': x + rw // 2, 'cy': y + rl // 2,
                })
                placed += 1

        for room in self.rooms:
            self._rooms_by_level.setdefault(room['z'], []).append(room)

        # Snapshot here, before any stairwell room gets appended to
        # self.rooms (_carve_stair_room does that later, always at a
        # higher index) -- _apply_continuous_elevation only ever considers
        # self.rooms[:self._scattered_room_count] as elevation candidates,
        # since a stairwell room's geometry (floor_openings, the stair
        # mesh itself) assumes a flat floor.
        self._scattered_room_count = len(self.rooms)

    # -- corridor connections ---------------------------------------------------
    @staticmethod
    def _manhattan(a, b):
        return abs(a['cx'] - b['cx']) + abs(a['cy'] - b['cy'])

    def _mst_pairs(self, rooms):
        """Prim's algorithm over room centers, O(n^2) via the standard
        incrementally-tracked nearest-tree-distance per remaining room,
        rather than rescanning every in-tree x remaining pair from scratch
        each step (which is O(n^3) overall). Matters once a big map pushes
        room counts into the hundreds. An MST (rather than just chaining
        rooms in placement order) guarantees every room on the level is
        reachable and keeps total corridor length low."""
        n = len(rooms)
        if n < 2:
            return []
        in_tree = [False] * n
        in_tree[0] = True
        nearest_dist = [self._manhattan(rooms[0], rooms[i]) for i in range(n)]
        nearest_tree_idx = [0] * n
        pairs = []
        for _ in range(n - 1):
            best_j, best_dist = None, None
            for j in range(n):
                if not in_tree[j] and (best_dist is None or nearest_dist[j] < best_dist):
                    best_dist, best_j = nearest_dist[j], j
            in_tree[best_j] = True
            pairs.append((rooms[nearest_tree_idx[best_j]], rooms[best_j]))
            for j in range(n):
                if in_tree[j]:
                    continue
                d = self._manhattan(rooms[best_j], rooms[j])
                if d < nearest_dist[j]:
                    nearest_dist[j] = d
                    nearest_tree_idx[j] = best_j
        return pairs

    def _connect_rooms_per_level(self):
        if self.room_shape == 'CAVE':
            # Cave floors are already fully connected by construction --
            # every chamber was carved at the end of a tunnel walked from an
            # earlier chamber (see _carve_cave_floors). Running the ordinary
            # MST corridor pass on top would draw extra straight-line
            # corridors ignoring those organic tunnels entirely.
            return
        for z in range(self.h):
            level_rooms = self._rooms_by_level.get(z, [])
            for a, b in self._mst_pairs(level_rooms):
                self._carve_corridor(a['cx'], a['cy'], b['cx'], b['cy'], z)

    def _corridor_stair_fits(self, x, y, fw, fl, z):
        """Fits-check for a Corridor Stairs footprint (CORRIDOR_STAIR_WIDTH
        1 on whichever axis is perpendicular to travel) -- used instead of
        _room_fits's uniform margin. The footprint can sit flush (no
        buffer) against existing floor at its two TRAVEL-axis ends, since
        that's exactly where the connecting corridor is meant to attach --
        margin=0 is deliberate there. But its PERPENDICULAR sides must stay
        clear: unlike a room-based stairwell (which reserves a real
        walkway alongside the stair), a 1-wide corridor stair has no side
        buffer at all, so an existing walkable cell directly beside a
        tread/landing would let a player step onto the stairs from the
        side with no wall there to stop them. A uniform margin=0
        _room_fits check (the only option before this) allowed exactly
        that -- rare on RECT/ROUND floors (corridors are sparse, so a
        stairwell searching nearby empty space rarely lands beside one),
        but routine on Cave floors (chambers are densely surrounded by
        their own tunnels): 48% of stair cells across a 40-trial stress
        test had an open perpendicular side before this fix, 0% after."""
        for xi in range(x, x + fw):
            for yi in range(y, y + fl):
                if not self.in_bounds(xi, yi, z) or self.grid[xi][yi][z] != TILE_AIR:
                    return False
        for i in self.ported_rooms:
            r = self.rooms[i]
            if r['z'] == z and x < r['x'] + r['w'] + 1 and x + fw > r['x'] - 1 and y < r['y'] + r['l'] + 1 and y + fl > r['y'] - 1:
                return False
        if fw == 1:
            for yi in range(y, y + fl):
                for xi in (x - 1, x + 1):
                    if self.in_bounds(xi, yi, z) and self.grid[xi][yi][z] in WALKABLE:
                        return False
        else:
            for xi in range(x, x + fw):
                for yi in (y - 1, y + 1):
                    if self.in_bounds(xi, yi, z) and self.grid[xi][yi][z] in WALKABLE:
                        return False
        return True

    def _find_stair_footprint(
        self, z, width, length, center_x=None, center_y=None, margin=1, corridor_mode=False,
    ):
        """Searches for an empty width x length rectangle that is free
        (with `margin` of buffer) on BOTH level z and level z+1 -- a
        stairwell reserves the identical footprint on the level it starts on
        and the level above, so both must be clear or the two floors would
        collide with whatever else is already there. Tries all 4 cardinal
        orientations (which axis the climb runs along). If center_x/center_y
        is given, candidate positions are tried nearest-first so the
        stairwell lands close to the room it's meant to serve; otherwise
        positions are sampled at random across the whole level.

        corridor_mode swaps the fits-check to _corridor_stair_fits (see
        there) instead of the plain uniform-margin _room_fits -- margin is
        ignored in that case (_corridor_stair_fits doesn't take one).

        Returns (x, y, footprint_w, footprint_l, rotation) or None if no
        orientation/position combination fits anywhere."""
        orientations = list(STAIR_EXIT_ROTATION.items())
        random.shuffle(orientations)

        if center_x is not None:
            max_radius = max(self.w, self.l)
            candidates = []
            for radius in range(max_radius):
                ring = [
                    (center_x + ox - width // 2, center_y + oy - length // 2)
                    for ox in range(-radius, radius + 1)
                    for oy in range(-radius, radius + 1)
                    if max(abs(ox), abs(oy)) == radius
                ]
                random.shuffle(ring)
                candidates.extend(ring)
                if len(candidates) >= 250:
                    break
        else:
            candidates = [
                (random.randint(0, self.w - 1), random.randint(0, self.l - 1))
                for _ in range(150)
            ]

        for direction, rotation in orientations:
            dx, _dy = direction
            fw, fl = (length, width) if dx != 0 else (width, length)
            for x, y in candidates:
                if corridor_mode:
                    fits = self._corridor_stair_fits(x, y, fw, fl, z) and \
                           self._corridor_stair_fits(x, y, fw, fl, z + 1)
                else:
                    fits = self._room_fits(x, y, fw, fl, z, margin=margin) and \
                           self._room_fits(x, y, fw, fl, z + 1, margin=margin)
                # never over the entrance or the exit: the stairwell's hole or steps would swallow the marker
                if fits and not any(x <= mx < x + fw and y <= my < y + fl and mz in (z, z + 1) for mx, my, mz in (self.start, self.end)):
                    return x, y, fw, fl, rotation
        return None

    def _carve_stair_room(self, x, y, fw, fl, rotation, z, bend=None):
        """Reserves the fw x fl rectangle as a proper enclosed room on BOTH
        z and z+1 -- this is what makes the wall pass clean: every cell in
        the footprint is walkable on both floors, so walls only ever form at
        the rectangle's true outer edge, never as a special case around the
        stair itself.

        The stair runs the full footprint length along one center
        row/column (still bordered by walkable floor on either side, which
        doubles as the walkway around the stairwell); the level above gets a
        fixed 2-tile-wide, 1-tile-deep opening directly above the stair's
        top step -- sized independently of the room so it always reads as a
        stairwell hole rather than swallowing the whole upper floor. The
        rest of that upper footprint is ordinary floor, i.e. the upper level
        is a real room that already accommodates the stairwell below it,
        not a corridor punching an isolated hole into whatever was there.

        bend, if given (90 / -90 / 180, see _carve_bent_stair_path), tries
        a bent climb -- two straight segments through one landing -- INSIDE
        this same reserved rectangle instead of one straight run. Falls
        back to the ordinary straight run automatically (this method
        always successfully carves SOME valid stair) if the bent path
        doesn't fit -- see _carve_bent_stair_path's own docstring.

        Returns (lower_room, upper_room) dicts, in the same shape as
        self.rooms entries, so the caller can corridor-connect each into its
        level's existing room network."""
        dx, dy = DIRECTION_FOR_ROTATION.get(rotation, (0, 1))
        travel_along_x = dx != 0
        size_perp, size_along = (fl, fw) if travel_along_x else (fw, fl)

        # along_idx must walk in the SAME sense as (dx, dy) -- i.e. along_idx
        # 0 is always the entry (bottom of the climb) and size_along-1 is
        # always the exit (top of the climb, where the hole below goes) --
        # not just "increasing world coordinate". _build_stair_mesh rotates
        # its local climb axis to point along (dx, dy) from the run's start
        # cell, so for the two rotations where dx/dy is negative, a naive
        # always-increasing mapping would put the stair's physical low end
        # at along_idx=size_along-1 instead of 0, stranding the hole at the
        # entrance while the stairs themselves climb away from it.
        forward = dx > 0 or dy > 0

        def world_xy(perp_idx, along_idx):
            a = along_idx if forward else (size_along - 1 - along_idx)
            if travel_along_x:
                return (x + a, y + perp_idx)
            return (x + perp_idx, y + a)

        stair_perp_idx = size_perp // 2
        walk_perp_idx = 0 if stair_perp_idx != 0 else size_perp - 1

        lower_id = len(self.rooms)
        for perp_idx in range(size_perp):
            for along_idx in range(size_along):
                wx, wy = world_xy(perp_idx, along_idx)
                self.grid[wx][wy][z] = TILE_FLOOR
                self.room_id[wx][wy][z] = lower_id
        lwx, lwy = world_xy(walk_perp_idx, 0)
        lower_room = {'x': x, 'y': y, 'z': z, 'w': fw, 'l': fl, 'cx': lwx, 'cy': lwy}
        self.rooms.append(lower_room)
        self._rooms_by_level.setdefault(z, []).append(lower_room)

        upper_id = len(self.rooms)
        for perp_idx in range(size_perp):
            for along_idx in range(size_along):
                wx, wy = world_xy(perp_idx, along_idx)
                self.grid[wx][wy][z + 1] = TILE_FLOOR
                self.room_id[wx][wy][z + 1] = upper_id
        uwx, uwy = world_xy(walk_perp_idx, size_along - 1)
        upper_room = {'x': x, 'y': y, 'z': z + 1, 'w': fw, 'l': fl, 'cx': uwx, 'cy': uwy}
        self.rooms.append(upper_room)
        self._rooms_by_level.setdefault(z + 1, []).append(upper_room)

        if bend and self._carve_bent_stair_path(x, y, fw, fl, rotation, bend, z):
            return lower_room, upper_room

        # Leave a 1-tile walkable buffer before the first step and after the
        # last one, so the stair itself never occupies the room's full
        # length. Without this, the physical stair mesh (which spans
        # exactly the tiles it's carved into) touches the room's boundary
        # wall directly at both ends -- the top step visibly clips through
        # the far wall, and a corridor arriving at the entry lands the
        # player straight onto the first step with no flat ground to land
        # on. Degrades to no buffer (old behavior) only when the room is
        # too short along the climb axis to spare the tiles (e.g. the
        # absolute-minimum 2x2 emergency fallback).
        entry_offset = 1 if size_along >= 3 else 0
        climb_len = size_along - 2 * entry_offset

        run_id = self._next_stair_run_id
        self._next_stair_run_id += 1
        for i in range(climb_len):
            wx, wy = world_xy(stair_perp_idx, entry_offset + i)
            self.grid[wx][wy][z] = TILE_STAIR
            self.rotations[wx][wy][z] = rotation
            self.room_id[wx][wy][z] = -1
            self.stair_run_id[wx][wy][z] = run_id

        hole_along = entry_offset + climb_len - 1
        hole_b = stair_perp_idx + 1 if stair_perp_idx + 1 < size_perp else stair_perp_idx - 1
        for perp_idx in {stair_perp_idx, hole_b} & set(range(size_perp)):
            wx, wy = world_xy(perp_idx, hole_along)
            self.floor_openings.add((wx, wy, z + 1))

        return lower_room, upper_room

    def _carve_bent_stair_path(self, x, y, fw, fl, rotation, turn, z):
        """Carves a bent stairwell's climb -- two straight segments joined
        by one flat landing tile -- INSIDE the already-fully-floored fw x
        fl rectangle _carve_stair_room just reserved, rather than needing
        any non-rectangular room reservation of its own. Every tile outside
        the two climb segments and the landing is already ordinary walkable
        floor from that same reservation, so no separate walkway logic is
        needed here either -- exactly the same principle a straight run's
        own "the other lanes are already floor" already relies on.

        turn is the second segment's direction change relative to the
        first, in degrees: 90 (turns left), -90 (turns right), or 180
        (reverses -- offset sideways into a second parallel lane, since
        reversing straight back from the landing would walk directly
        through the first segment's own already-carved tiles; see
        BENT_STAIR_LANE_OFFSET).

        Every touched cell is bounds-checked against the reserved
        rectangle before anything is carved -- if the bent path would step
        outside it (a real possibility for a modestly-sized footprint,
        especially a 180-degree turn's offset second lane), this carves
        NOTHING and returns False, so the caller falls back to an ordinary
        straight run instead. All-or-nothing by design: a half-carved bent
        path would leave a real gap in what's supposed to be a continuous
        climb.

        The landing's own world-Z sits proportionally between this level's
        floor and the next, matching how far along the TOTAL climb (both
        segments combined) the first segment alone covers -- baked directly
        into cell_z_offset, the same mechanism WFC_Level_Solver.
        _apply_continuous_elevation already uses for elevated rooms, so
        Walls/Doors pick up the landing's correct height with no changes of
        their own. Safe to write here (rather than only from that pass):
        stairwell rooms are appended to self.rooms AFTER
        _apply_continuous_elevation's own snapshot of eligible room
        indices, so that pass never touches or overwrites this."""
        dx1, dy1 = DIRECTION_FOR_ROTATION.get(rotation, (0, 1))
        px, py = -dy1, dx1  # 90 degrees CCW from segment 1's own direction

        if turn == 180:
            dx2, dy2 = -dx1, -dy1
            shift_x, shift_y = px * BENT_STAIR_LANE_OFFSET, py * BENT_STAIR_LANE_OFFSET
        elif turn == 90:
            dx2, dy2 = px, py
            shift_x, shift_y = 0, 0
        else:  # -90
            dx2, dy2 = -px, -py
            shift_x, shift_y = 0, 0

        travel_along_x = dx1 != 0
        size_perp, size_along = (fl, fw) if travel_along_x else (fw, fl)
        forward = dx1 > 0 or dy1 > 0
        stair_perp_idx = size_perp // 2

        def world_xy(perp_idx, along_idx):
            a = along_idx if forward else (size_along - 1 - along_idx)
            if travel_along_x:
                return (x + a, y + perp_idx)
            return (x + perp_idx, y + a)

        entry_offset = 1 if size_along >= 3 else 0
        usable = size_along - 2 * entry_offset
        if usable < 3:
            return False  # not enough room along the climb axis for 2 segments + a landing
        climb1_len = usable // 2
        climb2_len = usable - climb1_len - 1  # usable minus climb1 minus the landing tile itself
        if climb1_len < 1 or climb2_len < 1:
            return False

        start_x, start_y = world_xy(stair_perp_idx, entry_offset)
        seg1_cells = [(start_x + dx1 * i, start_y + dy1 * i) for i in range(climb1_len)]
        landing_cell = (start_x + dx1 * climb1_len, start_y + dy1 * climb1_len)
        if turn == 180:
            seg2_start = (landing_cell[0] + shift_x, landing_cell[1] + shift_y)
        else:
            seg2_start = (landing_cell[0] + dx2, landing_cell[1] + dy2)
        seg2_cells = [(seg2_start[0] + dx2 * i, seg2_start[1] + dy2 * i) for i in range(climb2_len)]

        all_cells = seg1_cells + [landing_cell] + seg2_cells
        if not all(x <= cx < x + fw and y <= cy < y + fl for cx, cy in all_cells):
            return False  # bent path steps outside the reserved rectangle

        # Segment 1 is centered on its own perpendicular axis by
        # construction (stair_perp_idx = size_perp // 2), so it always has
        # a walkway tile free on both sides within the rectangle -- the
        # same guarantee a straight run gets for free. Segment 2's
        # perpendicular axis is the ORIGINAL along-axis, and its position
        # on that axis is just wherever the landing happened to land
        # (entry_offset + climb1_len), which has no such guarantee. If a
        # segment 2 tread ends up flush against the rectangle's own edge,
        # the wall built along that edge lands right on top of the tread
        # instead of past it. Bail out to a straight run instead of
        # carving a bent path that overlaps a wall.
        def _has_perp_buffer(cx, cy, ddx, ddy):
            pdx, pdy = -ddy, ddx
            return all(
                x <= cx + s * pdx < x + fw and y <= cy + s * pdy < y + fl
                for s in (1, -1)
            )

        if not all(_has_perp_buffer(cx, cy, dx1, dy1) for cx, cy in seg1_cells):
            return False
        if not all(_has_perp_buffer(cx, cy, dx2, dy2) for cx, cy in seg2_cells):
            return False

        rotation2 = STAIR_EXIT_ROTATION.get((dx2, dy2), rotation)
        run_id = self._next_stair_run_id
        self._next_stair_run_id += 1

        for cx, cy in seg1_cells:
            self.grid[cx][cy][z] = TILE_STAIR
            self.rotations[cx][cy][z] = rotation
            self.room_id[cx][cy][z] = -1
            self.stair_run_id[cx][cy][z] = run_id
            self.stair_segment_index[cx][cy][z] = 0

        lx, ly = landing_cell
        self.stair_landings.add((lx, ly, z))
        self.room_id[lx][ly][z] = -1
        self.cell_z_offset[lx][ly][z] = self.level_height * climb1_len / (climb1_len + climb2_len)

        for cx, cy in seg2_cells:
            self.grid[cx][cy][z] = TILE_STAIR
            self.rotations[cx][cy][z] = rotation2
            self.room_id[cx][cy][z] = -1
            self.stair_run_id[cx][cy][z] = run_id
            self.stair_segment_index[cx][cy][z] = 1

        # Ceiling opening spans segment 2's own final tile (directly above
        # the last actual step -- without this the climb dead-ends into a
        # solid ceiling) PLUS one adjacent tile for a bit of width, same
        # "stair's own lane + one adjacent lane" shape _carve_stair_room's
        # straight-run hole placement already uses, just relative to
        # segment 2's own travel axis instead of the run's single shared
        # one.
        hole_x, hole_y = seg2_cells[-1]
        self.floor_openings.add((hole_x, hole_y, z + 1))
        hole_px, hole_py = -dy2, dx2
        for ox, oy in ((hole_x + hole_px, hole_y + hole_py), (hole_x - hole_px, hole_y - hole_py)):
            if x <= ox < x + fw and y <= oy < y + fl:
                self.floor_openings.add((ox, oy, z + 1))
                break

        return True

    def _stair_footprint_chain(self, z, center_x, center_y, prefer_bend_size=False):
        """Tries progressively smaller/more permissive stairwell footprints
        around (center_x, center_y) on level z, room-based or
        corridor-based depending on self.corridor_stairs. Returns whatever
        _find_stair_footprint returns: (x, y, fw, fl, rotation), or None
        if nothing fit anywhere.

        Corridor mode needs far fewer fallback tiers than room mode --
        CORRIDOR_STAIR_WIDTH plus margin=0 is already close to the
        cheapest possible placement (no buffered ring, no separate
        walkway), so there's little room left to relax further before
        the length itself has to shrink.

        prefer_bend_size (ignored for Corridor Stairs -- bending is never
        offered there, see _pick_stair_bend) searches for at least
        MIN_BENT_STAIR_ROOM_WIDTH/LENGTH on the FIRST tier instead of the
        plain self.stair_room_width/length, when the caller already knows
        this stairwell is about to attempt a bend -- a bend carved into
        the ordinary (often smaller) default footprint would almost
        always fail its own bounds check and silently fall back to
        straight, which works but wastes the caller's RNG roll finding
        that out. The later fallback tiers still shrink to the ordinary
        MIN_STAIR_ROOM_WIDTH/LENGTH sizes if nothing bigger fits anywhere
        -- at that point a bend genuinely can't be spared, and
        _carve_bent_stair_path's own bounds check falls back to straight
        exactly as it would from any other footprint that turned out too
        small, not a special case here."""
        if self.corridor_stairs:
            return (
                self._find_stair_footprint(
                    z, CORRIDOR_STAIR_WIDTH, self.stair_room_length,
                    center_x=center_x, center_y=center_y, corridor_mode=True,
                ) or self._find_stair_footprint(
                    z, CORRIDOR_STAIR_WIDTH, FALLBACK_STAIR_ROOM_LENGTH,
                    center_x=center_x, center_y=center_y, corridor_mode=True,
                )
            )
        first_width = self.stair_room_width
        first_length = self.stair_room_length
        if prefer_bend_size:
            first_width = max(first_width, MIN_BENT_STAIR_ROOM_WIDTH)
            first_length = max(first_length, MIN_BENT_STAIR_ROOM_LENGTH)
        return (
            self._find_stair_footprint(
                z, first_width, first_length,
                center_x=center_x, center_y=center_y,
            ) or self._find_stair_footprint(
                z, MIN_STAIR_ROOM_WIDTH, MIN_STAIR_ROOM_LENGTH,
                center_x=center_x, center_y=center_y,
            ) or self._find_stair_footprint(
                z, MIN_STAIR_ROOM_WIDTH, FALLBACK_STAIR_ROOM_LENGTH,
                center_x=center_x, center_y=center_y,
            ) or self._find_stair_footprint(
                # Last try before giving up on this connection entirely:
                # same minimal footprint (still gives the stair its own
                # internal buffer via _carve_stair_room's entry_offset),
                # but margin=0 lets the stairwell room sit flush against
                # a neighbor instead of needing a full empty ring around
                # it. In dense layouts that empty ring is often what's
                # actually unavailable -- allowing a shared wall here
                # avoids falling all the way to the bufferless
                # single-tile emergency stair in _ensure_connectivity,
                # which is what visibly clips into/opens straight at a
                # wall.
                z, MIN_STAIR_ROOM_WIDTH, FALLBACK_STAIR_ROOM_LENGTH,
                center_x=center_x, center_y=center_y, margin=0,
            )
        )

    def _connect_room_to_point(self, from_x, from_y, to_x, to_y, z):
        """Corridor-connects (from_x, from_y) to (to_x, to_y) at level z --
        a straight L-shaped corridor for every room_shape except Cave,
        where a target-biased tunnel walk (see _carve_cave_tunnel) keeps
        the organic look instead of cutting one dead-straight line across
        open cave air. A stairwell's footprint search routinely lands far
        from the chamber it's meant to serve on a Cave floor -- chambers
        are densely surrounded by their own tunnels, leaving little open
        space nearby, so the search has to range much further out to find
        any at all -- so this needs exactly the same treatment
        _carve_cave_floors already gives the exit corner. The walk is only
        biased, not guaranteed to land exactly on the target, so a short
        straight bridge closes whatever's left; it's a no-op whenever the
        walk actually arrived."""
        if self.room_shape == 'CAVE':
            wx, wy = self._carve_cave_tunnel(from_x, from_y, z, target=(to_x, to_y))
            if (wx, wy) != (to_x, to_y):
                self._carve_corridor(wx, wy, to_x, to_y, z)
        else:
            self._carve_corridor(from_x, from_y, to_x, to_y, z)

    def _pick_stair_bend(self):
        """Rolls whether the NEXT stairwell placed should bend, and if so,
        by how much -- see stair_bend_chance's own __init__ comment. Never
        offered for Corridor Stairs (self.corridor_stairs) -- a 1-wide
        footprint has no room for a second lane or a landing, so
        _carve_bent_stair_path's own bounds check would just reject it
        anyway; skipped here instead so a Corridor Stairs level doesn't
        waste an RNG roll on something guaranteed to fall back to
        straight every time."""
        if self.corridor_stairs or random.random() >= self.stair_bend_chance:
            return None
        if self.stair_bend_style == 'L':
            return random.choice((90, -90))
        if self.stair_bend_style == 'U':
            return 180
        return random.choice((90, -90, 180))

    def _connect_levels_with_stairs(self):
        # Cap how many rooms per level actually get their own stair down --
        # one per room floods a big map with stairs; the level's own corridor
        # network (already fully connected via MST) means every room stays
        # reachable through however few stairs actually get placed.
        for z in range(self.h - 1):
            # Snapshot before the loop: _carve_stair_room appends new
            # stairwell rooms to these same level buckets as it runs, and
            # those shouldn't feed back in as more stairs to connect this
            # pass.
            lower_rooms = list(self._rooms_by_level.get(z, []))
            upper_rooms = list(self._rooms_by_level.get(z + 1, []))
            if not lower_rooms or not upper_rooms:
                continue

            if len(upper_rooms) > self.stairs_per_level:
                chosen_rooms = random.sample(upper_rooms, self.stairs_per_level)
            else:
                chosen_rooms = upper_rooms

            for upper in chosen_rooms:
                lower = min(lower_rooms, key=lambda lo: self._manhattan(lo, upper))

                # Decided BEFORE the footprint search, not after, so a
                # stairwell that's about to attempt a bend can search for
                # a large-enough footprint in the first place -- see
                # _stair_footprint_chain's own prefer_bend_size comment.
                bend = self._pick_stair_bend()
                placement = self._stair_footprint_chain(
                    z, upper['cx'], upper['cy'], prefer_bend_size=bool(bend),
                )
                if placement is None:
                    continue  # no room anywhere for a stairwell -- skip this connection

                x, y, fw, fl, rotation = placement
                lower_room, upper_room = self._carve_stair_room(x, y, fw, fl, rotation, z, bend=bend)
                self._connect_room_to_point(lower['cx'], lower['cy'], lower_room['cx'], lower_room['cy'], z)
                self._connect_room_to_point(upper['cx'], upper['cy'], upper_room['cx'], upper_room['cy'], z + 1)

    def _wire_entrance_and_exit(self):
        sx, sy, sz = self.start
        ex, ey, ez = self.end

        # Stamp as Floor for now (Entrance/Exit IDs are applied at the very
        # end of solve()) so wall propagation and BFS treat them as ordinary
        # walkable cells while corridors get carved into them.
        if self.grid[sx][sy][sz] == TILE_AIR:
            self.grid[sx][sy][sz] = TILE_FLOOR
        if self.grid[ex][ey][ez] == TILE_AIR:
            self.grid[ex][ey][ez] = TILE_FLOOR

        start_rooms = self._rooms_by_level.get(sz, [])
        end_rooms = self._rooms_by_level.get(ez, [])

        if start_rooms:
            nearest = min(start_rooms, key=lambda r: abs(r['cx'] - sx) + abs(r['cy'] - sy))
            self._carve_corridor(sx, sy, nearest['cx'], nearest['cy'], sz)
        if end_rooms:
            nearest = min(end_rooms, key=lambda r: abs(r['cx'] - ex) + abs(r['cy'] - ey))
            self._carve_corridor(ex, ey, nearest['cx'], nearest['cy'], ez)

    def _would_expose_stair_side(self, x, y, z):
        """True if turning (x, y, z) into Floor would open an unwalled side
        of an adjacent 1-wide (Corridor Stairs) run. Checks all 4
        neighbors; for any neighbor that's a TILE_STAIR cell, (x, y) is
        only safe if it's on that stair's TRAVEL axis (its front/back --
        exactly where a corridor is meant to attach). Any other neighbor
        of a stair cell is its PERPENDICULAR side, which a 1-wide corridor
        stair has no walkway or wall buffer for by design -- carving real
        floor there removes the wall that's supposed to enclose it,
        letting a player step onto the stairs from the side.

        Used by every corridor-carving path (_carve_corridor,
        _carve_cave_tunnel), not just Cave mode's own machinery: a plain
        RECT/ROUND floor using Corridor Stairs can hit this too, it's just
        far rarer there (corridors are sparse, so a stairwell's nearby
        empty space is unlikely to already border one) than on a Cave
        floor (chambers are densely surrounded by their own tunnels)."""
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = x + dx, y + dy
            if not self.in_bounds(nx, ny, z) or self.grid[nx][ny][z] != TILE_STAIR:
                continue
            tdx, tdy = DIRECTION_FOR_ROTATION.get(self.rotations[nx][ny][z], (0, 1))
            if (x, y) in ((nx + tdx, ny + tdy), (nx - tdx, ny - tdy)):
                continue  # travel-axis neighbor -- legitimate entry/exit
            return True
        return False

    def _carve_corridor(self, x0, y0, x1, y1, z):
        """L-shaped Manhattan corridor of Floor tiles at a fixed Z level.

        Deliberately does NOT apply _would_expose_stair_side here the way
        _carve_cave_tunnel does: this is a straight line with no alternate
        routing, used in places where connectivity must not be allowed to
        fail (bridging a gap to a just-placed stairwell, MST room
        corridors, _ensure_connectivity's repair pass) -- skipping one
        cell mid-path would leave a real hole in what's supposed to be an
        unbroken corridor, trading a rare cosmetic stair-side exposure for
        a guaranteed-worse disconnected floor. _carve_cave_tunnel's own
        guard (it can just try a different direction instead of skipping a
        step) already covers the large majority of this case -- see its
        docstring and _corridor_stair_fits for the placement-time half of
        the fix."""
        path = self._route_round(x0, y0, x1, y1, z)
        if path is not None:
            for px, py in path:
                if self.grid[px][py][z] == TILE_AIR:
                    self.grid[px][py][z] = TILE_FLOOR
            return
        x, y = x0, y0
        step_x = 1 if x1 >= x0 else -1
        while x != x1:
            if self.in_bounds(x, y, z) and self.grid[x][y][z] == TILE_AIR:
                self.grid[x][y][z] = TILE_FLOOR
            x += step_x
        step_y = 1 if y1 >= y0 else -1
        while y != y1:
            if self.in_bounds(x, y, z) and self.grid[x][y][z] == TILE_AIR:
                self.grid[x][y][z] = TILE_FLOOR
            y += step_y

    def _route_round(self, x0, y0, x1, y1, z):
        """Cells of a corridor that respects the Round rooms of level z: inside a round room's rectangle it may only run along the two middle
        lines, so it always arrives square on the middle of a side. None when the level has no such room (the plain L corridor then) or no
        route exists. Prefers few turns and keeps off stairs."""
        boxes = [self.rooms[i] for i in self.ported_rooms if i < len(self.rooms) and self.rooms[i]['z'] == z]
        stairs = self._stair_directions(z)
        holes = {c for c in self.floor_openings if c[2] == z}
        if not boxes and not stairs and not holes:
            return None
        inside = {}
        for r in boxes:
            for xi in range(r['x'], r['x'] + r['w']):
                for yi in range(r['y'], r['y'] + r['l']):
                    inside[(xi, yi)] = r

        def passable(a, b):
            for c in (a, b):
                r = inside.get(c)
                if r is None:
                    continue
                other = b if c == a else a
                if not ((c[0] == r['cx'] and other[0] == c[0]) or (c[1] == r['cy'] and other[1] == c[1])):
                    return False
            return True
        beside = set()                      # cells touching a round room's floor away from its doorway middles: the ring closes that edge
        for r in boxes:
            for xi, yi in inside:
                if inside[(xi, yi)] is not r or self.room_id[xi][yi][z] < 0:
                    continue
                for dx, dy in HORIZONTAL_NEIGHBORS:
                    nb = (xi + dx, yi + dy)
                    if nb not in inside and not ((dy == 0 and yi == r['cy']) or (dx == 0 and xi == r['cx'])):
                        beside.add(nb)
        start, goal = (x0, y0), (x1, y1)
        best, prev = {(start, None): 0.0}, {}
        todo = [(0.0, 0, start, None)]
        tick = 0
        while todo:
            cost, _, cell, came = heapq.heappop(todo)
            if cell == goal:
                path, key = [], (cell, came)
                while key is not None:
                    path.append(key[0])
                    key = prev.get(key)
                return path[::-1]
            if cost > best[(cell, came)]:
                continue
            for d in HORIZONTAL_NEIGHBORS:
                nb = (cell[0] + d[0], cell[1] + d[1])
                if not self.in_bounds(nb[0], nb[1], z) or not passable(cell, nb):
                    continue
                if not can_step((cell[0], cell[1], z), (nb[0], nb[1], z), stairs, holes, self.stair_landings):
                    continue
                step = 1.0 + (1.5 if came is not None and d != came else 0.0)
                if nb in beside:
                    step += 500.0
                if self.grid[nb[0]][nb[1]][z] == TILE_STAIR:
                    step += 100.0
                elif self.grid[nb[0]][nb[1]][z] == TILE_AIR and self._would_expose_stair_side(nb[0], nb[1], z):
                    step += 50.0
                if cost + step < best.get((nb, d), 1e18):
                    best[(nb, d)], prev[(nb, d)] = cost + step, (cell, came)
                    tick += 1
                    heapq.heappush(todo, (cost + step, tick, nb, d))
        return None

    # -- connectivity (BFS) + repair -------------------------------------------
    def _stair_directions(self, z):
        """(x, y, z) -> (dx, dy) for the stair cells of level z."""
        return {(x, y, z): DIRECTION_FOR_ROTATION.get(self.rotations[x][y][z], (0, 1))
                for x in range(self.w) for y in range(self.l) if self.grid[x][y][z] == TILE_STAIR}

    def _climbs(self, s):
        """The cell on the level above that the stair cell s leads to, or None when its run goes on."""
        x, y, z = s
        dx, dy = DIRECTION_FOR_ROTATION.get(self.rotations[x][y][z], (0, 1))
        ax, ay = x + dx, y + dy
        if not self.in_bounds(ax, ay, z + 1) or self.grid[ax][ay][z] == TILE_STAIR or (ax, ay, z) in self.stair_landings:
            return None
        top = (ax, ay, z + 1)
        return top if self.grid[ax][ay][z + 1] in WALKABLE and top not in self.floor_openings else None

    def _neighbors(self, cell):
        x, y, z = cell
        stairs = {}
        for nx, ny in [(x, y)] + [(x + dx, y + dy) for dx, dy in HORIZONTAL_NEIGHBORS]:
            if self.in_bounds(nx, ny, z) and self.grid[nx][ny][z] == TILE_STAIR:
                stairs[(nx, ny, z)] = DIRECTION_FOR_ROTATION.get(self.rotations[nx][ny][z], (0, 1))
        for dx, dy in HORIZONTAL_NEIGHBORS:
            nx, ny = x + dx, y + dy
            if self.in_bounds(nx, ny, z) and self.grid[nx][ny][z] in WALKABLE \
                    and can_step(cell, (nx, ny, z), stairs, self.floor_openings, self.stair_landings):
                yield (nx, ny, z)
        if cell in stairs:                                  # up from the last stair of a run
            top = self._climbs(cell)
            if top is not None:
                yield top
        for dx, dy in HORIZONTAL_NEIGHBORS:                 # and back down to it
            below = (x + dx, y + dy, z - 1)
            if self.in_bounds(*below) and self.grid[below[0]][below[1]][below[2]] == TILE_STAIR and self._climbs(below) == cell:
                yield below

    def _bfs_reachable(self, start, goal):
        if self.grid[start[0]][start[1]][start[2]] not in WALKABLE:
            return False
        visited = {start}
        queue = deque([start])
        while queue:
            cell = queue.popleft()
            if cell == goal:
                return True
            for nxt in self._neighbors(cell):
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)
        return False

    def _ensure_connectivity(self):
        if self._bfs_reachable(self.start, self.end):
            return

        # Repair pass: climb one Z level at a time from the entrance,
        # placing a stairwell as close as possible to wherever we actually
        # are, until we reach the exit's Z, then corridor straight into the
        # exit. Each iteration's search is centered on the CURRENT (x, y) --
        # not the exit's fixed corner -- otherwise every level's repair
        # stair converges on the exact same (x, y) column and each new
        # single-tile fallback overwrites the previous one's landing floor,
        # stacking unrelated stairs on top of each other with no landing
        # between them.
        x, y, z = self.start
        ex, ey, ez = self.end

        while z != ez:
            next_z = z + 1  # start.z is always 0 and end.z is always h-1, so z only climbs

            placement = self._stair_footprint_chain(z, x, y)
            if placement is not None:
                px, py, fw, fl, rotation = placement
                lower_room, upper_room = self._carve_stair_room(px, py, fw, fl, rotation, z)
                self._carve_corridor(x, y, lower_room['cx'], lower_room['cy'], z)
                x, y = upper_room['cx'], upper_room['cy']
                others = [r for r in self._rooms_by_level.get(next_z, []) if r is not upper_room]
                if others:                       # join the new landing to the rest of that floor, not a pocket of its own
                    near = min(others, key=lambda r: self._manhattan(r, upper_room))
                    self._connect_room_to_point(near['cx'], near['cy'], x, y, next_z)
            else:
                # Absolute last resort: a single steep tile with no
                # enclosing room, guaranteeing a path exists even if there's
                # truly no free space anywhere for a proper stairwell.
                #
                # Placed at the nearest genuinely EMPTY (TILE_AIR) cell,
                # never on (x, y) itself or a cell that already belongs to
                # some other room/corridor if avoidable. Checking only the
                # 4 immediate neighbors wasn't enough: whenever ALL of them
                # already belonged to an existing room (a very plausible
                # coincidence near a busy map corner), it fell through to
                # overwriting (x, y) or a neighbor that was already claimed
                # floor -- hijacking a tile out of an unrelated room with no
                # buffer around it, the exact wall-clipping symptom this was
                # meant to avoid. A growing ring search finds real empty
                # space much more often; only if the entire level truly has
                # no Air cell left does it fall back to (x, y).
                tx, ty = x, y
                found = False
                for radius in range(1, max(self.w, self.l) + 1):
                    ring = [
                        (x + ox, y + oy)
                        for ox in range(-radius, radius + 1)
                        for oy in range(-radius, radius + 1)
                        if max(abs(ox), abs(oy)) == radius
                    ]
                    random.shuffle(ring)
                    for nx, ny in ring:
                        near_round = any(r['z'] in (z, next_z) and r['x'] - 1 <= nx <= r['x'] + r['w'] and r['y'] - 1 <= ny <= r['y'] + r['l']
                                         for r in (self.rooms[i] for i in self.ported_rooms))     # never up into (or against) a Round room
                        marker = (nx, ny) in (self.start[:2], self.end[:2])
                        if self.in_bounds(nx, ny, z) and self.grid[nx][ny][z] == TILE_AIR and not near_round and not marker:
                            tx, ty = nx, ny
                            found = True
                            break
                    if found:
                        break
                if (tx, ty) != (x, y):
                    self._carve_corridor(x, y, tx, ty, z)

                # Orient the mesh to face back toward wherever it's actually
                # walked in from -- found by checking (tx, ty)'s own
                # cardinal neighbors post-corridor, NOT the raw (tx - x,
                # ty - y) placement delta. That delta can be diagonal (the
                # ring search above scans 8-connected rings, and a diagonal
                # jump isn't one of the 4 keys in STAIR_EXIT_ROTATION), and
                # even when x/y are orthogonal, _carve_corridor's own
                # L-shaped path can approach from a different side than the
                # straight-line delta implies. A fixed rotation regardless
                # of the real approach side is what made most of these
                # stairs visually unreachable (the ramp facing away from
                # its only connected neighbor).
                fallback_rotation = 0.0
                for ndx, ndy in HORIZONTAL_NEIGHBORS:
                    nnx, nny = tx + ndx, ty + ndy
                    if self.in_bounds(nnx, nny, z) and self.grid[nnx][nny][z] in WALKABLE:
                        fallback_rotation = STAIR_EXIT_ROTATION.get((-ndx, -ndy), 0.0)
                        break

                if self.grid[tx][ty][next_z] == TILE_AIR:
                    self.grid[tx][ty][next_z] = TILE_FLOOR
                self.grid[tx][ty][z] = TILE_STAIR
                self.rotations[tx][ty][z] = fallback_rotation
                self.stair_run_id[tx][ty][z] = self._next_stair_run_id
                self._next_stair_run_id += 1
                self.floor_openings.add((tx, ty, next_z))
                x, y = tx, ty

            z = next_z

        self._carve_corridor(x, y, ex, ey, z)

    # -- continuous room elevation (see DEVELOPMENT.md) -------------------------
    def _apply_continuous_elevation(self):
        """Middle-ground version of "true continuous room elevation": the
        grid, BFS connectivity, room-fit/carve and stairs are all already
        finished by the time this runs -- this only decides, per eligible
        room, a world-Z offset to render its floor at, and fills in
        self.cell_z_offset for that room's footprint plus EVERY doorway's
        corridor run leading to it, so the slope actually interpolates down
        to flat ground at each one instead of leaving a cliff.

        A room with N doorways needs all N ramped -- any doorway left flat
        would meet the room's raised/lowered floor as a cliff right there.
        So a room only gets elevated if EVERY one of its doorways can grow
        a usable ramp (see _room_elevation_paths); if even one can't, the
        whole room stays flat rather than partially ramping it.

        Only self.rooms[:self._scattered_room_count] are eligible --
        stairwell rooms (appended later, always at higher indices) keep
        their flat floor, since their geometry (floor_openings, the stair
        mesh itself) assumes it."""
        if self.elevation_chance <= 0.0 or self.elevation_range <= 0.0:
            return

        max_slope = math.radians(self.max_ramp_slope_deg)
        claimed = set()  # cells already spent on some room's ramp

        for room_index in range(self._scattered_room_count):
            if random.random() > self.elevation_chance:
                continue

            room = self.rooms[room_index]
            z = room['z']
            footprint = [
                (xi, yi)
                for xi in range(room['x'], room['x'] + room['w'])
                for yi in range(room['y'], room['y'] + room['l'])
                if self.room_id[xi][yi][z] == room_index
            ]
            footprint_set = set(footprint)
            if not footprint or footprint_set & claimed:
                continue

            paths = self._room_elevation_paths(room_index, z, footprint_set, claimed)
            if paths is None:
                continue  # at least one doorway has no usable ramp -- stay flat

            # One offset for the whole room, so every one of its ramps has
            # to individually satisfy the slope constraint -- the shortest
            # (steepest-constrained) doorway run caps what the room can use.
            max_offset = min(
                (len(path) - 1) * self.tile_size * math.tan(max_slope)
                for path in paths
            )
            if max_offset <= 0.0:
                continue

            raw_offset = random.uniform(-self.elevation_range, self.elevation_range)
            offset = max(-max_offset, min(max_offset, raw_offset))
            if offset == 0.0:
                continue

            for xi, yi in footprint:
                self.cell_z_offset[xi][yi][z] = offset
            for path in paths:
                usable_span = len(path) - 1
                for i, (px, py) in enumerate(path):
                    t = i / usable_span
                    self.cell_z_offset[px][py][z] = offset * (1.0 - t)

            claimed.update(footprint_set)
            for path in paths:
                claimed.update(path)

    def _room_elevation_paths(self, room_index, z, footprint_set, claimed):
        """Finds one ramp-corridor path per doorway of the given room's
        footprint, or None if any doorway can't grow a usable one (in which
        case the caller must leave the whole room flat -- see
        _apply_continuous_elevation).

        A "doorway" is one connected cluster of boundary cells (a wide
        corridor mouth is one doorway, not several) -- this matches how
        _build_door_mesh's own merge pass would read the same boundary as
        a single frame, not because this pass renders doors, but because
        treating each boundary cell as its own independent doorway would
        spawn redundant near-parallel ramps for what is really one
        entrance.

        Each path is grown the same conservative way V1 grows its single
        path: walk outward along single-file, room_id == -1 corridor
        cells, stopping at a dead end, a branch, or a cell that is itself
        a doorway into some OTHER room (which would otherwise meet this
        room's sloped floor as an unramped cliff). Cells already spent by
        an EARLIER doorway of this same room (tracked in `reserved`, kept
        separate from the caller's `claimed` until every doorway succeeds)
        or by any other room's ramp are never reused -- a path that runs
        into one simply ends there, same as hitting a dead end."""
        # TILE_FLOOR only (not just WALKABLE) -- a doorway that opens
        # straight onto a stair tile (possible with Corridor Stairs, whose
        # climb cells carry room_id == -1 exactly like an ordinary
        # corridor cell) must never become a ramp's start: the stair mesh
        # is built with its own fixed, offset-ignorant geometry, so
        # treating one as sloped floor would desync it from the render.
        thresholds = set()
        for xi, yi in footprint_set:
            for dx, dy in HORIZONTAL_NEIGHBORS:
                nx, ny = xi + dx, yi + dy
                if (nx, ny) in footprint_set:
                    continue
                if self.in_bounds(nx, ny, z) and self.grid[nx][ny][z] == TILE_FLOOR:
                    thresholds.add((nx, ny))
        if not thresholds:
            return None  # no doorway opens onto plain floor -- e.g. straight into a stair tile

        # Cluster adjacent threshold cells into doorway groups (connected
        # components over cardinal adjacency), then pick one deterministic
        # representative start cell per doorway.
        remaining = set(thresholds)
        starts = []
        while remaining:
            seed = min(remaining)
            stack = [seed]
            group = set()
            while stack:
                cell = stack.pop()
                if cell in group:
                    continue
                group.add(cell)
                remaining.discard(cell)
                cx, cy = cell
                for dx, dy in HORIZONTAL_NEIGHBORS:
                    nb = (cx + dx, cy + dy)
                    if nb in remaining:
                        stack.append(nb)
            starts.append(min(group))

        reserved = set()  # cells this room's own earlier doorway paths already used

        def is_clean(cell, own_path_visited):
            """A ramp cell must not touch (even diagonally-adjacent via a
            cardinal step) any OTHER room, any stair tile (Corridor
            Stairs' climb cells carry room_id == -1 too, but their mesh is
            built with fixed, offset-ignorant geometry -- meeting one
            head-on would desync it from a sloped floor beside it), or any
            cell already spent by ANY ramp -- this room's own earlier
            doorway included -- since two independently-interpolated ramps
            can pass a legal slope each on its own and still clash where
            they run side by side without ever sharing a cell.
            own_path_visited exempts the CURRENT path's own prior cells,
            which are of course adjacent to whatever comes next in that
            same, single interpolation."""
            cx, cy = cell
            for dx, dy in HORIZONTAL_NEIGHBORS:
                ax, ay = cx + dx, cy + dy
                if (ax, ay) in footprint_set or (ax, ay) in own_path_visited:
                    continue
                if not self.in_bounds(ax, ay, z):
                    continue
                neighbor_tile = self.grid[ax][ay][z]
                if neighbor_tile == TILE_STAIR:
                    return False
                if neighbor_tile not in WALKABLE:
                    continue
                if self.room_id[ax][ay][z] not in (-1, room_index):
                    return False
                if (ax, ay) in claimed or (ax, ay) in reserved:
                    return False
            return True

        paths = []
        for start in starts:
            if start in claimed or start in reserved or not is_clean(start, {start}):
                return None
            path = [start]
            visited = {start}
            current = start
            while True:
                candidates = [
                    (nx, ny)
                    for dx, dy in HORIZONTAL_NEIGHBORS
                    for nx, ny in [(current[0] + dx, current[1] + dy)]
                    if (nx, ny) not in visited
                    and (nx, ny) not in footprint_set
                    and (nx, ny) not in claimed
                    and (nx, ny) not in reserved
                    and self.in_bounds(nx, ny, z)
                    and self.room_id[nx][ny][z] == -1
                    and self.grid[nx][ny][z] == TILE_FLOOR
                    and is_clean((nx, ny), visited | {(nx, ny)})
                ]
                if len(candidates) != 1:
                    break
                current = candidates[0]
                visited.add(current)
                path.append(current)

            if len(path) < 2:
                return None  # this doorway has no usable run -- bail for the whole room
            paths.append(path)
            reserved.update(path)

        return paths
