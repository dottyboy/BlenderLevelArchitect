"""Vehicle generator for strategy and action games: separate parts with their pivots where the game turns them.

    <name> (empty, on the ground)
      Hull
        Turret      turns about Z
          Barrel    tilts about X
      Wheel_L1.. / Wheel_R1..   spin about X
      Track_L / Track_R

The vehicle faces -Y, its left side is +X. Painted parts share one atlas (both sides mirrored); the team colour is a
material of its own, GLA_Team_<name>, so a game can swap it per player.
"""

import math

import bpy
import numpy as np
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty
from mathutils import Matrix, Vector

from .model_textures import _noise, _to_srgb, atlas_material, material_image

VEHICLE_ITEMS = (('TANK', "Tank", "Tracks, turret and gun"), ('APC', "Armoured carrier", "Eight wheels and a small turret"),
                 ('JEEP', "Jeep", "Four wheels and a pintle gun"), ('TRUCK', "Truck", "Cab and cargo bed"),
                 ('ARTILLERY', "Artillery", "Tracks and a long gun at the back"))
CAMO_ITEMS = (('PLAIN', "Plain", ""), ('CAMO', "Camouflage", ""), ('PANELS', "Panels", ""))
_CELLS = ("Hull", "Turret", "Barrel", "Wheel", "Track", "Cab")
_GRID = 3
# length, width, hull height, wheel radius, wheels per side, tracks, turret (length, width, height, y) or None, barrel length
_SPECS = {
    'TANK': (6.0, 3.2, 0.8, 0.42, 5, True, (2.6, 2.1, 0.75, 0.3), 3.2),
    'APC': (6.2, 2.8, 1.2, 0.55, 4, False, (1.4, 1.3, 0.5, -0.4), 1.5),
    'JEEP': (3.6, 1.9, 0.6, 0.42, 2, False, (0.5, 0.5, 0.35, 0.5), 0.9),
    'TRUCK': (6.4, 2.5, 0.5, 0.55, 3, False, None, 0.0),
    'ARTILLERY': (6.4, 3.1, 0.8, 0.42, 6, True, (2.4, 2.4, 1.1, 1.3), 4.6),
}


def _prism(profile, x0, x1):
    """A side profile [(y, z)] (counter-clockwise seen from +X) extruded from x0 to x1."""
    n = len(profile)
    verts = [Vector((x, y, z)) for x in (x0, x1) for y, z in profile]
    faces = [tuple(range(n - 1, -1, -1)), tuple(range(n, 2 * n))]
    faces += [(i, (i + 1) % n, (i + 1) % n + n, i + n) for i in range(n)]
    volume = sum(verts[f[0]].dot(verts[f[i]].cross(verts[f[i + 1]])) for f in faces for i in range(1, len(f) - 1))
    if volume < 0:
        faces = [tuple(reversed(f)) for f in faces]
    return verts, faces


def _wheel(radius, width, sides=12):
    return _prism([(radius * math.cos(2 * math.pi * k / sides), radius * math.sin(2 * math.pi * k / sides)) for k in range(sides)],
                  -width / 2, width / 2)


def _slab(length, height, width, front=0.0, back=0.0, taper_x=1.0):
    """A box standing on z = 0 whose front (-Y) and back slope in towards the top; taper_x narrows the top."""
    h = length / 2
    verts, faces = _prism([(-h, 0), (h, 0), (h - back, height), (-h + front, height)], -width / 2, width / 2)
    for v in verts:
        if v.z > height / 2:
            v.x *= taper_x
    return verts, faces


