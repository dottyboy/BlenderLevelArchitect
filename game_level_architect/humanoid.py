"""Humanoid generator: a Mixamo-named skeleton in T-pose with a rigid part on every bone (like an action figure),
symmetric about X with optional one-sided gear, the user's own parts, and animations retargeted from a library.

The character faces -Y, its left side is +X. Nothing is skinned: each part is a mesh parented to one bone.
"""

import math
import os

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty
from mathutils import Matrix, Vector

from .animations import _remove_new, _snapshot
from .model_textures import CAP_STRIP, PATTERN_ITEMS, atlas_material, cell_uv, material_image, paint_atlas

CHARACTER_NAME = "Humanoid"
_SIDES = (("Left", 1.0), ("Right", -1.0))
_ADDON_ITEMS = (('SHOULDER_PAD', "Shoulder pad", "", 1), ('ARM_GUN', "Arm gun", "", 2), ('BACKPACK', "Backpack", "", 4),
                ('ANTENNA', "Antenna", "", 8), ('HOLSTER', "Holster", "", 16))
_PART_BONES = ("Hips", "Spine", "Spine1", "Spine2", "Neck", "Head") + tuple(
    side + b for side, _ in _SIDES for b in ("Shoulder", "Arm", "ForeArm", "Hand", "UpLeg", "Leg", "Foot"))


def humanoid_joints(height=1.8, shoulders=1.0, hips=1.0, head=1.0, legs=1.0, arms=1.0):
    """{bone: (head, tail, parent)} in T-pose; exactly mirrored, feet on the floor, the crown at `height`."""
    h = height
    head_size = 0.135 * h * head
    hip_z = min(0.53 * h * legs, 0.62 * h)
    neck_z = h - head_size - 0.045 * h
    trunk = neck_z - hip_z
    z = lambda f: hip_z + trunk * f
    joints = {}

    def bone(name, a, b, parent):
        joints[name] = (Vector(a), Vector(b), parent)

    bone("Hips", (0, 0, hip_z), (0, 0, z(0.18)), None)
    bone("Spine", (0, 0, z(0.18)), (0, 0, z(0.45)), "Hips")
    bone("Spine1", (0, 0, z(0.45)), (0, 0, z(0.7)), "Spine")
    bone("Spine2", (0, 0, z(0.7)), (0, 0, neck_z), "Spine1")
    bone("Neck", (0, 0, neck_z), (0, 0, h - head_size), "Spine2")
    bone("Head", (0, 0, h - head_size), (0, 0, h), "Neck")
    shoulder_x, hip_x = 0.105 * h * shoulders, 0.052 * h * hips
    upper, fore, hand = 0.16 * h * arms, 0.145 * h * arms, 0.095 * h * arms
    arm_z = z(0.9)
    knee_z, ankle_z = hip_z * 0.52, 0.045 * h
    for side, s in _SIDES:
        bone(side + "Shoulder", (s * 0.02 * h, 0, arm_z), (s * shoulder_x, 0, arm_z), "Spine2")
        x = shoulder_x
        bone(side + "Arm", (s * x, 0, arm_z), (s * (x + upper), 0, arm_z), side + "Shoulder")
        bone(side + "ForeArm", (s * (x + upper), 0, arm_z), (s * (x + upper + fore), 0, arm_z), side + "Arm")
        bone(side + "Hand", (s * (x + upper + fore), 0, arm_z), (s * (x + upper + fore + hand), 0, arm_z), side + "ForeArm")
        bone(side + "UpLeg", (s * hip_x, 0, hip_z - 0.02 * h), (s * hip_x, 0, knee_z), "Hips")
        bone(side + "Leg", (s * hip_x, 0, knee_z), (s * hip_x, 0, ankle_z), side + "UpLeg")
        bone(side + "Foot", (s * hip_x, 0, ankle_z), (s * hip_x, -0.07 * h, 0.015 * h), side + "Leg")
        bone(side + "ToeBase", (s * hip_x, -0.07 * h, 0.015 * h), (s * hip_x, -0.11 * h, 0.015 * h), side + "Foot")
    return joints


