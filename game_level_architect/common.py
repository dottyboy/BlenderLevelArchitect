"""Shared constants and small helpers."""

import math


# ==============================================================================
# 0. SHARED CONSTANTS
# ==============================================================================
# Tile IDs baked into the "tile_id" point attribute and consumed by the GN graph.
TILE_AIR = 0


TILE_FLOOR = 1


TILE_WALL = 2  # reserved: walls are now a derived silhouette (see section 2b), not a solver tile


TILE_STAIR = 3


TILE_ENTRANCE = 4


TILE_EXIT = 5


WALKABLE = {TILE_FLOOR, TILE_STAIR, TILE_ENTRANCE, TILE_EXIT}


# Object names, shared between the blueprint operator and the wall operator
# (the latter reads the former's mesh data directly).
BLUEPRINT_OBJECT_NAME = "Procedural_Level_Blueprint"


ROUND_FLOOR_OBJECT_NAME = "Procedural_Level_RoundFloors"


WALLS_OBJECT_NAME = "Procedural_Level_Walls"


WALLS_ROUND_OBJECT_NAME = "Procedural_Level_RoundWalls"


WINDOWS_OBJECT_NAME = "Procedural_Level_Windows"


STAIRS_OBJECT_NAME = "Procedural_Level_Stairs"


DOORS_OBJECT_NAME = "Procedural_Level_Doors"


DOORS_ROUND_OBJECT_NAME = "Procedural_Level_RoundDoors"


# Panels are named f"{DOORS_OBJECT_NAME}_Panel_{i:03d}" (see
# _build_door_panels), which _remove_objects_by_prefix(DOORS_OBJECT_NAME)
# already cleans up on regeneration -- it matches base_name + "_...".
DOOR_PANELS_COLLECTION_NAME = "Procedural Level Door Panels"


PROPS_TORCH_OBJECT_NAME = "Procedural_Level_Torches"


PROPS_DECORATION_OBJECT_NAME = "Procedural_Level_Decoration"


PROPS_LIGHT_NAME_PREFIX = "Procedural_Level_Light"


PROPS_COLLECTION_NAME = "Procedural Level Props"


PROPS_TORCH_COLLECTION_NAME = "Procedural Level Props - Torches"


PROPS_LIGHT_COLLECTION_NAME = "Procedural Level Props - Lights"


PROPS_DECORATION_COLLECTION_NAME = "Procedural Level Props - Decoration"


BLUEPRINT_SPLIT_COLLECTION_NAME = "Procedural Level Blueprint (Split)"


# Prefix for the collection OBJECT_OT_FreezeForTextureWork creates each time
# it runs (one new collection per freeze, named f"{FROZEN_COLLECTION_PREFIX}
# - Seed{n}", disambiguated with a trailing " (2)" etc. on a name collision).
FROZEN_COLLECTION_PREFIX = "Frozen"


# The four cardinal horizontal neighbor offsets, used for corridor/BFS moves.
HORIZONTAL_NEIGHBORS = [
    (-1, 0),
    (1, 0),
    (0, -1),
    (0, 1),
]


# Which tile_rotation value makes a stair's ascent (local +Y, per
# _build_stair_mesh) exit toward a given cardinal direction -- the spec's
# four allowed rotation values (0/90/180/270 deg).
STAIR_EXIT_ROTATION = {
    (0, 1): 0.0,
    (-1, 0): 1.5708,
    (0, -1): 3.1415,
    (1, 0): 4.7123,
}


DIRECTION_FOR_ROTATION = {rotation: direction for direction, rotation in STAIR_EXIT_ROTATION.items()}


def _direction_for_rotation(rot, tolerance=0.01):
    """Same lookup as DIRECTION_FOR_ROTATION[rot], but tolerant of the
    value having round-tripped through a baked FLOAT mesh attribute --
    Blender stores those as 32-bit floats, so a rotation written as one
    of the exact Python float64 constants above (e.g. 3.1415) can read
    back as something like 3.1414999961853027. A plain dict lookup
    requires exact equality and silently misses that, falling through to
    the default (0, 1) -- which is exactly wrong, not just imprecise,
    since it picks a real (just different) direction rather than failing
    loudly. This finds the nearest of the 4 known rotations instead, and
    only gives up (returning the (0, 1) default) if nothing is within
    tolerance, i.e. the value is truly unrecognized rather than just
    float32-rounded. Only needed where rotation is ever read back OUT of
    a mesh attribute (_read_stair_runs) -- solver-internal call sites
    pass the exact float64 constant directly and can use
    DIRECTION_FOR_ROTATION's plain dict lookup safely."""
    closest = min(DIRECTION_FOR_ROTATION, key=lambda r: abs(r - rot))
    if abs(closest - rot) > tolerance:
        return (0, 1)
    return DIRECTION_FOR_ROTATION[closest]


# The smallest stairwell room that can still have a 1-tile walkable buffer
# on every side of the stair -- 1 tile of climb-axis buffer before AND
# after the shortest meaningful climb (2 tiles), plus 1 tile of walkway on
# both sides of the (always 1-tile-wide) stair column. Anything smaller
# forces the stair to touch the room's boundary wall directly, which is
# exactly what caused stairs to visibly clip through walls / open into
# thin air -- so this is the floor for every stairwell placement attempt,
# including the last-resort fallback before giving up on a proper room
# entirely (see _find_stair_footprint's callers).
MIN_STAIR_ROOM_WIDTH = 3


