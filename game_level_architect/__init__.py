# Game Architect -- procedural levels, worlds, models and animation libraries for games, in Blender
# Copyright (C) 2026 Ivica Sršan
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later
bl_info = {
    "name": "Game Architect",
    "author": "Ivica Sršan",
    "version": (0, 68, 0),
    "blender": (4, 2, 0),
    "location": "View3D > Sidebar > Game Architect Tab",
    "description": "Procedural levels, worlds, characters, vehicles, items and animation libraries for games.",
    "category": "3D View",
    "warning": "Early testing release -- feedback welcome",
    "license": "GPL-3.0-or-later",
}

import importlib
import sys

# Drop submodules left over from an earlier load, so an updated zip takes effect without a restart.
for _name in [n for n in sys.modules if n.startswith(__name__ + ".")]:
    del sys.modules[_name]

import bpy
from bpy.props import (
    BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty,
    IntProperty, StringProperty,
)

from .common import MIN_STAIR_ROOM_LENGTH, MIN_STAIR_ROOM_WIDTH
from .styles import BRICK_COLOR_ITEMS
from .plan_format import PLAN_BIOMES, PLAN_STYLES
from .ui import (
    WFC_FloorProfile, _update_door_height, _update_level_height, _update_sub_levels_per_floor,
    _update_wall_height, classes,
)
from .modes import register_modes, unregister_modes

_MODULES = (
    "common",
    "solver",
    "geonodes",
    "materials",
    "styles",
    "masonry",
    "scene",
    "meshes",
    "blueprint",
    "level_ops",
    "structures",
    "plan_format",
    "plan_buildings",
    "water",
    "cities",
    "rock_city",
    "floor_plan",
    "tilemap",
    "world",
    "terrain",
    "plan_build",
    "plan_ops",
    "gameplay",
    "game_ready",
    "export",
    "animations",
    "model_textures",
    "humanoid",
    "vehicles",
    "items",
    "ui",
    "modes",
)
# Shared state that changes while building: read through the module that owns it, never copied.
_SHARED_STATE = {"_ACTIVE_SKIN": "styles", "_INK_PAPER": "styles", "_INK_IMAGES": "styles"}

# Every name stays reachable on the package itself (tests and tools use it).
for _name in _MODULES:
    _module = importlib.import_module("." + _name, __name__)
    globals().update({k: v for k, v in vars(_module).items() if not k.startswith("__") and k not in _SHARED_STATE and k != "bl_info"})


