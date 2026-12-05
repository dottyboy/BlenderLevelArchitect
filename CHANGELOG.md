# Changelog

## Unreleased

- **New name: Game Architect** (was Game Level Architect): the add-on now does much more than levels. The sidebar tab and workspace are called *Game Architect*; the package name, zip name and operators are unchanged, so installations and .blend files keep working. A workspace called *Level Architect* in an older file stays as it is; open the new one from the sidebar and delete the old.

## 0.68.0 — animation libraries, characters, vehicles, items, Godot addon

- **Godot addon** (`godot/addons/gla_import`): a game package becomes a scene with collision, a baked navmesh, markers, locked doors and lights; helpers for exported vehicles and characters.
- **Animations mode**: tidies your own downloads (zips and FBX), lists what a clip set still misses (Shooter, RTS infantry, or your `clips.json`) and builds one GLB library, optionally with walk and run in place. No animation files are included. **Everything** builds one library per pack; files without an animation are skipped and listed.
- **Models mode, items**: five weapons with grip origin and muzzle marker, six pickups, one-click "into the hand" of a generated character.
- **Models mode, vehicles**: tank, armoured carrier, jeep, truck and artillery with turret, barrel and wheels as separate pivoted parts, mirrored paint, a separate team-colour material, own parts, GLB export.
- **Models mode, humanoids**: humanoid generator with a Mixamo-named skeleton, rigid parts (mirrored limbs, one-sided gear, optional four arms), own parts that survive regeneration, animations retargeted from a library, GLB export.
- **Character textures**: one painted atlas per character (plain, panels, stripes, camouflage, simple face), mirrored limbs share it, a hand-painted one can be kept through regeneration.

## 0.67.0 — work modes, game-ready export, gameplay data, reachable upper floors

- **Godot dungeon demo** (`examples/godot_dungeon_demo`): loads a game package with its collision, locked doors, keys, loot, enemies and exit. **Export Game Package** has a new *Godot collision* option.
- **Fixed**: decoration no longer lands on stairs or floats over a stairwell (a seed with props gives a slightly different scatter); gameplay data no longer treats stairs and the holes above them as walkable.
- **Fixed: upper floors that could not be reached** (a fault since before 0.65: 27-44 of 100 two-floor levels with Corridor Stairs, 1-3 without). Corridors no longer run across the holes above stairwells or through the side of a stair, stairwells keep off the entrance and exit, and the connectivity check treats stairs as they are built. A seed with stairs can give a different layout than before.
- **Gameplay data in the game package**: a `gameplay` block with the player spawn, enemy spawn points, loot, room and exit triggers, and locked rooms with their keys; every key is checked to be reachable. Settings in the Export mode.
- **Game-ready export** (Export mode): one glTF of everything visible or selected, with LOD copies (`_LOD0/1/2`, 100/50/25 % triangles, meshes of 200+ triangles) and simplified collision meshes (`-colonly` for Godot, or `_col`; doors, torches, grass and water get none). Works on temporary copies, so the scene is unchanged.
- **Work modes**: a switch in the 3D View header and at the top of the sidebar panel — Level, Structures, Plans, World, Export — shows only that mode's tools.
- **Level Architect workspace**: made on demand from the current workspace; its Properties editor (Tool tab) holds the mode switch and the mode's main actions in the order they are used.
- **World generator panel**: size, cell, seed, chunks, erosion, rock strata, river meander, monuments and ink look, with **Generate World** (replaces the previous one) and **Export World**.
- **Code split into the `game_level_architect/` package** (was one file); the install zip works as before. The checks are split into `tests/suite/`.

## 0.66.0 — better round rooms, eroded worlds, meandering rivers

