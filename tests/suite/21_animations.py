# ==============================================================================
# Animation library: made-up skeletons and clips stand in for the user's downloads.
print("\n--- Animation library ---")
import zipfile
_an_dir = tempfile.mkdtemp()
os.makedirs(os.path.join(_an_dir, "downloads"))


def _an_rig(prefix, turn, path):
    arm = bpy.data.objects.new("rig", bpy.data.armatures.new("rig"))
    scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    hips = arm.data.edit_bones.new(prefix + "Hips")
    hips.head, hips.tail = (0, 0, 1), (0, 0, 1.3)
    spine = arm.data.edit_bones.new(prefix + "Spine")
    spine.head, spine.tail, spine.parent = (0, 0, 1.3), (0, 0, 1.6), hips
    bpy.ops.object.mode_set(mode='OBJECT')
    if turn:
        bone = arm.pose.bones[prefix + "Spine"]
        bone.rotation_mode = 'QUATERNION'
        for frame, value in ((1, (1, 0, 0, 0)), (11, (math.cos(turn / 2), math.sin(turn / 2), 0, 0))):
            bone.rotation_quaternion = value
            bone.keyframe_insert("rotation_quaternion", frame=frame)
    for o in bpy.context.view_layer.objects:
        o.select_set(o == arm)
    bpy.ops.export_scene.fbx(filepath=path, use_selection=True, add_leaf_bones=False, bake_anim_use_all_actions=False,
                             bake_anim_use_nla_strips=False, bake_anim=bool(turn))
    for action in ([arm.animation_data.action] if arm.animation_data else []):
        bpy.data.actions.remove(action)
    bpy.data.objects.remove(arm)


_an_rig("mixamorig:", 0, os.path.join(_an_dir, "bot.fbx"))
_an_rig("mixamorig:", 0.5, os.path.join(_an_dir, "a.fbx"))
_an_rig("mixamorig1:", 1.0, os.path.join(_an_dir, "b.fbx"))          # another prefix, as Mixamo sometimes gives
with zipfile.ZipFile(os.path.join(_an_dir, "downloads", "Pro Rifle Pack.zip"), "w") as _z:
    _z.write(os.path.join(_an_dir, "a.fbx"), "idle.fbx")
    _z.write(os.path.join(_an_dir, "b.fbx"), "../../walk forward.fbx")
    _z.write(os.path.join(_an_dir, "a.fbx"), "idle (copy).fbx")
shutil_ = __import__("shutil")
shutil_.copy(os.path.join(_an_dir, "b.fbx"), os.path.join(_an_dir, "downloads", "Hanging Idle.fbx"))

_an_found = addon.organize(_an_dir)
check("Animations: zips and loose files are tidied, copies dropped",
      sorted(_an_found) == ["loose/hanging_idle", "pro_rifle_pack/idle", "pro_rifle_pack/walk_forward"], str(sorted(_an_found)))
check("Animations: a path inside a zip stays inside clean/",
      all(os.path.realpath(p).startswith(os.path.realpath(os.path.join(_an_dir, "clean"))) for p in _an_found.values()))
_an_have, _an_missing = addon.match_clips(_an_found, addon.clip_set(_an_dir, 'SHOOTER'))
check("Animations: found and missing clips of a set", sorted(_an_have) == ["hang", "idle", "walk"] and len(_an_missing) == len(addon.CLIP_SETS['SHOOTER']) - 3,
      str(sorted(_an_have)))
_an_before = (len(bpy.data.objects), len(bpy.data.actions), len(bpy.data.armatures), scene.render.fps)
scene.gla_anim_folder, scene.gla_anim_rig, scene.gla_anim_set = _an_dir, os.path.join(_an_dir, "bot.fbx"), 'SHOOTER'
check("Animations: build operator", bpy.ops.object.gla_anim_build() == {'FINISHED'})
check("Animations: the scene is left as it was", (len(bpy.data.objects), len(bpy.data.actions), len(bpy.data.armatures), scene.render.fps) == _an_before)
with open(os.path.join(_an_dir, "library", "shooter.glb"), "rb") as _f:
    _glb = _f.read()
_gltf = json.loads(_glb[20:20 + int.from_bytes(_glb[12:16], "little")])
_an_names = sorted(a["name"] for a in _gltf.get("animations", []))
check("Animations: one GLB with an animation per clip", _an_names == ["hang", "idle", "walk"], str(_an_names))
_an_moving = []
_bin = _glb[28 + int.from_bytes(_glb[12:16], "little"):]
for _a in _gltf.get("animations", []):
    _moved = False
    for _c in _a["channels"]:
        if _c["target"]["path"] == "rotation" and _gltf["nodes"][_c["target"]["node"]]["name"].endswith("Spine"):
            _acc = _gltf["accessors"][_a["samplers"][_c["sampler"]]["output"]]
            _view = _gltf["bufferViews"][_acc["bufferView"]]
            _at = _view.get("byteOffset", 0) + _acc.get("byteOffset", 0)
            _vals = __import__("struct").unpack("<%df" % (4 * _acc["count"]), _bin[_at:_at + 16 * _acc["count"]])
            _moved = max(abs(_vals[i] - _vals[i % 4]) for i in range(len(_vals))) > 0.05
    _an_moving.append(_moved)
