# ==============================================================================
# Game-ready export: LODs and collision meshes on temporary copies.
print("\n--- Game-ready export ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
scene.gla_mode = 'LEVEL'
scene.wfc_width, scene.wfc_length, scene.wfc_height = 16, 16, 2
scene.wfc_export_binary = True
bpy.ops.object.generate_all_steps()
_before = (sorted(o.name for o in bpy.data.objects), len(bpy.data.meshes), len(bpy.data.collections))
_gr_path = os.path.join(tempfile.mkdtemp(), "ready.glb")
_gr = addon.game_ready_export(bpy.context, _gr_path, [o for o in bpy.context.view_layer.objects if o.visible_get()])
check("Game-ready: the glb is written with LODs and collision meshes",
      os.path.exists(_gr_path) and _gr["objects"] > 0 and _gr["lods"] >= 2 and _gr["collisions"] > 0, str(_gr))
check("Game-ready: collision has fewer triangles than what is seen", 0 < _gr["collision_triangles"] < _gr["triangles"], str(_gr))
check("Game-ready: the scene is left as it was (objects, meshes, collections)",
      (sorted(o.name for o in bpy.data.objects), len(bpy.data.meshes), len(bpy.data.collections)) == _before)
with open(_gr_path, "rb") as _f:
    _raw = _f.read()
_doc = json.loads(_raw[20:20 + int.from_bytes(_raw[12:16], "little")])
_names = [n.get("name", "") for n in _doc["nodes"]]
_tris = {n["name"]: sum(_doc["accessors"][p["indices"]]["count"] // 3 for p in _doc["meshes"][n["mesh"]]["primitives"])
         for n in _doc["nodes"] if "mesh" in n}
_chains = [n[:-5] for n in _tris if n.endswith("_LOD0")]
check("Game-ready: every LOD chain gets smaller level by level",
      bool(_chains) and all(_tris[c + "_LOD0"] > _tris[c + "_LOD1"] >= _tris[c + "_LOD2"] for c in _chains),
      str({n: t for n, t in _tris.items() if "_LOD" in n}))
check("Game-ready: Godot collision nodes are named -colonly, none for doors or torches",
      any(n.endswith("-colonly") for n in _names)
      and not any(n.endswith("-colonly") and ("Door" in n or "Torch" in n) for n in _names), str(_names)[:300])
_gr2 = addon.game_ready_export(bpy.context, _gr_path, list(bpy.context.view_layer.objects), 'NONE', 0, False)
check("Game-ready: collision and LODs can both be switched off", _gr2["lods"] == 0 and _gr2["collisions"] == 0)
check("Game-ready: the operator runs", bpy.ops.object.gla_export_game_ready('EXEC_DEFAULT', filepath=_gr_path, collision='SUFFIX') == {'FINISHED'})