def __getattr__(name):
    if name in _SHARED_STATE:
        return getattr(sys.modules[__name__ + "." + _SHARED_STATE[name]], name)
    raise AttributeError(name)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.Scene.wfc_width = IntProperty(name="Width", default=10, min=5, max=50)
    bpy.types.Scene.wfc_length = IntProperty(name="Length", default=10, min=5, max=50)
    bpy.types.Scene.wfc_height = IntProperty(name="Height", default=3, min=1, max=10)
    bpy.types.Scene.wfc_seed = IntProperty(
        name="Seed", default=0, min=0, max=999_999,
        description="Random seed for this generation -- with Random Seed off, the same "
                    "seed plus the same settings always reproduces the identical layout"
    )
    bpy.types.Scene.wfc_random_seed = BoolProperty(
        name="Random Seed", default=True,
        description="Pick a fresh random seed every time Generate Blueprint runs. "
                    "Disable to keep reusing the Seed value above"
    )
    bpy.types.Scene.wfc_rooms_min = IntProperty(name="Min Rooms", default=10, min=1, max=200)
    bpy.types.Scene.wfc_rooms_max = IntProperty(name="Max Rooms", default=30, min=1, max=200)
    bpy.types.Scene.wfc_room_size_min = IntProperty(name="Min Room Size", default=2, min=1, max=20)
    bpy.types.Scene.wfc_room_size_max = IntProperty(name="Max Room Size", default=4, min=1, max=20)
    bpy.types.Scene.wfc_room_shape = EnumProperty(
        name="Room Shape",
        items=[
            ('RECT', "Rectangular", "Classic rectangular rooms"),
            ('ROUND', "Round", "Circular/oval rooms -- a real merged n-gon floor disc and a "
                                "matching wall ring hug the actual shape"),
            ('MIXED', "Mixed", "Randomly rectangular or round, chosen per room"),
            ('CAVE', "Cave", "Every floor becomes one organic connected network of winding "
                              "tunnels and round chambers instead of discrete rooms joined by "
                              "straight corridors. Reuses Min/Max Rooms as the chamber count and "
                              "Min/Max Room Size as chamber size. Pairs well with Corridor Stairs"),
        ],
        default='RECT',
    )
    bpy.types.Scene.wfc_room_shape_sides = IntProperty(
        name="Room Shape Sides", default=16, min=3, max=32,
        description="Sides of a Round room's floor disc and wall ring -- 3=triangle, 4=square, "
                    "higher=smoother circle. Only affects rooms resolved to Round (including via "
                    "Mixed and Cave)",
    )
    bpy.types.Scene.wfc_floor_profiles = CollectionProperty(type=WFC_FloorProfile)
    bpy.types.Scene.wfc_floor_profiles_active_index = IntProperty(default=0)
    bpy.types.Scene.wfc_sub_levels_per_floor = IntProperty(
        name="Sub-Levels per Floor", default=1, min=1, max=4,
        description="Subdivide each floor into this many internal height slices so some rooms "
                    "can sit raised or lowered relative to the rest of their floor (split-level), "
                    "still connected by the normal stairwell system. 1 = off, every room on a "
                    "floor sits at the same height. Raising this shrinks the headroom available "
                    "to each slice (Level Height / Sub-Levels) -- Level Height grows to compensate "
                    "automatically so Wall Height and Door Height still fit without clipping into "
                    "the slice above",
        update=_update_sub_levels_per_floor,
    )
    bpy.types.Scene.wfc_split_level_chance = FloatProperty(
        name="Split-Level Chance", default=0.3, min=0.0, max=1.0, subtype='FACTOR',
        description="Only used when Sub-Levels per Floor > 1: chance a given room is placed on "
                    "a raised/lowered slice of its floor instead of the floor's base height"
    )
    bpy.types.Scene.wfc_elevation_chance = FloatProperty(
        name="Elevation Chance", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
        description="Chance a single-doorway room's floor gets a smooth continuous height offset "
                    "instead of sitting flush with its floor -- 0 = off (default, no change from "
                    "before this existed). Only rooms with exactly one doorway and enough corridor "
                    "run leading to it are eligible; others are skipped automatically"
    )
    bpy.types.Scene.wfc_elevation_range = FloatProperty(
        name="Elevation Range (m)", default=0.0, min=0.0, max=3.0, unit='LENGTH',
        description="Maximum world-space height an eligible room's floor can be raised or lowered "
                    "by. The actual offset is clamped further by Max Ramp Angle and however much "
                    "corridor run is actually available to slope down over"
    )
    bpy.types.Scene.wfc_max_ramp_slope = FloatProperty(
        name="Max Ramp Angle (deg)", default=30.0, min=5.0, max=60.0,
        description="Steepest slope a continuous-elevation connector is allowed to use -- an "
                    "eligible room's offset is clamped down to whatever fits this angle over its "
                    "available corridor run, so a short run always yields a gentler rise, never a "
                    "cliff"
    )
    bpy.types.Scene.wfc_stairs_per_level = IntProperty(
        name="Stairs per Level Transition", default=3, min=1, max=50,
        description="How many stairs connect each pair of adjacent Z-slices -- including "
                    "split-level transitions within the same floor, not just between floors. "
                    "Raise this for bigger maps"
    )
    bpy.types.Scene.wfc_stair_room_width = IntProperty(
        name="Stair Room Width", default=3, min=MIN_STAIR_ROOM_WIDTH, max=8,
        description="Tiles across each stairwell room, perpendicular to the climb -- "
                    "3 is the minimum that still leaves a walkway on both sides of the stair"
    )
    bpy.types.Scene.wfc_stair_room_length = IntProperty(
        name="Stair Room Length", default=4, min=MIN_STAIR_ROOM_LENGTH, max=12,
        description="Tiles along each stairwell room, in the direction of the climb -- longer is a gentler "
                    "slope; 4 is the minimum that still leaves a landing before and after the steps. Also "
                    "used as the climb length for Corridor Stairs"
    )
    bpy.types.Scene.wfc_corridor_stairs = BoolProperty(
        name="Corridor Stairs", default=False,
        description="Place stairs as a flush 1-tile-wide strip directly in the corridor network "
                    "instead of a whole buffered stairwell room -- no separate walkway beside the "
                    "climb, but far cheaper on space, so dense layouts should hit the emergency "
                    "bufferless fallback much less often. Stair Room Width is ignored in this mode"
    )
    bpy.types.Scene.wfc_tile_size = FloatProperty(
        name="Tile Size", default=4.0, min=0.5, max=20.0, unit='LENGTH',
        description="Physical size (in meters) of one grid cell / primitive, in X/Y"
    )
    bpy.types.Scene.wfc_level_height = FloatProperty(
        name="Level Height", default=4.0, min=1.0, max=20.0, unit='LENGTH',
        description="Vertical distance (in meters) between floor levels/stories. Shrinking this "
                    "below what Wall Height or Door Height needs (that height x Sub-Levels per "
                    "Floor) reduces them automatically so walls/doors don't clip into the slice "
                    "above",
        update=_update_level_height,
    )
    bpy.types.Scene.wfc_floor_thickness = FloatProperty(
        name="Floor Thickness", default=0.0, min=0.0, max=0.5, unit='LENGTH',
        description="0 = flat plane (merged by distance), otherwise a solid slab"
    )
    bpy.types.Scene.wfc_add_ceiling = BoolProperty(
        name="Add Ceiling", default=False,
        description="Add a ceiling slab above every walkable tile, so no room ever opens onto "
                    "empty space/world background overhead -- needed for a proper FPS view. Live "
                    "GN toggle (no regeneration needed), and automatically hidden by Isometric "
                    "Mode's existing top-down culling, so dollhouse-style editing still works "
                    "with it left on"
    )
    bpy.types.Scene.wfc_ceiling_thickness = FloatProperty(
        name="Ceiling Thickness", default=0.1, min=0.0, max=0.5, unit='LENGTH',
        description="Only visible when Add Ceiling is on -- 0 = flat plane (merged by distance), "
                    "otherwise a solid slab"
    )
    bpy.types.Scene.wfc_style = EnumProperty(
        name="Style",
        items=[
            ('0', "Dungeon", "Strict modular grids"),
            ('1', "Cave", "Organic rock layouts"),
            ('2', "Open Area", "Flat layout with barriers"),
        ],
        default='0',
    )
    bpy.types.Scene.wfc_iso_mode = BoolProperty(name="Isometric Mode", default=False)
    bpy.types.Scene.wfc_color_rooms = BoolProperty(
        name="Color Rooms/Corridors", default=True,
        description="Tint room floors differently from corridor floors"
    )
    bpy.types.Scene.wfc_simple_materials = BoolProperty(
        name="Simple Viewport Colors", default=True,
        description=(
            "Skip the procedural style shaders and use flat Viewport Display "
            "colors instead -- light grey for corridors/structure, a random "
            "color per room. Fast and clear for modeling/layout work"
        )
    )
    bpy.types.Scene.wfc_wall_height = FloatProperty(
        name="Wall Height", default=4.0, min=0.0, max=40.0, unit='LENGTH',
        description="How tall the generated walls stand above each level's floor -- capped to "
                    "Level Height / Sub-Levels per Floor, since anything taller would clip into "
                    "the slice above; Level Height grows automatically to fit instead, up to its "
                    "own max",
        update=_update_wall_height,
    )
    bpy.types.Scene.wfc_wall_thickness = FloatProperty(
        name="Wall Thickness", default=0.3, min=0.0, max=2.0, unit='LENGTH',
        description="How thick the generated walls are"
    )
    bpy.types.Scene.wfc_wall_cap_top = BoolProperty(
        name="Cap Top", default=False,
        description="Keep a ceiling cap at the top of each wall run instead of leaving it open"
    )
    bpy.types.Scene.wfc_wall_grouping = EnumProperty(
        name="Wall Grouping",
        items=[
            ('SINGLE', "Single Object", "One combined walls object for the whole building"),
            ('PER_FLOOR', "Per Floor", "One walls object per logical floor -- easier to isolate or hide a floor"),
        ],
        default='SINGLE',
    )
    bpy.types.Scene.wfc_wall_corner_rounding = BoolProperty(
        name="Round Corners", default=False,
        description="Add a live Bevel modifier to the wall object(s) that rounds every sharp "
                    "vertical edge -- genuine building corners, and wall runs ending at a "
                    "doorway/opening jamb alike (edge angle alone can't tell those apart). Also "
                    "rounds the top rim if Cap Top is on. Live/adjustable -- no regeneration "
                    "needed to change the radius"
    )
    bpy.types.Scene.wfc_wall_corner_radius = FloatProperty(
        name="Corner Radius", default=0.1, min=0.01, max=1.0, unit='LENGTH',
        description="Bevel width for Round Corners -- Blender's own Clamp Overlap keeps an "
                    "oversized radius from self-intersecting on a thin wall"
    )
    bpy.types.Scene.wfc_wall_style = EnumProperty(
        name="Wall Style",
        items=[
            ('BOXES', "Boxes", "Plain merged boxes along every exposed edge (default, unchanged)"),
            ('MASONRY', "Masonry", "Brick-textured walls: one smooth textured wall per straight run, dressed-stone "
                                   "caps and window frames, scattered proud stones, optional ruin. Corners overlap "
                                   "and close; doorway jambs get end caps. Ignores Organic Irregularity"),
        ],
        default='BOXES',
        description="How ordinary room/corridor walls are built"
    )
    bpy.types.Scene.wfc_masonry_room_colors = BoolProperty(
        name="Room Brick Colors", default=True,
        description="Masonry walls (ordinary and Round rooms): every room gets its own brick tint (warm ochre, "
                    "slate, moss, rose, umber, sand) so rooms read apart; corridors keep the plain brick. A wall "
                    "run belongs to the room on its inner side. Off = one brick colour everywhere"
    )
    bpy.types.Scene.wfc_wall_ruin = FloatProperty(
        name="Wall Ruin", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
        description="Masonry walls only: how ruined the walls are (jagged stepped tops, breaches). Doorways stay "
                    "passable. 0 = intact"
    )
    bpy.types.Scene.wfc_window_chance = FloatProperty(
        name="Window Chance", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
        description="Chance that each exposed room-wall edge gets a real window opening (cut "
                    "through the wall, with a frame, mullions and a glass pane). Corridors, Round "
                    "rooms and Corridor-Stairs sides are never windowed; windows on one wall are "
                    "kept at least 2 tiles apart. 0 = no windows (default)"
    )
    bpy.types.Scene.wfc_window_width = FloatProperty(
        name="Window Width", default=1.0, min=0.3, max=4.0, unit='LENGTH',
        description="Opening width in meters (clamped to leave 0.1 m of wall each side of a tile)"
    )
    bpy.types.Scene.wfc_window_sill = FloatProperty(
        name="Window Sill", default=1.0, min=0.0, max=5.0, unit='LENGTH',
        description="Height of the window's bottom edge above the floor"
    )
    bpy.types.Scene.wfc_window_height = FloatProperty(
        name="Window Height", default=1.0, min=0.3, max=5.0, unit='LENGTH',
        description="Height of the opening (clamped so a lintel always remains under the wall top)"
    )
    bpy.types.Scene.wfc_round_wall_style = EnumProperty(
        name="Round Room Walls",
        items=[
            ('MASONRY', "Masonry", "Brick-textured smooth ring on the room's rim with real arched/"
                                   "pointed/flat openings exactly where corridors meet it, stone frames "
                                   "and scattered stones (the Round Tower method). Uses Door Style and "
                                   "Door Height; Round rooms then get no separate RoundDoors object"),
            ('CLASSIC', "Classic", "Plain-box n-gon ring (Room Shape Sides) with whole polygon "
                                   "edges left open, plus separate oriented door frames"),
        ],
        default='MASONRY',
        description="How the walls of Round rooms are built"
    )
    bpy.types.Scene.wfc_round_wall_ruin = FloatProperty(
        name="Ruin", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
        description="Masonry Round-room walls only: how ruined they are. Wall tops break down to a "
                    "jagged edge that steps along whole brick courses, deep breaches open up (an arch "
                    "or window whose top fell away becomes a plain gap), and fallen blocks lie against "
                    "the inside of the wall. Doorways stay passable. 0 = intact (default)"
    )
    bpy.types.Scene.wfc_organic_amount = FloatProperty(
        name="Organic Irregularity", default=0.0, min=0.0, max=0.3, unit='LENGTH',
        description="Jitters wall height/thickness, stair tread width, and ramp edges for a "
                    "hand-carved look -- purely cosmetic, never affects which cells are walkable "
                    "or connectivity. 0 = perfectly regular (default)"
    )
    bpy.types.Scene.wfc_uv_tile_size = FloatProperty(
        name="UV Tile Size", default=1.0, min=0.05, max=20.0, unit='LENGTH',
        description="Meters-per-UV-tile used to box-map every baked mesh (walls/doors/stairs/"
                    "ramps/torches/decoration) -- set this to match a tiling texture or trim "
                    "sheet's real-world size so it repeats correctly instead of stretching across "
                    "a whole wall run. Doesn't affect Simple Viewport Colors (flat swatches read "
                    "the same regardless of UV), only materials that actually sample varying "
                    "texture detail across a face"
    )
    bpy.types.Scene.wfc_stair_mesh_style = EnumProperty(
        name="Mesh Style",
        items=[
            ('STAIRS', "Stairs", "Discrete ascending steps"),
            ('RAMP', "Ramp", "One continuous sloped wedge per run, flush with the floor at both "
                              "ends -- suits caves and open terrain better than boxy steps"),
        ],
        default='STAIRS',
    )
    bpy.types.Scene.wfc_stair_steps = IntProperty(
        name="Steps per Tile", default=4, min=2, max=12,
        description="How many ascending step boxes make up each tile of a stair run's length "
                    "(Stairs mesh style only)"
    )
    bpy.types.Scene.wfc_stair_grouping = EnumProperty(
        name="Stair Grouping",
        items=[
            ('PER_FLOOR', "Per Floor", "One stairs object per floor, combining every stair that starts there"),
            ('PER_STAIR', "Per Stair", "One stairs object per individual stairwell -- move/hide/regenerate any one independently"),
        ],
        default='PER_FLOOR',
    )
    bpy.types.Scene.wfc_stair_bend_chance = FloatProperty(
        name="Bend Chance", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
        description="Chance a given stairwell bends through one landing into two straight "
                    "segments instead of climbing in one straight run. 0 = off (default, no "
                    "change from every stairwell before this existed). Only offered for "
                    "room-based stairwells, never Corridor Stairs (no room for a landing) or "
                    "the emergency connectivity-repair fallback"
    )
    bpy.types.Scene.wfc_stair_bend_style = EnumProperty(
        name="Bend Style",
        items=[
            ('RANDOM', "Random", "Each bent stairwell independently rolls L or U"),
            ('L', "L (90°)", "The second segment turns 90 degrees, left or right at random"),
            ('U', "U (180°)", "The second segment reverses into a second parallel lane -- a \"dog-leg\""),
        ],
        default='RANDOM',
    )
    bpy.types.Scene.wfc_door_height = FloatProperty(
        name="Door Height", default=2.2, min=0.5, max=10.0, unit='LENGTH',
        description="Height of each door frame's opening, from floor to the underside of the "
                    "lintel -- capped to Level Height / Sub-Levels per Floor, since anything "
                    "taller would clip into the slice above; Level Height grows automatically to "
                    "fit instead, up to its own max",
        update=_update_door_height,
    )
    bpy.types.Scene.wfc_door_frame_thickness = FloatProperty(
        name="Door Frame Thickness", default=0.15, min=0.02, max=1.0, unit='LENGTH',
        description="How thick the frame's posts and lintel are"
    )
    bpy.types.Scene.wfc_door_grouping = EnumProperty(
        name="Door Grouping",
        items=[
            ('SINGLE', "Single Object", "One combined doors object for the whole building"),
            ('PER_FLOOR', "Per Floor", "One doors object per logical floor"),
        ],
        default='SINGLE',
    )
    bpy.types.Scene.wfc_door_merge_distance = IntProperty(
        name="Merge Distance", default=2, min=0, max=5,
        description="Two doorways facing each other across a corridor this many tiles long or "
                    "shorter collapse into a single door instead of one at each end. 0 = never merge"
    )
    bpy.types.Scene.wfc_door_style = EnumProperty(
        name="Door Style",
        items=[
            ('FLAT', "Flat", "A flat lintel across the top of the frame (default, unchanged)"),
            ('ROUND', "Round", "A rounded (segmental/elliptical) arch replaces the flat lintel"),
            ('POINTED', "Pointed", "A two-centered pointed (Gothic/lancet) arch replaces the flat lintel"),
        ],
        default='FLAT',
        description="Shape of every ORDINARY doorway's top. Entrance and Exit always get their "
                    "own larger, always-arched Gate regardless of this setting, so they stay "
                    "visually distinct from ordinary doors either way"
    )
    bpy.types.Scene.wfc_door_arch_height = FloatProperty(
        name="Arch Height", default=0.6, min=0.1, max=3.0, unit='LENGTH',
        description="How far a Round/Pointed arch rises above the springline (ignored for Flat). "
                    "Also scales the Entrance/Exit Gate's own (larger) arch"
    )
    bpy.types.Scene.wfc_generate_door_panels = BoolProperty(
        name="Generate Door Panels", default=True,
        description="Also build one real swinging panel object per ordinary doorway (never for "
                    "Entrance/Exit gates), hinged on its span_min side -- see _build_door_panels"
    )
    bpy.types.Scene.wfc_upbge_hinge_physics = BoolProperty(
        name="UPBGE Hinge Physics (Experimental)", default=False,
        description="EXPERIMENTAL, off by default: on UPBGE only (silent no-op on stock Blender), "
                    "best-effort adds a RIGID_BODY + HINGE constraint to each door panel so it can "
                    "swing during play. Confirmed working correctly on UPBGE 0.53-alpha, but on "
                    "UPBGE 0.50 the constraint-setup step was unreliable enough to crash Blender "
                    "under repeated regeneration -- see _try_setup_hinge_physics. Whether UPBGE's "
                    "live game runtime actually simulates the constraint in real time, even when "
                    "setup succeeds, was also not verified -- confirm by pressing Start Game and "
                    "pushing a door before relying on this for anything"
    )
    bpy.types.Scene.wfc_torch_chance = FloatProperty(
        name="Torch Chance", default=0.15, min=0.0, max=1.0, subtype='FACTOR',
        description="Chance any given wall-adjacent tile gets a torch, independent of the "
                    "guarantee that every room with a wall gets at least one regardless"
    )
    bpy.types.Scene.wfc_torch_height = FloatProperty(
        name="Torch Height", default=1.6, min=0.2, max=4.0, unit='LENGTH',
        description="Height above the floor a torch's flame sits at"
    )
    bpy.types.Scene.wfc_torch_light_energy = FloatProperty(
        name="Torch Light Energy", default=60.0, min=1.0, max=1000.0,
        description="Power (Watts) of each torch's Point light"
    )
    bpy.types.Scene.wfc_torch_light_color = FloatVectorProperty(
        name="Torch Light Color", subtype='COLOR', size=3, default=(1.0, 0.55, 0.2), min=0.0, max=1.0,
        description="Color of every torch's Point light"
    )
    bpy.types.Scene.wfc_torch_light_radius = FloatProperty(
        name="Torch Light Radius", default=0.25, min=0.01, max=2.0, unit='LENGTH',
        description="Shadow soft size of each torch's Point light -- larger softens shadows"
    )
    bpy.types.Scene.wfc_torch_light_chance = FloatProperty(
        name="Torch Light Chance", default=0.4, min=0.0, max=1.0, subtype='FACTOR',
        description="Chance any given torch also gets a real Point light, independent of Torch "
                    "Chance (which only controls the mesh). Real-time lights are the expensive "
                    "part in a game engine, not the placeholder mesh -- lower this to keep torches "
                    "visually dense while cutting the actual light count. Every room with a torch "
                    "still gets at least one lit torch regardless of this roll"
    )
    bpy.types.Scene.wfc_max_lights = IntProperty(
        name="Max Lights", default=150, min=1, max=2000,
        description="Hard cap on total torch lights generated -- trims the optional ones "
                    "(from Torch Light Chance) first if there are too many; the one guaranteed "
                    "light per room is never trimmed, so an aggressively low cap on a big map "
                    "can still exceed it slightly rather than leave a room dark"
    )
    bpy.types.Scene.wfc_prop_chance = FloatProperty(
        name="Prop Chance", default=0.1, min=0.0, max=1.0, subtype='FACTOR',
        description="Chance any given non-doorway floor tile in a room gets a crate/barrel/cone "
                    "decoration prop"
    )
    bpy.types.Scene.wfc_prop_theme = EnumProperty(
        name="Prop Theme",
        items=[
            ('GENERIC', "Generic", "Crates, barrels and cones (original look)"),
            ('MIXED', "Mixed Rooms", "Each room randomly gets one of the themes below"),
            ('CRYPT', "Crypt", "Coffins, tombs, columns, candle stands"),
            ('LIBRARY', "Library", "Bookshelves along walls, tables, chairs, chests"),
            ('HALL', "Hall", "Tables, chairs, barrels, chests"),
            ('BEDROOM', "Bedroom", "Beds, chests, chairs, bookshelves"),
            ('STORAGE', "Storage", "Crates, barrels, chests"),
        ],
        default='GENERIC',
        description="What kind of furniture decoration props are. Themed props are stacked "
                    "primitives (tables, chairs, bookshelves, coffins, beds...) placed against "
                    "walls or rotated to quarter turns; all in the one decoration mesh"
    )
    bpy.types.Scene.wfc_tower_radius = FloatProperty(
        name="Tower Radius", default=3.0, min=1.5, max=15.0, unit='LENGTH',
        description="Outer radius of the tower"
    )
    bpy.types.Scene.wfc_tower_height = FloatProperty(
        name="Tower Height", default=9.0, min=3.0, max=40.0, unit='LENGTH',
        description="Total height including battlements"
    )
    bpy.types.Scene.wfc_tower_wall = FloatProperty(
        name="Tower Wall Thickness", default=0.55, min=0.2, max=2.0, unit='LENGTH',
        description="Wall thickness; must stay at least 0.3 m under the radius"
    )
    bpy.types.Scene.wfc_tower_detail = EnumProperty(
        name="Brick Detail",
        items=[
            ('LOW', "Low", "Textured shell + openings + plinth/cornice/battlements only. Fewest vertices"),
            ('MEDIUM', "Medium", "Adds dressed-stone door/window frames and scattered proud stones"),
            ('HIGH', "High", "Medium plus many more proud stones for a rougher, more irregular surface"),
        ],
        default='MEDIUM',
        description="How much real geometry is added on top of the brick-textured shell"
    )
    bpy.types.Scene.wfc_tower_battlements = BoolProperty(
        name="Battlements", default=True, description="Crenellated top (merlons with gaps)"
    )
    bpy.types.Scene.wfc_tower_door = BoolProperty(
        name="Arched Door", default=True, description="Round-headed door at ground level"
    )
    bpy.types.Scene.wfc_tower_door_angle = FloatProperty(
        name="Door Angle", default=270.0, min=0.0, max=360.0,
        description="Compass angle of the door around the tower (270 = facing -Y)"
    )
    bpy.types.Scene.wfc_tower_windows = IntProperty(
        name="Windows per Storey", default=2, min=0, max=8,
        description="Slit windows around each 3 m storey (staggered per storey)"
    )
    bpy.types.Scene.wfc_castle_width = FloatProperty(
        name="Castle Width", default=26.0, min=12.0, max=120.0, unit='LENGTH',
        description="East-west distance between the corner tower centres"
    )
    bpy.types.Scene.wfc_castle_depth = FloatProperty(
        name="Castle Depth", default=20.0, min=12.0, max=120.0, unit='LENGTH',
        description="North-south distance between the corner tower centres (the gate is on the south side)"
    )
    bpy.types.Scene.wfc_castle_wall_height = FloatProperty(
        name="Castle Wall Height", default=7.0, min=3.0, max=25.0, unit='LENGTH',
        description="Curtain wall height including battlements"
    )
    bpy.types.Scene.wfc_castle_wall_thickness = FloatProperty(
        name="Castle Wall Thickness", default=1.5, min=0.8, max=2.5, unit='LENGTH',
        description="Curtain wall thickness: the outer 0.5 m is the parapet, the rest is the walkway"
    )
    bpy.types.Scene.wfc_castle_tower_radius = FloatProperty(
        name="Castle Tower Radius", default=3.2, min=2.0, max=8.0, unit='LENGTH',
        description="Outer radius of the four corner towers"
    )
    bpy.types.Scene.wfc_castle_tower_height = FloatProperty(
        name="Castle Tower Height", default=12.0, min=5.0, max=40.0, unit='LENGTH',
        description="Corner tower height (kept at least 3 m above the curtain walls)"
    )
    bpy.types.Scene.wfc_castle_gate = BoolProperty(
        name="Gate", default=True, description="A large arched gate in the middle of the south wall"
    )
    bpy.types.Scene.wfc_castle_keep = BoolProperty(
        name="Keep", default=True, description="A square keep in the courtyard with a door facing the gate"
    )
    bpy.types.Scene.wfc_castle_hall_props = BoolProperty(
        name="Hall Furniture", default=True,
        description="Furnish the keep's hall: a long table with chairs, bookshelves, chests, a bed and candle stands"
    )
    bpy.types.Scene.wfc_castle_ruin = FloatProperty(
        name="Ruin", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
        description="How ruined every part of the castle is (towers, walls, keep). 0 = intact"
    )
    bpy.types.Scene.wfc_tower_brick_color = EnumProperty(
        name="Brick Color", items=BRICK_COLOR_ITEMS, default='PLAIN',
        description="Tint of the tower's bricks (the same tints as Room Brick Colors); Plain = the original brick"
    )
    bpy.types.Scene.wfc_castle_brick_color = EnumProperty(
        name="Brick Color", items=BRICK_COLOR_ITEMS + [('MIXED', "Mixed", "Walls, keep and each tower get their own tint")],
        default='PLAIN',
        description="Tint of the castle's bricks: one tint for everything, or Mixed (walls ochre, keep umber, towers slate/moss/rose/sand)"
    )
    bpy.types.Scene.wfc_tower_ruin = FloatProperty(
        name="Ruin", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
        description="How ruined the tower is: the top breaks down to a jagged edge that steps along "
                    "brick courses, breaches open, an arch or window whose top fell away becomes a "
                    "gap, rubble lies around the base, and floors above the lowest broken wall top "
                    "are gone. Battlements disappear. 0 = intact"
    )
    bpy.types.Scene.wfc_tower_interior = BoolProperty(
        name="Floors + Spiral Stairs", default=True,
        description="Floor slabs every >= 3 m (the top one is the roof platform behind the "
                    "battlements) joined by one full turn of stone spiral stairs per storey, hugging "
                    "the inner wall. Skipped automatically when the inner radius is under 1.6 m"
    )
    bpy.types.Scene.wfc_tower_props = BoolProperty(
        name="Furniture", default=True,
        description="A few pieces of furniture (chests, barrels, crates, a table, a chair, candle stands) on every "
                    "floor of the tower's interior, inside the disc the stair lane leaves free. Needs Floors + "
                    "Spiral Stairs"
    )
    bpy.types.Scene.wfc_tower_lights = BoolProperty(
        name="Lanterns", default=True,
        description="A hanging lantern and a real Point light under every floor of the tower's interior (needs "
                    "Floors + Spiral Stairs). Light strength/colour follow the Props tab's torch settings"
    )
    bpy.types.Scene.wfc_tower_stair_rail = BoolProperty(
        name="Stair Railing", default=True,
        description="A low stone balustrade along the open inner edge of the spiral stairs and round the "
                    "stairwell opening of every floor"
    )
    bpy.types.Scene.wfc_tower_stair_width = FloatProperty(
        name="Stair Width", default=1.0, min=0.7, max=2.0, unit='LENGTH',
        description="Radial width of the spiral stair lane along the inner wall"
    )
    bpy.types.Scene.wfc_debug_params = StringProperty(
        name="Debug Params", default="",
        description="Internal: snapshot of every wfc_* setting as of the most recent Step "
                    "operator run, for the Debug panel's Copy Parameters button. Not meant to be "
                    "edited directly"
    )
    bpy.types.Scene.wfc_export_binary = BoolProperty(
        name="Binary (.glb)", default=True,
        description="On: one self-contained .glb file with textures embedded. Off: a .gltf text "
                    "file plus a separate .bin and a textures folder -- easier to inspect/version, "
                    "but multiple files to keep together"
    )
    bpy.types.Scene.wfc_export_include_lights = BoolProperty(
        name="Include Lights", default=True,
        description="Export the real Point lights placed by Step 5 (Torch Light Chance) as glTF "
                    "punctual lights. Turn off to export geometry only and light the level by "
                    "hand in-engine instead"
    )
    bpy.types.Scene.wfc_plan_shape = EnumProperty(
        name="Shape", items=[('REGULAR', "Regular", "Rectangles and straight street grids"),
                             ('ROUND', "Round", "Circular enclosures and ring-and-spoke streets"),
                             ('ORGANIC', "Organic", "Free-form outlines and winding streets")],
        default='REGULAR', description="Outline and street pattern of new compounds and blocks")
    bpy.types.Scene.wfc_plan_edit_node = StringProperty(
        name="Node", default="", description="Which node of the plan: empty = the plan itself, or a node id such as 'farm' or 'land/hamlet'")
    bpy.types.Scene.wfc_plan_edit_key = StringProperty(
        name="Key", default="", description="'style', 'seed', 'name', 'transform.x' / y / z / rot, or a parameter such as 'biome', 'fence', 'floors', 'scatter'")
    bpy.types.Scene.wfc_plan_edit_value = StringProperty(
        name="Value", default="", description="A number, true/false, a word, or JSON such as [1, 2]")
    bpy.types.Scene.wfc_plan_biome = EnumProperty(
        name="Biome", items=[(k, v["label"], "Ground colours, relief, water and vegetation of a new terrain plan")
                             for k, v in PLAN_BIOMES.items()],
        default='meadow', description="Biome of terrain plans created with the Terrain button")
    bpy.types.Scene.wfc_plan_style = EnumProperty(
        name="Style", items=[(k, v["label"], "Style pack for new plans: wall, trim, roof and wood materials and building proportions")
                             for k, v in PLAN_STYLES.items()] + [('mixed', "Mixed", "Every building gets a random style pack")],
        default='medieval', description="Style pack used by plans created with the buttons below")
    bpy.types.Scene.wfc_plan_paper = EnumProperty(
        name="Paper", items=[('white', "White paper", "Pale grey-white paper"), ('old', "Old paper", "Yellowed, aged paper"),
                             ('grey', "Grey paper", "Greyish paper"), ('cream', "Cream paper", "Warm cream paper")],
        default='white', description="Paper of an ink-style plan: grass and leaves tint it green, water blue, wood brown")
    bpy.types.Scene.wfc_ink_images = BoolProperty(
        name="Image textures", default=False,
        description="Ink materials use tileable pictures (stipple, wave lines, cracks, grain) instead of shaders, so a glTF export carries them")
    bpy.types.Scene.wfc_structure_kind = EnumProperty(
        name="Structure",
        items=[
            ('TOWER', "Tower", "Round tower: brick shell, arched door, windows, spiral stairs", 'MESH_CYLINDER', 0),
            ('CASTLE', "Castle", "Walled castle: corner towers, curtain walls, gate, keep, ruins", 'HOME', 1),
        ],
        default='TOWER',
        description="Which stand-alone structure the Structures tab shows",
    )
    bpy.types.Scene.wfc_active_tab = EnumProperty(
        name="Active Tab",
        items=[
            ('SETUP', "Setup", "Map, seed, rooms, scale, and style settings, plus Step 1: "
                                "Generate Blueprint", 'MESH_CUBE', 0),
            ('WALLS', "Walls", "Wall settings, plus Step 2: Generate Walls", 'MOD_BUILD', 1),
            ('CONNECTIONS', "Stairs & Doors", "Stair and door settings, plus Step 3: Generate "
                                              "Stairs and Step 4: Generate Doors", 'MOD_BEVEL', 2),
            ('PROPS', "Props", "Torch and decoration settings, plus Step 5: Generate Props",
                      'LIGHT', 3),
            ('EXPORT', "Export", "glTF/GLB export, collision mesh and game packages", 'EXPORT', 4),
            ('STRUCTURES', "Structures", "Stand-alone buildings built at the 3D cursor: round "
                                         "tower and walled castle", 'HOME', 5),
        ],
        default='SETUP',
        description="Which step's settings the panel below shows",
    )

    register_modes()