def vehicle_parts(kind, scale=1.0, width=1.0, length=1.0, turret=1.0, barrel=1.0):
    """{name: (parent name or None, pivot in the world, verts about the pivot, faces, cell, is team colour)}"""
    L, W, H, R, wheels, tracks, tur, gun = _SPECS[kind]
    L, W, H, R = L * length * scale, W * width * scale, H * scale, R * scale
    out = {}

    def add(name, parent, pivot, mesh, cell, team=False):
        out[name] = (parent, Vector(pivot), mesh[0], mesh[1], cell, team)

    track_w = 0.18 * W
    wheel_w = track_w * (0.8 if tracks else 1.0)
    side_x = W / 2 - wheel_w / 2
    hull_w = W - 2 * track_w * 1.02 if tracks or kind in ('JEEP', 'TRUCK') else W - 2 * wheel_w * 1.05
    floor = R * (1.0 if tracks else 0.9)
    add("Hull", None, (0, 0, floor), _slab(L * (0.96 if tracks else 1.0), H, hull_w, H * 0.9 if kind != 'TRUCK' else 0.0,
                                           H * 0.25 if kind != 'TRUCK' else 0.0), "Hull")
    span = L - 2 * R * (1.0 if tracks else 1.25)
    for side, s in (("L", 1.0), ("R", -1.0)):
        for i in range(wheels):
            y = -span / 2 + span * i / max(1, wheels - 1)
            add("Wheel_%s%d" % (side, i + 1), "Hull", (s * side_x, y, R), _wheel(R * (0.82 if tracks else 1.0), wheel_w), "Wheel")
        if tracks:
            # the run of the track as one closed band around the wheels
            arc = [math.pi / 2 + math.pi * k / 6 for k in range(7)]
            outer = [(-span / 2 + R * math.cos(a), R + R * math.sin(a)) for a in arc] + \
                    [(span / 2 - R * math.cos(a), R - R * math.sin(a)) for a in arc]
            x0, x1 = sorted((s * (W / 2 - track_w), s * (W / 2)))
            verts, faces = _prism(outer, x0, x1)
            # open the sides so the wheels show: keep only the band
            faces = [f for f in faces if len(f) == 4]
            add("Track_" + side, "Hull", (0, 0, 0), (verts, faces), "Track")
        # a team-coloured plate on each side of the hull
        plate_x = s * (hull_w / 2 + 0.012 * scale)
        add("Team_" + side, "Hull", (plate_x, 0, floor + H * 0.35),
            _prism([(-L * 0.12, 0), (L * 0.12, 0), (L * 0.12, H * 0.3), (-L * 0.12, H * 0.3)], -0.012 * scale, 0.012 * scale), "Hull", True)
    top = floor + H
    if kind in ('TRUCK', 'JEEP'):
        cab_l = L * (0.28 if kind == 'TRUCK' else 0.3)
        cab_h = (1.4 if kind == 'TRUCK' else 0.55) * scale
        cab_y = -L / 2 + cab_l / 2 + (0.0 if kind == 'TRUCK' else L * 0.27)
        add("Cab", "Hull", (0, cab_y, top), _slab(cab_l, cab_h, W * 0.86, cab_h * 0.35, 0.0, 0.92), "Cab")
    if kind == 'TRUCK':
        bed_l = L * 0.64
        add("Cargo", "Hull", (0, L / 2 - bed_l / 2, top), _slab(bed_l, 1.2 * scale, W * 0.92, 0.0, 0.0, 0.8), "Turret")
        add("Team_Roof", "Cab", (0, -L / 2 + L * 0.14, top + 1.4 * scale),
            _slab(L * 0.14, 0.04 * scale, W * 0.5), "Cab", True)
    if tur:
        t_l, t_w, t_h, t_y = (v * scale for v in tur)
        t_l, t_w, t_h = t_l * turret, t_w * turret, t_h * turret
        base = top + (0.55 * scale if kind == 'JEEP' else 0.0)
        y = t_y * length
        add("Turret", "Hull", (0, y, base), _slab(t_l, t_h, t_w, t_h * 0.55, t_h * 0.2, 0.82), "Turret")
        add("Team_Turret", "Turret", (0, y + t_l * 0.12, base + t_h),
            _slab(t_l * 0.3, 0.05 * scale, t_w * 0.5), "Turret", True)
        g = gun * barrel * scale
        r = (0.11 if kind != 'JEEP' else 0.05) * scale
        pivot = (0, y - t_l / 2 + t_h * 0.3, base + t_h * 0.5)
        verts, faces = _prism([(r * math.cos(2 * math.pi * k / 8), r * math.sin(2 * math.pi * k / 8)) for k in range(8)], 0, g)
        turn = Matrix.Rotation(-math.pi / 2, 3, 'Z')                      # the extrusion axis becomes -Y
        add("Barrel", "Turret", pivot, ([turn @ v for v in verts], faces), "Barrel")
    return out


