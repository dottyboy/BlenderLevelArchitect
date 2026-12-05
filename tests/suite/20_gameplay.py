# ==============================================================================
# Gameplay data: spawns, loot, triggers, locks that can always be opened.
print("\n--- Gameplay data ---")
_gp_bad, _gp_locks, _gp_required, _gp_levels = [], 0, 0, 0
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
scene.wfc_random_seed = False
scene.wfc_width, scene.wfc_length, scene.wfc_height = 22, 22, 2
scene.wfc_rooms_min, scene.wfc_rooms_max, scene.wfc_room_size_min, scene.wfc_room_size_max = 8, 14, 3, 6
scene.gla_locked_rooms, scene.gla_enemy_density, scene.gla_loot_chance = 3, 0.1, 0.6
for _shape in ('RECT', 'ROUND', 'MIXED', 'CAVE'):
    for _seed in (1, 2, 3, 4, 5, 6):
        scene.wfc_room_shape, scene.wfc_seed = _shape, _seed
        bpy.ops.object.generate_game_blueprint()
        _bp = bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME]
        _pk = addon._build_game_package(scene, _bp, "g.glb")
        _g = _pk["gameplay"]
        _gp_levels += 1
        _gp_locks += len(_g["locks"])
        _gp_required += sum(l["required_for_exit"] for l in _g["locks"])
        _spots = [tuple(i["cell"]) + (i["floor"],) for k in ("enemy_spawns", "loot", "keys") for i in _g[k]]
        if (not _g["exit_reachable"] or len(_g["keys"]) != len(_g["locks"]) or len(_spots) != len(set(_spots))
                or addon._build_game_package(scene, _bp, "g.glb")["gameplay"] != _g):
            _gp_bad.append((_shape, _seed, _g["exit_reachable"], len(_g["keys"]), len(_g["locks"])))
check("Gameplay: exit reachable, a key for every lock, no two items on a cell, same seed same data (24 levels)", not _gp_bad, str(_gp_bad))
check("Gameplay: levels get locked rooms, some of them on the way to the exit", _gp_locks >= _gp_levels and _gp_required >= 3,
      "%d locks, %d required, %d levels" % (_gp_locks, _gp_required, _gp_levels))
# the lock solver itself: a corridor 0-1-2-3-4, a lock between 2 and 3
_line = {(i, 0, 0): {(j, 0, 0) for j in (i - 1, i + 1) if 0 <= j <= 4} for i in range(5)}
_lock = {"id": 1, "edges": {frozenset(((2, 0, 0), (3, 0, 0)))}, "key_cell": (4, 0, 0)}
check("Gameplay: a key behind its own door is found out", addon.solve_locks(_line, (0, 0, 0), [_lock]) == ({(0, 0, 0), (1, 0, 0), (2, 0, 0)}, set()))
_lock["key_cell"] = (1, 0, 0)
check("Gameplay: a key in front of the door opens it", len(addon.solve_locks(_line, (0, 0, 0), [_lock])[0]) == 5)
scene.gla_gameplay = False
check("Gameplay: can be switched off", addon._build_game_package(scene, bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME], "g.glb")["gameplay"] is None)
scene.gla_gameplay = True
