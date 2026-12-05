# ==============================================================================
# Humanoid generator: skeleton, mirrored rigid parts, own parts, retargeted animations.
print("\n--- Humanoid ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)


def _hu_world(obj):
    bpy.context.view_layer.update()
    return [obj.matrix_world @ v.co for v in obj.data.vertices]


def _hu_parts(rig):
    return {o["gla_part"]: o for o in rig.children}


_hu = addon.build_humanoid(bpy.context, height=2.0, addons={'SHOULDER_PAD', 'ARM_GUN'}, side='LEFT')
_hp = _hu_parts(_hu)
_zs = [v.z for p, o in _hp.items() for v in _hu_world(o)]
check("Humanoid: Mixamo bone names, a part on every part bone", all("mixamorig:" + p in _hu.data.bones and p in _hp for p in addon._PART_BONES))
check("Humanoid: feet on the floor, the crown at the chosen height", abs(min(_zs)) < 0.02 and abs(max(_zs) - 2.0) < 0.02, "%f %f" % (min(_zs), max(_zs)))
_mirror_off = max(min((Vector((-a.x, a.y, a.z)) - b).length for b in _hu_world(_hp["Right" + p])) for p in ("Arm", "Hand", "Leg", "Foot")
                  for a in _hu_world(_hp["Left" + p]))
check("Humanoid: right limbs mirror the left ones", _mirror_off < 1e-5, str(_mirror_off))
check("Humanoid: one-sided gear is on the chosen side only", all(v.x > 0 for p in ("ShoulderPad", "ArmGun") for v in _hu_world(_hp[p])))
_inward = []
for _p, _o in _hp.items():
    _m = _o.data
    _c = sum((v.co for v in _m.vertices), Vector()) / len(_m.vertices)
    _inward += [_p for f in _m.polygons if f.normal.dot(f.center - _c) < -1e-4]
check("Humanoid: normals point outward", not _inward, str(sorted(set(_inward))))

# the user's own part survives a new generation with other proportions
_mine = bpy.data.objects.new("my_head", bpy.data.meshes.new("my_head"))
_mine.data.from_pydata([(0, 0, 1.8), (0.1, 0, 1.8), (0, 0.1, 1.9)], [], [(0, 1, 2)])
scene.collection.objects.link(_mine)
addon.use_own_part(bpy.context, _hu, _mine, "Head")
_at = _hu_world(_mine)
check("Humanoid: an own part replaces the generated one where it stands", _hu_parts(_hu)["Head"] == _mine and (_at[0] - Vector((0, 0, 1.8))).length < 1e-5)
_hu = addon.build_humanoid(bpy.context, height=2.0, bulk=1.4, four_arms=True, replace=_hu)
_hp = _hu_parts(_hu)
check("Humanoid: regenerating keeps the own part", _hp["Head"] == _mine and (_hu_world(_mine)[0] - Vector((0, 0, 1.8))).length < 1e-5
      and sum(1 for o in bpy.data.objects if o.get("gla_character")) == 1)
check("Humanoid: four arms", all("extra:" + s + p in _hu.data.bones and "Extra" + s + p in _hp for s in ("Left", "Right") for p in ("Arm", "ForeArm", "Hand")))

# animations from a library whose bones point along other axes and whose size differs
_hu_dir = tempfile.mkdtemp()
_src = bpy.data.objects.new("src", bpy.data.armatures.new("src"))
scene.collection.objects.link(_src)
bpy.context.view_layer.objects.active = _src
bpy.ops.object.mode_set(mode='EDIT')
_made = {}
for _n, _a, _bb, _par in (("Hips", (0, 0, 1), (0, 0.2, 1), None), ("LeftArm", (0.2, 0, 1.4), (0.5, 0, 1.4), "Hips")):
    _e = _src.data.edit_bones.new("mixamorig:" + _n)
    _e.head, _e.tail, _e.parent = _a, _bb, _made.get(_par)
    _made[_n] = _e
bpy.ops.object.mode_set(mode='OBJECT')
_pb = _src.pose.bones["mixamorig:LeftArm"]
_axes = _src.data.bones["mixamorig:LeftArm"].matrix_local.to_3x3()
_pb.rotation_mode = 'QUATERNION'
for _f, _angle in ((1, 0.0), (11, math.pi / 2)):              # the arm swings from the T-pose down to the side
    _world_turn = __import__("mathutils").Matrix.Rotation(_angle, 3, 'Y')
    _pb.rotation_quaternion = (_axes.inverted() @ _world_turn @ _axes).to_quaternion()
    _pb.keyframe_insert("rotation_quaternion", frame=_f)
_hips = _src.pose.bones["mixamorig:Hips"]
_haxes = _src.data.bones["mixamorig:Hips"].matrix_local.to_3x3()
for _f, _drop in ((1, 0.0), (11, -0.5)):
    _hips.location = _haxes.inverted() @ Vector((0, 0, _drop))
    _hips.keyframe_insert("location", frame=_f)
_act = _src.animation_data.action
_tr = _src.animation_data.nla_tracks.new()
_tr.name = "swing"
_st = _tr.strips.new("swing", 1, _act)
if hasattr(_st, "action_slot"):
    _st.action_slot = _act.slots[0]
_src.animation_data.action = None
for o in bpy.context.view_layer.objects:
    o.select_set(o == _src)
_lib = os.path.join(_hu_dir, "lib.glb")
bpy.ops.export_scene.gltf(filepath=_lib, use_selection=True, export_animation_mode='NLA_TRACKS', export_force_sampling=True)
bpy.data.actions.remove(_act)
bpy.data.objects.remove(_src)
_count = (len(bpy.data.objects), len(bpy.data.armatures))
_names = addon.animate_humanoid(bpy.context, _hu, _lib)
check("Humanoid: animations come from the library, nothing else stays", _names == ["swing"] and (len(bpy.data.objects), len(bpy.data.armatures)) == _count, str(_names))
_last = int(_hu.animation_data.action.frame_range[1])
scene.frame_set(_last)
bpy.context.view_layer.update()
_dirs = []
for _n in ("mixamorig:LeftArm", "extra:LeftArm", "mixamorig:RightArm"):
    _p = _hu.pose.bones[_n]
    _dirs.append((_p.tail - _p.head).normalized())
check("Humanoid: the retargeted arm points where the source's did, the extra arm copies it",
      _dirs[0].z < -0.99 and _dirs[1].z < -0.99 and _dirs[2].x < -0.99, str(_dirs))
_hip_z = _hu.pose.bones["mixamorig:Hips"].head.z
_rest_z = _hu.data.bones["mixamorig:Hips"].head_local.z
check("Humanoid: hip travel is scaled to the character's legs", abs((_hip_z - _rest_z) + 0.5 * _rest_z) < 0.02, "%f %f" % (_hip_z, _rest_z))
_out = os.path.join(_hu_dir, "hero.glb")
addon.export_humanoid(bpy.context, _hu, _out)
with open(_out, "rb") as _f:
    _glb = _f.read()
_gltf = json.loads(_glb[20:20 + int.from_bytes(_glb[12:16], "little")])
check("Humanoid: the GLB has the parts and the animation", [a["name"] for a in _gltf.get("animations", [])] == ["swing"]
      and len(_gltf["meshes"]) == len(_hu.children), "%d %d" % (len(_gltf["meshes"]), len(_hu.children)))
scene.frame_set(1)
scene.gla_mode = 'MODELS'
check("Humanoid: operator makes another one", bpy.ops.object.gla_character(new=True) == {'FINISHED'}
      and sum(1 for o in bpy.data.objects if o.get("gla_character")) == 2)
scene.gla_mode = 'LEVEL'
__import__("shutil").rmtree(_hu_dir)
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
