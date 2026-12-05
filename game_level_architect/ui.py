"""UI helpers, property groups and panels."""

import bpy
from bpy.props import EnumProperty, IntProperty, StringProperty

from .common import (
    BLUEPRINT_OBJECT_NAME, CASTLE_OBJECT_NAME, DOORS_OBJECT_NAME, DOORS_ROUND_OBJECT_NAME,
    PROPS_DECORATION_OBJECT_NAME, PROPS_TORCH_OBJECT_NAME, STAIRS_OBJECT_NAME, WALLS_OBJECT_NAME,
    WALLS_ROUND_OBJECT_NAME, WINDOWS_OBJECT_NAME,
)
from .scene import OBJECT_OT_CopyLevelArchitectParams
from .blueprint import (
    OBJECT_OT_ExportLevelCollisionGLTF, OBJECT_OT_ExportLevelGLTF, OBJECT_OT_FreezeForTextureWork,
    OBJECT_OT_GenerateGameBlueprint, OBJECT_OT_SeparateLevelByFloor,
)
from .level_ops import (
    OBJECT_OT_GenerateLevelDoors, OBJECT_OT_GenerateLevelProps, OBJECT_OT_GenerateLevelStairs,
    OBJECT_OT_GenerateLevelWalls,
)
from .structures import OBJECT_OT_GenerateLevelCastle, OBJECT_OT_GenerateLevelTower
from .plan_format import PlanError, plan_list_ids, plan_read_from_blend, plan_summary
from .plan_ops import (
    OBJECT_OT_ExportTilemapPackage, OBJECT_OT_ExportWorldChunks, OBJECT_OT_InkBlockout,
    OBJECT_OT_PlanBuild, OBJECT_OT_PlanCreate, OBJECT_OT_PlanFreezeLayout, OBJECT_OT_PlanImport,
    OBJECT_OT_PlanImportHouse, OBJECT_OT_PlanImportTilemap, OBJECT_OT_PlanLoad,
    OBJECT_OT_PlanRemove, OBJECT_OT_PlanSave, OBJECT_OT_PlanSetParam,
)
from .export import OBJECT_OT_ExportCastlePackage, OBJECT_OT_ExportGamePackage


def _section(layout, idname, title, icon, default_closed=False):
    """A collapsible section with a native disclosure triangle (Blender's
    UILayout.panel(), added in 4.1) that remembers open/closed state on its
    own -- falls back to a plain always-open box on any Blender build where
    that API isn't available or has a different signature, so the panel
    still renders either way.

    Returns the body layout to draw into, or None if the section is
    currently collapsed -- callers must check before adding widgets."""
    panel_func = getattr(layout, 'panel', None)
    if panel_func is not None:
        try:
            header, body = panel_func(idname, default_closed=default_closed)
            header.label(text=title, icon=icon)
            return body
        except TypeError as exc:
            print(f"[Level Architect] layout.panel() unavailable, using a plain box: {exc}")
    box = layout.box()
    box.label(text=title, icon=icon)
    return box


def _color_swatch(layout, color_icon):
    """A small colored square, purely a visual accent with no function --
    reuses Blender's own built-in collection-color icon set (the same
    swatches used for collection/strip color tags, stable since 2.80)
    rather than shipping or generating custom icon images. Wrapped
    defensively: this is cosmetic only, so if a future Blender build ever
    renames these icons, the addon quietly draws a blank space here
    instead of breaking the whole panel."""
    swatch = layout.row(align=True)
    swatch.scale_x = 0.4
    try:
        swatch.label(text="", icon=color_icon)
    except TypeError as exc:
        print(f"[Level Architect] Could not draw color accent '{color_icon}': {exc}")
        swatch.label(text="")


_STEP_OUTPUT_PREFIXES = {
    1: (BLUEPRINT_OBJECT_NAME,),
    2: (WALLS_OBJECT_NAME, WALLS_ROUND_OBJECT_NAME, WINDOWS_OBJECT_NAME),
    3: (STAIRS_OBJECT_NAME,),
    4: (DOORS_OBJECT_NAME, DOORS_ROUND_OBJECT_NAME),
    5: (PROPS_TORCH_OBJECT_NAME, PROPS_DECORATION_OBJECT_NAME),
}


def _level_step_done(step):
    """True if the objects Step <step> generates are in the file (prefix match, so per-floor
    groupings count too). Pure name check -- cheap enough to run on every panel redraw."""
    prefixes = _STEP_OUTPUT_PREFIXES[step]
    return any(name.startswith(prefixes) for name in bpy.data.objects.keys())


def _step_button(layout, idname, text, icon, color_icon, done=False):
    """One of the 3 main generation buttons -- taller than a normal button
    and paired with a color accent so the actions that actually DO
    something stand out from the settings stacked above them. Always
    drawn at full visibility (never inside a collapsible section), so
    collapsing a step's settings to save space never hides its button."""
    row = layout.row(align=True)
    row.scale_y = 1.4
    _color_swatch(row, color_icon)
    row.operator(idname, text=text, icon='CHECKMARK' if done else icon)


class WFC_FloorProfile(bpy.types.PropertyGroup):
    """One per-floor override breakpoint (see 'Per-Floor Overrides' in the
    Rooms section) -- floor_index is a LOGICAL floor (0-based, same axis as
    the Height field), room_size_min/max and room_shape apply from this
    floor onward until the next breakpoint (room size interpolates
    smoothly between breakpoints, room_shape/style switch at the
    breakpoint since they're not numeric -- see WFC_Level_Solver.
    _room_size_for_floor / _room_shape_for_floor and this file's
    _style_for_logical_floor). An empty list (the default) falls back to
    the flat Rooms-section values everywhere, unchanged from before this
    feature existed. Deliberately no 'Cave' room_shape option here --
    mixing Cave with non-Cave floors in one generation is a separate,
    larger, already-tracked limitation (DEVELOPMENT.md "Cave mode is an
    all-or-nothing setting"), not something this feature attempts."""
    floor_index: IntProperty(name="Floor", min=0, default=0)
    room_size_min: IntProperty(name="Min Size", min=1, max=20, default=2)
    room_size_max: IntProperty(name="Max Size", min=1, max=20, default=4)
    room_shape: EnumProperty(
        name="Shape",
        items=[
            ('RECT', "Rectangular", "Classic rectangular rooms"),
            ('ROUND', "Round", "Circular/oval rooms, approximated on the tile grid"),
            ('MIXED', "Mixed", "Randomly rectangular or round, chosen per room"),
        ],
        default='RECT',
    )
    style: EnumProperty(
        name="Style",
        items=[
            ('0', "Dungeon", "Strict modular grids"),
            ('1', "Cave", "Organic rock layouts"),
            ('2', "Open Area", "Flat layout with barriers"),
        ],
        default='0',
    )