- **Meandering rivers**: `generate_world(..., meander=0..1)` (`--meander=0.8`) bends the world's rivers, more on flat ground, with tributaries staying joined; off by default.
- **Round rooms rebuilt around their doorways**: round rooms now have odd sides, corridors are routed round them and enter only at the middle of a side (so every doorway is centred and square to the ring), the square floor tiles under them are no longer drawn (a smooth slab is the floor) and nothing is placed flush against them. A given seed with round rooms gives a different layout than before, and a crowded small grid holds slightly fewer of them. Cave chambers are unchanged.
- **Connecting paths walk round things**: a path between two anchors leaves each one the way it faces and goes round buildings and yards in between (it used to cut straight through a farm whose gate faced away); the Terrain example's farm now faces its village.
- **Erosion and rock layers in the world generator**: `generate_world(..., erosion=0..1, strata=0..10)` (`tools/generate_world.py --erosion=0.6 --strata=3`). Rain cuts gullies and lays debris down (virtual-pipe hydraulic plus thermal erosion), strata step the land into ledges; both are off by default, so existing seeds give the same worlds. Adapted from [heightmap-level-generator](https://github.com/m-w-marker/heightmap-level-generator) (c) 2026 Michael Marker, MIT.
- **Lighter world chunks**: the export swaps every image larger than 512 px for a scaled copy while it writes the glTF (the style packs' 1024 x 887 albedo and normal maps made a rock-city chunk 42 MB; now 14 MB), and the originals are put back afterwards.
- **Closed corners on houses**: the south and north wall runs cover the corner squares and their ends were left open, so the inside of the wall showed from the side; they are capped now (houses and the tower-style `_sw_wall`).
- **Monuments first, with real footprints**: `generate_world` now picks the monument sites on a first pass of the maps, levels the ground under each *real* footprint (radii measured from the built plans: town 100 m, mansion 78 m, castle 26 m ... tower 8 m, flat all the way out to the radius, blending away over half a radius) in the raw height field, and only then works out rivers, lakes, biomes and roads. Water flows round the places instead of through them, nothing stands half on a slope, and large places are no longer rejected by one steep cell (the 90th percentile of the slope decides).
- **Papers in the ink world**: every kind of place gets its own paper when the world is built in the ink look (castles, fortresses, towers and towns grey; hamlets, huts, farms and mansions old; the rock city cream).
- **World fixes found in the game**: rock materials are exported with a plain colour (a procedural rock shader exported white, so the Rock city looked like a snow mountain); the Rock city is placed by its real footprint (radius 130, gentle slope) so its ground slab no longer hangs over a falling slope; scattered rocks on slopes are sunk in by their radius times the slope.
- **World export for engines**: `world_write` also writes `height.f32` (raw float32 metres, row 0 = the southern edge, `height_f32` in the manifest) so an engine reads the height field without decoding a PNG; the built world's ground uses a Color Attribute material (`LA_WorldGround`) so glTF carries the baked biome colours as COLOR_0 (an engine must switch vertex colours on: Godot's importer does not), and an ink world uses the image-textured ink materials so the glb carries the look. A Godot viewer for the exported world lives in the *World Runtime* project (streamed chunks, three camera rigs).
- **World generator, stage B: the world in Blender** — `world_build(context, world, chunk_cells=64, monuments=True, skin="")` builds a generated world chunk by chunk (64 x 64 cells, about 256 m at 4 m cells; neighbouring chunks share their edge vertices, so the ground is seamless): ground with vertex colours from the biome map (rock on steep slopes) and planar UVs, the sea and each lake as depth-shaded water (`lake_label` / `lake_levels` come from the generator), river water, roads as ribbons on the ground, and every monument built as its plan on its levelled ground, styled by biome (desert Egyptian, tundra and mountains Alpine, otherwise medieval; `skin="ink"` dresses the whole world in the ink look). A 2 km island with 17 monuments builds in about 30 seconds. `world_export_chunks` writes one glb per chunk (ground, water, roads and the monuments inside) and `world.json` extended with `chunks` (id, file, centre, size, monuments); `tools/generate_world.py ... --build [--ink]` does it from the command line, `tools/render_worldgen.py` renders it.
- **World generator (M0 of the game project)** — `generate_world(size, res, seed)`, numpy only, deterministic, no Blender calls: an island **made as maps first** (height with a ragged coast and a dome so valleys drain, ridged mountains inland; sea level 0), **rivers by flow** (priority-flood fill, D8 flow direction, accumulation from the high cells down; cells draining more than `area_km2` are rivers that cut their bed; the depressions the fill raised are lakes), **biomes** (ocean, beach, meadow, forest, desert, tundra, snow, mountain: cold toward the north and with altitude, dry in the south, rock on steep ground), **monuments placed by rules** (`WG_MONUMENTS`: the add-on's plans — town, castle, fortress, rock city, mansion, hamlet, farm, huts, tower — each with allowed biomes, ground height, distance to water, a slope limit over its footprint and a minimum distance to the others; the ground under each is levelled to a pad) and **roads** (a minimum spanning tree plus a ring round the world, each edge an A* path whose cost grows with slope, with the sea and lakes impassable, rivers crossed by a bridge and existing roads cheap). `world_manifest` / `world_write` write `world.json` (`gla-worldgen/1`: monuments, roads, biomes), a 16-bit `height16.png`, `biome.png` and an `overview.png`; `tools/generate_world.py` does it from the command line (a 2 km island in about 2 seconds).

## 0.65.0 — big worlds, guessed doors, a Godot level menu

- **Big worlds** (`plan_world`, Plans panel *Add a plan > World (3 x 3 chunks)*, **Export World Chunks (glb + manifest)**): a world bigger than one terrain sheet is a grid of up to 16 x 16 terrain **chunks** under one plan (`c<column>_<row>`, each with `offset`, the shared `world_seed`, only its outer sides keeping a skirt). The terrain's Geometry Nodes tree reads its noise at the world position (new `Offset X / Y` inputs), so **heights meet exactly along the seams** (tested: the seam vertices are equal to 1e-5); the region noise masks use the offset too. New terrain params `offset`, `world_seed`, `skirt_sides`. The export writes one glb per chunk plus a `gla-world/1` manifest (chunk ids, files, centres, size) so an engine can stream the pieces. Limits: heightmaps and explicit rivers are per chunk (rivers default to none), trees are not shared across a seam.
- **House from a picture: guessed doors**: a door-width gap (0.7-1.4 m) between two rooms whose swing arc is not found (the arc touches other lines) now gets a door hung in it, hinged at its start end, instead of staying an open doorway; the trace reports `door_guesses`. Wider openings stay open archways, exterior gaps stay windows.
- **Godot demo level menu**: the start screen lists every `level/*.json` + `.glb` package (Esc returns to it), `--level name` still goes straight in; `--menu --pick name` picks an entry for screenshots and tests.

Game Level Architect — early testing release. Generation is fully seeded, so any level can be
reproduced exactly from its settings (see **Debug: Last Generation Params** in the panel).

## 0.64.0 — terrain look, tile-map levels, the ink style

- **Godot demo plays the ink dungeon too** (`--level ink`): floors are tracked (the platform of a two-height level can only be entered over its stairs, the height rises smoothly on them), the headless `--selftest` also walks the stairs and checks the cliff; `tools/export_demo_package.py -- ink` writes the package.
- **Ink pictures (export-ready)**: with `ink_textures` on the plan (Plans panel checkbox *Image textures (export-ready)*, also an option of the blockout) the ink materials use **tileable pictures** (stipple, wave lines, cracks, grain, fine lines; `LA_InkTex_<kind>_<paper>`) sampled by UV instead of shaders, so a glTF export carries them; the terrain sheet now has planar UVs (one repeat per 8 m) and small meshes zoom into the picture. The masonry (walls, trim, roofs, wood) was already pictures.
- **Ink blockout** (button in the Plans panel, `ink_blockout(scene, paper, only_selected)`): one click turns every recognised material of the scene's meshes (leaves, water, terrain, rock, wood, roofs, metal, masonry; judged by name) into its ink counterpart on the chosen paper — also on scenes that were built in another style — and the next click puts the originals back (kept on each object as `gla_ink_restore`). A quick blockout look for any level.
- **Ink on paper style pack** (`ink`, not part of *Mixed*): wall, trim, roof and wood textures are pale blocks outlined in black (`_masonry_images(ink=True)`), and while a plan of this style is built an active **skin** gives the whole scene the look: stippled terrain (denser on grass, which tints the paper green; the paper darkens with the baked colour's brightness), stippled leaves and cacti, water in wave lines on bluish paper (lakes and rivers), rock cracks, wood and metal lines; the skin is switched off again after the build. **Paper**: the plan's `paper` field (`white`, `old`, `grey`, `cream`; Plans panel dropdown when the style is Ink) tints every surface (`INK_PAPERS`), green things greenish, water bluish, wood brownish (`INK_TINTS`); `tools/render_ink_style.py` renders a village in the style, `INK_PAPER=old python3 tools/make_ink_tileset.py` draws the ink tileset on another paper.
- **Level from a tile map** (`tilemap` building, **Level from Tile Map...** button): a picture of a whole level made of square tiles (as in 16-bit action games) becomes a 3D level. Every tile gets a role from its colour and texture — floor, canopy (green mass) or stone (grey, rough) — `tilemap_analyze`, numpy only; single tiles can be overridden with `roles: {"x,y": 0|1|2}`. Floor stays flat, canopy and stone are raised (`canopy`, `stone` heights), walls are built where heights differ, and the picture itself is the texture with nearest filtering, so the pixel look is kept. `tile` (px) and `tile_m` (metres per tile) set the scale. **Tilesets and a modern look**: a `tileset` (sheet + roles JSON) matches map tiles exactly and adds a fourth role, **water**; the ground is one smooth surface (canopy swells into rounded mounds, banks slope into water), stone tiles are walls in tile-high bands with a bevelled top (`smooth: false` for plain blocks). `tools/make_tileset.py` draws an original 16-px tileset and a demo map. **Objects, trees, walk check**: a small clump of stone tiles standing alone on the floor (≤ `prop_max` tiles, ≤ 3 x 3) is a **prop** (role 4, `statue`), a small canopy clump is a `bush`; each prop is its own object (a short box carrying its sprite, `gla_prop` = {kind, rect}) with a floor tile showing under it, ready to be swapped for a model. **Canopy becomes real 3D trees** (`trees`, `tree_spacing`): round and cone trees on a jittered lattice well inside the forest, the canopy ground only a low mound (`canopy` 0.7). `tilemap_walk_check(roles)` floods the floor (canopy, stone, water and props block) from a start tile or the biggest region and reports regions, the reached share and the pockets. Tileset sheets may have a border and lines between tiles (`margin`, `gutter`). **Two heights and stairs**: new roles `upper` (5, a raised platform at `upper` metres, default 1.2, with cliffs down to lower neighbours) and `stairs` (6, `stair_steps` steps rising towards the upper tile it touches, flat floor when there is none). Floor and upper tiles touch without a way across; only a stairs tile joins them, which the walk check and the exit search respect. The game package gets a second floor at the platform's height and a `stairs` entry per stairs tile ({from, to, pos, up, rise}). The ink dungeon generator raises a platform at the end of one room, reached by a flight of stairs. **Apses**: a tileset lists tiles under `prop_kinds` (`{index: "apse"}`); such a prop tile becomes a half column built into the wall it stands against (`facing` = the wall side found from the stone neighbours): a semicircular stone shaft up to wall height whose flat top shows the tile's own picture; the ink tileset has four (wall north, east, south, west) and the dungeon generator lines two rooms with them. **Wall tiles with a partial brick top** (ink tileset): 15 side-mask variants (bricks only along the sides that face open ground, N=1 E=2 S=4 W=8) plus 4 corner variants, the rest stipple rock, like the walls of a hand-inked plan; a tileset can name a `wall_side` tile that the wall faces show instead of the map's own tile (the map and the sheet then become one atlas picture, `LA_TilemapAtlas_<id>`); `walltiles.first` in the json tells generators where the variants start. The re-skin simplifies the old layouts (1-tile spurs and dead-end nubs removed) before choosing tiles. **Re-skin into the ink style** (`tools/reskin_map.py` with `ink_tileset`): forest and stone become solid rock, rock beside open ground brick wall, water a chasm, small loose bits of the old map (statues, bushes) pillars and tiny floor pockets wall; several old sheets can be given comma separated. **Ink dungeon from scratch** (`tools/make_ink_tileset.py`): an original ink-on-paper tileset (paper floors with a dotted grid, outlined brick walls, stippled rock, pillars, chasm) and a generator that carves rooms and corridors from rock, fills a hall with pillars, rings another with pillars and cuts a chasm. Tiles a tileset marks `prop` become props: a single one is a **pillar** (a cylinder with a plain stone shaft and the tile's picture as its cap), several together an object. **Autotiles**: the demo tileset (`tools/make_tileset.py`) now carries 3 x 16 autotile variants (dirt over grass, water over sand, canopy over grass; the variant follows which of the four neighbours are the same kind, bits N=1 E=2 S=4 W=8) with rounded wobbly edges, foam and shadow rims, so coasts, forest edges and paths join up; `tileset_demo.json` lists them under `autotiles`. **Fix**: round tree crowns had zero-width pole quads that the glTF export dropped (hollow crowns in Godot); they now stop short of the poles and end in flat caps. **Re-skin** (`tools/reskin_map.py`): every tile of a map is looked up in its old tileset, takes its role and is replaced by a same-role tile of a new tileset, so one layout can wear any art; choose the new tiles per role (`floor=dirt,grass stone=brick`). **Godot demo** (`examples/godot_tilemap_demo`, `tools/export_demo_package.py`): a small Godot 4 project loads a tile-map package and lets you walk it with WASD; headless `--selftest` checks entrance, exit, props and trees against the walk rectangles. **Game package**: **Export Tile Map Package (glb + json)** writes the level (ground, props, trees) as glTF plus a `gla-export/1` JSON — the floor tiles merged into exact walkable rectangles, the entrance at the start of the biggest floor region, the exit at the tile farthest from it by walking, props (kind, position) and tree positions, and the walk check; `tilemap_game_package(data)` builds it from the `gla_tilemap` custom property the ground object carries. Limits: colour decides the roles without a tileset (green machinery reads as forest), no game export yet. The tool works with any tile map picture; none from a commercial game is shipped.
- **Rapids**: a river's bed steepness (0-9) rides in the whole part of the ribbon's u; the river shader turns steep stretches into white water across the whole width.
- **Ground cover**: scatter kinds `grass` (tufts of blades, up to 900/ha) and `flower` (five colours) in meadow, forest, tundra, mountain and island biomes (capped at 6000 per kind); rules may carry `wet` (0-1) so trees prefer low, damp ground near water.
- **Water**: lakes are a sheet only over the wet grid cells with a baked `depth` attribute, shaded from turquoise shallows to deep blue with growing opacity, shore foam and ripples (`LA_Lake`); rivers get edge foam and flow streaks from their ribbon UVs (`LA_River`). Shader only.
- **Ground look**: the terrain material multiplies the baked colour by patches (~6 m), grain and a slow warm/cool tint, and bumps the normal with fine noise; shader only, no geometry.
- **Relief**: new `warp` (domain warp, metres) and `sharp` (broad flats, narrower crests) terrain parameters, set per biome (mountains `warp 45, sharp 1.6, ridged 0.7`); mountains now have ridges and valleys and **snow on the peaks**. Verified on Blender 5.3.0 (full suite passes).

## 0.63.0 — a house from a picture of its floor plan

- **House from Floor-Plan Picture...** (Plans panel): reads an architect's drawing (black walls on a light background, thin lines for furniture and text, door swings as quarter circles) and builds a `floor_plan` building. Only thick strokes count as walls (thin lines are ignored); **a window** is a gap in an outside wall (big glazing and a garage door by width), **a door** is a swing arc in front of a gap in a wall (each with its own hinged `Door_Panel_NNN` leaf; a doorway whose arc is not recognised simply stays an open doorway), the lowest opening in the picture is the front entrance and stays open. Floor and roof slabs follow the outline, lamps hang in the rooms. The scale is set by the real width of the house (`House width`) or `mpp`.
- **Several floors**: give the pictures of the upper floors (same scale; lined up on the middle of their walls) and add `params.stairs` (`floor`, `x`, `y`, `dir`, `width`): the flight is built, the floor above gets a hole over it.
- **`floor_plan_walk_check(layout)`** walks the house from the front opening (doorways, stairs) and reports the share of every floor that can be reached and the unreachable pockets. The tests draw a house with numpy (walls, a door with its arc, a window, furniture outlines, two floors, stairs) and check all of this.
- Limits: walls must be axis-aligned (a diagonal wall becomes steps), rooms are not named (no text reading), doors whose swing arc touches other lines may be missed (the gap stays open), furniture is not built, the roof is a flat slab.

## 0.62.0 — richer rock city, one Add menu

(see the two entries below under 0.61.0 — they ship in 0.62.0)

## 0.61.0 — plans: the rock city

- **`rock_city` building** (**Rock city** button): a city carved into a mountain. **The mountain is made first** (a ridge height function that follows the stepped profile of the city and climbs on to a summit behind it, rock on steep cells, earth on gentle ones) and the ledges are cut into it: they taper towards the summit, are uneven (rise, depth, left and right width all vary), and each ledge's side cuts reach up to the mountain's own surface. Ledges one above the other (`levels` 2-8, `rise`, `depth`, `width`), a cliff wall behind each ledge with **carved facades** (temple fronts with a pediment, house fronts with windows, tombs, some sealed) cut into it, a **real room behind every facade** (floor, ceiling, bench and table, a lamp, the door leaf as a separate `..._Panel_NNN` object that opens), stairs up the side of every cliff (alternating sides), boulders along the edges, trees and bushes on the ledges, rock flanks and a summit mass with lumpy skyline. A **serpentine road** with parapets zigzags up to the first ledge (`road`; without it a straight flight of steps).
- **Curved terraces** (`curve`): every ledge wall bows forward or back along a parabola (zero at the ledge ends), so the terraces are no longer straight; facades sit flat on their own face and follow the curve. **Caves** (`caves`): a doorway cut into the rock opens on a short tunnel and an uneven chamber (a lumpy ring of rock walls, a domed ceiling, an earth floor) under the ledge above; walkable and checked. **No cracks**: the cut walls come flush with the mountain's surface at the top and the floors run on under the rock.
- **Richer rock city**: crags and ridges on the mountain, grass on gentle slopes with scrub and trees, columned **porticos** with free-standing columns, pointed-arch surrounds on tombs (the arch beam helpers at work), lanterns beside every door, rooms with shelves, barrels and sarcophagi, caves with stalactites, stalagmites and a pool, fountains on the ledges and flags along the lips.
- **Simpler Plans panel**: the wall of ~28 buttons is one **Add a plan at the 3D cursor** menu, grouped (buildings, places, cities on hills and in rock, ground); the panel is no longer "experimental" and opens by default; a test checks the menu offers every kind exactly once.
- **Organic materials**: procedural rock built from stretched noise bands (strata) and fine grain on object coordinates, no image tiles — three tones (`rock`: SAND / GREY / RED), a lighter carved-stone material for the facades and a dusty ground.
- **`rock_city_walk_check`**: a grid walk from the foot of the road proves the road, every ledge, the stairs and every room through its door can be reached; obstacles block only at their own height. The walk is two-layered (the surface and the insides under the ledges, joined only at doorways), so rooms and caves under a ledge never hide its floor. The tests run it for several seeds, level counts and the no-road variant.
- The great-arch idea for the terrace city was tried and dropped (too big); the arch beam / road helpers (`_ac_beam`, `_ac_curve`, `_ac_ramp`, `_ac_spiral`) are kept for gates and entrances.

## 0.60.0 — plans: generated house plans, Swan castle variants

- **Villa generator** (**Villa** button, `plan: "random"`): a house plan from a seed instead of one fixed plan — square junction halls joined by wings (a corridor down the middle, rooms on both sides) arranged as a bar, an L, a U, a T or a ring round a courtyard (`plan_shape`, `random` picks one), 1-3 floors, wing length and room depth, public rooms / service rooms / bedrooms by wing and floor, stair towers on the outside of junction halls serving every floor, a front entrance facing south where it can and a side door. `mansion_generate_plan(shape, seed, floors, wing, depth)` returns the plan dict, so a generated plan can also be edited by hand. The tests build and walk-check every shape for several seeds and floor counts.
- **Swan castle variants**: `shuffle` puts the hall themes in a seeded order, `roof_pitch`, `turret_r` and `top` (`dome` / `spire` / `lantern` over the stair tower) change the silhouette; defaults are unchanged.
- The terraced hill city was already generated from its seed and parameters (tiers, peaks, shapes, irregularity, buildings).

## 0.59.0 — plans: the mansion (a house from a floor plan)

- **`mansion` building** (**Mansion** button): a big country house built from a floor plan given as data — rooms with a name, floor, rectangle and kind on up to three floors. Walls and pointed windows from the wall-run builder,
  gable / hip roofs and chimneys from the house roof builders, **doors found from the plan** (circulation rooms join each other, every other room joins the one it touches, wide archways between halls, extra doors from the plan),
  **stair towers** from the round tower builder linked to the rooms and floors they serve, entrances with a porch, rooms furnished by kind (a piece stays only if the room remains walkable) and lit, door leaves as separate objects.
- **The built-in plan `bearwood`** follows the arrangement of the Bear Wood plan: public rooms (drawing room, morning room, library, dining room, billiard room) round a two-storey picture gallery, a stair hall with a tower, bedrooms,
  nurseries and dressing rooms above, and a long servants' wing (kitchens, servants' hall, pantries, maids' rooms) with its own stair tower — 48 rooms, 47 doors, 2 towers. `params.plan` also takes your own dict, so any plan can be typed in or traced.
- **Façade** (`facade`, on by default): window sills, jambs and lintels, a cornice under the eaves, pilasters on long runs, blind bay windows on the garden rooms, gabled dormers on the long roof slopes (kept clear of other roofs and towers) and a pediment over the porch. Decoration only — walkability is unchanged.
- **`mansion_walk_check`**: every room reached from the front door through doors and stair towers, every room walkable between its own doors; the tests run it for many seeds, a tiny custom plan and a plan with an unreachable room.

## 0.58.0 — plans: the Swan castle

- **`swan_castle` building** (**Swan** button, `palace: "castle"` in a terrace city): a tall castle combined from the plugin's own builders — the **round tower builder** as the central stair tower (a storey and a turn of
  spiral stairs per floor, lanterns), the **wall-run builder** of the village houses for the outer walls (tall pointed windows, an arched door), the **house roof builder** for the gable roofs, more round towers as corner turrets with spires,
  the terrace city's domes and furniture, the plugin's barrel props. A lobby with a fountain, a great hall on each side of the stair tower on every floor (banquet, ballroom, throne room, library, treasury, salon, gallery, bedrooms), all lit.
- **`swan_castle_walk_check`**: every hall is walked from its doorway at the stair tower, the lobby from the front door, and the tower's storeys and doorways are checked against the floors; the tests run it for many sizes and inside the terrace city.
- **Terrace city + castle**: `palace: "castle"` builds it on the first summit (the summit is drawn at least 27 m across); the **Land** example does. The city mesh has a gold material (slot 7).

## 0.57.0 — plans: the terraced hill city

- **`terrace_city` building** (**Terraces** and **Twin** buttons): a stepped hill with terraces all round it — each a ring round the next — joined by one to three flights of real steps (`flights`) per terrace, on different
  sides and not in line, so the way up winds round the hill; you can walk from the gate over the arched bridge, up every level, round the hill and into the palace. `peaks: 2` gives **two summits**
  on a shared base, each with a palace, joined by an arched viaduct. `width` / `depth` 0 = the smallest size that fits (`terrace_city_size`). Open domed pavilions, domed houses with windows (sills, reveals) and a door, slim minarets, a domed palace with
  four spired turrets and a lantern, a gate house with an arch, a pool, trees and bushes, ribbed domes, plinth and cornice rings, a paved central lane.
- **More buildings**: houses, chapels and huts from the village generator (`village`) with the textures of the node's `style`, arcades, belfries, summer-houses; **crenellated walls with towers and a gate** (`walls`);
  **waterfalls** (`waterfalls`) with a spillway and a pool; **city on land** (**Land** button, `terrace_city_heightmap()`): the city in a terrain whose heightmap makes a valley, hills and mountains.
- **Mixed terrace shapes** (`shapes`: `mixed`, `rect`, `round`, `polygon`): round, 6/8/10/12-sided, capsule (half-round ends) and apse (one half-round end) terraces, each inscribed in its rectangle
  and shrunk until a ring of at least 14 m fits round it; a summit that comes out too small is redrawn. Two summits can have different shapes; the viaduct finds where a line across both meets their outlines.
- **Irregular, off-centre terraces** (`irregular`): every terrace is a polygon — corners cut diagonally or stepped, bays bitten out of the sides — pulled in by a different amount on each
  side, so the summit sits to one side. New buildings: eight-sided houses with double doors, tower houses with pointed roofs, **ruins** (`ruins`: broken wall ring, column stumps, rubble, an open doorway),
  **fountains** (`fountains`: basin, water, stem, bowl, spray) on the plaza and the terraces. The walk check also handles polygons, flights at any angle and thin walls at any angle.
- **Interiors**: about 70 % of the houses (`interiors`) are furnished with a dwelling (bed, chest, round table, stools), a library (shelves, reading table) or a shrine
  (altar, candles, pillars, runner); the palace has a hall (mosaic floor, ten columns, dais with a throne, runner, chandelier). Every room gets a warm point light (`lights`).
  The other houses have a fixed shut door.
- **Doors that open**: every doorway has its leaf as a separate object `Door_Panel_NNN` with its origin on the hinge (two leaves on the palace), the convention the
  game engines swing.
- **Proper UVs**: the new builder maps every face planar (the old box helper smeared tops and bottoms into stripes), so stone and paving look like stone and paving.
- **`terrace_city_walk_check(layout)`**: walks a height grid from the gate (steps of at most two risers) and reports whether the palace front, every furnished room (85 %+ of its
  floor) and 97 % of the free terrace cells can be reached. The tests also check that a missing flight of stairs or a wall in front of the palace is noticed.

## 0.56.0 — plans: pictures, instancing, rounded roads, round-hut UVs

- **Import a floor plan from a picture** (PNG, JPG, BMP, TIFF, WebP — *Import Plan (SVG, DXF, image)...*): a colour legend says what each colour is
  (`PLAN_RASTER_LEGEND`: red house, magenta chapel, orange barn, yellow stable, purple tower, green tree, brown/grey yard, dark grey road, sand / dark green / pale blue /
  light grey desert / forest / tundra / mountain regions). Filled areas become buildings (smallest rotated rectangle) or yards and regions (outline), blobs trees
  or towers, strokes of the road colour are thinned to centre lines (Zhang-Suen) and simplified. Example: `docs/examples/village_plan.png` (0.15 m per pixel).
- **Instancing**: `params.instancing` on a plan's root (`true` = 4 variants, or a number) makes houses and huts of the same kind and parameters share a few meshes
  (sizes snap to whole metres); a city is stored once per variant instead of once per house. The City example uses it.
- **Rounded road corners**: at dead ends and bends (> 12 degrees) the ribbon now ends in a disc with a curved kerb instead of a square corner; junctions of three or more roads keep the overlap.
- **Round huts (dome, silo)**: textures run around each ring in whole tiles and along the meridian — no diagonal planar smear, no seam.

## 0.55.0 — plans: heightmaps and several region biomes

- **Heightmap terrain**: `params.heightmap` = `{"file": "map.png"}` (relative to the .blend, or absolute) or `{"image": "name in this file"}`, with `height`
  (metres from the darkest to the brightest pixel), `mix` (0 = noise relief only, 1 = heightmap only; between blends them) and `invert`. The image is
  stretched over the terrain (top of the image = +y), sampled bilinearly, stored per vertex and combined with the noise in the Geometry Nodes tree
  (*Heightmap Height* / *Heightmap Mix* inputs). Pads, rivers, bridges, colours and vegetation follow the real heights.
- **Several biomes in regions**: `params.regions` is a list of `{"biome": "desert", "polygon": [...], "blend": 12}` or `{"biome": "tundra", "noise": {"scale", "bias",
  "blend"}}` entries — up to three different biomes besides the terrain's own (entries with the same biome join up). Each biome brings its relief, palette and
  vegetation; later ones override earlier ones where they overlap. `region_biome` and friends still work and count first.
- **`pad_mode: "terrain"`**: instead of cutting the ground to each plan's `z`, every plan takes the ground height where it stands — buildings, yards and street
  networks are lifted (with everything below them), and a road between two plans slopes between the ground heights at its ends. The default, `"plan"`, keeps the old behaviour.
- **Drawing import**: several differently labelled biome shapes in an SVG now give several regions.

## 0.54.0 — plans: floor-plan import and polygon regions

- **Import SVG / DXF floor plans** (*Import SVG/DXF...* in the Plans panel, or `plan_import_file`): closed shapes become buildings (the smallest rotated
  rectangle gives width, depth and rotation), shapes labelled *yard / compound / farm / fence / ward / wall* become compounds with a fence and a gate that
  adopt the buildings inside them, open lines become one bare-road block, circles become trees or towers. A shape's kind comes from its label (SVG id or
  Inkscape label, DXF layer): `house`, `chapel_2`, `barn-north` ... Set *Metres per unit* to scale the drawing.
