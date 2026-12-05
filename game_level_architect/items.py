"""Weapons and pickups.

A weapon's origin is its grip: the barrel (or blade) points along -Y, up is +Z, and an empty "Muzzle_<name>" marks
the tip. A pickup stands on its origin. All share one small painted atlas of swatches (metal, dark, wood, accent,
light). equip() puts a weapon into a character's hand.
"""

import math

import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty
from mathutils import Matrix, Vector

from .model_textures import _noise, _to_srgb, atlas_material

ITEM_ITEMS = (('PISTOL', "Pistol", "", 0), ('SMG', "Submachine gun", "", 1), ('RIFLE', "Rifle", "", 2), ('LAUNCHER', "Rocket launcher", "", 3),
              ('SWORD', "Sword", "", 4), ('GRENADE', "Grenade", "", 5), ('HEALTH', "Health pack", "", 6), ('AMMO', "Ammo box", "", 7),
              ('ARMOR', "Armour", "", 8), ('KEY', "Key", "", 9), ('CRATE', "Crate", "", 10))
WEAPONS = ('PISTOL', 'SMG', 'RIFLE', 'LAUNCHER', 'SWORD')
_SWATCHES = ('metal', 'dark', 'wood', 'accent', 'light')


def _box(x0, x1, y0, y1, z0, z1):
    verts = [Vector((x, y, z)) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return verts, faces


def _rod(a, b, r0, r1=None, sides=8):
    a, b = Vector(a), Vector(b)
    axis = (b - a).normalized()
    u = axis.orthogonal().normalized()
    v = axis.cross(u)
    verts = [p + (u * math.cos(2 * math.pi * k / sides) + v * math.sin(2 * math.pi * k / sides)) * r
             for p, r in ((a, r0), (b, r0 if r1 is None else r1)) for k in range(sides)]
    faces = [(k, (k + 1) % sides, (k + 1) % sides + sides, k + sides) for k in range(sides)]
    faces += [tuple(range(sides - 1, -1, -1)), tuple(range(sides, 2 * sides))]
    return verts, faces


def item_pieces(kind):
    """-> [(verts, faces, swatch)], muzzle point or None; sizes in metres."""
    B, R = _box, _rod
    if kind == 'PISTOL':
        return [(B(-.016, .016, -.13, .05, .02, .065), 'metal'), (B(-.015, .015, -.005, .045, -.075, .025), 'dark'),
                (B(-.006, .006, -.05, -.005, -.012, .02), 'dark')], (0, -.13, .045)
    if kind == 'SMG':
        return [(B(-.025, .025, -.22, .1, .02, .09), 'metal'), (B(-.018, .018, -.005, .045, -.085, .025), 'dark'),
                (B(-.014, .014, -.12, -.075, -.14, .02), 'dark'), (R((0, -.22, .062), (0, -.3, .062), .014), 'dark'),
                (B(-.012, .012, .1, .22, .045, .075), 'metal')], (0, -.3, .062)
    if kind == 'RIFLE':
        return [(B(-.024, .024, -.28, .12, .02, .09), 'metal'), (B(-.018, .018, -.005, .045, -.09, .025), 'dark'),
                (B(-.022, .022, .12, .36, -.02, .075), 'wood'), (B(-.027, .027, -.46, -.28, .025, .08), 'wood'),
                (R((0, -.46, .062), (0, -.68, .062), .011), 'dark'), (B(-.016, .016, -.16, -.1, -.13, .02), 'dark'),
                (R((0, -.14, .12), (0, .04, .12), .019), 'dark'), (B(-.006, .006, -.06, -.04, .09, .105), 'metal')], (0, -.68, .062)
    if kind == 'LAUNCHER':
        return [(R((0, -.55, .09), (0, .45, .09), .07), 'metal'), (R((0, -.62, .09), (0, -.55, .09), .095, .07), 'dark'),
                (R((0, .45, .09), (0, .53, .09), .07, .095), 'dark'), (B(-.018, .018, -.005, .045, -.08, .025), 'dark'),
                (B(-.018, .018, -.22, -.18, -.07, .025), 'dark'), (R((0, -.2, .09), (0, -.12, .09), .073), 'accent')], (0, -.62, .09)
    if kind == 'SWORD':
        blade = B(-.006, .006, -.82, -.09, -.028, .028)
        for v in blade[0]:
            if v.y < -.5:
                v.z *= 0.1
        return [(blade, 'light'), (B(-.018, .018, -.09, -.065, -.09, .09), 'accent'), (R((0, -.065, 0), (0, .11, 0), .016), 'wood'),
                (R((0, .11, 0), (0, .145, 0), .028), 'accent')], (0, -.82, 0)
    if kind == 'GRENADE':
        return [(R((0, 0, 0), (0, 0, .03), .028, .048), 'metal'), (R((0, 0, .03), (0, 0, .08), .048), 'metal'),
                (R((0, 0, .08), (0, 0, .105), .048, .022), 'metal'), (R((0, 0, .105), (0, 0, .13), .018), 'dark'),
                (B(.018, .032, -.008, .008, .06, .135), 'accent')], None
    if kind == 'HEALTH':
        return [(B(-.18, .18, -.08, .08, 0, .26), 'light'), (B(-.035, .035, -.086, -.08, .05, .21), 'accent'),
                (B(-.1, .1, -.087, -.08, .095, .165), 'accent'), (B(-.06, .06, -.015, .015, .26, .3), 'dark')], None
    if kind == 'AMMO':
        return [(B(-.17, .17, -.09, .09, 0, .2), 'metal'), (B(-.175, .175, -.095, .095, .2, .235), 'dark'),
                (B(-.12, .12, -.096, -.09, .08, .13), 'accent'), (B(-.05, .05, -.012, .012, .235, .27), 'dark')], None
    if kind == 'ARMOR':
        return [(B(-.2, .2, -.07, .07, .06, .34), 'metal'), (B(-.2, -.09, -.065, .065, .34, .46), 'metal'),
                (B(.09, .2, -.065, .065, .34, .46), 'metal'), (B(-.13, .13, -.09, -.07, .12, .3), 'accent'),
                (B(-.17, .17, -.06, .06, 0, .06), 'dark')], None
    if kind == 'KEY':
        pieces = [(R((0, 0, .02), (0, 0, .2), .012), 'accent'), (B(-.006, .006, 0, .05, .03, .055), 'accent'),
                  (B(-.006, .006, 0, .035, .08, .1), 'accent')]
        for k in range(8):
            a, b = (2 * math.pi * i / 8 for i in (k, k + 1))
            pieces.append((R((math.cos(a) * .05, 0, .25 + math.sin(a) * .05), (math.cos(b) * .05, 0, .25 + math.sin(b) * .05), .012), 'accent'))
        for (points, _faces), _swatch in pieces:
            for point in points:
                point.z -= 0.02
        return pieces, None
    if kind == 'CRATE':
        pieces = [(B(-.36, .36, -.36, .36, .04, .76), 'wood')]
        for x in (-.4, .32):
            for y in (-.4, .32):
                pieces.append((B(x, x + .08, y, y + .08, 0, .8), 'dark'))
        for z in (0, .72):
            for y in (-.39, .33):
                pieces.append((B(-.32, .32, y, y + .06, z, z + .08), 'dark'))
            for x in (-.39, .33):
                pieces.append((B(x, x + .06, -.32, .32, z, z + .08), 'dark'))
        return pieces, None
    raise ValueError("Unknown item %r" % kind)


def paint_swatches(accent, size=320, seed=0):
    colours = {'metal': (0.16, 0.17, 0.19), 'dark': (0.025, 0.025, 0.03), 'wood': (0.2, 0.09, 0.03), 'accent': accent, 'light': (0.62, 0.64, 0.66)}
    atlas = np.ones((size, size, 4), dtype=np.float32)
    step = size // len(_SWATCHES)
    rng = np.random.default_rng(seed)
    for i, name in enumerate(_SWATCHES):
        shade = 1.0 + 0.08 * _noise(rng, size, 40) + 0.05 * _noise(rng, size, 6)
        if name == 'wood':
            shade += 0.22 * np.tile(_noise(rng, size, 30)[:1], (size, 1)).T     # grain
        atlas[:, i * step:(i + 1) * step, :3] = np.clip(_to_srgb(colours[name]) * shade[:, i * step:(i + 1) * step, None], 0, 1)
    return atlas


def build_item(context, kind='RIFLE', scale=1.0, accent=(0.75, 0.05, 0.03), location=(0, 0, 0)):
    """-> the item's object, with a Muzzle empty under it for weapons."""
    pieces, muzzle = item_pieces(kind)
    verts, faces, uvs = [], [], []
    for (points, polygons), swatch in pieces:
        low = Vector(map(min, *points))
        span = Vector(max(1e-6, b - a) for a, b in zip(low, Vector(map(max, *points))))
        # outward whatever the order the faces were written in
        centre = sum(points, Vector()) / len(points)
        column = _SWATCHES.index(swatch)
        for face in polygons:
            a, b, c = (points[i] for i in face[:3])
            normal = (b - a).cross(c - a)
            middle = sum((points[i] for i in face), Vector()) / len(face)
            if normal.dot(middle - centre) < 0:
                face = tuple(reversed(face))
            axis = max(range(3), key=lambda i: abs(normal[i]))
            i, j = [(1, 2), (0, 2), (0, 1)][axis]
            uvs.append([((column + 0.05 + 0.9 * (points[k][i] - low[i]) / span[i]) / len(_SWATCHES),
                         0.05 + 0.9 * (points[k][j] - low[j]) / span[j]) for k in face])
            faces.append(tuple(k + len(verts) for k in face))
        verts += [p * scale for p in points]
    name = kind.title()
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(v) for v in verts], [], faces)
    layer = mesh.uv_layers.new(name="UVMap")
    for polygon, corners in zip(mesh.polygons, uvs):
        for loop, uv in zip(polygon.loop_indices, corners):
            layer.data[loop].uv = uv
    key = "GLA_Items_%02x%02x%02x" % tuple(int(round(c * 255)) for c in accent)
    mesh.materials.append(bpy.data.materials.get(key) or atlas_material(key, paint_swatches(accent)))
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    obj["gla_item"] = kind
    context.scene.collection.objects.link(obj)
    obj.location = location
    if muzzle:
        tip = bpy.data.objects.new("Muzzle_" + obj.name, None)
        tip.empty_display_size = 0.04
        context.scene.collection.objects.link(tip)
        tip.parent = obj
        tip.location = Vector(muzzle) * scale
    context.view_layer.update()
    return obj


