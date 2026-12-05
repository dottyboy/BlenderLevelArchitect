# Godot addon

For Godot 4.4 or newer.

1. Copy `addons/gla_import` into your project's `addons` folder and enable **Game Level Architect Import** under *Project > Project Settings > Plugins*.
2. In Blender, **Export** mode: **Export Game Package** with *Godot collision* on. Put the `.glb`, `.json` and textures into a folder of your project and let Godot import them.
3. *Project > Tools > Import Game Level Architect package...*, pick the `.json`. You get `<name>.tscn` next to it: geometry with collision, a baked navmesh, spawn, exit, enemy, loot and key markers, locked doors and torch lights.

The nodes are ordinary ones in groups `gla_player_spawn`, `gla_exit`, `gla_enemy`, `gla_loot`, `gla_key`, `gla_door`, `gla_prop`; each marker's package data is in its `gla` metadata. Importing again overwrites the scene, so put your own additions into a scene that instances it.

**Navmesh:** baked for an agent of radius 0.5 m and height 1.75 m. The default step stairs are too high for it: use the *Ramp* stair style for levels with floors. Locked doors are not cut out of the navmesh.

**Models** (`GlaModel`): `loop_animations(character)`, and for vehicles `aim(vehicle, yaw, elevation)`, `roll(vehicle, metres)`, `set_team_colour(vehicle, colour)`.