def _loft(rings, sides=8):
    """A closed mesh through rings of (centre, u, v): u and v are the half-axes of that cross-section.
    -> verts, faces, per face its corners' texture coordinates (side unrolled above, the two caps below)."""
    verts, faces, uvs = [], [], []
    for centre, u, v in rings:
        for k in range(sides):
            a = 2 * math.pi * (k + 0.5) / sides
            verts.append(Vector(centre) + Vector(u) * math.cos(a) + Vector(v) * math.sin(a))
    for r in range(len(rings) - 1):
        for k in range(sides):
            a, b = r * sides + k, r * sides + (k + 1) % sides
            faces.append((a, b, b + sides, a + sides))
            low, high = (CAP_STRIP + (1 - CAP_STRIP) * i / (len(rings) - 1) for i in (r, r + 1))
            uvs.append(((k / sides, low), ((k + 1) / sides, low), ((k + 1) / sides, high), (k / sides, high)))
    faces.append(tuple(range(sides - 1, -1, -1)))
    faces.append(tuple(range((len(rings) - 1) * sides, len(rings) * sides)))
    for u_mid, order in ((0.25, range(sides - 1, -1, -1)), (0.75, range(sides))):
        radius = CAP_STRIP * 0.45
        uvs.append(tuple((u_mid + radius * math.cos(2 * math.pi * (k + 0.5) / sides),
                          CAP_STRIP / 2 + radius * math.sin(2 * math.pi * (k + 0.5) / sides)) for k in order))
    # outward whatever the direction of the axis
    volume = 0.0
    for face in faces:
        for i in range(1, len(face) - 1):
            volume += verts[face[0]].dot(verts[face[i]].cross(verts[face[i + 1]]))
    if volume < 0:
        faces = [tuple(reversed(f)) for f in faces]
        uvs = [tuple(reversed(f)) for f in uvs]
    return verts, faces, uvs


def _segment(a, b, profile, flat=1.0, sides=8):
    """A limb from a to b; profile = [(position 0..1, radius)], flat scales the second half-axis."""
    axis = (b - a).normalized()
    u = axis.orthogonal().normalized() if abs(axis.y) > 0.9 else Vector((0, 1, 0)).cross(axis).normalized()
    v = axis.cross(u).normalized()
    return _loft([(a.lerp(b, t), u * r, v * r * flat) for t, r in profile], sides)


def _box(centre, size):
    cx, cy, cz = centre
    sx, sy, sz = (s / 2 for s in size)
    return _loft([((cx, cy, cz + dz * sz), (sx * math.sqrt(2), 0, 0), (0, sy * math.sqrt(2), 0)) for dz in (-1, 1)], 4)