def equip(context, weapon, rig, hand='Right'):
    """Puts a weapon into a character's hand (T-pose: palm down, thumb forward), so it follows every animation."""
    if weapon.get("gla_item") not in WEAPONS:
        raise ValueError("Select a generated weapon")
    name = "mixamorig:%sHand" % hand
    if name not in rig.data.bones:
        raise ValueError("The character has no %s" % name)
    bone = rig.data.bones[name]
    along = (bone.tail_local - bone.head_local).normalized()          # the barrel continues the fingers
    up = Vector((0, -1, 0))                                           # towards the thumb
    up = (up - along * up.dot(along)).normalized()
    back = -along
    frame = Matrix((back.cross(up), back, up)).transposed().to_4x4()   # columns: the weapon's X, Y, Z
    frame.translation = bone.head_local + along * bone.length * 0.55
    weapon.parent, weapon.parent_type, weapon.parent_bone = rig, 'BONE', name
    weapon.matrix_parent_inverse = (bone.matrix_local @ Matrix.Translation((0, bone.length, 0))).inverted()
    weapon.matrix_basis = frame
    weapon["gla_own"], weapon["gla_part"], weapon["gla_bone"] = True, "Weapon" + hand, name   # stays when the character is regenerated


def export_item(context, obj, path):
    tree = [obj] + list(obj.children_recursive)
    for other in context.view_layer.objects:
        other.select_set(other in tree)
    context.view_layer.objects.active = obj
    world = obj.matrix_world.copy()
    parent, kind, bone, inverse, basis = obj.parent, obj.parent_type, obj.parent_bone, obj.matrix_parent_inverse.copy(), obj.matrix_basis.copy()
    obj.parent = None
    obj.matrix_world = Matrix.Identity(4)
    try:
        bpy.ops.export_scene.gltf(filepath=path, export_format='GLB', use_selection=True, export_animations=False)
    finally:
        if parent:
            obj.parent, obj.parent_type, obj.parent_bone = parent, kind, bone
            obj.matrix_parent_inverse, obj.matrix_basis = inverse, basis
        else:
            obj.matrix_world = world