- **Biome regions from a drawing**: a closed shape labelled with a biome (`desert`, `forest_2` ...) makes the plan a terrain whose second biome fills it.
- **Polygon regions** on terrain: `params.region_polygons` (a list of polygons, or `{"polygon": [...], "blend": metres}`) says exactly where `region_biome`
  rules; the border fades over `blend`. The noise mask is off unless `region_noise: true`.

## 0.53.0 — plans: districts and a city

- **Blocks see each other**: a block now keeps its lots clear of every building and road of the rest of the plan (earlier districts, explicit buildings,
  other roads), so districts side by side never overlap.
- **City example** (**City** button): a round wall (250 m) with towers and four gates, two avenues, and five districts — a ring-and-spoke market centre,
  a grid craft quarter, an organic old town, gardens with trees and a harbour road — each its own block with its own road generator, `fill` rules and `infill`.

## 0.52.0 — plans: bridges, ridged biomes

- **Bridges**: where a block's road crosses a river the road no longer dams it; the river wins under the road and a stone bridge (deck, parapets, end posts)
  is built along the road across the crossing (`PB_<id>.bridges`).
- **Ridged relief** (`params.ridged`, 0..1; a *Ridged* input on the modifier): crest-like ridges — dunes in the desert, sharper peaks in the mountains.
  Mountains are greyer with snow only on the highest tops; desert hollows are sand coloured.