class WFC_UL_FloorProfiles(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, "floor_index", text="Floor")
        row.prop(item, "room_size_min", text="Min")
        row.prop(item, "room_size_max", text="Max")
        row.prop(item, "room_shape", text="")
        row.prop(item, "style", text="")


class OBJECT_OT_FloorProfileAdd(bpy.types.Operator):
    """Adds a new per-floor override breakpoint, seeded from the current
    flat Rooms-section values (and one floor past the highest existing
    breakpoint, or 0 for the first one) so it starts as a no-op until the
    user actually changes something on it."""
    bl_idname = "object.wfc_floor_profile_add"
    bl_label = "Add Floor Override"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        profiles = scene.wfc_floor_profiles
        item = profiles.add()
        item.floor_index = max((p.floor_index for p in profiles[:-1]), default=-1) + 1
        item.room_size_min = min(scene.wfc_room_size_min, scene.wfc_room_size_max)
        item.room_size_max = max(scene.wfc_room_size_min, scene.wfc_room_size_max)
        item.room_shape = scene.wfc_room_shape if scene.wfc_room_shape != 'CAVE' else 'RECT'
        item.style = scene.wfc_style
        scene.wfc_floor_profiles_active_index = len(profiles) - 1
        return {'FINISHED'}


class OBJECT_OT_FloorProfileRemove(bpy.types.Operator):
    bl_idname = "object.wfc_floor_profile_remove"
    bl_label = "Remove Floor Override"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        profiles = scene.wfc_floor_profiles
        index = scene.wfc_floor_profiles_active_index
        if 0 <= index < len(profiles):
            profiles.remove(index)
            scene.wfc_floor_profiles_active_index = min(index, len(profiles) - 1)
        return {'FINISHED'}


PRESETS = {
    'ISOMETRIC': dict(
        # Isometric / top-down: looking down INTO rooms, so no ceiling;
        # moderate size/room count, Mixed shapes for readable variety, a
        # couple of logical floors with light elevation for gentle
        # verticality without needing to look up/down much.
        wfc_width=30, wfc_length=30, wfc_height=2, wfc_rooms_min=15, wfc_rooms_max=25,
        wfc_room_size_min=3, wfc_room_size_max=6, wfc_room_shape='MIXED', wfc_room_shape_sides=12,
        wfc_sub_levels_per_floor=1, wfc_split_level_chance=0.2, wfc_elevation_chance=0.1,
        wfc_elevation_range=0.5, wfc_stairs_per_level=3, wfc_tile_size=2.0, wfc_level_height=3.5,
        wfc_add_ceiling=False, wfc_iso_mode=True, wfc_wall_height=3.0, wfc_wall_thickness=0.25,
        wfc_door_height=2.2, wfc_torch_chance=0.15, wfc_prop_chance=0.12, wfc_organic_amount=0.05,
    ),
    'FPS': dict(
        # FPS / Immersive-Sim: seen from INSIDE, so Add Ceiling is on and
        # Isometric Mode is off; Round rooms read as genuinely interesting
        # geometry walking through them in first-person (unlike a top-down
        # view, where corner-cutting barely registers); more sub-levels/
        # elevation range and more logical floors for real dramatic
        # verticality, taller walls, arched doors.
        wfc_width=26, wfc_length=26, wfc_height=4, wfc_rooms_min=10, wfc_rooms_max=18,
        wfc_room_size_min=4, wfc_room_size_max=8, wfc_room_shape='ROUND', wfc_room_shape_sides=10,
        wfc_sub_levels_per_floor=2, wfc_split_level_chance=0.4, wfc_elevation_chance=0.3,
        wfc_elevation_range=1.5, wfc_stairs_per_level=4, wfc_stair_bend_chance=0.3,
        # Level Height must be >= Sub-Levels per Floor * Wall Height (see
        # the module-level _adjusting_level_geometry cross-consistency
        # system near register()) -- 2 sub-levels * a 4.0m wall needs at
        # least 8.0m of headroom, so this is picked to already satisfy
        # that constraint rather than relying on the auto-grow callback.
        wfc_tile_size=2.2, wfc_level_height=8.0, wfc_add_ceiling=True, wfc_iso_mode=False,
        wfc_wall_height=4.0, wfc_wall_thickness=0.3, wfc_wall_cap_top=True, wfc_door_height=2.4,
        wfc_door_style='ROUND', wfc_torch_chance=0.25, wfc_torch_light_chance=0.6,
        wfc_prop_chance=0.2, wfc_organic_amount=0.1,
    ),
    'ROGUELIKE': dict(
        # Compact Roguelike: small tight Rect rooms, high room count
        # relative to a small map, single floor -- classic dense top-down
        # crawler. Door Merge Distance=0 keeps doorways as many distinct
        # openings rather than merging nearby ones into fewer big gaps;
        # Organic Irregularity off for a clean, deliberate grid look.
        wfc_width=20, wfc_length=20, wfc_height=1, wfc_rooms_min=20, wfc_rooms_max=35,
        wfc_room_size_min=2, wfc_room_size_max=4, wfc_room_shape='RECT', wfc_room_shape_sides=16,
        wfc_sub_levels_per_floor=1, wfc_split_level_chance=0.0, wfc_elevation_chance=0.0,
        wfc_elevation_range=0.0, wfc_stairs_per_level=1, wfc_tile_size=2.0, wfc_level_height=3.0,
        wfc_add_ceiling=False, wfc_iso_mode=True, wfc_wall_height=2.5, wfc_wall_thickness=0.2,
        wfc_door_merge_distance=0, wfc_door_height=2.0, wfc_torch_chance=0.1, wfc_prop_chance=0.15,
        wfc_organic_amount=0.0,
    ),
    'MEGADUNGEON': dict(
        # Megadungeon: large map, big room count, several logical floors
        # grouped Per-Floor (so each story's stairs/walls are easy to
        # isolate on a map this size), Mixed shapes and moderate elevation
        # variety for sprawl rather than any one particular camera style.
        wfc_width=45, wfc_length=45, wfc_height=6, wfc_rooms_min=40, wfc_rooms_max=70,
        wfc_room_size_min=3, wfc_room_size_max=7, wfc_room_shape='MIXED', wfc_room_shape_sides=12,
        wfc_sub_levels_per_floor=2, wfc_split_level_chance=0.3, wfc_elevation_chance=0.15,
        wfc_elevation_range=1.0, wfc_stairs_per_level=6, wfc_stair_grouping='PER_FLOOR',
        # Same headroom constraint as FPS's own preset entry above: 2
        # sub-levels * a 3.5m wall needs at least 7.0m of Level Height.
        wfc_wall_grouping='PER_FLOOR', wfc_tile_size=2.0, wfc_level_height=7.0,
        wfc_add_ceiling=True, wfc_iso_mode=False, wfc_wall_height=3.5, wfc_wall_thickness=0.25,
        wfc_torch_chance=0.15, wfc_prop_chance=0.1, wfc_organic_amount=0.05,
    ),
}