class OBJECT_OT_GLAItem(bpy.types.Operator):
    """Generate a weapon or pickup at the 3D cursor"""
    bl_idname = "object.gla_item"
    bl_label = "Generate Item"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = context.scene
        obj = build_item(context, s.gla_item_kind, s.gla_item_scale, tuple(s.gla_item_colour), s.cursor.location.copy())
        for other in context.view_layer.objects:
            other.select_set(other == obj)
        context.view_layer.objects.active = obj
        return {'FINISHED'}


class OBJECT_OT_GLAEquip(bpy.types.Operator):
    """Put the selected weapon into the hand of the selected (or only) character"""
    bl_idname = "object.gla_equip"
    bl_label = "Put in Hand"
    bl_options = {'REGISTER', 'UNDO'}

    left: BoolProperty(name="Left hand", default=False)

    def execute(self, context):
        weapon = next((o for o in context.selected_objects if o.get("gla_item")), None)
        rigs = [o for o in context.selected_objects if o.get("gla_character")] or [o for o in context.scene.objects if o.get("gla_character")]
        try:
            if weapon is None or not rigs:
                raise ValueError("Select a generated weapon (and have a character)")
            equip(context, weapon, rigs[0], 'Left' if self.left else 'Right')
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class OBJECT_OT_GLAItemExport(bpy.types.Operator):
    """Export the selected item as GLB, at the origin"""
    bl_idname = "object.gla_item_export"
    bl_label = "Export Item"

    filepath: bpy.props.StringProperty(subtype='FILE_PATH')

    def invoke(self, context, event):
        self.filepath = self.filepath or "item.glb"
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        obj = context.view_layer.objects.active
        if obj is None or not obj.get("gla_item"):
            self.report({'ERROR'}, "Select a generated item")
            return {'CANCELLED'}
        try:
            export_item(context, obj, bpy.path.ensure_ext(self.filepath, ".glb"))
        except (OSError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


def _draw_items(layout, scene):
    col = layout.column(align=True)
    col.prop(scene, "gla_item_kind", text="")
    col.prop(scene, "gla_item_scale")
    col.prop(scene, "gla_item_colour", text="Accent")
    big = layout.row()
    big.scale_y = 1.4
    big.operator("object.gla_item", icon='MODIFIER')
    col = layout.column(align=True)
    row = col.row(align=True)
    row.operator("object.gla_equip", text="Right Hand", icon='VIEW_PAN').left = False
    row.operator("object.gla_equip", text="Left Hand").left = True
    col.operator("object.gla_item_export", icon='EXPORT')


ITEM_CLASSES = (OBJECT_OT_GLAItem, OBJECT_OT_GLAEquip, OBJECT_OT_GLAItemExport)
ITEM_PROPS = {
    "gla_item_kind": lambda: EnumProperty(name="Item", items=ITEM_ITEMS, default='RIFLE'),
    "gla_item_scale": lambda: FloatProperty(name="Scale", default=1.0, min=0.2, max=5.0),
    "gla_item_colour": lambda: FloatVectorProperty(name="Accent", subtype='COLOR', size=3, min=0, max=1, default=(0.75, 0.05, 0.03)),
}