## 0.51.0 — plans: polish round 3

- **Edit parameters in the panel**: an *Edit a parameter* box in the Plans panel — Node (empty = the plan, or an id like `farm` / `land/hamlet`),
  Key (`biome`, `fence_height`, `style`, `transform.z` ...) and Value (number, word, true/false or JSON) with a *Set on <plan>* button; the plan is
  validated, a bad value is refused. Then press Build. (`plan_set_param`.)
- **Earth and earthbag** look like cob and stacked bags instead of brick; weathering blotches on every procedural texture are smooth, not blocky.
- **No more black squares** at the corners of flat roofs with parapets (coplanar wall caps overlapped there).
- **Denser towns**: blocks take `infill` (0..): after the lots along the roads, houses are also placed in the space between streets, turned toward the
  nearest road (`infill_reach`). The Town example uses it.
- **Smoother rivers**: paths are corner-cut (Chaikin) before carving.

## 0.50.0 — plans: biome regions

- **Two biomes on one terrain**: `params.region_biome` (any biome name) takes over where a slow noise mask says so — `region_scale`
  (feature size, m), `region_bias` (share of each biome), `region_blend` (how soft the border is). Relief, feature size, palette, rock and
  earth colours and vegetation all blend; the second biome never dips below the first one's water line, so mountains do not flood. Plan pads still win.

## 0.49.0 — plans: rivers

- **Rivers** on terrain plans: `params.rivers` is `"auto"` (default: one meandering river in meadow, forest and mountains, routed to keep
  clear of your plans), `"none"`, or a list of `{"path": [[x, y], ...], "width": 2..40}`. The channel is carved by the same Geometry Nodes
  tree, the bed never rises downstream, a water ribbon follows it, and vegetation keeps off the banks.

## 0.48.0 — plans: terrain, biomes, towns

- **Terrain plans** (`type: "terrain"`): a gridded ground sheet whose relief and colours come from a **Geometry Nodes** modifier
  (4D noise, island fall-off, flattening pads, skirt; *Amplitude, Feature Size, Detail, Roughness, Seed, Base, Sea Level, Island* stay
  editable in the modifier panel). Every building, compound and road below it flattens the ground to its own height and eases back into
  the relief; paths between plans on different heights slope.
- **Six biomes**: meadow, forest, desert, tundra, mountains, island — ground palette (altitude ramp, rock on slopes, trodden earth under
  plans), relief, lakes or sea, and scattered trees, bushes, rocks and cacti (merged into a few meshes). A *Biome* dropdown and a
  **Terrain** button (hamlet + farm + watchtower + path on a terrain) in the Plans panel.
- **Walled town** example (**Town** button): round wall with towers, gate and approach road, ring-and-spoke streets with houses.
  Wall towers are never placed in a gateway.
- `"fill": []` on a block now means a bare road (no lots); sloping connection roads; terrain, biome and town docs.

## 0.47.0 — plans: styles, shapes, huts

- **Seven style packs** — Medieval, Egyptian, Mexican adobe, Chinese, Inca, Modern (futuristic), Alpine chalet — plus **Mixed** (every building,
  fence and road picks its own pack). Packs are data: wall, trim, roof and wood materials (procedural, packed textures) and per-kind
  building proportions; explicit parameters always win. A *Style* dropdown in the Plans panel; layouts account for each style's sizes.
- **New roofs**: hipped, **curved** (concave sweep with upturned eaves, used by the Chinese pack) and flat with a parapet; `roof_overhang`.
- **Shapes**: a *Shape* dropdown (Regular / Round / Organic). Compounds can take a circle, ellipse, blob or L-shaped footprint
  (`params.shape`); stone and wooden fences follow it and gates snap to the outline; blocks can generate their roads
  (`params.road_generator`: `grid`, `organic` with Perlin-like noise, `ring` with spokes). Round fortresses get about six towers.
- **Huts**: construction methods straw, branches, timber, cob, earthbag, aircrete; forms box, dome, tunnel, silo, A-frame; up to three levels
  and a basement (box), stilts with steps, dwelling or storage; `near: "attach"` joins huts wall to wall with passages.
- **More buildings and polish**: stairs between storeys, open door leaves, basements, `doors` on several sides, trees, barrels, crates, haystacks,
  straight kerbs across road joins, no z-fighting where roads overlap, calmer terracotta.
- Fixed: brick tints / roof-colour `vary` entries no longer fight the chosen style.

## 0.46.0 — plans (M3, M4 and a first polish round)

Polish round 1 (on top of the M3/M4 entries below):
- **Variety**: layout and fill rules take `vary` (`{"brick_color": [...], "roof_color": [...]}`), so houses on a street differ.
  Streets, blocks and the hamlet use it. Terracotta is less saturated.
- **Houses get a chimney** (`chimney`, on by default for houses only).
- **Wood** has a packed plank texture instead of a flat colour.
- **Keep** building plan (a free-standing keep); the Fortress now uses it, so there is no second curtain wall inside the ward.
- **Roads get kerbs**, cut away where roads cross.
- The Plans panel shows a one-line summary per plan.

### plans (M4)

- **Blocks and streets.** A `block` plan carries a road graph (`params.road_graph`: nodes and straight edges with optional
  widths); the road surface is built as flat stone ribbons and buildings are generated along both sides of every edge
  (`lot_width`, `lot_depth`, `setback`, `lot_gap`, `skip_chance`, weighted `fill` rules with `size` ranges for width, depth
  and floors). Doors face the road; buildings are skipped where they would touch a road, another building or the block's
  footprint. Dead ends of the graph get `road` anchors.
- **Connecting roads.** A block with `params.from` / `params.to` (anchor references, e.g. `"farm/gate"`) and no graph becomes a
  straight road between those two anchors, wherever the plans are placed or rotated.
- New **Street** (72 m street with houses, stables and barns on both sides) and **Block** (a grid of streets) examples.

### plans (M3)

- **Wooden fence** (`fence: "wood"`): posts about every 2 m and two rails along the footprint, an open gap with taller gate posts at
  `gate` anchors; plain wood material.
- **Barn** building plan; layout rule `near: "ring"` with `ring: [inner, outer]` places buildings in a ring around the compound's
  centre; compounds without a castle (no `layout_target`) now turn doors toward their centre.
- **Farm** example (wooden fence with gate, barn, house, optional stable, well in the yard) and **Hamlet** example (well in the
  middle, chapel and 5-7 houses on a ring facing it) in the Plans panel.

## 0.45.0 — plans (M2)

M2 in one list: house, chapel, stable and well plans; stone enclosure with gate anchors; automatic seeded layout with Freeze; roof tiles; corner towers and the Fortress example; fix for double-offset wrapped buildings.



### plans (M2, step 4)

- **Roof tiles.** Procedural terracotta and slate roof materials (packed like the masonry textures); houses, stables, the
  chapel (slate by default) and the well use them. `roof_color` = `TERRACOTTA`, `SLATE` or `STONE` (the earlier stone look).
  Brick tints do not affect the roof.
