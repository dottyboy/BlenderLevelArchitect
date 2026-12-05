"""Work modes, the Level Architect workspace and the world generator panel."""

import time

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty

from .common import BLUEPRINT_OBJECT_NAME, CASTLE_OBJECT_NAME
from .plan_format import PlanError, plan_list_ids, plan_clear_stored, plan_clear_built
from .world import generate_world, world_export_chunks
from .plan_build import world_build
from .ui import _level_step_done
from .game_ready import OBJECT_OT_GLAGameReadyExport
from .animations import ANIMATION_CLASSES, ANIMATION_PROPS, _draw_animations
from .humanoid import HUMANOID_CLASSES, HUMANOID_PROPS, _draw_characters
from .vehicles import VEHICLE_CLASSES, VEHICLE_PROPS, _draw_vehicles
from .items import ITEM_CLASSES, ITEM_PROPS, _draw_items


WORKSPACE_NAME = "Level Architect"

# (id, name, description, icon, number); the second entry is the sidebar tab the mode opens.
MODES = (
    (('LEVEL', "Level", "Dungeons and interiors, step by step", 'MESH_GRID', 0), 'SETUP'),
    (('STRUCTURES', "Structures", "Round tower and walled castle", 'HOME', 1), 'STRUCTURES'),
    (('PLANS', "Plans", "Houses, villages, cities and terrain from editable plans", 'OUTLINER_COLLECTION', 2), None),
    (('WORLD', "World", "Whole islands: maps, erosion, rivers, roads, chunks", 'WORLD', 3), None),
    (('EXPORT', "Export", "glTF/GLB, collision meshes and game packages", 'EXPORT', 4), 'EXPORT'),
    (('ANIM', "Animations", "Your downloaded animations as one library for the game", 'ARMATURE_DATA', 5), None),
    (('MODELS', "Models", "Generated humanoids, vehicles, weapons and pickups", 'OUTLINER_OB_ARMATURE', 6), None),
)
_LEVEL_TABS = ('SETUP', 'WALLS', 'CONNECTIONS', 'PROPS')
_LEVEL_STEPS = (
    (1, "object.generate_game_blueprint", "1  Blueprint"),
    (2, "object.generate_level_walls", "2  Walls"),
    (3, "object.generate_level_stairs", "3  Stairs"),
    (4, "object.generate_level_doors", "4  Doors"),
    (5, "object.generate_level_props", "5  Props"),
)

# The world last generated in this session (its maps are not stored in the .blend).
_LAST_WORLD = {}


def _update_mode(scene, context):
    tab = next(tab for item, tab in MODES if item[0] == scene.gla_mode)
    if tab and not (tab == 'SETUP' and scene.wfc_active_tab in _LEVEL_TABS):
        scene.wfc_active_tab = tab


def _widen_view(context):
    """A world is kilometres across; Blender's default view clips at 1 km."""
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                space = area.spaces.active
                space.clip_end = max(space.clip_end, 20000.0)


def _setup_workspace(name):
    """Runs a moment after the workspace is made, once Blender has switched to it."""
    workspace = bpy.data.workspaces.get(name)
    if workspace is None:
        return None
    for screen in workspace.screens:
        for area in screen.areas:
            space = area.spaces.active
            try:
                if area.type == 'PROPERTIES':
                    space.context = 'TOOL'
                elif area.type == 'VIEW_3D':
                    space.show_region_ui = True
                    space.clip_end = max(space.clip_end, 20000.0)
            except (TypeError, AttributeError):
                pass                                         # the area has not been drawn yet: Blender's default stays
            area.tag_redraw()
    bpy.app.timers.register(lambda: _show_sidebar_tab(name), first_interval=0.5)
    return None


def _show_sidebar_tab(name):
    """The sidebar's tabs exist only once it has been drawn, so this comes after _setup_workspace."""
    workspace = bpy.data.workspaces.get(name)
    for screen in workspace.screens if workspace else ():
        for area in screen.areas:
            if area.type != 'VIEW_3D':
                continue
            for region in area.regions:
                if region.type == 'UI':
                    try:
                        region.active_panel_category = 'Level Architect'
                    except (TypeError, AttributeError):
                        pass                                 # older Blender: the tab is picked by hand
    return None