def humanoid_parts(joints, height, bulk=1.0):
    """{part bone: (verts, faces, uvs, material slot)}: right limbs are the exact mirror of the left ones."""
    h, w = height, height * bulk
    J = {k: v[0] for k, v in joints.items()}
    parts = {}

    def ring(z, rx, ry, y=0.0):
        return ((0, y, z), (rx, 0, 0), (0, ry, 0))

    chest = abs(J["LeftArm"].x)
    hip_half = abs(J["LeftUpLeg"].x)
    waist = max(hip_half * 0.95, 0.05 * w)
    parts["Hips"] = _loft([ring(J["Hips"].z - 0.05 * h, hip_half * 1.25, 0.045 * w), ring(J["Spine"].z, waist * 1.1, 0.05 * w)]) + ('secondary',)
    parts["Spine"] = _loft([ring(J["Spine"].z, waist, 0.045 * w), ring(J["Spine1"].z, waist * 1.1, 0.05 * w)]) + ('primary',)
    parts["Spine1"] = _loft([ring(J["Spine1"].z, waist * 1.1, 0.052 * w), ring(J["Spine2"].z, chest * 0.85, 0.062 * w)]) + ('primary',)
    parts["Spine2"] = _loft([ring(J["Spine2"].z, chest * 0.88, 0.065 * w), ring(J["LeftArm"].z, chest * 0.95, 0.06 * w),
                             ring(J["Neck"].z, chest * 0.45, 0.04 * w)]) + ('primary',)
    neck_top = joints["Neck"][1]
    parts["Neck"] = _segment(J["Neck"], neck_top, [(0, 0.028 * w), (1, 0.026 * w)]) + ('skin',)
    size = joints["Head"][1].z - J["Head"].z
    parts["Head"] = _loft([ring(J["Head"].z, size * 0.22, size * 0.26, -size * 0.05), ring(J["Head"].z + size * 0.25, size * 0.36, size * 0.42),
                           ring(J["Head"].z + size * 0.65, size * 0.4, size * 0.46), ring(J["Head"].z + size * 0.9, size * 0.3, size * 0.34),
                           ring(J["Head"].z + size, size * 0.12, size * 0.14)], 10) + ('skin',)
    limbs = (("Shoulder", 'primary', [(0.35, 0.03), (1, 0.034)], 1.0), ("Arm", 'primary', [(0, 0.033), (0.25, 0.035), (1, 0.024)], 1.0),
             ("ForeArm", 'secondary', [(0, 0.025), (0.3, 0.029), (1, 0.018)], 1.0), ("Hand", 'skin', [(0, 0.018), (0.4, 0.028), (1, 0.016)], 0.45),
             ("UpLeg", 'secondary', [(0, 0.05), (0.2, 0.052), (1, 0.032)], 1.0), ("Leg", 'secondary', [(0, 0.033), (0.3, 0.037), (1, 0.022)], 1.0))
    for name, slot, profile, flat in limbs:
        a, b = joints["Left" + name][0], joints["Left" + name][1]
        parts["Left" + name] = _segment(a, b, [(t, r * w) for t, r in profile], flat) + (slot,)
    ankle = J["LeftFoot"]
    toe = joints["LeftToeBase"][1]
    parts["LeftFoot"] = _loft([((ankle.x, y, z), (rx, 0, 0), (0, 0, rz)) for y, z, rx, rz in (
        (0.025 * h, 0.028 * h, 0.024 * w, 0.028 * h), (-0.02 * h, 0.032 * h, 0.028 * w, 0.032 * h), (toe.y, 0.016 * h, 0.026 * w, 0.016 * h))]) + ('primary',)
    for key in [k for k in parts if k.startswith("Left")]:
        verts, faces, uvs, slot = parts[key]
        parts["Right" + key[4:]] = ([Vector((-v.x, v.y, v.z)) for v in verts], [tuple(reversed(f)) for f in faces],
                                    [tuple(reversed(f)) for f in uvs], slot)
    return parts


def humanoid_addons(joints, height, chosen, side):
    """{name: (bone, verts, faces, uvs, material slot)}: gear on one side only (or on the back / head)."""
    h = height
    s = 1.0 if side == 'LEFT' else -1.0
    name = "Left" if side == 'LEFT' else "Right"
    out = {}
    if 'SHOULDER_PAD' in chosen:
        top = joints[name + "Arm"][0] + Vector((s * 0.015 * h, 0, 0.012 * h))
        verts, faces, uvs = _loft([(top + Vector((0, 0, dz * h)), Vector((r * h, 0, 0)), Vector((0, r * h * 1.15, 0)))
                              for dz, r in ((-0.012, 0.055), (0.02, 0.048), (0.04, 0.022))], 10)
        out["ShoulderPad"] = (name + "Arm", verts, faces, uvs, 'accent')
    if 'ARM_GUN' in chosen:
        a, b = joints[name + "ForeArm"][0], joints[name + "Hand"][1]
        verts, faces, uvs = _segment(a.lerp(b, 0.15), b + (b - a).normalized() * 0.08 * h, [(0, 0.036 * h), (0.65, 0.042 * h), (0.7, 0.022 * h), (1, 0.02 * h)])
        out["ArmGun"] = (name + "ForeArm", verts, faces, uvs, 'accent')
    if 'BACKPACK' in chosen:
        chest = joints["Spine1"][0]
        verts, faces, uvs = _box((0, 0.095 * h, chest.z + 0.06 * h), (0.15 * h, 0.07 * h, 0.17 * h))
        out["Backpack"] = ("Spine2", verts, faces, uvs, 'accent')
    if 'ANTENNA' in chosen:
        base = joints["Head"][0] + Vector((s * 0.05 * h, 0.01 * h, 0.07 * h))
        verts, faces, uvs = _segment(base, base + Vector((s * 0.02 * h, 0.03 * h, 0.14 * h)), [(0, 0.006 * h), (1, 0.002 * h)], 1.0, 6)
        out["Antenna"] = ("Head", verts, faces, uvs, 'accent')
    if 'HOLSTER' in chosen:
        hip = joints[name + "UpLeg"][0]
        verts, faces, uvs = _box((hip.x + s * 0.055 * h, 0, hip.z - 0.08 * h), (0.03 * h, 0.045 * h, 0.11 * h))
        out["Holster"] = (name + "UpLeg", verts, faces, uvs, 'accent')
    return out