- **Corner towers for compounds.** A layout rule with `"at": "corners"` puts one building (e.g. a tower) on every vertex of the
  compound's footprint, so the stone enclosure becomes a curtain wall with towers. New **Fortress** example in the Plans panel:
  an outer ward with corner towers and a gate, the castle inside as its keep, and a house or two.
- tools/render_media.py: jobs `houses_still`, `grounds_still`, `fortress_still`, `fortress_turntable`.

### plans (M2, step 1)

- **House, chapel and stable building plans.** Masonry buildings on a rectangular footprint: four wall runs with a door
  (arched, pointed or rectangular) and windows per storey, stone floor, ceiling slabs between storeys, gable or flat roof,
  ruin (roof and ceiling are dropped, walls break down), brick colour (incl. Mixed). Parameters are validated against ranges.
  New buttons House / Chapel / Stable in the Plans sub-panel.

### plans (M2, step 2)

- **Well** building plan (stone ring, shaft, posts with a small roof; ruin drops the roof).
- **Stone enclosure** for compound plans: `params.fence = "stone"` runs a wall (height, thickness, brick colour, ruin) along
  the compound's footprint, any counter-clockwise polygon; an arched opening is cut wherever one of the compound's `gate`
  anchors sits on an edge (narrowed or turned into a plain opening when the wall is too low for a full arch).
- The *Castle Grounds* example now has the enclosure with a south gate, the castle, a watchtower and a well.
- Fix: buildings that the wrapped Tower/Castle operators place were offset twice when the plan had a non-zero position
  (the parent inverse was computed from a stale matrix); tests now update the view layer before measuring.

### plans (M2, step 3)

- **Automatic layout for compound plans.** `params.layout` is a list of rules (`kind`, `count` as a number or `[min, max]`,
  `near` = `free` or `wall`, `min_gap`, `params`) that are expanded into child plans when the plan is built. Existing
  children are obstacles; a corridor from each `gate` anchor to the target (the castle, or `layout_target`) stays free;
  buildings keep a margin from the fence and turn their door toward the target. Seeded: the same plan always gives the same
  arrangement. What does not fit is skipped with a warning.
- **Freeze** button in the Plans panel writes the generated buildings into the stored plan as ordinary children.
- The *Castle Grounds* example now lays out a chapel, stables and houses.

## 0.44.0 — plans (M1)

- **Plans, experimental.** A new collapsed *Plans (experimental)* sub-panel: create a starter plan at the 3D cursor
  (Tower, Castle, or Castle Grounds = a compound holding a castle and a watchtower), Build, Save to `.plan.json`, Load,
  Remove. Plans follow the `gla-plan/1` format (docs/PLAN_FORMAT.md): nested nodes with derived seeds, local transforms,
  anchors and validation; stored in the .blend as `Plan_<path>` collections and as JSON files with revisions.
- Building plans wrap the existing Tower and Castle builders, so output is identical to the panel buttons (tests compare
  vertex counts, positions, props and lanterns). Out-of-range or unknown parameter values are refused instead of clamped.
  A plan build never touches a tower or castle made from the panel.
- Kinds without a builder yet (house, barn, chapel...) are skipped with a message; compounds only place their children for now.

## 0.43.0 — panel reorganisation

- **Calmer panel layout, no behaviour change.** Setup: *Rooms* is split into *Rooms* and *Floors & Elevation*;
  UV Tile Size and Isometric Mode moved to a closed *Advanced* section; Separate by Floor/Room and Freeze for Texture Work
  moved into a closed *Tools* section. Walls: the flat list is now *Shape*, *Masonry* (styles, ruin, brick colours) and
  *Windows*. Doors: UPBGE Hinge Physics moved to *Advanced*. All property names are unchanged, so saved scenes and presets work as before.
- **Step 2: fewer, labelled tabs.** Tabs now show text and sit in a 3-column grid: Setup, Walls, Stairs & Doors, Props,
  Export, Structures. *Stairs* and *Doors* are one tab (each keeps its own Step button); *Tower* and *Castle* are one
  *Structures* tab with a Tower/Castle switch. A scene saved with a removed tab name simply opens on the first tab.
- **Step 3: Generate All Steps.** A button under the tabs (Setup, Walls, Stairs & Doors, Props) runs Step 1-5 in order with
  the current settings, and asks for confirmation first when any step's output already exists. A level without stair tiles
  (single floor) skips Step 3 instead of failing. Each Step button now shows a check mark when its output is in the file.
- New headless test draws every tab on a stub layout and checks that each control is still reachable.

## 0.42.0

- **Neighbouring rooms never share a brick tint.** Room Brick Colors now colours rooms like a map: rooms within
  2 tiles of each other (same level) get different tints whenever the palette allows; each room still starts from its own
  preferred tint so levels vary. Applies to ordinary masonry walls and Round-room rings alike.
- **Game packages for levels with Sub-Levels per Floor.** Per-floor packages no longer require one level per floor:
  with several sub-levels each grid level gets its own `_f<k>` package, every floor object (walls, doors, Blueprint
  pieces, stairs) cut down to that level's faces, door panels taken by their hinge height, the Round-room floor cut
  by height. Stair links join the sub-levels like they join floors.
- **Tower furniture** (Tower tab, "Furniture", on by default): a few chests, barrels, crates, a table, a chair and
  candle stands on every floor slab and the roof platform, kept inside the disc the stair lane leaves free. A separate
  `Procedural_Level_InteriorProps` object (with the placements in `gla_props`) so an engine can swap its own models.
- **Furnished keep hall** (Castle tab, "Hall Furniture", on by default): a long table with chairs, bookshelves along
  the north wall, chests along the west wall, a bed against the east wall and candle stands in the corners, as
  `Procedural_Level_HallProps`. The castle package lists the pieces as props, and the furniture's footprints (plus a
  0.35 m margin) are removed from the hall's walkable ground; the door lane stays clear.
- Tested on Blender 4.2.21 LTS and 5.2.2 LTS as well as 5.2.1.

## 0.41.0

- **Tower interiors are finished off.**
  - Slit windows now keep clear of the spiral steps: each window's sill is moved up or down (nearest first, inside
    its storey) until no step block overlaps the opening plus a small margin; a window that fits nowhere is dropped.
  - **Stair Railing** (on by default): a low stone balustrade along the open inner edge of the stairs and round the
    stairwell opening of every floor (about 650 more vertices; switch it off to save them).
  - **Lanterns** (on by default): a lantern hanging on a chain from under every floor slab, on the tower's axis (the
    one place the stair lane never reaches), each with a real Point light that follows the Props tab's torch
    strength and colour. They are removed and rebuilt with the tower and included in a glTF export with
    "Include Lights".
- **Castle keep has an interior hall**: a stone floor, a ceiling slab at the walkway level (its top is the roof
  walkway behind the battlements), and the keep's door opens into it. The castle package lists a KEEP_HALL area, the
  hall and the door passage as walkable ground, and a light in the hall.
- Tests: no step overlaps any window on a 13 m tower with 3 windows per storey, railing stops a ray across the lane,
  one lantern light per storey on the axis, regeneration replaces them, hall floor/ceiling/roof, walking in through
  the door.

## 0.40.0

- **Brick Color for the Round Tower and the Castle** (Tower and Castle tabs). Pick Plain or one of the room tints
  (warm ochre, slate, moss, rose, dark umber, pale sand); the castle also offers **Mixed** -- walls ochre, keep umber,
  and each corner tower its own tint (slate / moss / rose / sand). Plain keeps the old two-material setup, a tint
  uses the same material list as Room Brick Colors. Fixed on the way: the castle's courtyard slab would have taken a
  brick tint instead of the stone material.
- Tests: tower Plain/Ochre material slots, castle Plain/Slate/Mixed slot sets.

## 0.39.0

- **Room Brick Colors** (Walls tab, on by default with Masonry): every room gets its own brick tint -- warm
  ochre, slate blue-grey, mossy green, rosy red, dark umber, pale sand -- while corridors keep the plain brick, so
  rooms read apart at a glance. Applies to masonry Round-room rings and to ordinary masonry walls (a wall run belongs
  to the room on its inner side; runs are split where the room changes). The tint is a Hue/Saturation node between the
  albedo image and the shader (a plain colour multiply cannot move red-brown bricks toward blue or green), so it
  survives glTF export as a colour-adjusted material. Off = one brick colour, two material slots as before.
- **Stone door frames** with Masonry walls: the door frame object uses the dressed-stone material (UVs at the
  masonry scale) while the swinging panels stay wood. Boxes walls keep wooden frames.
- Tests: material slots (one per tint plus stone), Hue/Saturation node per tint, the inner face of every wall carries
  its room's slot (corridors untinted), several tints used in one level, colours off = two slots, stone frames /
  wooden panels / wooden frames with Boxes.

## 0.38.0

- **New: Masonry walls for ordinary rooms and corridors** (Walls tab, "Wall Style": Boxes (default) / Masonry).
  Every straight run of exposed wall edges becomes one smooth brick-textured wall with a dressed-stone cap,
  scattered proud stones and, where Window Chance put a window, a real stone-framed opening plus the existing
  frame and glass. Corners close without overlapping caps (the horizontal run reaches half a thickness past the
  corner, the vertical run stops half a thickness short), doorway jambs get end caps, and nothing blocks a doorway.
  "Wall Ruin" (0..1) breaks these walls down like the tower's and the castle's. Masonry ignores Organic
  Irregularity and the corner-rounding Bevel; collision and glTF export include it like any other wall object.
- Tests: across 2 seeds x intact/ruined: no passage between adjacent walkable cells is blocked (0.3 m and 1.2 m
  rays), every exposed edge is walled, diagonal rays out of every convex corner hit a wall, the first face met from
  inside faces into the room, windows are cut and framed.

## 0.37.0

- **Export Package per Floor** (Export tab; or "One package per floor" in the Game Package dialog). Writes
  `<name>_f0.glb/.json`, `<name>_f1.glb/.json`, ... one self-contained package per floor. Each JSON carries its
  floor index and count, `floor_y` (the loader shifts the scene down so the floor sits at y = 0; every position in
  the JSON is already floor-relative), only that floor's walk rectangles, rooms, lights and props, and
  `stair_links`: for each stairwell the trigger cell and the arrival cell on the neighbouring floor, up from the
  lower floor and back down from the upper one (arrival is the cell the run points at / the cell behind the stair).