class OBJECT_OT_GLAWorkspace(bpy.types.Operator):
    """Switches to the Level Architect workspace, creating it from the current one the first time"""
    bl_idname = "object.gla_workspace"
    bl_label = "Level Architect Workspace"

    def execute(self, context):
        if context.window is None:
            self.report({'ERROR'}, "No window to show a workspace in.")
            return {'CANCELLED'}
        workspace = next((w for w in bpy.data.workspaces if w.get("gla_workspace")), None)
        if workspace is None:
            before = set(bpy.data.workspaces.keys())
            bpy.ops.workspace.duplicate()
            new = [n for n in bpy.data.workspaces.keys() if n not in before]
            if not new:
                self.report({'ERROR'}, "Blender did not create the workspace.")
                return {'CANCELLED'}
            workspace = bpy.data.workspaces[new[0]]
            workspace.name = WORKSPACE_NAME
            workspace["gla_workspace"] = True
        context.window.workspace = workspace
        name = workspace.name
        bpy.app.timers.register(lambda: _setup_workspace(name), first_interval=0.2)
        return {'FINISHED'}


class OBJECT_OT_GLAWorldGenerate(bpy.types.Operator):
    """Generates an island world with the settings above and builds it in chunks, replacing the one built before"""
    bl_idname = "object.gla_world_generate"
    bl_label = "Generate World"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        if scene.gla_world_size / scene.gla_world_res > 2048:
            self.report({'ERROR'}, "Too many map cells: raise Cell size or lower Size (at most 2048 cells a side).")
            return {'CANCELLED'}
        started = time.time()
        try:
            world = generate_world(
                scene.gla_world_size, scene.gla_world_res, scene.gla_world_seed,
                monuments=scene.gla_world_monuments, erosion=scene.gla_world_erosion,
                strata=scene.gla_world_strata, meander=scene.gla_world_meander,
            )
            for old in [c for c in bpy.data.collections if c.get("gla_world")]:
                for obj in list(old.objects):
                    bpy.data.objects.remove(obj)
                bpy.data.collections.remove(old)
            for plan_id in [i for i in plan_list_ids() if i.startswith("wg_")]:    # the old world's monuments
                plan_clear_built(plan_id)
                plan_clear_stored(plan_id)
            built = world_build(context, world, scene.gla_world_chunk,
                                monuments=scene.gla_world_monuments, skin="ink" if scene.gla_world_ink else "")
        except (PlanError, ValueError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        built["collection"]["gla_world"] = True
        _LAST_WORLD.clear()
        _LAST_WORLD.update(world=world, built=built, collection=built["collection"].name)
        _widen_view(context)
        self.report({'INFO'}, "World: %d chunks, %d monuments, %d roads in %.1f s." % (
            len(built["chunks"]), len(world["monuments"]), len(world["roads"]), time.time() - started))
        return {'FINISHED'}


def _world_ready():
    return bool(_LAST_WORLD) and bpy.data.collections.get(_LAST_WORLD["collection"]) is not None


class OBJECT_OT_GLAWorldExport(bpy.types.Operator):
    """Writes one glb per chunk, world.json and the height and biome maps into a folder"""
    bl_idname = "object.gla_world_export"
    bl_label = "Export World"

    directory: bpy.props.StringProperty(subtype='DIR_PATH')

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        if not _world_ready():
            self.report({'ERROR'}, "Generate a world first (it has to be generated in this session).")
            return {'CANCELLED'}
        if not self.directory or not hasattr(bpy.ops.export_scene, "gltf"):
            self.report({'ERROR'}, "Choose a folder, with the glTF 2.0 exporter enabled.")
            return {'CANCELLED'}
        try:
            manifest = world_export_chunks(context, _LAST_WORLD["world"], _LAST_WORLD["built"], self.directory)
        except (ReferenceError, OSError) as exc:             # chunk objects deleted by hand, or an unwritable folder
            self.report({'ERROR'}, "Export failed: %s" % exc)
            return {'CANCELLED'}
        self.report({'INFO'}, "Exported %d chunks." % len(manifest["chunks"]))
        return {'FINISHED'}


def _draw_world(layout, scene):
    col = layout.column(align=True)
    row = col.row(align=True)
    row.prop(scene, "gla_world_size", text="Size (m)")
    row.prop(scene, "gla_world_res", text="Cell (m)")
    row = col.row(align=True)
    row.prop(scene, "gla_world_seed", text="Seed")
    row.prop(scene, "gla_world_chunk", text="Chunk cells")
    col.separator()
    col.prop(scene, "gla_world_erosion", text="Erosion")
    col.prop(scene, "gla_world_strata", text="Rock strata")
    col.prop(scene, "gla_world_meander", text="River meander")
    row = col.row(align=True)
    row.prop(scene, "gla_world_monuments", text="Monuments")
    row.prop(scene, "gla_world_ink", text="Ink look")
    big = layout.row()
    big.scale_y = 1.4
    big.operator("object.gla_world_generate", text="Generate World", icon='WORLD')
    row = layout.row()
    row.enabled = _world_ready()
    row.operator("object.gla_world_export", text="Export World (glb + maps)", icon='EXPORT')


def _draw_models(layout, scene):
    layout.row(align=True).prop(scene, "gla_model_kind", expand=True)
    {'HUMANOID': _draw_characters, 'VEHICLE': _draw_vehicles, 'ITEM': _draw_items}[scene.gla_model_kind](layout, scene)


def _draw_gameplay(layout, scene):
    layout.prop(scene, "gla_gameplay")
    col = layout.column(align=True)
    col.enabled = scene.gla_gameplay
    col.prop(scene, "gla_enemy_density", text="Enemies")
    col.prop(scene, "gla_loot_chance", text="Loot")
    col.prop(scene, "gla_locked_rooms", text="Locked rooms")


def _draw_actions(layout, scene):
    """The main actions of the current mode, in the order they are used."""
    mode = scene.gla_mode
    col = layout.column(align=True)
    if mode == 'LEVEL':
        row = col.row()
        row.scale_y = 1.4
        row.operator("object.generate_all_steps", text="Generate All Steps", icon='PLAY')
        col.separator()
        for step, idname, label in _LEVEL_STEPS:
            col.operator(idname, text=label, icon='CHECKMARK' if _level_step_done(step) else 'RADIOBUT_OFF')
        col.separator()
        col.operator("object.separate_level_by_floor", text="Separate by Floor / Room")
        col.operator("object.freeze_level_for_texture_work", text="Freeze for Texture Work")
    elif mode == 'STRUCTURES':
        col.row(align=True).prop(scene, "wfc_structure_kind", expand=True)
        kind = scene.wfc_structure_kind.lower()
        col.operator("object.generate_level_" + kind, text="Generate " + kind.title(), icon='HOME')
    elif mode == 'PLANS':
        col.prop(scene, "wfc_plan_style", text="Style")
        col.prop(scene, "wfc_plan_biome", text="Biome")
        col.menu("VIEW3D_MT_gla_plan_add", text="Add a plan at the 3D cursor", icon='ADD')
        for plan_id in plan_list_ids():
            col.operator("object.gla_plan_build", text="Build " + plan_id, icon='PLAY').plan_id = plan_id
    elif mode == 'WORLD':
        _draw_world(col, scene)
    elif mode == 'ANIM':
        _draw_animations(col, scene)
    elif mode == 'MODELS':
        _draw_models(col, scene)
    else:
        big = col.row()
        big.scale_y = 1.4
        big.operator("object.gla_export_game_ready", text="Game-Ready (LOD + collision)", icon='EXPORT')
        col.separator()
        level = col.column(align=True)
        level.enabled = bpy.data.objects.get(BLUEPRINT_OBJECT_NAME) is not None
        level.operator("object.export_level_gltf", text="Level (glTF/GLB)", icon='EXPORT')
        level.operator("object.export_level_collision_gltf", text="Level Collision Mesh", icon='PHYSICS')
        level.operator("object.export_game_package", text="Level Game Package", icon='PACKAGE')
        _draw_gameplay(level, scene)
        castle = col.column(align=True)
        castle.enabled = bpy.data.objects.get(CASTLE_OBJECT_NAME) is not None
        castle.operator("object.export_castle_package", text="Castle Package", icon='PACKAGE')
        col.operator("object.export_tilemap_package", text="Tile Map Package", icon='PACKAGE')
        col.operator("object.export_world_chunks", text="World Plan Chunks", icon='PACKAGE')
        world = col.column(align=True)
        world.enabled = _world_ready()
        world.operator("object.gla_world_export", text="Generated World", icon='WORLD')


class VIEW3D_PT_GLAWorkflow(bpy.types.Panel):
    """Mode switch and main actions, in the Properties editor of the Level Architect workspace. Blender's Tool tab shows the
    3D View's "Tool" category panels, so that is where this one is registered."""
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Tool"
    bl_label = "Level Architect"
    bl_order = -1

    @classmethod
    def poll(cls, context):
        return context.workspace is not None and bool(context.workspace.get("gla_workspace"))

    def draw(self, context):
        scene = context.scene
        self.layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True).prop(scene, "gla_mode", expand=True)
        self.layout.separator()
        _draw_actions(self.layout, scene)