def _project(verts, faces, cell, low, size):
    """Box projection into the part's cell: each of the three directions has its own strip; both sides share it."""
    index = _CELLS.index(cell)
    column, row = index % _GRID, index // _GRID
    uvs = []
    for face in faces:
        normal = (verts[face[1]] - verts[face[0]]).cross(verts[face[2]] - verts[face[0]])
        axis = max(range(3), key=lambda i: abs(normal[i]))
        a, b = [(1, 2), (0, 2), (0, 1)][axis]
        corners = []
        for i in face:
            u = (verts[i][a] - low[a]) / size[a]
            v = (verts[i][b] - low[b]) / size[b]
            corners.append(((column + 0.01 + 0.98 * min(1, max(0, u))) / _GRID,
                            (row + (axis + 0.02 + 0.96 * min(1, max(0, v))) / 3) / _GRID))
        uvs.append(corners)
    return uvs


def paint_vehicle(colour, pattern='CAMO', seed=0, size=1024):
    atlas = np.zeros((size, size, 4), dtype=np.float32)
    atlas[..., 3] = 1.0
    step = size // _GRID
    rng = np.random.default_rng(seed)
    base = _to_srgb(colour)
    for index, name in enumerate(_CELLS):
        column, row = index % _GRID, index // _GRID
        u = np.tile((np.arange(step) + 0.5) / step, (step, 1))
        v = (u.T * 3) % 1                                          # inside one of the three strips
        tile = np.ones((step, step, 3), dtype=np.float32) * base
        shade = 1.0 + 0.07 * _noise(rng, step, 30) + 0.06 * _noise(rng, step, 5)
        if name == "Track":
            tile[:] = (0.13, 0.12, 0.11)
            shade[(u * 24) % 1 < 0.3] *= 1.9
        elif name == "Wheel":
            tile[:] = (0.09, 0.09, 0.09)
            radius = np.hypot(u - 0.5, v - 0.5)
            tile[radius < 0.3] = base * 0.8
            tile[radius < 0.08] = base * 0.45
        elif name == "Barrel":
            tile[:] = base * 0.6
        else:
            if pattern == 'CAMO':
                blot = _noise(rng, step, 8)
                tile[blot > 0.2] = base * 0.55
                tile[blot < -0.3] = np.clip(base * 1.45 + 0.05, 0, 1)
            elif pattern == 'PANELS':
                seam = (np.abs((u * 4) % 1 - 0.5) < 0.012) | (np.abs(v - 0.75) < 0.012)
                shade[seam] *= 0.6
            shade *= 0.8 + 0.2 * np.minimum(1.0, v * 3)            # dirt towards the bottom
            if name == "Cab":
                glass = (v > 0.55) & (v < 0.85) & (np.abs((u * 2) % 1 - 0.5) < 0.38) & ((u.T * 3) < 2)
                tile[glass] = (0.12, 0.2, 0.26)
        atlas[row * step:(row + 1) * step, column * step:(column + 1) * step, :3] = np.clip(tile * shade[..., None], 0, 1)
    return atlas


def find_vehicle(context):
    obj = context.view_layer.objects.active
    while obj is not None and not obj.get("gla_vehicle"):
        obj = obj.parent
    return obj


def _tree(root):
    return [root] + list(root.children_recursive)