- Needs Wall/Door/Stair grouping = Per Floor and Separate by Floor/Room run first (the per-floor objects it
  exports). Because Separate consumes the Blueprint object, a copy of the cells (tile id, rotation, room, offset)
  is now stored on the scene when the Blueprint is generated (`gla_package_cache`); the package builder reads it
  when the Blueprint is gone. The Round-room floor overlay (one object for all floors) is cut per floor.
- Tests: cache, separating, one glb+json per floor, floor index/count/height, stair trigger and arrival cells on the
  right floors' walkable cells, floor-relative y, lights/props split by floor.
- Vampire Adventure uses it for a two-floor location (stairs = fade to the other floor) and swings the exported
  door panels open as the player approaches (the panel origin is its hinge).

## 0.36.0

- **Castle package lists named areas** (`rooms`): COURTYARD (inside the gate), KEEP_FRONT, WEST_YARD and EAST_YARD,
  each snapped to a walkable cell, so a loader can anchor story props to them. Tests: four areas, each on a
  walkable cell.

## 0.35.0

- **Game package lists the decoration placements.** The JSON now has `props` (kind, engine position, yaw) and
  `wall_height`, taken from a `gla_props` custom property the Props step stores on the decoration object. The glb
  still contains the baked prop mesh; an engine that has its own models can ignore the mesh and place those
  instead (Vampire Adventure does: crates, columns, coffins, tombs, tables, chairs, beds, shelves, chests,
  barrels, candelabra).

## 0.34.0

- **New: Export Castle Package (glb + json)** (Castle tab). The same "gla-export/1" format as a level
  package, for the castle: walkable courtyard (minus the keep and the tower bases), the gate passage and an
  open apron in front of the gate on a 0.5 m grid, an entrance at the far end of the apron, six torch lights
  (both sides of the gate, courtyard corners). `kind: "castle"`, `interior: false` tell a loader to use a sky.
  Every cell keeps 0.45 m clear of masonry.
- Tests: format/kind, cell/rectangle consistency, and a ray from every walkable cell to each walkable
  neighbour proving no wall stands between them (>500 pairs), no cell inside masonry, gate on/off entrance,
  operator writing both files.
- Used by Vampire Adventure as a playable location (`dungeon_castle`) -- see that project's README.

## 0.33.0

- **New: Export Game Package (glb + json)** (Export tab). Besides the glTF it writes a JSON file
  ("gla-export/1") next to it describing what a game engine has to know: per floor the walkable tiles merged
  into a few rectangles (an exact cover), the entrance and exit, stairs, every room (shape and rectangle),
  and the torch lights (position, colour, watts, radius). Everything is in engine coordinates (x right, y up,
  z = -Blender y). The glb always comes out as one self-contained binary with textures embedded.
- First consumer: the Vampire Adventure project loads such a package as a playable location (see its
  README, "Generated dungeons"): rectangle-based walking, route finding over the tiles, wall cut-away
  between camera and player, torches as real lights, Architect's flat room colours restyled to that game's
  stone/wood/cobble, brick rings keep their own textures.
- Tests: the rectangle merge on 40 random tile sets, coverage = exactly the walkable tiles, entrance/exit
  inside a rectangle, light list and axis conversion, the export operator writing both files.
- Known: a package describes all floors but a consumer is expected to use one; export single-floor
  levels (Height = 1) for such loaders. Tower and Castle are not packaged yet.

## 0.32.0

- **Fixed: torches floated in open air.** The wall-adjacency test for torch placement compared a 2D
  position against a set of 3D cells, so every direction always counted as "has a wall" and a torch could
  hang on an open doorway or in the middle of a room. It checks the real neighbouring cell now. This changes
  where torches land for existing seeds (they now sit on real walls), which is the point.
- **Round rooms: torches and props follow the curved wall.** With Masonry walls, torches hang on the inner
  skin of the ring (oriented along the wall's normal, kept out of doorways, none on ruined rings), the
  real lights move with them, and decoration props stay inside the ring and no longer try to stand against
  invisible square-cell walls.
- **Castle is walkable.** The curtain walls have a walkway behind a parapet (merlons only on the outer
  half, wall thickness default 1.5 m), and each corner tower has a floor exactly at the wall-walk height
  with doors out onto both walls, so ground door -> spiral stairs -> wall-level floor -> door -> walkway
  is one continuous path. Tower floors can now be placed at explicit heights (`floor_levels`).
- **Better stone.** Stone blocks, caps, merlons, plinth and floor slabs use a textured limestone
  (large dressed blocks, normal map) instead of flat grey; bricks are less orange, and both have soft
  weathering blotches.
- Tests: ring torches/props geometry, wall-walk height, parapet, walking out of the tower door onto the walk.
- Known: a tower's windows can still end up behind a spiral step; tower interiors have no props or lights.

## 0.31.0

- **New: Castle** (new Castle tab, built at the 3D cursor). A walled castle assembled from masonry parts:
  four corner towers (each with a door facing the courtyard, slit windows and the Round Tower's interior
  of floors and spiral stairs), four curtain walls with battlements and arrow slits whose ends are buried
  in the tower masonry, a large arched gate in the south wall, an optional keep in the courtyard (its
  door faces the gate) and a stone courtyard slab. Width, depth, wall height/thickness, tower radius and
  height, Gate, Keep and Brick Detail are adjustable.
- **Ruin works on the whole castle** (one slider): towers, walls and keep break down into stepped
  jagged edges with breaches, collapsed arches and rubble; the gate stays passable.
- **New building block: straight masonry wall runs** (`_WallRunBuilder`), the flat sibling of the tower
  shell: brick-textured skins, arched/pointed/flat openings with reveals and stone frames, plinth,
  battlements, ruin, stones, rubble. Used by the castle's curtain walls and keep; not yet wired into
  ordinary level walls.
- Tests: wall solidity and outward normals, gate and ruined-gate passability, tower/wall joints without
  holes, towers above walls, keep/gate toggles, more ruin = lower walls, deterministic seed, refusal when
  the towers do not fit.
- Known: the tower doors open onto the courtyard but nothing connects a tower's upper floors to the wall
  tops, and the keep has no interior.

## 0.30.0

- **New: ruins.** A "Ruin" slider (0..1, default 0) on the Tower tab and, for Masonry Round rooms, on the
  Walls tab. The wall top breaks down into a jagged edge that steps along whole brick courses (low-
  frequency noise plus a few deep notches), flat stone caps and vertical end faces close the broken
  edges, and fallen blocks lie around the base (outside for towers, inside against the wall for rooms,
  always clear of doorways and low enough to step over). A window or arch whose top fell away becomes a
  plain breach; windows above the broken top simply vanish. Battlements disappear, tower floors above the
  lowest broken wall top are gone, and doorways stay passable. Seeded, so a ruin is reproducible.
- **Fixed: stacked tower windows.** On towers of three or more storeys the windows of different storeys
  share an angle, and only the lowest was actually cut through the wall. Every storey's window is cut now.
- Tests: ruin profile (varied, lower with more ruin, deterministic), upward-facing caps, door ray,
  no geometry below ground, stacked windows; Round-room passages with Ruin = 1 across 5 seeds x 3 door
  styles (27 108 cell pairs).

## 0.29.1

- **Fixed: masonry Round-room rings clipped stair runs at full wall height.** The "stair clips the
  ring" problem showed up once walls were as tall as in a real level (the old tests only used 0.61 m
  walls). Two causes in the masonry ring: a floor-level doorway got a window-sill stone that sank
  0.14 m below the floor into the stairs of the level underneath (now only real windows get a sill
  stone), and the ring, frames and proud stones stood exactly on the room's rim, so anything 6 cm
  proud poked into the neighbouring cell (the ring now stays 0.1 m inside the rim). The stairs test
  now runs at both wall heights and asserts zero overlaps.
- Not fixed: the Classic ring still clips stairs in 1 of 5 test seeds at 3 m wall height (4 face
  overlaps); Masonry is the default.

## 0.29.0

