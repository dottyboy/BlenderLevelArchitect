# ==============================================================================
# Vehicles: separate parts with pivots, mirrored paint, a team colour of its own.
print("\n--- Vehicles ---")
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)


def _ve_parts(root):
    bpy.context.view_layer.update()
    return {o["gla_part"]: o for o in root.children_recursive}


def _ve_pts(obj):
    return [obj.matrix_world @ v.co for v in obj.data.vertices]


for _kind, _name, _desc in addon.VEHICLE_ITEMS:
    _v = addon.build_vehicle(bpy.context, _kind)
    _p = _ve_parts(_v)
    _low = min(p.z for o in _p.values() for p in _ve_pts(o))
    _wl = sorted(k for k in _p if k.startswith("Wheel_L"))
    check("Vehicle %s: stands on the ground, wheels in pairs, one paint and one team material" % _kind,
          abs(_low) < 0.02 and _wl and all("Wheel_R" + k[7:] in _p for k in _wl)
          and len({o.data.materials[0].name for o in _p.values()}) == 2, "%f %s" % (_low, _wl))
    check("Vehicle %s: a wheel turns about its own centre" % _kind,
          all((sum((v.co for v in _p[k].data.vertices), Vector()) / len(_p[k].data.vertices)).length < 1e-5 for k in _wl))
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)

_v = addon.build_vehicle(bpy.context, 'TANK', location=(5, 0, 0))
_p = _ve_parts(_v)
check("Vehicle: hull, turret and barrel are a chain", _p["Barrel"].parent == _p["Turret"] and _p["Turret"].parent == _p["Hull"] and _p["Hull"].parent == _v)
check("Vehicle: the gun points forward from its pivot", min(v.co.y for v in _p["Barrel"].data.vertices) < -3 and max(v.co.y for v in _p["Barrel"].data.vertices) < 1e-5)
_uv = lambda o: sorted((round(d.uv.x, 4), round(d.uv.y, 4)) for d in o.data.uv_layers[0].data)
check("Vehicle: both sides share the paint", _uv(_p["Wheel_L1"]) == _uv(_p["Wheel_R1"]) and all(0 <= c <= 1 for o in _p.values() for uv in _uv(o) for c in uv))
_closed = []
for _n in ("Hull", "Turret", "Barrel", "Wheel_L1"):
    _m = _p[_n].data
    _c = sum((v.co for v in _m.vertices), Vector()) / len(_m.vertices)
    _closed += [_n for f in _m.polygons if f.normal.dot(f.center - _c) < -1e-4]
check("Vehicle: normals point outward", not _closed, str(set(_closed)))

# the user's own turret takes the old pivot and keeps the gun
_mine = bpy.data.objects.new("mine", bpy.data.meshes.new("mine"))
_pts = [(5, 0, 2.0), (6, 0, 2.0), (5, 1, 2.4)]
_mine.data.from_pydata(_pts, [], [(0, 1, 2)])
scene.collection.objects.link(_mine)
bpy.context.view_layer.update()
_pivot = _p["Turret"].matrix_world.translation.copy()
_gun_at = _p["Barrel"].matrix_world.translation.copy()
addon.use_own_vehicle_part(bpy.context, _mine, _p["Turret"])
_p = _ve_parts(_v)
check("Vehicle: an own turret stays where modelled, turns about the old pivot, keeps the gun",
      _p["Turret"] == _mine and (_mine.matrix_world.translation - _pivot).length < 1e-5 and (_ve_pts(_mine)[0] - Vector(_pts[0])).length < 1e-4
      and _p["Barrel"].parent == _mine and (_p["Barrel"].matrix_world.translation - _gun_at).length < 1e-4)
_v = addon.build_vehicle(bpy.context, 'TANK', width=1.2, replace=_v)
_p = _ve_parts(_v)
check("Vehicle: regenerating keeps the own turret with the gun on it", _p["Turret"] == _mine and _p["Barrel"].parent == _mine
      and (_ve_pts(_mine)[0] - Vector(_pts[0])).length < 1e-4 and sum(1 for o in bpy.data.objects if o.get("gla_vehicle")) == 1)
_ve_dir = tempfile.mkdtemp()
addon.export_vehicle(bpy.context, _v, os.path.join(_ve_dir, "tank.glb"))
with open(os.path.join(_ve_dir, "tank.glb"), "rb") as _f:
    _glb = _f.read()
_gltf = json.loads(_glb[20:20 + int.from_bytes(_glb[12:16], "little")])
_nodes = {n["name"] for n in _gltf["nodes"]}
check("Vehicle: the GLB keeps the named parts and the team material", {"Hull", "Turret", "Barrel", "Wheel_L1"} <= _nodes
      and any(m["name"].startswith("GLA_Team_") for m in _gltf["materials"]), str(sorted(_nodes)))
check("Vehicle: exporting does not move it", abs(_v.location.x - 5) < 1e-6)
scene.gla_veh_kind = 'JEEP'
check("Vehicle: operator", bpy.ops.object.gla_vehicle(new=True) == {'FINISHED'} and sum(1 for o in bpy.data.objects if o.get("gla_vehicle")) == 2)
__import__("shutil").rmtree(_ve_dir)
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