def _flat_material(name, colour):
    material = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    material.use_nodes = True
    bsdf = next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs["Base Color"].default_value = (colour[0], colour[1], colour[2], 1.0)
    bsdf.inputs["Roughness"].default_value = 0.8
    material.diffuse_color = (colour[0], colour[1], colour[2], 1.0)
    return material


def _attach(obj, rig, bone_name):
    """Rigidly on a bone, staying where it is in the world."""
    world = obj.matrix_world.copy()
    bone = rig.data.bones[bone_name]
    obj.parent, obj.parent_type, obj.parent_bone = rig, 'BONE', bone_name
    obj.matrix_parent_inverse = (rig.matrix_world @ bone.matrix_local @ Matrix.Translation((0, bone.length, 0))).inverted()
    obj.matrix_basis = world


def find_character(context):
    obj = context.view_layer.objects.active
    while obj is not None and not obj.get("gla_character"):
        obj = obj.parent
    if obj is None:
        obj = next((o for o in context.scene.objects if o.get("gla_character")), None)
    return obj


def build_humanoid(context, height=1.8, shoulders=1.0, hips=1.0, head=1.0, legs=1.0, arms=1.0, bulk=1.0, four_arms=False,
                   addons=(), side='RIGHT', colours=None, location=(0, 0, 0), replace=None,
                   textured=True, pattern='PANELS', seed=0, keep_texture=False):
    """-> the armature. With `replace` (an earlier character) its own parts move over to the new skeleton."""
    colours = colours or {'primary': (0.08, 0.16, 0.35), 'secondary': (0.05, 0.05, 0.07), 'skin': (0.55, 0.33, 0.22), 'accent': (0.8, 0.45, 0.03)}
    own = []
    kept = None
    if replace is not None:
        if keep_texture:
            kept = next((bpy.data.materials.get(c.data.materials[0].name) for c in replace.children
                         if not c.get("gla_own") and c.data.materials and material_image(c.data.materials[0])), None)
        location = replace.location.copy()
        replace.data.pose_position = 'REST'
        context.view_layer.update()
        for child in list(replace.children):
            if child.get("gla_own"):
                local = replace.matrix_world.inverted() @ child.matrix_world
                child.parent = None
                own.append((child, local))
            else:
                bpy.data.objects.remove(child)
        data = replace.data
        bpy.data.objects.remove(replace)
        bpy.data.armatures.remove(data)
    joints = humanoid_joints(height, shoulders, hips, head, legs, arms)
    rig = bpy.data.objects.new(CHARACTER_NAME, bpy.data.armatures.new(CHARACTER_NAME))
    rig["gla_character"] = True
    context.scene.collection.objects.link(rig)
    if context.object is not None and context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    context.view_layer.objects.active = rig
    extra = []
    bpy.ops.object.mode_set(mode='EDIT')
    made = {}
    for name, (a, b, parent) in joints.items():
        bone = rig.data.edit_bones.new("mixamorig:" + name)
        bone.head, bone.tail = a, b
        bone.parent = made.get(parent)
        made[name] = bone
    if four_arms:                                      # the second pair sits lower on the trunk and copies the first
        drop = Vector((0, 0, joints["Spine1"][0].z - joints["LeftArm"][0].z + 0.02 * height))
        for side_name, _ in _SIDES:
            parent = made["Spine1"]
            for part in ("Arm", "ForeArm", "Hand"):
                a, b, _p = joints[side_name + part]
                bone = rig.data.edit_bones.new("extra:" + side_name + part)
                bone.head, bone.tail, bone.parent = a + drop, b + drop, parent
                parent = bone
                extra.append((side_name + part, drop))
    bpy.ops.object.mode_set(mode='OBJECT')
    rig.show_in_front = False

    parts = humanoid_parts(joints, height, bulk)
    gear = humanoid_addons(joints, height, set(addons), side)
    material = kept
    if textured and material is None:
        slots = {part: data[-1] for part, data in parts.items()}
        slots.update({part: data[-1] for part, data in gear.items()})
        material = atlas_material("GLA_" + rig.name, paint_atlas(slots, colours, pattern, seed))

    def add(part, bone_name, verts, faces, uvs, slot):
        mesh = bpy.data.meshes.new(part)
        mesh.from_pydata([tuple(v) for v in verts], [], faces)
        layer = mesh.uv_layers.new(name="UVMap")
        for polygon, corners in zip(mesh.polygons, uvs):
            for loop, (u, v) in zip(polygon.loop_indices, corners):
                layer.data[loop].uv = cell_uv(part, u, v)
        mesh.materials.append(material if material is not None else _flat_material("GLA_Humanoid_" + slot, colours[slot]))
        mesh.update()
        obj = bpy.data.objects.new(part, mesh)
        obj["gla_part"] = part
        context.scene.collection.objects.link(obj)
        context.view_layer.update()
        _attach(obj, rig, bone_name)

    taken = {o.get("gla_part") for o, _ in own}
    for part, (verts, faces, uvs, slot) in parts.items():
        if part not in taken:
            add(part, "mixamorig:" + part, verts, faces, uvs, slot)
    for part, drop in extra:
        verts, faces, uvs, slot = parts[part]
        add("Extra" + part, "extra:" + part, [v + drop for v in verts], faces, uvs, slot)
    for part, (bone_name, verts, faces, uvs, slot) in gear.items():
        if part not in taken:
            add(part, "mixamorig:" + bone_name, verts, faces, uvs, slot)
    rig.location = location
    context.view_layer.update()
    for obj, local in own:
        obj.matrix_world = rig.matrix_world @ local
        context.view_layer.update()
        _attach(obj, rig, obj["gla_bone"])
    return rig