- **Round rooms get masonry walls** (Walls tab, "Round Rooms": Masonry (default) / Classic). Masonry
  uses the Round Tower method on every Round room: a smooth brick-textured ring sitting on the room's
  rim ellipse (the wall grows inward, so it stays inside the room's reserved rectangle), dressed-stone
  frames, scattered proud stones, an optional flat stone cap (Cap Top), and real openings cut exactly
  where a corridor or neighbouring room meets the ring -- as wide as the passage (at least 1.4 m)
  instead of a whole 30-degree polygon edge. Openings follow Door Style (Flat / Round arch / Pointed
  arch) and Door Height; walls too low for a door get a plain full-height gap. Elliptical rooms
  (width != length) are handled by building a circle and stretching it. Round rooms no longer get a
  separate RoundDoors object in Masonry mode (the frames are part of the ring). Classic keeps the old
  n-gon ring and oriented door frames unchanged.
- Tower: pointed arches and a "gap" opening kind were added to the shared builder.
- Verified by ray casts: across 5 seeds x 3 door styles x 2 wall heights (>1000 adjacent walkable cell
  pairs), no passage between walkable cells is blocked by a masonry ring; stairs never intersect a ring
  with low walls.
- Known: with full-height (3 m) walls, a stair run can still clip a Round room's ring. The Classic ring
  does it too (the older tests only ran with 0.61 m walls); not fixed here.

## 0.28.0

- **Round Tower interiors.** New "Floors + Spiral Stairs" option (on by default) and "Stair Width".
  The tower is split into storeys of at least 3 m that divide the shell height exactly, so the top
  slab is the roof platform right behind the battlements. Floor slabs (with thickness) separate the
  storeys, joined by one full turn of stone spiral stairs per storey hugging the inner wall
  (~0.18 m risers). Each slab is open over the stair lane exactly where a climber would otherwise
  hit their head (the last 2.2 m of the climb) and solid everywhere else. Windows now align to the
  storeys. Towers with an inner radius under 1.6 m skip the interior instead of failing.
- Verified with ray casts: every step's top is at its expected height, 2 m of headroom above every
  step, correct slab heights. Not handled yet: a step can sit in front of a slit window's inner
  side, and there is no railing on the open side of the stairs.

## 0.27.0

- **New: Round Tower** (new Tower tab, built at the 3D cursor). Instead of modelling every brick
  (a 9 m tower needed ~1400 bricks and ~8 400 vertices, and still looked ragged), the wall is a
  smooth cylindrical shell (outer + inner skin) carrying a procedural brick albedo + normal map,
  generated once per session and embedded in glTF exports. Everything that gives the silhouette is
  real geometry: an arched door and slit windows cut through the wall (with reveals), dressed-stone
  jamb/voussoir frames, plinth, cornice, battlements and a ground slab.
- **Brick Detail** picks the geometry budget: Low (~900 vertices: textured shell, openings, plinth,
  cornice, battlements), Medium (~1 900: adds stone frames and scattered proud stones, default),
  High (~3 700: many more proud stones). Radius, height, wall thickness, door angle, battlements and
  windows per storey are adjustable. The Export tab includes the tower.
- Not yet: interior floors/stairs, towers as rooms inside a generated level, tapered towers.

## 0.26.0

- **New: windows.** Walls tab, "Window Chance" (0 = off, default). Exposed edges of ordinary
  (Rect-style) room walls get a real rectangular opening cut through the wall — two piers, a sill
  and a lintel, so you can see and shoot through it — plus a separate "Procedural_Level_Windows"
  object with frame, mullion cross and a translucent glass pane. Width, sill height and opening
  height are adjustable. Corridors, Round rooms and Corridor-Stairs sides never get windows;
  windows on one wall stay at least 2 tiles apart. Seeded like everything else. The glass is
  excluded from the Collision Mesh export (it exports Walls only), the openings are not.
- **New: themed decoration props.** Props tab, "Theme": Generic (the old crates/barrels/cones,
  default and unchanged), Mixed Rooms (each room randomly themed), Crypt (coffins, tombs,
  columns, candle stands), Library (bookshelves, tables, chairs, chests), Hall, Bedroom, Storage.
  Props are stacked primitives (tables with legs, chairs with backs, bookshelves with books,
  beds, coffins, candle stands...), all still in the single decoration mesh. Wall-type props
  stand against a wall facing into the room; every placement is checked to stay inside its own
  tile and clear of walls (new regression test checks every vertex in every theme).
- Idea source: the prop shapes and room themes come from the sibling Dracula adventure project's
  prop library, reduced to plain primitives.

## 0.25.1

- **Fixed: Round rooms could clip stairs, or wall off a corridor that should be walkable.** User
  repro (a Round-room level with multiple Sub-Levels per Floor): stairs sometimes visibly clipped
  through a nearby Round room's wall, and some corridors dead-ended at a low wall a player would
  have to jump rather than walk through. Three real, independent bugs, all in the Round room wall
  ring/floor disc/door frame machinery added in 0.23.0/0.24.0:
  - A Round room only carves cells inside its inscribed ellipse, leaving its own bounding-box
    corners empty -- room/stairwell placement treated that as free space (it genuinely has no
    floor there), but the wall ring is a real ellipse spanning the room's FULL rectangle, cutting
    straight through those corners. Room/stairwell placement now also reserves a Round room's full
    rectangle, not just its carved cells.
  - A corridor can still legitimately route through that same "empty" corner (corridors can't be
    allowed to fail mid-carve) -- the wall ring and door-frame builders now also open wherever that
    happens, instead of silently sealing a real, walkable corridor.
  - The deeper root cause behind the actual clipping: the ring/disc/door builders computed a Round
    room's world-space center half a tile off from where its cells are actually carved (an
    off-by-one ported in from the sibling project, which uses a different grid convention) -- fixed
    to match the grid-space ellipse test exactly.
  - Added a dedicated multi-seed regression test (Round rooms + multi-floor Stairs together) --
    the existing Round rooms test pins Height=1 (no stairs ever run), so this exact combination had
    no guaranteed coverage before.

## 0.25.0

- **New: Door panels + experimental UPBGE hinge physics.** Every ordinary doorway now gets a real
  swinging panel object, not just a frame -- "Generate Door Panels" in the Doors tab, on by
  default, hinged on one edge. On UPBGE specifically, an experimental "UPBGE Hinge Physics" toggle
  (off by default) also wires up a rigid body + hinge constraint per panel. Whether UPBGE's live
  game runtime actually simulates that constraint hasn't been verified -- confirm by pressing
  Start Game and pushing a door before relying on it. Entrance/Exit gates and Round room doorways
  are unaffected -- gates stay fixed set pieces, Round doors are still frame-only for now.
- Fixed: Isometric Mode's top-slice cull could silently delete an elevated room's entire floor.
  Continuous elevation (Elevation Chance/Split Level Chance) could push a room's Z close enough to
  a sub-level boundary that the cull's modulo math wrapped around into the cull zone meant for
  ceilings -- rescoped the cull to ceiling only, since floor should never be culled by this
  feature in the first place.
- Fixed: Freeze for Texture Work renamed a frozen object but never its underlying mesh/light data,
  so the next regeneration's same-named data silently drifted to a numeric `.001` suffix instead
  -- the data-block gets the same rename treatment as the object now.

## 0.24.0

- **Round room doors now follow the curved wall too.** A doorway on a Round room's rim still
  placed a straight, axis-aligned frame -- now it's oriented along the wall's own curve at that
  exact spot, matching the real n-gon wall ring instead of standing at a mismatched angle against
  it. Works with Flat, Round, and Pointed Door Style. Rect rooms are unaffected.

## 0.23.0

- **Round rooms now have a real shape.** Every Round room's floor is a real merged n-gon disc
  (`Room Shape Sides`, 3=triangle, 4=square/diamond, higher=smoother circle) instead of a blocky
  per-tile grid approximation, and the guard-rail wall now hugs that same shape exactly -- with a
  real opening left wherever a corridor connects, not a fully sealed ring. Rect rooms are
  unchanged.
- **New: Presets** (Isometric / FPS-Immersive-Sim / Compact Roguelike / Megadungeon). One click
  sets Width/Rooms/Room Shape/Sub-Levels/Elevation/Stairs/Walls/Doors/Torches to values tuned for
  a target camera/genre -- Step 1 still has to be pressed afterward, same as any other setting.
- Known limitation: a Round room's door frame is still a straight box, even against its now-curved
  wall -- doors still open in the correct place, the frame shape itself just doesn't match yet.

## 0.22.0

- **New: Export Collision Mesh** (Export tab, second button). Exports Floor + Walls + Stairs
  only -- no Doors, Torches, Decoration, or Lights -- suitable to assign directly as a level's
  collision geometry in a game engine. Doors are left out because they're a walk-through frame by
  design; their posts would otherwise be a minor snag at every doorway.

## 0.21.0

- **New: One-click glTF/GLB Export** (new **Export** tab). Selects every generated object and
  exports straight to `.glb`/`.gltf`, aware of the addon's own naming/grouping so you don't have
  to know which objects to select yourself. Two settings: **Binary (.glb)** (default -- one
  self-contained file) and **Include Lights** (default on -- exports the real torch-placed Point
  lights too). glTF only for now, not FBX.

## 0.20.0

- **New: Arched Doors + Entrance/Exit Gates.** Ordinary doorways can now use a Round or Pointed
  arch instead of a flat lintel (**Style**, Doors tab, plus an **Arch Height** slider). Entrance
  and Exit always get their own larger, always-arched Gate in the usual green/red, regardless of
  Style, so they read as landmarks distinct from an ordinary room doorway.
- **New: Bent Stairwells.** Room-based stairwells can now bend through one flat landing instead
  of climbing in a single straight line -- a 90-degree L turn or a 180-degree U dog-leg
  (**Bend Chance** / **Bend Style**, Stairs tab). Off by default; not available with Corridor
  Stairs, which is too narrow for a landing.

## 0.19.0

- **New: Trim-sheet-ready UVs.** Every baked mesh (Walls/Doors/Stairs/Ramps/Torches/Decoration)
  now gets real world-space UVs instead of a flat placeholder, so a tiling texture or trim sheet
  repeats correctly across a wall run instead of sampling one pixel everywhere. New **UV Tile
  Size** setting (Scale & Style section) controls how large a texture reads in-world (meters per
  tile). Simple Viewport Colors' flat swatches look identical either way -- this only matters once
  you assign your own detailed texture.
- **New: Round Corners** (Walls tab) -- an opt-in live Bevel modifier that rounds sharp wall
  corners, with an adjustable radius. Doesn't touch the underlying wall mesh, so it's adjustable
  after generation with no regeneration needed.
- **New: Freeze for Texture Work** (Setup tab) -- renames the current Blueprint/Walls/Stairs/
  Doors/Props out of the way into a dedicated collection, so the next Generate click can't touch
  them. Lets you hand-apply materials/textures to a specific generated level and keep experimenting
  with settings afterward without losing that work.

## 0.18.0

- **New: Per-Floor Overrides.** In the Rooms section, add breakpoints like "floor 0: small
  rectangular rooms, Dungeon style" / "floor 5: big round rooms, Cave style" -- room size blends
  smoothly between breakpoints, Shape and Style switch at each one. Leave the list empty (the
  default) and nothing changes from before. Doesn't apply while Room Shape is Cave (the whole
  level stays Cave, as before); Walls/Doors/Stairs/Props still use one material for the whole
  level regardless of these breakpoints.
- **Lower polycount for Stairs, Ramps, and Decoration** -- same idea as 0.17.4's Walls/Doors fix:
  every stair tread, ramp segment, and prop (crate/barrel/cone) no longer carries a bottom face,
  since it was always hidden behind the floor underneath it. Torches were checked too and left
  as-is -- they're wall-mounted, not floor-touching, so there's nothing hidden to remove.

## 0.17.4

- **Fixed: the last Corridor Stairs "missing wall" cases** (~7-10% of stair cells, previously a
  known, accepted residual). A corridor pathfound after a stairwell was placed could still end up
  running alongside its open (no-walkway-by-design) side with nothing between them. Now fixed at
  wall-generation time -- every Corridor Stairs cell's perpendicular sides always get a wall,
  regardless of what ends up next to them. Room-based stairs (which have a real walkway there by
  design) are unaffected.
- **Lower polycount for Walls and Doors** -- every wall box, and every door post, no longer
  carries a bottom face (it was always hidden behind the floor tile underneath it). A door's
  lintel keeps its bottom face, since that one actually is visible from underneath. Purely a
  polycount reduction on large maps; nothing should look different.

## 0.17.3

- **Major fix: "Separate by Floor/Room" could crash on its second run** with
  `RuntimeError: Collection '...' already in collection '...'`. Caused by Blender leaving the
  outliner's active collection sitting inside the PREVIOUS run's own nested split tree; running
  the operator again then tried to re-file that same top-level collection inside its own
  descendant. Fixed -- re-running it (or Generate Props, which had the same latent exposure) no
  longer depends on what's currently active in the outliner.

## 0.17.2

