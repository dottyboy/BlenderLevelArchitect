# ==============================================================================
# Weapons and pickups.
print("\n--- Items ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
_it_bad, _it_muzzle = [], []
for _kind, *_rest in addon.ITEM_ITEMS:
    _o = addon.build_item(bpy.context, _kind)
    _uvs = [d.uv for d in _o.data.uv_layers[0].data]
    if not all(0 <= c <= 1 for uv in _uvs for c in uv) or len(_o.data.materials) != 1 or addon.material_image(_o.data.materials[0]) is None:
        _it_bad.append((_kind, "paint"))
    _zmin = min(v.co.z for v in _o.data.vertices)
    if _kind in addon.WEAPONS:
        _tip = _o.children[0]
        if not (_tip.location.y < -0.1 and abs(_tip.location.y - min(v.co.y for v in _o.data.vertices)) < 1e-4):
            _it_muzzle.append(_kind)
    elif abs(_zmin) > 1e-4 or _o.children:
        _it_bad.append((_kind, _zmin))
    bpy.data.objects.remove(_o)
check("Items: all kinds painted from one atlas, pickups stand on their origin", not _it_bad, str(_it_bad))
check("Items: a weapon's muzzle marks its front tip", not _it_muzzle, str(_it_muzzle))
_hu = addon.build_humanoid(bpy.context)
_gun = addon.build_item(bpy.context, 'RIFLE', location=(3, 0, 0))
addon.equip(bpy.context, _gun, _hu)
bpy.context.view_layer.update()
_hand = _hu.data.bones["mixamorig:RightHand"]
_m = _gun.matrix_world
_forward, _up = (_m.to_3x3() @ Vector((0, -1, 0))).normalized(), (_m.to_3x3() @ Vector((0, 0, 1))).normalized()
check("Items: in the hand the grip is in the palm, the barrel continues the fingers, up is the thumb side",
      (_m.translation - _hand.head_local).length < _hand.length and _forward.x < -0.99 and _up.y < -0.99 and abs(_m.to_3x3().determinant() - 1) < 1e-4,
      "%s %s %s" % (_m.translation, _forward, _up))
_pb = _hu.pose.bones["mixamorig:RightArm"]
_pb.rotation_mode = 'XYZ'
_before = _gun.matrix_world.translation.copy()
_pb.rotation_euler.z = 1.0
bpy.context.view_layer.update()
check("Items: the weapon follows the arm", (_gun.matrix_world.translation - _before).length > 0.2)
_pb.rotation_euler.z = 0.0
_hu = addon.build_humanoid(bpy.context, height=2.2, replace=_hu)
check("Items: the weapon stays when the character is regenerated", _gun.parent == _hu and _gun.parent_bone == "mixamorig:RightHand")
_it_dir = tempfile.mkdtemp()
_at = _gun.matrix_world.copy()
addon.export_item(bpy.context, _gun, os.path.join(_it_dir, "r.glb"))
bpy.context.view_layer.update()
with open(os.path.join(_it_dir, "r.glb"), "rb") as _f:
    _glb = _f.read()
_gltf = json.loads(_glb[20:20 + int.from_bytes(_glb[12:16], "little")])
_node = next(n for n in _gltf["nodes"] if n["name"].startswith("Rifle"))
check("Items: exported alone at the origin with its muzzle, and left in the hand",
      "translation" not in _node and "rotation" not in _node and len(_gltf["nodes"]) == 2
      and _gun.parent == _hu and max(abs(a - b) for r, s in zip(_gun.matrix_world, _at) for a, b in zip(r, s)) < 1e-5,
      str(_gltf["nodes"]))
scene.gla_item_kind = 'KEY'
check("Items: operator", bpy.ops.object.gla_item() == {'FINISHED'} and bpy.context.view_layer.objects.active.get("gla_item") == 'KEY')
__import__("shutil").rmtree(_it_dir)
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