def unregister():
    unregister_modes()
    del bpy.types.Scene.wfc_width
    del bpy.types.Scene.wfc_length
    del bpy.types.Scene.wfc_height
    del bpy.types.Scene.wfc_seed
    del bpy.types.Scene.wfc_random_seed
    del bpy.types.Scene.wfc_rooms_min
    del bpy.types.Scene.wfc_rooms_max
    del bpy.types.Scene.wfc_room_size_min
    del bpy.types.Scene.wfc_room_size_max
    del bpy.types.Scene.wfc_room_shape
    del bpy.types.Scene.wfc_room_shape_sides
    del bpy.types.Scene.wfc_floor_profiles
    del bpy.types.Scene.wfc_floor_profiles_active_index
    del bpy.types.Scene.wfc_sub_levels_per_floor
    del bpy.types.Scene.wfc_split_level_chance
    del bpy.types.Scene.wfc_elevation_chance
    del bpy.types.Scene.wfc_elevation_range
    del bpy.types.Scene.wfc_max_ramp_slope
    del bpy.types.Scene.wfc_stairs_per_level
    del bpy.types.Scene.wfc_stair_room_width
    del bpy.types.Scene.wfc_stair_room_length
    del bpy.types.Scene.wfc_corridor_stairs
    del bpy.types.Scene.wfc_tile_size
    del bpy.types.Scene.wfc_level_height
    del bpy.types.Scene.wfc_floor_thickness
    del bpy.types.Scene.wfc_add_ceiling
    del bpy.types.Scene.wfc_ceiling_thickness
    del bpy.types.Scene.wfc_style
    del bpy.types.Scene.wfc_iso_mode
    del bpy.types.Scene.wfc_color_rooms
    del bpy.types.Scene.wfc_simple_materials
    del bpy.types.Scene.wfc_wall_height
    del bpy.types.Scene.wfc_wall_thickness
    del bpy.types.Scene.wfc_wall_cap_top
    del bpy.types.Scene.wfc_wall_grouping
    del bpy.types.Scene.wfc_wall_corner_rounding
    del bpy.types.Scene.wfc_wall_corner_radius
    del bpy.types.Scene.wfc_wall_style
    del bpy.types.Scene.wfc_masonry_room_colors
    del bpy.types.Scene.wfc_wall_ruin
    del bpy.types.Scene.wfc_window_chance
    del bpy.types.Scene.wfc_window_width
    del bpy.types.Scene.wfc_window_sill
    del bpy.types.Scene.wfc_window_height
    del bpy.types.Scene.wfc_round_wall_style
    del bpy.types.Scene.wfc_round_wall_ruin
    del bpy.types.Scene.wfc_organic_amount
    del bpy.types.Scene.wfc_uv_tile_size
    del bpy.types.Scene.wfc_stair_mesh_style
    del bpy.types.Scene.wfc_stair_steps
    del bpy.types.Scene.wfc_stair_grouping
    del bpy.types.Scene.wfc_stair_bend_chance
    del bpy.types.Scene.wfc_stair_bend_style
    del bpy.types.Scene.wfc_door_height
    del bpy.types.Scene.wfc_door_frame_thickness
    del bpy.types.Scene.wfc_door_grouping
    del bpy.types.Scene.wfc_door_merge_distance
    del bpy.types.Scene.wfc_door_style
    del bpy.types.Scene.wfc_door_arch_height
    del bpy.types.Scene.wfc_generate_door_panels
    del bpy.types.Scene.wfc_upbge_hinge_physics
    del bpy.types.Scene.wfc_torch_chance
    del bpy.types.Scene.wfc_torch_height
    del bpy.types.Scene.wfc_torch_light_energy
    del bpy.types.Scene.wfc_torch_light_color
    del bpy.types.Scene.wfc_torch_light_radius
    del bpy.types.Scene.wfc_torch_light_chance
    del bpy.types.Scene.wfc_max_lights
    del bpy.types.Scene.wfc_prop_chance
    del bpy.types.Scene.wfc_prop_theme
    del bpy.types.Scene.wfc_tower_radius
    del bpy.types.Scene.wfc_tower_height
    del bpy.types.Scene.wfc_tower_wall
    del bpy.types.Scene.wfc_tower_detail
    del bpy.types.Scene.wfc_tower_battlements
    del bpy.types.Scene.wfc_tower_door
    del bpy.types.Scene.wfc_tower_door_angle
    del bpy.types.Scene.wfc_tower_windows
    del bpy.types.Scene.wfc_castle_width
    del bpy.types.Scene.wfc_castle_depth
    del bpy.types.Scene.wfc_castle_wall_height
    del bpy.types.Scene.wfc_castle_wall_thickness
    del bpy.types.Scene.wfc_castle_tower_radius
    del bpy.types.Scene.wfc_castle_tower_height
    del bpy.types.Scene.wfc_castle_gate
    del bpy.types.Scene.wfc_castle_keep
    del bpy.types.Scene.wfc_castle_hall_props
    del bpy.types.Scene.wfc_castle_ruin
    del bpy.types.Scene.wfc_tower_brick_color
    del bpy.types.Scene.wfc_castle_brick_color
    del bpy.types.Scene.wfc_tower_ruin
    del bpy.types.Scene.wfc_tower_interior
    del bpy.types.Scene.wfc_tower_props
    del bpy.types.Scene.wfc_tower_lights
    del bpy.types.Scene.wfc_tower_stair_rail
    del bpy.types.Scene.wfc_tower_stair_width
    del bpy.types.Scene.wfc_debug_params
    del bpy.types.Scene.wfc_export_binary
    del bpy.types.Scene.wfc_export_include_lights
    del bpy.types.Scene.wfc_active_tab
    del bpy.types.Scene.wfc_structure_kind
    del bpy.types.Scene.wfc_plan_style
    del bpy.types.Scene.wfc_plan_paper
    del bpy.types.Scene.wfc_ink_images
    del bpy.types.Scene.wfc_plan_shape
    del bpy.types.Scene.wfc_plan_biome
    del bpy.types.Scene.wfc_plan_edit_node
    del bpy.types.Scene.wfc_plan_edit_key
    del bpy.types.Scene.wfc_plan_edit_value

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