class VIEW3D_PT_GLAWorld(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Level Architect'
    bl_label = "World Generator"
    bl_parent_id = "VIEW3D_PT_GameLevelArchitect"

    @classmethod
    def poll(cls, context):
        return context.scene.gla_mode == 'WORLD'

    def draw(self, context):
        _draw_world(self.layout, context.scene)


class VIEW3D_PT_GLAAnimations(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Level Architect'
    bl_label = "Animation Library"
    bl_parent_id = "VIEW3D_PT_GameLevelArchitect"

    @classmethod
    def poll(cls, context):
        return context.scene.gla_mode == 'ANIM'

    def draw(self, context):
        _draw_animations(self.layout, context.scene)


class VIEW3D_PT_GLACharacters(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Level Architect'
    bl_label = "Model Generator"
    bl_parent_id = "VIEW3D_PT_GameLevelArchitect"

    @classmethod
    def poll(cls, context):
        return context.scene.gla_mode == 'MODELS'

    def draw(self, context):
        _draw_models(self.layout, context.scene)


def _draw_header(self, context):
    row = self.layout.row(align=True)
    row.prop(context.scene, "gla_mode", text="")
    if not (context.workspace and context.workspace.get("gla_workspace")):
        row.operator("object.gla_workspace", text="", icon='WORKSPACE')


_CLASSES = (OBJECT_OT_GLAGameReadyExport, OBJECT_OT_GLAWorkspace, OBJECT_OT_GLAWorldGenerate, OBJECT_OT_GLAWorldExport,
            VIEW3D_PT_GLAWorkflow, VIEW3D_PT_GLAWorld, VIEW3D_PT_GLAAnimations, VIEW3D_PT_GLACharacters) + ANIMATION_CLASSES + HUMANOID_CLASSES + VEHICLE_CLASSES + ITEM_CLASSES
_SCENE_PROPS = {
    "gla_mode": lambda: EnumProperty(name="Mode", items=[item for item, _tab in MODES], default='LEVEL', update=_update_mode,
                                     description="What you are working on: the panels show that mode's tools"),
    "gla_world_size": lambda: FloatProperty(name="Size", default=800.0, min=400.0, max=8000.0, description="Side of the square map in metres"),
    "gla_world_res": lambda: FloatProperty(name="Cell", default=4.0, min=1.0, max=16.0, description="Metres per map cell"),
    "gla_world_seed": lambda: IntProperty(name="Seed", default=1, min=0),
    "gla_world_chunk": lambda: IntProperty(name="Chunk cells", default=64, min=8, max=256, description="Cells along one side of a chunk"),
    "gla_world_erosion": lambda: FloatProperty(name="Erosion", default=0.0, min=0.0, max=1.0, subtype='FACTOR', description="Wear the land with rain and scree"),
    "gla_world_strata": lambda: FloatProperty(name="Rock strata", default=0.0, min=0.0, max=10.0, description="Step the land into rock layers"),
    "gla_world_meander": lambda: FloatProperty(name="River meander", default=0.0, min=0.0, max=1.0, subtype='FACTOR', description="Bend the rivers"),
    "gla_world_monuments": lambda: BoolProperty(name="Monuments", default=True, description="Place and build castles, villages and other plans"),
    "gla_world_ink": lambda: BoolProperty(name="Ink look", default=False),
    "gla_gameplay": lambda: BoolProperty(name="Gameplay data", default=True, description="Write spawns, loot, triggers and locked rooms into the game package"),
    "gla_enemy_density": lambda: FloatProperty(name="Enemies", default=0.05, min=0.0, max=0.5, description="Enemy spawn points per room cell"),
    "gla_loot_chance": lambda: FloatProperty(name="Loot", default=0.5, min=0.0, max=1.0, subtype='FACTOR', description="Chance of loot in a room"),
    "gla_locked_rooms": lambda: IntProperty(name="Locked rooms", default=1, min=0, max=8, description="Rooms locked behind keys placed where they can be reached"),
}


def register_modes():
    _SCENE_PROPS.update(ANIMATION_PROPS)
    _SCENE_PROPS.update(HUMANOID_PROPS)
    _SCENE_PROPS.update(VEHICLE_PROPS)
    _SCENE_PROPS.update(ITEM_PROPS)
    for name, make in _SCENE_PROPS.items():
        setattr(bpy.types.Scene, name, make())
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_HT_header.append(_draw_header)


def unregister_modes():
    bpy.types.VIEW3D_HT_header.remove(_draw_header)
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
    for name in _SCENE_PROPS:
        delattr(bpy.types.Scene, name)
    _LAST_WORLD.clear()