check("Animations: every clip moves the skeleton, whatever its bone prefix", _an_moving == [True] * 3, str(_an_moving))
check("Animations: a report names what is missing", "| walk_back | Pro Rifle Pack: walk backward |" in open(os.path.join(_an_dir, "NEEDED_shooter.md")).read())
os.makedirs(os.path.join(_an_dir, "other", "downloads"))
os.makedirs(os.path.join(_an_dir, "other", "clean", "mine"))
try:
    addon.organize(os.path.join(_an_dir, "other"))
    _an_refused = False
except ValueError:
    _an_refused = True
check("Animations: someone's own clean/ folder is not deleted", _an_refused and os.path.isdir(os.path.join(_an_dir, "other", "clean", "mine")))
# travel is taken out of a walk loop, the bobbing stays
_ip_rig = bpy.data.objects.new("rig", bpy.data.armatures.new("rig"))
scene.collection.objects.link(_ip_rig)
bpy.context.view_layer.objects.active = _ip_rig
bpy.ops.object.mode_set(mode='EDIT')
_b = _ip_rig.data.edit_bones.new("mixamorig:Hips")
_b.head, _b.tail = (0, 0, 1), (0, 0, 1.3)
bpy.ops.object.mode_set(mode='OBJECT')
_pb = _ip_rig.pose.bones["mixamorig:Hips"]
for _f, _loc in ((1, (0, 0, 0)), (6, (0.1, 0.2, -1.0)), (11, (0, 0, -2.0))):
    _pb.location = _loc                                  # bone axes: y is up here, -z forward
    _pb.keyframe_insert("location", frame=_f)
_ip_act = _ip_rig.animation_data.action
addon._keep_in_place(_ip_act, _ip_rig)
_ip_c = {c.array_index: c for c in addon._fcurves(_ip_act)}
check("Animations: a walk loop stays in place and keeps its bobbing",
      abs(_ip_c[2].evaluate(11)) < 1e-4 and abs(_ip_c[1].evaluate(6) - 0.2) < 1e-4 and abs(_ip_c[0].evaluate(6) - 0.1) < 1e-4,
      str([_ip_c[i].evaluate(f) for i in range(3) for f in (6, 11)]))
bpy.data.actions.remove(_ip_act)
bpy.data.objects.remove(_ip_rig)
_an_skipped = []
_an_ok = addon.build_library(bpy.context, os.path.join(_an_dir, "bot.fbx"), {"bad": os.path.join(_an_dir, "bot.fbx"), "good": os.path.join(_an_dir, "a.fbx")},
                             os.path.join(_an_dir, "library", "part.glb"), skipped=_an_skipped)
check("Animations: a file without an animation can be skipped and named", _an_ok == ["good"] and _an_skipped == ["bad"], str((_an_ok, _an_skipped)))
scene.gla_anim_folder, scene.gla_anim_rig, scene.gla_anim_set = _an_dir, os.path.join(_an_dir, "bot.fbx"), 'ALL'
shutil_.copy(os.path.join(_an_dir, "bot.fbx"), os.path.join(_an_dir, "downloads", "t pose.fbx"))
check("Animations: Everything builds one library per pack and names what it skipped",
      bpy.ops.object.gla_anim_check() == {'FINISHED'} and bpy.ops.object.gla_anim_build() == {'FINISHED'}
      and all(os.path.exists(os.path.join(_an_dir, "library", n + ".glb")) for n in ("loose", "pro_rifle_pack"))
      and "loose/t_pose" in open(os.path.join(_an_dir, "LIBRARIES.md")).read())
_an_long = {("mocap_take_" + "x" * 70 + tail): os.path.join(_an_dir, "a.fbx") for tail in ("_one", "_two", "_three")}
_an_titles = addon.build_library(bpy.context, os.path.join(_an_dir, "bot.fbx"), _an_long, os.path.join(_an_dir, "library", "long.glb"))
with open(os.path.join(_an_dir, "library", "long.glb"), "rb") as _f:
    _glb = _f.read()
_an_names = sorted(a["name"] for a in json.loads(_glb[20:20 + int.from_bytes(_glb[12:16], "little")])["animations"])
check("Animations: long names stay apart", _an_names == sorted(_an_titles) and len(set(_an_names)) == 3, str(_an_names))
scene.gla_anim_set = 'SHOOTER'
scene.gla_anim_folder = scene.gla_anim_rig = ""
shutil_.rmtree(_an_dir)