def use_own_part(context, rig, obj, part):
    """The user's mesh takes the place of a generated part and stays through later generations."""
    if part not in _PART_BONES:
        raise ValueError("Unknown part %r" % part)
    if obj.type != 'MESH' or obj == rig:
        raise ValueError("Pick a mesh for the part")
    rig.data.pose_position = 'REST'
    context.view_layer.update()
    world = obj.matrix_world.copy()
    for child in list(rig.children):
        if child != obj and child.get("gla_part") == part:
            bpy.data.objects.remove(child)
    obj.parent = None
    obj.matrix_world = world
    context.view_layer.update()
    obj["gla_part"], obj["gla_own"], obj["gla_bone"] = part, True, "mixamorig:" + part
    _attach(obj, rig, obj["gla_bone"])
    rig.data.pose_position = 'POSE'


def _rotation(matrix):
    return matrix.to_quaternion().normalized().to_matrix()


def _assign(obj, action, slot=None):
    obj.animation_data.action = action
    if hasattr(obj.animation_data, "action_slot") and action is not None and action.slots:
        obj.animation_data.action_slot = slot or action.slots[0]


def retarget(context, source, rig, action_name):
    """Bakes what `source` is doing (its active action) onto the character, whatever the source's bone axes are:
    for each bone the world rotation away from the rest pose is carried over. -> the new action."""
    scene = context.scene
    action = source.animation_data.action
    first, last = (int(round(v)) for v in action.frame_range)
    names = {b.name.split(":")[-1]: b.name for b in source.data.bones}
    SW, TW = source.matrix_world.copy(), rig.matrix_world.copy()
    order = sorted(rig.data.bones, key=lambda b: len(b.parent_recursive))
    rest = {b.name: _rotation(TW @ b.matrix_local) for b in order}
    source_rest = {n: _rotation(SW @ source.data.bones[full].matrix_local) for n, full in names.items()}
    hips_height = (SW @ source.data.bones[names["Hips"]].head_local).z - SW.translation.z
    own_hips = rig.data.bones["mixamorig:Hips"]
    scale = ((TW @ own_hips.head_local).z - TW.translation.z) / hips_height
    result = bpy.data.actions.new(action_name)
    rig.animation_data_create()
    _assign(rig, None)
    rig.animation_data.action = result
    previous = {}
    for frame in range(first, last + 1):
        scene.frame_set(frame)
        context.view_layer.update()
        world = {}
        for bone in order:
            short = bone.name.split(":")[-1]
            parent = bone.parent.name if bone.parent else None
            if short in names:                             # the extra arms follow the bone of the same name
                posed = _rotation(SW @ source.pose.bones[names[short]].matrix)
                world[bone.name] = posed @ source_rest[short].inverted() @ rest[bone.name]
            else:
                world[bone.name] = world[parent] @ rest[parent].inverted() @ rest[bone.name] if parent else rest[bone.name]
            if parent:
                basis = (rest[parent].inverted() @ rest[bone.name]).inverted() @ (world[parent].inverted() @ world[bone.name])
            else:
                basis = rest[bone.name].inverted() @ world[bone.name]
            quat = basis.to_quaternion()
            if bone.name in previous:
                quat.make_compatible(previous[bone.name])
            previous[bone.name] = quat
            pose = rig.pose.bones[bone.name]
            pose.rotation_mode = 'QUATERNION'
            pose.rotation_quaternion = quat
            pose.keyframe_insert("rotation_quaternion", frame=frame)
        moved = SW @ source.pose.bones[names["Hips"]].head - SW @ source.data.bones[names["Hips"]].head_local
        pose = rig.pose.bones[own_hips.name]
        pose.location = (TW @ own_hips.matrix_local).to_3x3().inverted() @ (moved * scale)
        pose.keyframe_insert("location", frame=frame)
    return result


