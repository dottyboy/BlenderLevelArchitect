"""Game-ready glTF export: collision meshes and LODs for anything in the scene."""

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ExportHelper

from .common import DOORS_OBJECT_NAME, DOORS_ROUND_OBJECT_NAME, PROPS_TORCH_OBJECT_NAME
from .blueprint import _run_gltf_export
from .world import _gltf_flat_colours, _gltf_restore_colours, _gltf_restore_images, _gltf_shrink_images


LOD_RATIOS = (0.5, 0.25)                 # share of triangles kept in LOD1 and LOD2
LOD_MIN_TRIANGLES = 200                  # smaller meshes are not worth reducing
# Godot makes a static body from a node ending in "-colonly"; elsewhere "_col" is a name to filter on at import.
COLLISION_SUFFIXES = {'GODOT': "-colonly", 'SUFFIX': "_col"}
_NO_COLLISION_PREFIXES = (DOORS_OBJECT_NAME, DOORS_ROUND_OBJECT_NAME, PROPS_TORCH_OBJECT_NAME)   # walk-through or cosmetic
_NO_COLLISION_WORDS = ("grass", "flower", "water", "river", "lake", "_sea")


def _blocks_movement(obj):
    name = obj.name.lower()
    return not obj.name.startswith(_NO_COLLISION_PREFIXES) and not any(w in name for w in _NO_COLLISION_WORDS)


def _triangles(mesh):
    return sum(len(p.vertices) - 2 for p in mesh.polygons)


def _baked_copy(obj, name, collection):
    """A new object holding obj as the viewport shows it (modifiers applied), at the same place."""
    mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()),
                                           preserve_all_data_layers=True, depsgraph=bpy.context.evaluated_depsgraph_get())
    copy = bpy.data.objects.new(name, mesh)
    collection.objects.link(copy)
    copy.matrix_world = obj.matrix_world.copy()
    return copy


def _simplify_for_collision(mesh):
    """Welds seams and merges flat areas: the same surface with far fewer triangles. Materials are dropped."""
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.001)
    bmesh.ops.dissolve_limit(bm, angle_limit=0.0175, verts=bm.verts, edges=bm.edges)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.clear()
    while mesh.uv_layers:
        mesh.uv_layers.remove(mesh.uv_layers[0])


def _named(obj, suffix):
    return obj.name[:55 - len(suffix)] + suffix            # Blender 4.2 cuts names at 63: never lose the suffix


def game_ready_export(context, filepath, objects, collision='GODOT', lods=2, include_lights=True):
    """Writes `objects` (meshes and, optionally, lights) to a glTF with up to `lods` reduced copies of each larger mesh (named _LOD0,
    _LOD1, _LOD2) and a simplified collision mesh per blocking object. Works on temporary copies: the scene is left as it was.
    Returns dict(path, objects, lods, collisions, triangles, collision_triangles)."""
    meshes = [o for o in objects if o.type == 'MESH']
    lights = [o for o in objects if o.type == 'LIGHT'] if include_lights else []
    temp = bpy.data.collections.new("GLA_GameReady_Temp")
    context.scene.collection.children.link(temp)
    selected, active = list(context.selected_objects), context.view_layer.objects.active
    stats = {"objects": 0, "lods": 0, "collisions": 0, "triangles": 0, "collision_triangles": 0}
    flat, shrunk = [], []
    try:
        targets = []
        for obj in meshes:
            base = _baked_copy(obj, _named(obj, "_LOD0"), temp)
            count = _triangles(base.data)
            if not count:
                spare = base.data
                bpy.data.objects.remove(base)
                bpy.data.meshes.remove(spare)
                continue
            reduce = lods > 0 and count >= LOD_MIN_TRIANGLES
            if not reduce:
                base.name = _named(obj, "_mesh")
            targets.append(base)
            stats["objects"] += 1
            stats["triangles"] += count
            for level, ratio in enumerate(LOD_RATIOS[:lods] if reduce else (), 1):
                copy = _baked_copy(base, _named(obj, "_LOD%d" % level), temp)
                copy.modifiers.new("LOD", 'DECIMATE').ratio = ratio
                reduced = _baked_copy(copy, copy.name + "_r", temp)
                name, spare = copy.name, copy.data
                bpy.data.objects.remove(copy)
                bpy.data.meshes.remove(spare)
                reduced.name = name
                targets.append(reduced)
                stats["lods"] += 1
            if collision != 'NONE' and _blocks_movement(obj):
                body = _baked_copy(base, _named(obj, COLLISION_SUFFIXES[collision]), temp)
                _simplify_for_collision(body.data)
                targets.append(body)
                stats["collisions"] += 1
                stats["collision_triangles"] += _triangles(body.data)
        if not targets:
            raise ValueError("no mesh with any faces to export")
        flat, shrunk = _gltf_flat_colours(), _gltf_shrink_images()
        context.view_layer.update()
        stats["path"] = _run_gltf_export(context, filepath, targets + lights, include_lights)
    finally:
        _gltf_restore_colours(flat)
        _gltf_restore_images(shrunk)
        for obj in list(temp.objects):
            mesh = obj.data
            bpy.data.objects.remove(obj)
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        bpy.data.collections.remove(temp)
        bpy.ops.object.select_all(action='DESELECT')
        for obj in selected:
            obj.select_set(True)
        context.view_layer.objects.active = active
    return stats


class OBJECT_OT_GLAGameReadyExport(bpy.types.Operator, ExportHelper):
    """Exports the visible (or selected) meshes with collision meshes and LODs, leaving the scene unchanged"""
    bl_idname = "object.gla_export_game_ready"
    bl_label = "Export Game-Ready (glTF/GLB)"
    filename_ext = ".glb"
    filter_glob: StringProperty(default="*.glb;*.gltf", options={'HIDDEN'})

    selected_only: BoolProperty(name="Selected only", default=False, description="Otherwise every visible mesh and light")
    collision: EnumProperty(name="Collision", default='GODOT', items=[
        ('GODOT', "Godot (-colonly)", "Nodes Godot turns into static collision on import"),
        ('SUFFIX', "Suffix _col", "Separate meshes to pick out by name in Unity, Unreal or your own loader"),
        ('NONE', "None", "No collision meshes")])
    lods: IntProperty(name="LOD levels", default=2, min=0, max=len(LOD_RATIOS),
                      description="Reduced copies of every larger mesh (50% and 25% of the triangles)")
    include_lights: BoolProperty(name="Include lights", default=True)

    def execute(self, context):
        if not hasattr(bpy.ops.export_scene, "gltf"):
            self.report({'ERROR'}, "glTF exporter isn't available -- enable Import-Export: glTF 2.0.")
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            self.report({'ERROR'}, "Switch to Object Mode first.")
            return {'CANCELLED'}
        source = context.selected_objects if self.selected_only else context.view_layer.objects
        objects = [o for o in source if o.type in {'MESH', 'LIGHT'} and o.visible_get()]
        try:
            stats = game_ready_export(context, self.filepath, objects, self.collision, self.lods, self.include_lights)
        except ValueError as exc:
            self.report({'ERROR'}, "Nothing to export: %s." % exc)
            return {'CANCELLED'}
        self.report({'INFO'}, "Exported %(objects)d meshes (%(triangles)d triangles), %(lods)d LODs, %(collisions)d collision meshes "
                    "(%(collision_triangles)d triangles) to %(path)s" % stats)
        return {'FINISHED'}