MIN_STAIR_ROOM_LENGTH = 4


# The smallest room that still gets a buffer at all -- 1 tile of buffer
# before and after a single-tile climb (1 + 1 + 1 = 3). Tried only after
# MIN_STAIR_ROOM_WIDTH x MIN_STAIR_ROOM_LENGTH fails to fit anywhere, as a
# last attempt at a walled, walkable-around stairwell before falling all
# the way back to a bare single tile with no room reserved around it at
# all -- which is what let stairs land in the middle of an ordinary 1-tile
# corridor with nowhere to walk around them.
FALLBACK_STAIR_ROOM_LENGTH = 3


# Width of a "corridor stair" (see WFC_Level_Solver.corridor_stairs) -- no
# separate walkway beside the climb, so it reserves only the single column
# it actually climbs through, same as an ordinary 1-tile-wide corridor.
# _carve_stair_room already degrades correctly at width 1 (walk_perp_idx
# and stair_perp_idx collapse to the same index, and the ceiling opening
# shrinks from 2 tiles to 1), so this is a placement-search choice, not a
# separate code path.
CORRIDOR_STAIR_WIDTH = 1


# Minimum room footprint a BENT stairwell (see WFC_Level_Solver.
# stair_bend_chance / _carve_bent_stair_path) is attempted against --
# needs more room along the climb axis than a straight run (two climb
# segments plus a landing tile, not one), and more room across it for a
# 'U' turn's second lane (see BENT_STAIR_LANE_OFFSET). Larger than the
# plain MIN_STAIR_ROOM_WIDTH/LENGTH on purpose: _carve_bent_stair_path
# already bounds-checks every cell it would carve and falls back to an
# ordinary straight run if the bent path doesn't fit, so these are a
# search-time head start toward footprints likely to actually succeed,
# not a hard requirement enforced anywhere else.
MIN_BENT_STAIR_ROOM_WIDTH = 5


MIN_BENT_STAIR_ROOM_LENGTH = 5


# How many tiles apart a 'U' turn's two parallel lanes sit -- reversing
# straight back from the landing would walk directly through the first
# segment's own already-carved tiles, so the second segment starts offset
# sideways by this many tiles instead, the real "dog-leg" shape.
BENT_STAIR_LANE_OFFSET = 2


def _set_prop(node, prop_name, value):
    """Best-effort setattr for node properties whose enum identifiers can drift
    between Blender versions (this addon targets an unreleased 5.2 API surface).
    Failing softly here means one renamed enum doesn't crash the whole generator."""
    try:
        setattr(node, prop_name, value)
    except (AttributeError, TypeError) as exc:
        print(f"[Level Architect] Could not set {node.bl_idname}.{prop_name} = {value!r}: {exc}")


def _set_input(node, socket_name, value):
    try:
        node.inputs[socket_name].default_value = value
    except (KeyError, TypeError, ValueError) as exc:
        print(f"[Level Architect] Could not set input '{socket_name}' on {node.bl_idname}: {exc}")


def _fine_level_height(scene):
    """The physical height (meters) of ONE sub-level slice, vs.
    wfc_level_height (the height of one whole logical floor). Split levels
    subdivide a floor into wfc_sub_levels_per_floor internal Z-slices, each
    this tall -- every place that positions/measures geometry along Z
    (vertex export, wall/stair mesh building, the GN modifier's Isometric
    Mode culling) uses THIS value, never wfc_level_height directly, so a
    sub_levels_per_floor of 1 (the default) reproduces the original
    single-slice-per-floor behavior exactly."""
    return scene.wfc_level_height / max(1, scene.wfc_sub_levels_per_floor)


# ==============================================================================
# 7. ROUND TOWER (brick-textured shell + real hard-surface details)
# ==============================================================================
# A round room / tower is NOT modelled brick by brick (a 9 m tower needs ~1400
# bricks, ~8 000 vertices, and still reads ragged). Instead:
#   * the wall is a smooth cylindrical shell (outer + inner skin) carrying a
#     procedural brick albedo + normal map -- bricks, joints and per-brick
#     variation cost zero geometry;
#   * everything that defines the SILHOUETTE stays real geometry: door/window
#     openings are cut into the shell (round arch, lancet-free rect slits) with
#     reveals, and framed with voussoir/jamb blocks; plinth, cornice and
#     battlements are wedge blocks; scattered proud stones break up the surface.
# Brick Detail picks how much of the second group is built (Low/Medium/High).
# All maths is plain Python (no Geometry Nodes), baked, and exports to glTF
# like every other part of the addon. See DEVELOPMENT.md section 2 (0.27.0).
TOWER_OBJECT_NAME = "Procedural_Level_Tower"


TOWER_LIGHT_PREFIX = "Procedural_Level_LanternLight"


INTERIOR_PROPS_OBJECT_NAME = "Procedural_Level_InteriorProps"   # tower storeys' furniture (not a TOWER_OBJECT_NAME prefix)


HALL_PROPS_OBJECT_NAME = "Procedural_Level_HallProps"           # the castle keep's furniture


TOWER_TAU = 2.0 * math.pi


TOWER_TILE_W = 2.4


CASTLE_OBJECT_NAME = "Procedural_Level_Castle"