def animate_humanoid(context, rig, library_path):
    """Every animation of a library GLB, retargeted onto the character as NLA tracks. -> their names."""
    if not os.path.isfile(library_path):
        raise ValueError("Pick an animation library .glb (see the Animations mode)")
    scene = context.scene
    frame = scene.frame_current
    before = _snapshot()
    done = []
    try:
        bpy.ops.import_scene.gltf(filepath=library_path)
        source = next((o for o in bpy.data.objects if o not in before["objects"] and o.type == 'ARMATURE'), None)
        if source is None or not source.animation_data:
            raise ValueError("No animated skeleton in %s" % os.path.basename(library_path))
        if not any(b.name.split(":")[-1] == "Hips" for b in source.data.bones):
            raise ValueError("The library's skeleton has no Hips bone: Mixamo bone names are needed")
        clips = [(t.name, t.strips[0].action, getattr(t.strips[0], "action_slot", None)) for t in source.animation_data.nla_tracks if t.strips]
        for track in list(source.animation_data.nla_tracks):
            source.animation_data.nla_tracks.remove(track)
        rig.data.pose_position = 'POSE'
        rig.animation_data_clear()
        baked = []
        for name, action, slot in clips:
            for bone in source.pose.bones:
                bone.matrix_basis = Matrix.Identity(4)
            _assign(source, action, slot)
            baked.append((name, retarget(context, source, rig, name)))
        rig.animation_data.action = None
        for name, action in baked:
            action.use_fake_user = True
            track = rig.animation_data.nla_tracks.new()
            track.name = name
            strip = track.strips.new(name, int(action.frame_range[0]), action)
            if hasattr(strip, "action_slot") and action.slots:
                strip.action_slot = action.slots[0]
            track.mute = True
            done.append(name)
        if baked:                                       # show the first one; the tracks are what gets exported
            _assign(rig, baked[0][1])
    finally:
        kept = {rig.animation_data.nla_tracks[n].strips[0].action for n in done} if done else set()
        before["actions"] |= kept
        _remove_new(before)
        scene.frame_set(frame)
    return done