PRESET_LABELS = {
    'ISOMETRIC': "Isometric", 'FPS': "FPS / Immersive-Sim",
    'ROGUELIKE': "Compact Roguelike", 'MEGADUNGEON': "Megadungeon",
}


class OBJECT_OT_ApplyGLAPreset(bpy.types.Operator):
    """Sets every scene property PRESETS[self.preset] names -- does NOT
    generate anything itself, same "one button, one job" precedent every
    other operator here follows (the user still presses Step 1
    afterward). Only ever touches the flat wfc_* scene properties --
    wfc_floor_profiles (Per-Floor Overrides) is left untouched, since an
    empty profile list already falls straight back to those flat values."""
    bl_idname = "object.apply_level_architect_preset"
    bl_label = "Apply Preset"
    bl_description = "Set Width/Rooms/Levels/Walls/etc. to values tuned for a target camera/genre"
    bl_options = {'REGISTER', 'UNDO'}

    preset: StringProperty()

    def execute(self, context):
        settings = PRESETS.get(self.preset)
        if settings is None:
            self.report({'ERROR'}, f"Unknown preset '{self.preset}'.")
            return {'CANCELLED'}
        scene = context.scene
        for key, value in settings.items():
            setattr(scene, key, value)
        self.report({'INFO'}, f"Applied {PRESET_LABELS.get(self.preset, self.preset)} preset.")
        return {'FINISHED'}


class OBJECT_OT_GenerateAllSteps(bpy.types.Operator):
    """Runs Step 1-5 in order with the current settings. Asks first when any step's output is
    already in the file, because regenerating replaces it."""
    bl_idname = "object.generate_all_steps"
    bl_label = "Generate All Steps"
    bl_description = "Run Step 1 to Step 5 in order with the current settings (Blueprint, Walls, Stairs, Doors, Props)"
    bl_options = {'REGISTER', 'UNDO'}

    STEPS = (
        ("object.generate_game_blueprint", "Step 1 (Blueprint)"),
        ("object.generate_level_walls", "Step 2 (Walls)"),
        ("object.generate_level_stairs", "Step 3 (Stairs)"),
        ("object.generate_level_doors", "Step 4 (Doors)"),
        ("object.generate_level_props", "Step 5 (Props)"),
    )

    def invoke(self, context, event):
        existing = [n for n in range(1, 6) if _level_step_done(n)]
        if not existing:
            return self.execute(context)
        message = "Replaces the existing output of step(s) " + ", ".join(str(n) for n in existing) + "."
        wm = context.window_manager
        try:
            return wm.invoke_confirm(self, event, title="Regenerate the whole level?", message=message)
        except TypeError:
            try:
                return wm.invoke_confirm(self, event)
            except (TypeError, AttributeError):
                return wm.invoke_props_dialog(self)

    def execute(self, context):
        for idname, label in self.STEPS:
            group, name = idname.split(".")
            try:
                result = getattr(getattr(bpy.ops, group), name)()
            except RuntimeError as exc:
                self.report({'ERROR'}, f"{label} failed: {exc}")
                return {'CANCELLED'}
            if 'FINISHED' not in result:
                if name == "generate_level_stairs":
                    # A single-floor level has no stair tiles; Step 3 declines, which is not a failure here.
                    self.report({'INFO'}, "No stairs in this level -- skipped Step 3.")
                    continue
                self.report({'ERROR'}, f"{label} did not finish -- stopped there.")
                return {'CANCELLED'}
        self.report({'INFO'}, "Generated all steps.")
        return {'FINISHED'}