- **"Separate by Floor/Room" now clearly refuses to run if you applied the Geometry Nodes
  modifier by hand first**, instead of silently giving rooms an empty material slot. This
  operator has never needed a manual "Apply Modifier" step (since 0.13.1) -- it does that
  correctly itself -- and doing it anyway discards the per-room material data Blender doesn't
  preserve across a real Apply Modifier. If you see this error: regenerate the Blueprint (Step 1)
  and run Separate by Floor/Room directly on it, without applying the modifier first.

## 0.17.1

- **Fixed: after "Separate by Floor/Room," a room object's Material field in the Properties
  panel showed the wrong material** (a floor-level color, not that room's own color) even though
  the room rendered with the correct color in the viewport. Split objects used to carry the
  entire level's material list (every floor level, every room, entrance, exit -- 30-50+ entries
  for a real level); now each split object only carries the material(s) it actually uses, so its
  Material field shows the right one immediately, no manual reassignment needed.

## 0.17.0

- **New: every room/corridor/ceiling and baked mesh (Walls, Stairs, Doors, Torches, Decoration)
  now carries a "viewport_color" Color Attribute.** In the viewport shading dropdown, switch
  Solid Shading's Color from "Material" to "Attribute" and rooms show their real distinct colors
  immediately -- no UV map, no material setup, and none of the fragility 0.16.1-0.16.3 fixed
  (this reads a plain per-face color, not a material or a UV-sampled texture, so it can't be
  affected by either class of bug). A second, more robust way to see per-room color at a glance,
  alongside "Material" mode (0.16.3) and "Texture" mode (0.16.1/0.16.2).
- **Fixed: Style mode (procedural dungeon/cave/open-area shaders) materials never set a real
  viewport display color at all**, so Solid Shading's "Material" color mode always showed them as
  flat default gray, room tint or not. Now they carry their real tinted color there too.

## 0.16.3

- **Major fix: Separate by Floor/Room objects all showed the same color, regardless of viewport
  shading mode.** The real root cause (not the UV gaps fixed in 0.16.1/0.16.2, though those were
  real too): rebuilding the material list during the split silently reset every face's material
  assignment to the same one, so every room object pointed at the same color -- only "Random"
  viewport shading (which colors by object, not material) ever looked different between rooms.
  Every room now correctly keeps its own distinct color after separating.

## 0.16.2

- **Fixed: Walls, Doors, Stairs, Ramps, Torches, and Decoration now also have a UV map.** 0.16.1
  only fixed this for the floor/room mesh -- every other generated mesh is built through separate
  code and had the exact same "Texture" viewport-shading-mode gap. Fixed the same way, same place.

## 0.16.1

- **Fixed: Solid Shading's "Texture" color mode now actually works.** The addon never generated
  a UV map before, so switching the viewport's Solid Shading color mode to "Texture" (a separate
  display path from "Material" -- useful if "Material" mode isn't showing what you expect) showed
  nothing useful, on both live-generated and Separate-by-Floor/Room-split objects.

## 0.16.0

- **New: the sidebar panel is now organized into tabs** (Setup / Walls / Stairs / Doors / Props)
  instead of one long scroll of collapsible sections -- pick a tab via the icon row at the top,
  and only that step's settings (plus its own Generate button) show. Debug params stay pinned at
  the bottom regardless of which tab is open. No settings were removed, renamed, or moved between
  steps -- purely a layout change.

## 0.15.0

- **New: Style mode (the procedural dungeon/cave/open-area shaders) now gets real per-floor and
  per-room coloring**, matching what Simple Viewport Colors already had. Previously every corridor
  on every floor was the same material, and so was every room -- now each room and each floor
  level gets its own tinted variant of the same procedural shader, so it still has the brick/rock/
  noise pattern, just colored distinctly like Simple mode's rooms are.

## 0.14.1

- **Door Height now joins the Wall Height / Level Height / Sub-Levels per Floor sync** from
  0.14.0 -- same clipping issue applied to door frames (default 2.2m), same fix. Shrinking Level
  Height below what either Wall Height or Door Height needs now shrinks both to fit.

## 0.14.0

- **New: Wall Height, Level Height, and Sub-Levels per Floor now keep each other consistent.**
  Previously, raising Sub-Levels per Floor (or Wall Height) with no cross-check let walls
  visibly clip through the floor above, since a wall's real headroom is Level Height divided by
  Sub-Levels per Floor, not Level Height alone. Now, changing any one of the three automatically
  adjusts the others to keep walls fitting within their slice -- Level Height grows first if it
  can, Wall Height only shrinks as a last resort. No more manual coordination between these three
  settings needed.

## 0.13.3

- **Major fix: with Floor Thickness set to 0.0, every floor face pointed the wrong way** --
  invisible from directly above with Backface Culling on in the viewport (fine with it off,
  Blender's default, which is why this went unnoticed). Same latent issue existed for Ceiling
  Thickness = 0.0, fixed too. If you've been generating with a 0.0 thickness and manually
  flipping normals afterward, you no longer need to -- it's correct straight out of Step 1 now.

## 0.13.2

- **Major fix: room boundaries could get corrupted data, causing a room to split into scattered
  pieces (or the wrong room's color) at the edges.** Root cause was in how Blender's own mesh
  Geometry Nodes system welds seams between adjacent floor tiles -- at a room/corridor boundary,
  the weld could keep the wrong neighboring tile's data for that shared corner. Fixed at the
  source, so this no longer happens. If you noticed odd room colors near walls, or "Separate by
  Floor/Room" giving you way more room objects than expected, this was it.
- **"Separate by Floor/Room" now gives ceilings their own object per floor** (when Add Ceiling is
  on), instead of a room's ceiling patch making that whole room look like two disconnected pieces.
- Rooms that are always genuinely split into two pieces (a stairwell's entry/exit landing tiles,
  with the stair itself in between) now fold into that floor's Corridors object instead of
  becoming a visibly fragmented "Room."

## 0.13.1

- **Fixed: "Separate by Floor/Room" lost per-room colors if you applied the Geometry Nodes
  modifier first, exactly as the previous instructions told you to.** Blender's own "Apply
  Modifier" / "Convert to Mesh" drops the material list this addon relies on for per-room
  coloring (a Blender behavior, not something this addon can prevent by asking nicely). Fixed by
  having the button do that step itself, correctly, instead of asking you to do it by hand first
  — **you no longer need to apply the modifier before using Separate by Floor/Room at all**, just
  run it directly on the Step 1 object.

## 0.13.0

- **"Separate by Floor" is now "Separate by Floor/Room".** Instead of one flat mesh object per
  floor, it now splits each floor into one object per room plus a single combined corridor
  object, organized into a real collection tree (`Procedural Level Blueprint (Split) > Floor N >
  Rooms` / `Corridors`) so you can hide, isolate, or export a single room or a single floor's
  corridors independently. Still needs the blueprint's Geometry Nodes modifier applied first,
  same as before.

## 0.12.3

- **Major fix: "Color Rooms/Corridors" (default ON) never actually applied on a fresh
  generation.** Every level generated so far, by anyone, rendered with flat floor-level coloring
  only — real per-room colors never reached the geometry, regardless of the checkbox in the
  panel. Root cause was in how the addon wired its own Geometry Nodes modifier at generation
  time; nothing you did was wrong. "Add Ceiling" had the same underlying issue if turned on
  before ever generating. Both are fixed now — a fresh Blueprint generation with default settings
  actually shows per-room colors immediately, no workaround needed.
- Found this while putting together a screenshot for the README, not from a report — if you've
  been generating levels and wondering why rooms all looked one flat color per floor instead of
  individually colored, this was it.

## 0.12.2

- **Fixed:** `Room18.png` was an accidental duplicate of `Room17.png`'s color — two "different"
  rooms could render identically. Now its own dark sage swatch as intended.
- **Lowered minimum Blender version from 5.2 to 4.2 LTS.** Actually tested the full pipeline
  against real Blender 4.2.21 LTS and 4.5.2 LTS — both pass clean, no addon changes were needed.
  The 5.2 floor was more conservative than the addon actually required.

## 0.12.1

- **Fixed:** Corridor Stairs could be missing a wall on one side, making them look wrong and
  hard to actually walk (most noticeable on Cave floors, where stairwells sit close to tunnels).
  Should be rare now, not gone completely — see Known Issues.

## 0.12.0

- **New: Room Shape = Cave.** Instead of separate rooms joined by corridors, a floor becomes one
  winding organic network of tunnels and round chambers. Chamber count/size reuse the existing
  Min/Max Rooms and Min/Max Room Size settings. Pairs well with Corridor Stairs.

## 0.11.0

- **New: Debug: Last Generation Params panel.** Collapsed section at the bottom of the sidebar
  showing every current setting plus a **Copy Parameters** button, so you can grab the exact
  config behind a level to report a bug or share a repro — paste the result back to me and I can
  reproduce your exact level.

## 0.10.2

- **Fixed:** Room Shape = Round rooms didn't actually look round at the sizes this generator
  produces — carved shape is now a visible plus/diamond at minimum size, scaling to a proper
  octagon at larger sizes.

## 0.10.1

- GUI cleanup: merged duplicate stair settings sections, collapsed the Rooms section by default,
  paired several settings onto shared rows — same settings, less scrolling.

## 0.10.0 and earlier

Everything up to and including: room/corridor/stair layout solver, Geometry Nodes floor
rendering, baked-mesh walls and stairs (stepped or ramp), doors, wall torches with real lights,
floor decoration props, continuous room elevation (sloped floors instead of hard steps),
Corridor Stairs, ceilings, per-floor/per-stair object splitting, and the flat-color texture/
palette system. See `DEVELOPMENT.md` if you want the full build history.

---

## Known issues

- **Cave mode ignores Sub-Levels per Floor / Split-Level Chance** — every Cave floor sits flat at
  its logical floor's base height.
- **Cave mode is an all-or-nothing setting per generation** — every floor becomes Cave, there's
  no per-floor mix yet (e.g. "floor 1 normal, floor 2 cave"). On the list for later.
- **Round rooms, extreme aspect ratios**: very rarely (~1-2% of rooms) a single stray tile can end
  up unreachable at odd width/length combinations. Pre-existing, low impact.

## Reporting a bug

Generation is fully seeded and reproducible. When something looks wrong:

1. Click **Copy Parameters** in the Debug panel (bottom of the sidebar).
2. Paste that alongside a screenshot or description of what looked wrong.

That's enough to reproduce your exact level from scratch.