def export_humanoid(context, rig, path):
    """The character with its parts and animations as one GLB."""
    for obj in context.view_layer.objects:
        obj.select_set(obj == rig or obj in rig.children_recursive)
    context.view_layer.objects.active = rig
    data = rig.animation_data
    shown = data.action if data else None
    if data:
        data.action = None
        for track in data.nla_tracks:
            track.mute = False
    for bone in rig.pose.bones:
        bone.matrix_basis = Matrix.Identity(4)
    try:
        bpy.ops.export_scene.gltf(filepath=path, export_format='GLB', use_selection=True, export_animations=True,
                                  export_animation_mode='NLA_TRACKS', export_force_sampling=True)
    finally:
        if data:
            for track in data.nla_tracks:
                track.mute = True
            if shown:
                _assign(rig, shown)


_ERRORS = (ValueError, OSError, RuntimeError, KeyError)


class OBJECT_OT_GLACharacter(bpy.types.Operator):
    """Generate a humanoid at the 3D cursor, or regenerate the selected one keeping your own parts"""
    bl_idname = "object.gla_character"
    bl_label = "Generate Humanoid"
    bl_options = {'REGISTER', 'UNDO'}

    new: BoolProperty(name="Always a new one", default=False)

    def execute(self, context):
        scene = context.scene
        old = None
        active = context.view_layer.objects.active
        if not self.new and active is not None and (active.get("gla_character") or (active.parent and active.parent.get("gla_character"))):
            old = find_character(context)
        rig = build_humanoid(context, height=scene.gla_char_height, shoulders=scene.gla_char_shoulders, hips=scene.gla_char_hips,
                             head=scene.gla_char_head, legs=scene.gla_char_legs, arms=scene.gla_char_arms, bulk=scene.gla_char_bulk,
                             four_arms=scene.gla_char_four_arms, addons=scene.gla_char_addons, side=scene.gla_char_side,
                             colours={k: tuple(getattr(scene, "gla_char_" + k)) for k in ("primary", "secondary", "skin", "accent")},
                             location=scene.cursor.location.copy(), replace=old, textured=scene.gla_char_textured,
                             pattern=scene.gla_char_pattern, seed=scene.gla_char_seed, keep_texture=scene.gla_char_keep_texture)
        for obj in context.view_layer.objects:
            obj.select_set(obj == rig)
        context.view_layer.objects.active = rig
        return {'FINISHED'}


class OBJECT_OT_GLACharacterPart(bpy.types.Operator):
    """Use the selected mesh as the chosen part of the humanoid"""
    bl_idname = "object.gla_character_part"
    bl_label = "Use Selected as Part"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        mesh = context.view_layer.objects.active
        rig = next((o for o in context.selected_objects if o.get("gla_character")), None) or next(
            (o for o in context.scene.objects if o.get("gla_character")), None)
        try:
            if rig is None or mesh is None:
                raise ValueError("Generate a humanoid and select your mesh")
            use_own_part(context, rig, mesh, context.scene.gla_char_part)
        except _ERRORS as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class OBJECT_OT_GLACharacterAnimate(bpy.types.Operator):
    """Retarget every animation of the library onto the humanoid"""
    bl_idname = "object.gla_character_animate"
    bl_label = "Add Animations"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        try:
            rig = find_character(context)
            if rig is None:
                raise ValueError("Generate a humanoid first")
            names = animate_humanoid(context, rig, bpy.path.abspath(context.scene.gla_char_library))
        except _ERRORS as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, "%d animations added" % len(names))
        return {'FINISHED'}


class OBJECT_OT_GLACharacterExport(bpy.types.Operator):
    """Export the humanoid with its animations as GLB"""
    bl_idname = "object.gla_character_export"
    bl_label = "Export Character"

    filepath: StringProperty(subtype='FILE_PATH')
    filename_ext = ".glb"

    def invoke(self, context, event):
        self.filepath = self.filepath or "character.glb"
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        try:
            rig = find_character(context)
            if rig is None:
                raise ValueError("Generate a humanoid first")
            export_humanoid(context, rig, bpy.path.ensure_ext(self.filepath, ".glb"))
        except _ERRORS as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