class VIEW3D_PT_GameLevelArchitect(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Level Architect'
    bl_label = "Procedural Game Architect"

    def draw(self, context):
        scene = context.scene
        layout = self.layout

        mode = scene.gla_mode
        modes = layout.grid_flow(row_major=True, columns=3, even_columns=True, even_rows=True, align=True)
        modes.prop(scene, "gla_mode", expand=True)
        if not (context.workspace and context.workspace.get("gla_workspace")):
            layout.operator("object.gla_workspace", text="Open Level Architect Workspace", icon='WORKSPACE')
        layout.separator()
        if mode in ('PLANS', 'WORLD', 'ANIM', 'MODELS'):
            return                                           # their sub-panels follow

        if mode == 'LEVEL':
            col = layout.column(align=True)
            col.label(text="Presets")
            preset_items = list(PRESET_LABELS.items())
            for k in range(0, len(preset_items), 2):
                row = col.row(align=True)
                for preset_key, label in preset_items[k:k + 2]:
                    op = row.operator("object.apply_level_architect_preset", text=label)
                    op.preset = preset_key
            layout.separator()

            tabs = layout.grid_flow(row_major=True, columns=2, even_columns=True, even_rows=True, align=True)
            for tab in ('SETUP', 'WALLS', 'CONNECTIONS', 'PROPS'):
                tabs.prop_enum(scene, "wfc_active_tab", tab)
            layout.separator()
        if scene.wfc_active_tab in ('SETUP', 'WALLS', 'CONNECTIONS', 'PROPS'):
            all_row = layout.row(align=True)
            all_row.scale_y = 1.2
            all_row.operator("object.generate_all_steps", text="Generate All Steps", icon='PLAY')
            layout.separator()

        if scene.wfc_active_tab == 'SETUP':
            self._draw_setup_tab(context, layout)
        elif scene.wfc_active_tab == 'WALLS':
            self._draw_walls_tab(context, layout)
        elif scene.wfc_active_tab == 'CONNECTIONS':
            self._draw_connections_tab(context, layout)
        elif scene.wfc_active_tab == 'PROPS':
            self._draw_props_tab(context, layout)
        elif scene.wfc_active_tab == 'EXPORT':
            self._draw_export_tab(context, layout)
        elif scene.wfc_active_tab == 'STRUCTURES':
            self._draw_structures_tab(context, layout)

        layout.separator()
        section = _section(layout, "LA_debug", "Debug: Last Generation Params", 'CONSOLE', default_closed=True)
        if section:
            if scene.wfc_debug_params:
                box = section.box()
                col = box.column(align=True)
                col.scale_y = 0.75
                for line in scene.wfc_debug_params.split("\n"):
                    col.label(text=line)
            else:
                section.label(text="Run a step below to capture its settings here.")
            section.operator("object.copy_level_architect_params", text="Copy Parameters", icon='COPYDOWN')

    def _draw_setup_tab(self, context, layout):
        scene = context.scene

        section = _section(layout, "LA_map", "Map & Seed", 'MESH_GRID')
        if section:
            col = section.column(align=True)
            row = col.row(align=True)
            row.prop(scene, "wfc_width", text="W")
            row.prop(scene, "wfc_length", text="L")
            col.prop(scene, "wfc_height", text="Height (Z)")
            col.separator()
            row = section.row(align=True)
            seed_row = row.row(align=True)
            seed_row.enabled = not scene.wfc_random_seed
            seed_row.prop(scene, "wfc_seed", text="Seed")
            row.prop(scene, "wfc_random_seed", text="", icon='FILE_REFRESH', toggle=True)

        section = _section(layout, "LA_rooms", "Rooms", 'HOME', default_closed=True)
        if section:
            col = section.column(align=True)
            row = col.row(align=True)
            row.prop(scene, "wfc_rooms_min", text="Min")
            row.prop(scene, "wfc_rooms_max", text="Max")
            row = col.row(align=True)
            row.prop(scene, "wfc_room_size_min", text="Min Size")
            row.prop(scene, "wfc_room_size_max", text="Max Size")
            col.prop(scene, "wfc_room_shape", text="Shape")
            col.prop(scene, "wfc_room_shape_sides", text="Shape Sides")
            col.separator()

            overrides_box = section.box()
            overrides_box.label(text="Per-Floor Overrides", icon='NLA_PUSHDOWN')
            if scene.wfc_room_shape == 'CAVE':
                overrides_box.label(
                    text="Ignored while Room Shape is Cave (whole level is Cave).", icon='INFO'
                )
            else:
                overrides_box.label(
                    text="Size/Shape/Style from this floor on -- size blends between rows, "
                         "Shape/Style switch.",
                )
                list_row = overrides_box.row()
                list_row.template_list(
                    "WFC_UL_FloorProfiles", "", scene, "wfc_floor_profiles",
                    scene, "wfc_floor_profiles_active_index", rows=3,
                )
                button_col = list_row.column(align=True)
                button_col.operator("object.wfc_floor_profile_add", text="", icon='ADD')
                button_col.operator("object.wfc_floor_profile_remove", text="", icon='REMOVE')
        section = _section(layout, "LA_floors", "Floors & Elevation", 'SORTSIZE', default_closed=True)
        if section:
            col = section.column(align=True)
            col.prop(scene, "wfc_sub_levels_per_floor", text="Sub-Levels / Floor")
            split_row = col.column(align=True)
            split_row.enabled = scene.wfc_sub_levels_per_floor > 1
            split_row.prop(scene, "wfc_split_level_chance", text="Split-Level Chance")
            col.separator()
            col.prop(scene, "wfc_elevation_chance", text="Elevation Chance")
            elevation_row = col.row(align=True)
            elevation_row.enabled = scene.wfc_elevation_chance > 0.0
            elevation_row.prop(scene, "wfc_elevation_range", text="Range")
            elevation_row.prop(scene, "wfc_max_ramp_slope", text="Max Angle")

        section = _section(layout, "LA_scale_style", "Scale & Style", 'SETTINGS', default_closed=True)
        if section:
            col = section.column(align=True)
            row = col.row(align=True)
            row.prop(scene, "wfc_tile_size", text="Tile (m)")
            row.prop(scene, "wfc_level_height", text="Floor (m)")
            col.prop(scene, "wfc_floor_thickness", text="Floor Thickness (m)")
            col.prop(scene, "wfc_add_ceiling", text="Add Ceiling")
            ceiling_row = col.column(align=True)
            ceiling_row.enabled = scene.wfc_add_ceiling
            ceiling_row.prop(scene, "wfc_ceiling_thickness", text="Ceiling Thickness (m)")
            col.prop(scene, "wfc_organic_amount", text="Organic Irregularity (m)")
            col.separator()
            col.prop(scene, "wfc_simple_materials", text="Simple Viewport Colors")
            style_col = section.column(align=True)
            style_col.enabled = not scene.wfc_simple_materials
            style_col.prop(scene, "wfc_style", text="Visual Style")
            col = section.column(align=True)
            col.prop(scene, "wfc_color_rooms", text="Color Rooms/Corridors")

        section = _section(layout, "LA_setup_advanced", "Advanced", 'PREFERENCES', default_closed=True)
        if section:
            col = section.column(align=True)
            col.prop(scene, "wfc_uv_tile_size", text="UV Tile Size (m)")
            col.prop(scene, "wfc_iso_mode", text="Isometric Mode (Cull Ceilings)")

        layout.separator()
        _step_button(
            layout, "object.generate_game_blueprint", "Step 1: Generate Blueprint",
            'MESH_CUBE', 'COLLECTION_COLOR_05',
            done=_level_step_done(1),
        )
        section = _section(layout, "LA_tools", "Tools", 'TOOL_SETTINGS', default_closed=True)
        if section:
            util_row = section.row(align=True)
            util_row.operator("object.separate_level_by_floor", text="Separate by Floor/Room", icon='MOD_EXPLODE')
            util_row.enabled = context.active_object is not None and context.active_object.type == 'MESH'

            freeze_row = section.row(align=True)
            freeze_row.operator("object.freeze_level_for_texture_work", text="Freeze for Texture Work", icon='LOCKED')
            freeze_row.enabled = bpy.data.objects.get(BLUEPRINT_OBJECT_NAME) is not None

    def _draw_walls_tab(self, context, layout):
        scene = context.scene
        masonry = scene.wfc_wall_style == 'MASONRY'
        round_masonry = scene.wfc_round_wall_style == 'MASONRY'

        section = _section(layout, "LA_wall_shape", "Shape", 'MOD_BUILD')
        if section:
            col = section.column(align=True)
            row = col.row(align=True)
            row.prop(scene, "wfc_wall_height", text="Height")
            row.prop(scene, "wfc_wall_thickness", text="Thick")
            col.prop(scene, "wfc_wall_cap_top", text="Cap Top")
            col.prop(scene, "wfc_wall_grouping", text="Grouping")
            col.separator()
            col.prop(scene, "wfc_wall_corner_rounding", text="Round Corners")
            radius_row = col.row(align=True)
            radius_row.enabled = scene.wfc_wall_corner_rounding
            radius_row.prop(scene, "wfc_wall_corner_radius", text="Radius")

        section = _section(layout, "LA_wall_masonry", "Masonry", 'MOD_WIREFRAME')
        if section:
            col = section.column(align=True)
            col.prop(scene, "wfc_wall_style", text="Wall Style")
            wall_ruin_row = col.row(align=True)
            wall_ruin_row.enabled = masonry
            wall_ruin_row.prop(scene, "wfc_wall_ruin", text="Wall Ruin")
            col.separator()
            col.prop(scene, "wfc_round_wall_style", text="Round Rooms")
            ruin_row = col.row(align=True)
            ruin_row.enabled = round_masonry
            ruin_row.prop(scene, "wfc_round_wall_ruin", text="Ruin")
            col.separator()
            colors_row = col.row(align=True)
            colors_row.enabled = masonry or round_masonry
            colors_row.prop(scene, "wfc_masonry_room_colors", text="Room Brick Colors")

        section = _section(layout, "LA_wall_windows", "Windows", 'MESH_PLANE', default_closed=True)
        if section:
            col = section.column(align=True)
            col.prop(scene, "wfc_window_chance", text="Window Chance")
            win_col = col.column(align=True)
            win_col.enabled = scene.wfc_window_chance > 0.0
            win_col.prop(scene, "wfc_window_width", text="Window Width")
            win_row = win_col.row(align=True)
            win_row.prop(scene, "wfc_window_sill", text="Sill")
            win_row.prop(scene, "wfc_window_height", text="Height")
        layout.separator()
        _step_button(
            layout, "object.generate_level_walls", "Step 2: Generate Walls",
            'MOD_SOLIDIFY', 'COLLECTION_COLOR_08',
            done=_level_step_done(2),
        )

    def _draw_stairs_body(self, context, layout):
        scene = context.scene
        col = layout.column(align=True)
        col.prop(scene, "wfc_stairs_per_level", text="Stairs / Level")
        col.prop(scene, "wfc_corridor_stairs", text="Corridor Stairs")
        row = col.row(align=True)
        width_col = row.column(align=True)
        width_col.enabled = not scene.wfc_corridor_stairs
        width_col.prop(scene, "wfc_stair_room_width", text="Room W")
        row.prop(scene, "wfc_stair_room_length", text="Room L")
        col.separator()
        col.prop(scene, "wfc_stair_mesh_style", text="Mesh Style")
        steps_col = layout.column(align=True)
        steps_col.enabled = scene.wfc_stair_mesh_style == 'STAIRS'
        steps_col.prop(scene, "wfc_stair_steps", text="Steps per Tile")
        col = layout.column(align=True)
        col.prop(scene, "wfc_stair_grouping", text="Grouping")
        col.separator()
        col.prop(scene, "wfc_stair_bend_chance", text="Bend Chance")
        bend_style_row = col.row(align=True)
        bend_style_row.enabled = scene.wfc_stair_bend_chance > 0.0 and not scene.wfc_corridor_stairs
        bend_style_row.prop(scene, "wfc_stair_bend_style", text="Bend Style")
        if scene.wfc_stair_bend_chance > 0.0 and scene.wfc_corridor_stairs:
            col.label(text="Bending needs a room-based stairwell -- ignored with Corridor Stairs on", icon='INFO')

    def _draw_connections_tab(self, context, layout):
        """Stairs and Doors share one tab: both are about the passages between spaces."""
        section = _section(layout, "LA_stairs", "Stairs", 'MOD_BEVEL')
        if section:
            self._draw_stairs_body(context, section)
        _step_button(
            layout, "object.generate_level_stairs", "Step 3: Generate Stairs",
            'TRIA_UP', 'COLLECTION_COLOR_02',
            done=_level_step_done(3),
        )
        layout.separator()
        section = _section(layout, "LA_doors", "Doors", 'MESH_PLANE')
        if section:
            self._draw_doors_body(context, section)
        _step_button(
            layout, "object.generate_level_doors", "Step 4: Generate Doors",
            'MOD_LATTICE', 'COLLECTION_COLOR_06',
            done=_level_step_done(4),
        )

    def _draw_structures_tab(self, context, layout):
        """Tower and Castle share one tab, switched by a Structure selector."""
        scene = context.scene
        layout.row(align=True).prop(scene, "wfc_structure_kind", expand=True)
        layout.separator()
        if scene.wfc_structure_kind == 'CASTLE':
            self._draw_castle_tab(context, layout)
        else:
            self._draw_tower_tab(context, layout)

    def _draw_doors_body(self, context, layout):
        scene = context.scene
        col = layout.column(align=True)
        row = col.row(align=True)
        row.prop(scene, "wfc_door_height", text="Height")
        row.prop(scene, "wfc_door_frame_thickness", text="Thick")
        col.prop(scene, "wfc_door_merge_distance", text="Merge Distance (tiles)")
        col.prop(scene, "wfc_door_grouping", text="Grouping")
        col.separator()
        col.prop(scene, "wfc_door_style", text="Style")
        arch_row = col.row(align=True)
        arch_row.enabled = scene.wfc_door_style != 'FLAT'
        arch_row.prop(scene, "wfc_door_arch_height", text="Arch Height")
        col.separator()
        col.prop(scene, "wfc_generate_door_panels", text="Generate Door Panels")
        section = _section(layout, "LA_door_advanced", "Advanced", 'PREFERENCES', default_closed=True)
        if section:
            hinge_row = section.row(align=True)
            hinge_row.enabled = scene.wfc_generate_door_panels
            hinge_row.prop(scene, "wfc_upbge_hinge_physics", text="UPBGE Hinge Physics (Experimental)")

    def _draw_castle_tab(self, context, layout):
        scene = context.scene
        col = layout.column(align=True)
        row = col.row(align=True)
        row.prop(scene, "wfc_castle_width", text="Width")
        row.prop(scene, "wfc_castle_depth", text="Depth")
        row = col.row(align=True)
        row.prop(scene, "wfc_castle_wall_height", text="Wall Height")
        row.prop(scene, "wfc_castle_wall_thickness", text="Thick")
        row = col.row(align=True)
        row.prop(scene, "wfc_castle_tower_radius", text="Tower R")
        row.prop(scene, "wfc_castle_tower_height", text="Tower H")
        col.prop(scene, "wfc_tower_detail", text="Brick Detail")
        col.prop(scene, "wfc_castle_brick_color", text="Brick Color")
        col.separator()
        col.prop(scene, "wfc_castle_gate", text="Gate")
        col.prop(scene, "wfc_castle_keep", text="Keep")
        hall_row = col.row(align=True)
        hall_row.enabled = scene.wfc_castle_keep
        hall_row.prop(scene, "wfc_castle_hall_props", text="Hall Furniture")
        col.prop(scene, "wfc_castle_ruin", text="Ruin")
        layout.label(text="Built at the 3D cursor.")
        layout.separator()
        _step_button(layout, "object.generate_level_castle", "Generate Castle", 'HOME', 'COLLECTION_COLOR_05')
        pkg_row = layout.row(align=True)
        pkg_row.operator("object.export_castle_package", text="Export Castle Package (glb + json)", icon='PACKAGE')
        pkg_row.enabled = bpy.data.objects.get(CASTLE_OBJECT_NAME) is not None

    def _draw_tower_tab(self, context, layout):
        scene = context.scene
        col = layout.column(align=True)
        row = col.row(align=True)
        row.prop(scene, "wfc_tower_radius", text="Radius")
        row.prop(scene, "wfc_tower_height", text="Height")
        col.prop(scene, "wfc_tower_wall", text="Wall Thickness")
        col.prop(scene, "wfc_tower_detail", text="Brick Detail")
        col.prop(scene, "wfc_tower_brick_color", text="Brick Color")
        col.separator()
        col.prop(scene, "wfc_tower_ruin", text="Ruin")
        battle_row = col.row(align=True)
        battle_row.enabled = scene.wfc_tower_ruin <= 0.0
        battle_row.prop(scene, "wfc_tower_battlements", text="Battlements")
        col.prop(scene, "wfc_tower_door", text="Arched Door")
        door_row = col.row(align=True)
        door_row.enabled = scene.wfc_tower_door
        door_row.prop(scene, "wfc_tower_door_angle", text="Door Angle")
        col.prop(scene, "wfc_tower_windows", text="Windows / Storey")
        col.prop(scene, "wfc_tower_interior", text="Floors + Spiral Stairs")
        stair_row = col.row(align=True)
        stair_row.enabled = scene.wfc_tower_interior
        stair_row.prop(scene, "wfc_tower_stair_width", text="Stair Width")
        rail_row = col.row(align=True)
        rail_row.enabled = scene.wfc_tower_interior
        rail_row.prop(scene, "wfc_tower_stair_rail", text="Stair Railing")
        lamp_row = col.row(align=True)
        lamp_row.enabled = scene.wfc_tower_interior
        lamp_row.prop(scene, "wfc_tower_lights", text="Lanterns")
        furn_row = col.row(align=True)
        furn_row.enabled = scene.wfc_tower_interior
        furn_row.prop(scene, "wfc_tower_props", text="Furniture")
        layout.label(text="Built at the 3D cursor.")
        layout.separator()
        _step_button(
            layout, "object.generate_level_tower", "Generate Round Tower",
            'MESH_CYLINDER', 'COLLECTION_COLOR_04',
        )

    def _draw_props_tab(self, context, layout):
        scene = context.scene
        col = layout.column(align=True)
        row = col.row(align=True)
        row.prop(scene, "wfc_torch_chance", text="Torch Chance")
        row.prop(scene, "wfc_torch_height", text="Height")
        row = col.row(align=True)
        row.prop(scene, "wfc_torch_light_chance", text="Light Chance")
        row.prop(scene, "wfc_max_lights", text="Max Lights")
        row = col.row(align=True)
        row.prop(scene, "wfc_torch_light_energy", text="Energy (W)")
        row.prop(scene, "wfc_torch_light_radius", text="Radius")
        col.prop(scene, "wfc_torch_light_color", text="Light Color")
        col.separator()
        col.prop(scene, "wfc_prop_chance", text="Prop Chance")
        col.prop(scene, "wfc_prop_theme", text="Theme")
        layout.separator()
        _step_button(
            layout, "object.generate_level_props", "Step 5: Generate Props",
            'LIGHT', 'COLLECTION_COLOR_03',
            done=_level_step_done(5),
        )

    def _draw_export_tab(self, context, layout):
        scene = context.scene
        col = layout.column(align=True)
        col.prop(scene, "wfc_export_binary", text="Binary (.glb)")
        col.prop(scene, "wfc_export_include_lights", text="Include Lights")
        layout.separator()
        layout.operator("object.gla_export_game_ready", text="Export Game-Ready (LOD + collision)", icon='EXPORT')
        layout.separator()
        export_row = layout.row(align=True)
        export_row.scale_y = 1.4
        _color_swatch(export_row, 'COLLECTION_COLOR_01')
        export_row.operator("object.export_level_gltf", text="Export Level (glTF/GLB)", icon='EXPORT')
        export_row.enabled = bpy.data.objects.get(BLUEPRINT_OBJECT_NAME) is not None

        gameplay = layout.column(align=True)
        gameplay.prop(scene, "gla_gameplay", text="Gameplay data in the package")
        if scene.gla_gameplay:
            gameplay.prop(scene, "gla_enemy_density", text="Enemies")
            gameplay.prop(scene, "gla_loot_chance", text="Loot")
            gameplay.prop(scene, "gla_locked_rooms", text="Locked rooms")

        package_row = layout.row(align=True)
        package_row.scale_y = 1.2
        _color_swatch(package_row, 'COLLECTION_COLOR_05')
        package_row.operator("object.export_game_package", text="Export Game Package (glb + json)", icon='PACKAGE')
        package_row.enabled = bpy.data.objects.get(BLUEPRINT_OBJECT_NAME) is not None or bool(scene.get("gla_package_cache"))
        floors_row = layout.row(align=True)
        floors_op = floors_row.operator("object.export_game_package", text="Export Package per Floor", icon='PACKAGE')
        floors_op.per_floor = True
        floors_row.enabled = package_row.enabled and scene.wfc_wall_grouping == 'PER_FLOOR'

        layout.separator()
        layout.label(text="Collision Mesh -- Floor + Walls + Stairs only")
        collision_row = layout.row(align=True)
        collision_row.scale_y = 1.2
        _color_swatch(collision_row, 'COLLECTION_COLOR_04')
        collision_row.operator(
            "object.export_level_collision_gltf", text="Export Collision Mesh", icon='PHYSICS',
        )
        collision_row.enabled = bpy.data.objects.get(BLUEPRINT_OBJECT_NAME) is not None


PLAN_ADD_GROUPS = (
    ("Buildings", (('TOWER', "Tower"), ('CASTLE', "Castle"), ('FORTRESS', "Fortress"), ('HOUSE', "House"), ('CHAPEL', "Chapel"), ('STABLE', "Stable"),
                   ('HUT', "Hut"), ('MANSION', "Mansion (Bear Wood plan)"), ('VILLA', "Villa (random plan)"), ('SWAN', "Swan castle"))),
    ("Places", (('GROUNDS', "Grounds"), ('FARM', "Farm"), ('HAMLET', "Hamlet"), ('STREET', "Street"), ('BLOCK', "Block"), ('HUTS', "Hut cluster"),
                ('TOWN', "Walled town"), ('CITY', "City"))),
    ("Cities on hills and in rock", (('TERRACES', "Terrace city"), ('TWIN', "Twin peaks"), ('LAND', "City on land"), ('ROCK', "Rock city"))),
    ("Ground", (('TERRAIN', "Terrain"), ('WORLD', "World (3 x 3 chunks)"))),
)


class VIEW3D_MT_GLAPlanAdd(bpy.types.Menu):
    """One menu instead of a wall of buttons: every kind of plan, grouped."""
    bl_idname = "VIEW3D_MT_gla_plan_add"
    bl_label = "Add a plan"

    def draw(self, context):
        layout = self.layout
        for title, items in PLAN_ADD_GROUPS:
            layout.label(text=title)
            for kind, label in items:
                layout.operator("object.gla_plan_create", text=label).kind = kind
            layout.separator()


class VIEW3D_PT_GLAPlans(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Level Architect'
    bl_label = "Plans"
    bl_parent_id = "VIEW3D_PT_GameLevelArchitect"

    @classmethod
    def poll(cls, context):
        return context.scene.gla_mode == 'PLANS'

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        col = box.column(align=True)
        col.prop(context.scene, "wfc_plan_style", text="Style")
        if context.scene.wfc_plan_style == 'ink':
            col.prop(context.scene, "wfc_plan_paper", text="Paper")
            col.prop(context.scene, "wfc_ink_images", text="Image textures (export-ready)")
        col.prop(context.scene, "wfc_plan_shape", text="Shape")
        col.operator("object.gla_ink_blockout", text="Ink Blockout (toggle)", icon='GREASEPENCIL')
        col.prop(context.scene, "wfc_plan_biome", text="Biome")
        layout.menu("VIEW3D_MT_gla_plan_add", text="Add a plan at the 3D cursor", icon='ADD')
        for plan_id in plan_list_ids():
            box = layout.box()
            box.label(text=plan_id, icon='OUTLINER_COLLECTION')
            try:
                box.label(text=plan_summary(plan_read_from_blend(plan_id)))
            except (PlanError, ValueError, KeyError):
                box.label(text="(unreadable plan)", icon='ERROR')
            row = box.row(align=True)
            row.operator("object.gla_plan_build", text="Build", icon='PLAY').plan_id = plan_id
            row.operator("object.gla_plan_freeze_layout", text="Freeze", icon='FREEZE').plan_id = plan_id
            row.operator("object.gla_plan_save", text="Save", icon='EXPORT').plan_id = plan_id
            row.operator("object.gla_plan_remove", text="", icon='TRASH').plan_id = plan_id
        if plan_list_ids():
            box = layout.box()
            box.label(text="Edit a parameter, then Set and Build:")
            box.prop(context.scene, "wfc_plan_edit_node", text="Node")
            box.prop(context.scene, "wfc_plan_edit_key", text="Key")
            box.prop(context.scene, "wfc_plan_edit_value", text="Value")
            for plan_id in plan_list_ids():
                box.operator("object.gla_plan_set_param", text="Set on %s" % plan_id).plan_id = plan_id
        row = layout.row(align=True)
        row.operator("object.gla_plan_load", text="Load Plan...", icon='IMPORT')
        row.operator("object.gla_plan_import", text="Import Plan (SVG, DXF, image)...", icon='IMPORT')
        layout.operator("object.gla_plan_import_house", text="House from Floor-Plan Picture...", icon='HOME')
        layout.operator("object.gla_plan_import_tilemap", text="Level from Tile Map...", icon='MESH_GRID')
        layout.operator("object.export_tilemap_package", text="Export Tile Map Package (glb + json)", icon='PACKAGE')
        layout.operator("object.export_world_chunks", text="Export World Chunks (glb + manifest)", icon='PACKAGE')


# ==============================================================================
# 5. REGISTRATION
# ==============================================================================
classes = (
    OBJECT_OT_ApplyGLAPreset,
    OBJECT_OT_GenerateGameBlueprint,
    OBJECT_OT_SeparateLevelByFloor,
    OBJECT_OT_FreezeForTextureWork,
    OBJECT_OT_GenerateLevelWalls,
    OBJECT_OT_GenerateLevelStairs,
    OBJECT_OT_GenerateLevelDoors,
    OBJECT_OT_GenerateLevelProps,
    OBJECT_OT_GenerateAllSteps,
    OBJECT_OT_PlanCreate,
    OBJECT_OT_PlanBuild,
    OBJECT_OT_PlanFreezeLayout,
    OBJECT_OT_PlanSetParam,
    OBJECT_OT_PlanRemove,
    OBJECT_OT_PlanSave,
    OBJECT_OT_PlanLoad,
    OBJECT_OT_PlanImport,
    OBJECT_OT_PlanImportHouse,
    OBJECT_OT_PlanImportTilemap,
    OBJECT_OT_ExportTilemapPackage,
    OBJECT_OT_ExportWorldChunks,
    OBJECT_OT_InkBlockout,
    OBJECT_OT_GenerateLevelTower,
    OBJECT_OT_GenerateLevelCastle,
    OBJECT_OT_ExportGamePackage,
    OBJECT_OT_ExportCastlePackage,
    OBJECT_OT_ExportLevelGLTF,
    OBJECT_OT_ExportLevelCollisionGLTF,
    OBJECT_OT_CopyLevelArchitectParams,
    WFC_FloorProfile,
    WFC_UL_FloorProfiles,
    OBJECT_OT_FloorProfileAdd,
    OBJECT_OT_FloorProfileRemove,
    VIEW3D_PT_GameLevelArchitect,
    VIEW3D_MT_GLAPlanAdd,
    VIEW3D_PT_GLAPlans,
)


# Wall Height, Door Height, Level Height, and Sub-Levels per Floor need to
# stay mutually consistent: the real headroom available before something
# pokes into whatever sits directly above (the next sub-level slice, or the
# next floor) is level_height / sub_levels_per_floor, NOT level_height
# alone -- Wall Height and Door Height used to be totally independent
# numbers, so raising Sub-Levels per Floor (which shrinks that headroom) or
# either height (which needs more of it) with no cross-check let walls (and
# door frames -- same bug, same fix, folded in once it came up) visibly
# clip through the floor above. User feedback: "if we change sublevels in
# rooms, heights of walls, vertical distance from floor must be
# connected... walls are generated they [are] visible on upper floor," then
# "there are doors, ok default is 2.2m and if we choose to make floor
# height 1m??" -- same gap, just never asked about walls specifically the
# first time. And specifically asked for properties to adjust each other
# rather than one silently clamping the others down. Whichever property the
# user just changed is treated as their real intent and left alone; Level
# Height is preferred to grow (respecting its own max) before either height
# ever shrinks. A module-level reentrancy guard stops the four update
# callbacks from ping-ponging off each other -- setting one property from
# within another's update callback still fires that property's own
# callback in Blender's RNA system.
_adjusting_level_geometry = False


def _sync_level_geometry(scene, changed):
    global _adjusting_level_geometry
    if _adjusting_level_geometry:
        return
    _adjusting_level_geometry = True
    try:
        sub_levels = max(1, scene.wfc_sub_levels_per_floor)
        if changed == 'level_height':
            # User set Level Height directly -- Wall Height and Door
            # Height are what give way here, since Level Height is the
            # one they just touched.
            max_height = scene.wfc_level_height / sub_levels
            if scene.wfc_wall_height > max_height:
                scene.wfc_wall_height = max_height
            if scene.wfc_door_height > max_height:
                scene.wfc_door_height = max_height
        else:
            # Wall Height, Door Height, or Sub-Levels changed -- grow
            # Level Height to fit both if it still can (respecting its own
            # max=20.0); only if even the max isn't enough does whichever
            # height still doesn't fit also give way, so the invariant
            # holds either way.
            required_level_height = max(scene.wfc_wall_height, scene.wfc_door_height) * sub_levels
            if scene.wfc_level_height < required_level_height:
                scene.wfc_level_height = min(required_level_height, 20.0)
            max_height = scene.wfc_level_height / sub_levels
            if scene.wfc_wall_height > max_height:
                scene.wfc_wall_height = max_height
            if scene.wfc_door_height > max_height:
                scene.wfc_door_height = max_height
    finally:
        _adjusting_level_geometry = False


def _update_wall_height(self, context):
    _sync_level_geometry(self, 'wall_height')


def _update_door_height(self, context):
    _sync_level_geometry(self, 'door_height')


def _update_sub_levels_per_floor(self, context):
    _sync_level_geometry(self, 'sub_levels_per_floor')


def _update_level_height(self, context):
    _sync_level_geometry(self, 'level_height')
