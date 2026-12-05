"""Makes the level of examples/godot_dungeon_demo: blender --factory-startup -b -P tools/make_godot_demo.py -- [seed=7] [shape=MIXED]
Writes level/demo.glb (with Godot collision) and level/demo.json (the game package with gameplay data)."""
import os, sys
import bpy
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import game_level_architect as gla
gla.register()
args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
scene = bpy.context.scene
scene.wfc_random_seed = False
scene.wfc_seed = int(args[0]) if args else 7
scene.wfc_room_shape = args[1] if len(args) > 1 else 'MIXED'
scene.wfc_width, scene.wfc_length, scene.wfc_height = 20, 20, 2
scene.wfc_rooms_min, scene.wfc_rooms_max, scene.wfc_room_size_min, scene.wfc_room_size_max = 8, 12, 3, 5
scene.wfc_corridor_stairs = False
scene.wfc_stair_mesh_style = 'RAMP'      # the default step boxes rise too high for a character controller to climb
scene.gla_locked_rooms, scene.gla_enemy_density, scene.gla_loot_chance = 2, 0.08, 0.6
bpy.ops.object.generate_all_steps()
out = os.path.join(ROOT, "examples", "godot_dungeon_demo", "level", "demo.glb")
bpy.ops.object.export_game_package(filepath=out, collision=True)
import json
assert json.load(open(out[:-4] + ".json"))["gameplay"]["exit_reachable"], "this seed's exit is cut off: pick another"
print("DEMO written:", out)