def _draw_characters(layout, scene):
    col = layout.column(align=True)
    for name in ("height", "bulk", "shoulders", "hips", "head", "legs", "arms"):
        col.prop(scene, "gla_char_" + name)
    col.prop(scene, "gla_char_four_arms")
    layout.label(text="Gear")
    layout.grid_flow(columns=2, align=True).prop(scene, "gla_char_addons")
    layout.row().prop(scene, "gla_char_side", expand=True)
    row = layout.row(align=True)
    for name in ("primary", "secondary", "skin", "accent"):
        row.prop(scene, "gla_char_" + name, text="")
    col = layout.column(align=True)
    col.prop(scene, "gla_char_textured")
    sub = col.column(align=True)
    sub.enabled = scene.gla_char_textured
    sub.prop(scene, "gla_char_pattern", text="Pattern")
    sub.prop(scene, "gla_char_seed", text="Seed")
    sub.prop(scene, "gla_char_keep_texture")
    big = layout.row()
    big.scale_y = 1.4
    big.operator("object.gla_character", icon='OUTLINER_OB_ARMATURE')
    col = layout.column(align=True)
    col.prop(scene, "gla_char_part", text="Part")
    col.operator("object.gla_character_part", icon='MESH_DATA')
    col = layout.column(align=True)
    col.prop(scene, "gla_char_library", text="Library")
    col.operator("object.gla_character_animate", icon='ARMATURE_DATA')
    col.operator("object.gla_character_export", icon='EXPORT')


def _factor(name, default=1.0, low=0.6, high=1.6):
    return lambda: FloatProperty(name=name, default=default, min=low, max=high)


def _colour(name, default):
    return lambda: FloatVectorProperty(name=name, subtype='COLOR', size=3, min=0.0, max=1.0, default=default)


HUMANOID_CLASSES = (OBJECT_OT_GLACharacter, OBJECT_OT_GLACharacterPart, OBJECT_OT_GLACharacterAnimate, OBJECT_OT_GLACharacterExport)
HUMANOID_PROPS = {
    "gla_char_height": lambda: FloatProperty(name="Height (m)", default=1.8, min=0.5, max=5.0),
    "gla_char_bulk": _factor("Bulk"),
    "gla_char_shoulders": _factor("Shoulders"),
    "gla_char_hips": _factor("Hips"),
    "gla_char_head": _factor("Head", high=2.0),
    "gla_char_legs": _factor("Legs", low=0.7, high=1.15),
    "gla_char_arms": _factor("Arms", low=0.7, high=1.5),
    "gla_char_four_arms": lambda: BoolProperty(name="Four arms", default=False),
    "gla_char_addons": lambda: EnumProperty(name="Gear", items=_ADDON_ITEMS, options={'ENUM_FLAG'}, default=set()),
    "gla_char_side": lambda: EnumProperty(name="Side", items=(('LEFT', "Left", ""), ('RIGHT', "Right", "")), default='RIGHT'),
    "gla_char_primary": _colour("Suit", (0.08, 0.16, 0.35)),
    "gla_char_secondary": _colour("Trousers", (0.05, 0.05, 0.07)),
    "gla_char_skin": _colour("Skin", (0.55, 0.33, 0.22)),
    "gla_char_accent": _colour("Gear", (0.8, 0.45, 0.03)),
    "gla_char_textured": lambda: BoolProperty(name="Texture", default=True, description="Paint a texture atlas instead of flat colours"),
    "gla_char_pattern": lambda: EnumProperty(name="Pattern", items=PATTERN_ITEMS, default='PANELS'),
    "gla_char_seed": lambda: IntProperty(name="Texture seed", default=0, min=0),
    "gla_char_keep_texture": lambda: BoolProperty(name="Keep painted texture", default=False,
                                                  description="Regenerating reuses the character's texture instead of painting a new one"),
    "gla_char_part": lambda: EnumProperty(name="Part", items=[(p, p, "") for p in _PART_BONES], default="Head"),
    "gla_char_library": lambda: StringProperty(name="Animation library", subtype='FILE_PATH'),
}
