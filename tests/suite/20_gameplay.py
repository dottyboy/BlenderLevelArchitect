# ==============================================================================
# Gameplay data: spawns, loot, triggers, locks that can always be opened.
print("\n--- Gameplay data ---")
_gp_bad, _gp_cut, _gp_locks, _gp_required, _gp_levels = [], [], 0, 0, 0
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
scene.wfc_random_seed = False
scene.wfc_stairs_per_level = 3
scene.wfc_width, scene.wfc_length, scene.wfc_height = 22, 22, 2
scene.wfc_rooms_min, scene.wfc_rooms_max, scene.wfc_room_size_min, scene.wfc_room_size_max = 8, 14, 3, 6
scene.gla_locked_rooms, scene.gla_enemy_density, scene.gla_loot_chance = 3, 0.1, 0.6
for _shape in ('RECT', 'ROUND', 'MIXED', 'CAVE'):
    for _seed in (1, 2, 3, 4, 5, 6):
        scene.wfc_room_shape, scene.wfc_seed, scene.wfc_corridor_stairs = _shape, _seed, _seed % 2 == 0
        bpy.ops.object.generate_game_blueprint()
        _bp = bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME]
        _pk = addon._build_game_package(scene, _bp, "g.glb")
        _g = _pk["gameplay"]
        _gp_levels += 1
        _gp_locks += len(_g["locks"])
        _gp_required += sum(l["required_for_exit"] for l in _g["locks"])
        _spots = [tuple(i["cell"]) + (i["floor"],) for k in ("enemy_spawns", "loot", "keys") for i in _g[k]]
        if not _g["exit_reachable"]:
            _gp_cut.append((_shape, _seed))
        if (len(_g["keys"]) != len(_g["locks"]) or len(_spots) != len(set(_spots))
                or addon._build_game_package(scene, _bp, "g.glb")["gameplay"] != _g):
            _gp_bad.append((_shape, _seed, _g["exit_reachable"], len(_g["keys"]), len(_g["locks"])))
check("Gameplay: the exit can be walked to in every level, with and without Corridor Stairs", not _gp_cut, str(_gp_cut))
check("Gameplay: a key for every lock, no two items on a cell, same seed same data (24 levels)", not _gp_bad, str(_gp_bad))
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
# a stairwell is solid: nobody crosses it sideways, nor walks over the hole above it
_cells = {(x, y, 0) for x in range(3) for y in range(3)} | {(1, 1, 1), (2, 1, 1)}
_graph = addon.passage_graph(_cells, [], [{"cell": [1, 1], "from_z": 0, "to_z": 1, "dir": [1, 0]}], {(1, 1, 1)})
check("Gameplay: a stairwell is entered at its foot and left at its top only",
      _graph[(1, 1, 0)] == {(0, 1, 0), (2, 1, 1)} and not _graph[(1, 1, 1)] and (1, 1, 0) not in _graph[(1, 0, 0)])
scene.wfc_seed, scene.wfc_room_shape = 3, 'MIXED'
bpy.ops.object.generate_all_steps()
_bp = bpy.data.objects[addon.BLUEPRINT_OBJECT_NAME]
_w, _e = addon._read_blueprint_points(_bp, scene.wfc_tile_size, addon._fine_level_height(scene), ("tile_id", "floor_opening"))
_holes = {c for c, t in _e["tile_id"].items() if t == addon.TILE_STAIR}
_holes |= {c for c, is_hole in _e["floor_opening"].items() if is_hole}
_deco = {(int(round(p[0] / scene.wfc_tile_size)), int(round(p[1] / scene.wfc_tile_size)), int(round(p[2] / addon._fine_level_height(scene))))
         for p in addon._prop_cells()}
check("Props: no decoration on a stair or over a stairwell", bool(_holes) and bool(_deco) and not _deco & _holes, str(sorted(_deco & _holes)))
# the solver itself: exit reachable and never under a stairwell, over many seeds
import random as _rnd
_cut = []
for _corr in (False, True):
    for _shape in ('RECT', 'ROUND', 'MIXED', 'CAVE'):
        for _seed in range(1, 41):
            _rnd.seed(_seed)
            _s = addon.WFC_Level_Solver(22, 22, 2, 11, room_size_min=3, room_size_max=6, room_shape=_shape, corridor_stairs=_corr)
            _s.solve()
            if not _s._bfs_reachable(_s.start, _s.end) or _s.start in _s.floor_openings or _s.end in _s.floor_openings:
                _cut.append((_shape, _corr, _seed))
check("Solver: every one of 320 two-floor levels can be walked from entrance to exit", not _cut, str(_cut[:10]))
_h = {(1, 0, 0): (1, 0)}
check("Solver: a stair is not stepped onto from the side, a hole not at all",
      addon.can_step((0, 0, 0), (1, 0, 0), _h, set()) and not addon.can_step((1, 1, 0), (1, 0, 0), _h, set())
      and not addon.can_step((2, 0, 0), (1, 0, 0), _h, set()) and not addon.can_step((0, 0, 0), (0, 1, 0), {}, {(0, 1, 0)}))