def build_vehicle(context, kind='TANK', scale=1.0, width=1.0, length=1.0, turret=1.0, barrel=1.0, colour=(0.09, 0.13, 0.05),
                  team=(0.6, 0.03, 0.02), pattern='CAMO', seed=0, location=(0, 0, 0), replace=None, keep_texture=False):
    """-> the root empty. With `replace` (an earlier vehicle) the user's own parts move over."""
    own, kept = [], None
    if replace is not None:
        location = replace.location.copy()
        context.view_layer.update()
        old = _tree(replace)
        if keep_texture:
            kept = next((o.data.materials[0] for o in old if o.type == 'MESH' and not o.get("gla_own") and o.data.materials
                         and material_image(o.data.materials[0])), None)
        for obj in old:
            if obj.get("gla_own"):
                local = replace.matrix_world.inverted() @ obj.matrix_world
                obj.parent = None
                own.append((obj, local))
        for obj in [o for o in old if not o.get("gla_own")]:
            bpy.data.objects.remove(obj)
    root = bpy.data.objects.new(kind.title(), None)
    root["gla_vehicle"] = kind
    context.scene.collection.objects.link(root)
    paint = kept or atlas_material("GLA_" + root.name, paint_vehicle(colour, pattern, seed))
    team_material = bpy.data.materials.new("GLA_Team_" + root.name)
    team_material.use_nodes = True
    bsdf = next(n for n in team_material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs["Base Color"].default_value = (*team, 1.0)
    team_material.diffuse_color = (*team, 1.0)
    parts = vehicle_parts(kind, scale, width, length, turret, barrel)
    # the extent of everything sharing a cell, so that mirrored parts project alike
    extents = {}
    for _name, (_p, _pivot, verts, _f, cell, _t) in parts.items():
        low, high = extents.get(cell, (verts[0].copy(), verts[0].copy()))
        for v in verts:
            low = Vector(map(min, low, v))
            high = Vector(map(max, high, v))
        extents[cell] = (low, high)
    made = {None: root}
    pivots = {None: Vector((0, 0, 0))}
    taken = {o.get("gla_part"): o for o, _ in own}
    for name, (parent, pivot, verts, faces, cell, is_team) in parts.items():
        pivots[name] = pivot
        if name in taken:
            made[name] = taken[name]
            continue
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([tuple(v) for v in verts], [], faces)
        low, high = extents[cell]
        layer = mesh.uv_layers.new(name="UVMap")
        for polygon, corners in zip(mesh.polygons, _project(verts, faces, cell, low, Vector(max(1e-6, b - a) for a, b in zip(low, high)))):
            for loop, uv in zip(polygon.loop_indices, corners):
                layer.data[loop].uv = uv
        mesh.materials.append(team_material if is_team else paint)
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        obj["gla_part"] = name
        context.scene.collection.objects.link(obj)
        made[name] = obj
    # parents first (the table is in that order); positions are relative to the parent's pivot
    for name, (parent, pivot, *_rest) in parts.items():
        obj = made[name]
        if name not in taken:
            obj.parent = made[parent]
            obj.location = pivot - pivots[parent]
    root.location = location
    context.view_layer.update()
    for obj, local in own:
        parent = made.get(obj.get("gla_parent") or None, root)
        world = root.matrix_world @ local
        obj.parent = parent
        obj.matrix_parent_inverse = Matrix.Identity(4)
        context.view_layer.update()
        obj.matrix_world = world
        context.view_layer.update()
    return root


def use_own_vehicle_part(context, obj, target):
    """The user's mesh takes the place of the part `target`, keeping its name, pivot rules and children."""
    root = target
    while root is not None and not root.get("gla_vehicle"):
        root = root.parent
    if root is None or target == root or obj == target or obj.type != 'MESH':
        raise ValueError("Select your mesh, then the vehicle part it replaces (active)")
    context.view_layer.update()
    name, parent = target["gla_part"], target.parent
    world, pivot = obj.matrix_world.copy(), target.matrix_world.translation.copy()
    # the user's mesh gets the old part's pivot, so that the game turns it about the same point
    obj.data = obj.data.copy()
    obj.data.transform(Matrix.Translation(-pivot) @ world)
    obj.parent = None
    obj.matrix_world = Matrix.Translation(pivot)
    context.view_layer.update()
    children = [(c, c.matrix_world.copy()) for c in target.children]
    bpy.data.objects.remove(target)
    obj.name = name
    obj["gla_part"], obj["gla_own"] = name, True
    obj["gla_parent"] = parent.get("gla_part", "") if parent else ""
    for child, at in [(obj, Matrix.Translation(pivot))] + children:
        child.parent = parent if child == obj else obj
        child.matrix_parent_inverse = Matrix.Identity(4)
        context.view_layer.update()
        child.matrix_world = at
        context.view_layer.update()


def export_vehicle(context, root, path):
    for obj in context.view_layer.objects:
        obj.select_set(obj in _tree(root))
    context.view_layer.objects.active = root
    at = root.location.copy()
    root.location = (0, 0, 0)
    try:
        bpy.ops.export_scene.gltf(filepath=path, export_format='GLB', use_selection=True, export_animations=False)
    finally:
        root.location = at


class OBJECT_OT_GLAVehicle(bpy.types.Operator):
    """Generate a vehicle at the 3D cursor, or regenerate the selected one keeping your own parts"""
    bl_idname = "object.gla_vehicle"
    bl_label = "Generate Vehicle"
    bl_options = {'REGISTER', 'UNDO'}

    new: BoolProperty(name="Always a new one", default=False)

    def execute(self, context):
        s = context.scene
        old = None if self.new else find_vehicle(context)
        root = build_vehicle(context, s.gla_veh_kind, s.gla_veh_scale, s.gla_veh_width, s.gla_veh_length, s.gla_veh_turret,
                             s.gla_veh_barrel, tuple(s.gla_veh_colour), tuple(s.gla_veh_team), s.gla_veh_pattern, s.gla_veh_seed,
                             s.cursor.location.copy(), old, s.gla_veh_keep_texture)
        for obj in context.view_layer.objects:
            obj.select_set(obj == root)
        context.view_layer.objects.active = root
        return {'FINISHED'}


class OBJECT_OT_GLAVehiclePart(bpy.types.Operator):
    """Replace the active vehicle part with the other selected mesh"""
    bl_idname = "object.gla_vehicle_part"
    bl_label = "Replace Active Part"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        target = context.view_layer.objects.active
        mine = [o for o in context.selected_objects if o != target]
        try:
            if target is None or len(mine) != 1 or not target.get("gla_part"):
                raise ValueError("Select your mesh, then the vehicle part it replaces (active)")
            use_own_vehicle_part(context, mine[0], target)
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class OBJECT_OT_GLAVehicleExport(bpy.types.Operator):
    """Export the vehicle as GLB, its parts as separate nodes"""
    bl_idname = "object.gla_vehicle_export"
    bl_label = "Export Vehicle"

    filepath: bpy.props.StringProperty(subtype='FILE_PATH')

    def invoke(self, context, event):
        self.filepath = self.filepath or "vehicle.glb"
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        root = find_vehicle(context)
        if root is None:
            self.report({'ERROR'}, "Select a generated vehicle")
            return {'CANCELLED'}
        try:
            export_vehicle(context, root, bpy.path.ensure_ext(self.filepath, ".glb"))
        except (OSError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


def _draw_vehicles(layout, scene):
    col = layout.column(align=True)
    col.prop(scene, "gla_veh_kind", text="")
    for name in ("scale", "width", "length", "turret", "barrel"):
        col.prop(scene, "gla_veh_" + name)
    col.prop(scene, "gla_veh_pattern", text="Paint")
    col.prop(scene, "gla_veh_seed")
    row = col.row(align=True)
    row.prop(scene, "gla_veh_colour", text="")
    row.prop(scene, "gla_veh_team", text="")
    col.prop(scene, "gla_veh_keep_texture")
    big = layout.row()
    big.scale_y = 1.4
    big.operator("object.gla_vehicle", icon='AUTO')
    col = layout.column(align=True)
    col.operator("object.gla_vehicle_part", icon='MESH_DATA')
    col.operator("object.gla_vehicle_export", icon='EXPORT')


def _factor(name):
    return lambda: FloatProperty(name=name, default=1.0, min=0.5, max=2.0)


VEHICLE_CLASSES = (OBJECT_OT_GLAVehicle, OBJECT_OT_GLAVehiclePart, OBJECT_OT_GLAVehicleExport)
VEHICLE_PROPS = {
    "gla_model_kind": lambda: EnumProperty(name="Model", items=(('HUMANOID', "Humanoid", ""), ('VEHICLE', "Vehicle", ""), ('ITEM', "Item", "")), default='HUMANOID'),
    "gla_veh_kind": lambda: EnumProperty(name="Vehicle", items=VEHICLE_ITEMS, default='TANK'),
    "gla_veh_scale": _factor("Scale"), "gla_veh_width": _factor("Width"), "gla_veh_length": _factor("Length"),
    "gla_veh_turret": _factor("Turret"), "gla_veh_barrel": _factor("Barrel"),
    "gla_veh_pattern": lambda: EnumProperty(name="Paint", items=CAMO_ITEMS, default='CAMO'),
    "gla_veh_seed": lambda: IntProperty(name="Paint seed", default=0, min=0),
    "gla_veh_colour": lambda: FloatVectorProperty(name="Paint", subtype='COLOR', size=3, min=0, max=1, default=(0.09, 0.13, 0.05)),
    "gla_veh_team": lambda: FloatVectorProperty(name="Team", subtype='COLOR', size=3, min=0, max=1, default=(0.6, 0.03, 0.02)),
    "gla_veh_keep_texture": lambda: BoolProperty(name="Keep painted texture", default=False),
}
