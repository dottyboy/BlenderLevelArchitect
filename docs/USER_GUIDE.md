# Game Level Architect — User Guide

The add-on lives in the 3D Viewport sidebar (**N** > **Level Architect**). Its tools are grouped into five **work modes**,
and only the current mode's settings and buttons are shown.

Contents: [Work modes](#work-modes-and-the-workspace) · [Building a level](#building-a-level) ·
[Walls and materials](#walls-and-materials) · [Towers and castles](#towers-and-castles) · [Ruins](#ruins) ·
[Plans: sites, villages, towns](#plans-sites-villages-towns) · [World generator](#world-generator) ·
[Exporting](#exporting) · [Tips](#tips)

## Installing and updating

See [Install](../README.md#install) for the steps.

**Something missing after installing or updating?** If a mode, button or panel is not there, save your work, **close Blender and start it again**: a running Blender can keep the old version loaded. Still missing: check that **Game Level Architect** is enabled under **Edit > Preferences > Add-ons**. The add-on is installed per Blender version, so install it in each one you use.

## Work modes and the workspace

| Mode | What it holds | Sidebar |
|---|---|---|
| **Level** | Dungeons and interiors | Presets; tabs *Setup*, *Walls*, *Stairs & Doors*, *Props* |
| **Structures** | Round tower, walled castle | Their settings and Generate |
| **Plans** | Houses, villages, cities, terrain, imports | The *Plans* panel |
| **World** | Whole islands | The *World Generator* panel |
| **Export** | Everything that leaves Blender | glTF, collision, game-ready, game packages |
| **Animations** | Libraries from your own downloaded clips | The *Animation Library* panel |
| **Models** | Characters, vehicles, weapons, pickups | The *Model Generator* panel |

Switch with the buttons at the top of the sidebar panel or the drop-down in the 3D View header.

![Switching work modes](img/work_modes.gif)

**Open Level Architect Workspace** (sidebar, or the icon beside the header drop-down) makes a workspace of that name from the
current one. Its lower right editor (Properties, Tool tab) holds the mode switch and the mode's main actions in the order
they are used — in *Level* mode the five steps, with a check mark on those already done — while the sidebar holds the settings.

![The Level Architect workspace in Level mode](img/workspace.png)

In *Level* mode, **Presets** set a bundle of settings tuned for a target camera or genre (*Isometric*, *FPS / Immersive-Sim*,
*Compact Roguelike*, *Megadungeon*); Step 1 still has to be pressed afterwards. **Generate All Steps** runs Step 1–5 with the
current settings and asks first if any step's output already exists. A **Debug** section at the bottom holds *Copy Parameters*,
the exact settings behind the last generation.

---

## Building a level

The steps build on each other's output, in order. Steps 2–5 can each be re-run on their own after tweaking their
settings without regenerating the blueprint; regenerating Step 1 rebuilds everything (new seed unless *Random Seed* is off).

| Step | Tab | What it builds |
|---|---|---|
| 1. **Generate Blueprint** | Setup | The room/corridor/stair layout and the floor mesh (a Geometry Nodes modifier). Map size, room count and size, room shape (Rect / Round / Mixed / Cave), floors, sub-levels per floor, continuous elevation, Corridor Stairs. |
| 2. **Generate Walls** | Walls | Walls from the blueprint's exposed edges (plain boxes or **Masonry**), Round-room rings, windows. |
| 3. **Generate Stairs** | Stairs & Doors | Stepped stairs or smooth ramps; straight, L-bent or U-bent stairwells. |
| 4. **Generate Doors** | Stairs & Doors | Frames wherever a corridor enters a room (Flat / Round / Pointed arch), real swinging panels, Entrance and Exit gates. |
| 5. **Generate Props** | Props | Wall torches (a mesh plus a real Point light each) and decoration: crates/barrels/cones or themed furniture. |

**Seeds.** Every generation is seeded and reproducible. Turn *Random Seed* off and note the seed to get the same level back.

**Separate by Floor/Room** (next to Step 1) splits the blueprint into one object per room plus a combined corridor
object per floor, in a collection tree (Floor N > Rooms / Corridors). Run it directly on the Step 1 object; it reads the
live Geometry Nodes modifier itself, so do not apply the modifier first (that drops the per-room materials).

**Add Ceiling** closes every room's ceiling for first-person play; **Isometric Mode** hides it again for a dollhouse view.

### Room shapes

*Rectangular*, *Round* (a smooth floor with a wall that follows the curve and a real opening
wherever a corridor connects — **Room Shape Sides** sets the smoothness), *Mixed*, and *Cave* (organic tunnel networks).
Round-room walls can be **Masonry** (default) or the older **Classic** plain-box ring.

Round rooms have odd sides, and corridors enter them only at the middle of a side, so every doorway sits square in the ring.
A small, crowded grid holds slightly fewer round rooms than rectangular ones.

### Props

The **Theme** setting picks the decoration: *Generic* (crates, barrels, cones), *Mixed Rooms* (each room gets a theme), or a
theme — *Crypt* (coffins, tombs, columns), *Library* (bookshelves, tables, chairs), *Hall*, *Bedroom*, *Storage*.
Wall-type pieces stand against a wall facing into the room, and in Round rooms torches hang on the curved wall itself.

---

## Walls and materials

**Wall Style** (Walls tab)

* **Boxes** — the original merged boxes (supports Organic Irregularity and corner rounding).
* **Masonry** — one smooth brick-textured wall per straight run with a dressed-stone cap, scattered proud stones, stone
  door frames and stone-framed windows. Corners close without overlapping, doorway jambs get end caps. Brick and stone
  textures are generated procedurally (normal-mapped), so the walls carry real detail at a few thousand vertices.

**Room Brick Colors** gives every room its own brick tint (ochre, slate, moss, rose, umber, sand); corridors keep the plain
brick and rooms near each other never share a tint. **Wall Ruin** breaks masonry walls down (see [Ruins](#ruins)).

**Windows** (**Window Chance**, width, sill, height) cut real openings through room walls with a frame, mullions and a glass
pane. Corridors, Round rooms and Corridor-Stairs sides are never windowed.

Materials: *Simple Viewport Colors* gives every room and floor a flat swatch from the bundled `Textures/` folder; *Style*
mode uses procedural dungeon/cave/open-area shaders; *Per-Floor Overrides* blend room size, shape and style per floor.

---

## Towers and castles

Both are standalone and built at the **3D cursor**, independent of the level blueprint.

**Structures mode, Tower** — a round tower with a brick-textured shell, a real arched door, slit windows (kept clear of the stairs),
stone frames, plinth, cornice and battlements. **Brick Detail** (Low / Medium / High) sets how much real geometry is added to
the textured shell. Inside: floors and **spiral stairs** with an optional **Stair Railing**, hanging **Lanterns** with real
lights, and **Furniture** on every floor. **Brick Color** tints the bricks.

**Structures mode, Castle** — four corner towers (with the same interiors), curtain walls with a parapet and a walkway behind it,
arrow slits, an arched gate, a keep with a furnished hall (**Hall Furniture**), and a courtyard. Each tower has a floor at
the wall-walk height with doors out onto both walls, so ground door → spiral stairs → wall walk is one continuous path.
**Brick Color** is one tint for everything, or **Mixed** (walls, keep and each tower get their own).

---

## Ruins

The **Ruin** slider (Structures mode, and *Wall Ruin* / the Round-room ruin on the Walls tab) breaks masonry down: wall
tops become a jagged edge that steps along whole brick courses, deep breaches open up, an arch or window whose top fell away
becomes a plain gap, battlements disappear, rubble lies around the base, and upper floors above the lowest broken wall are
gone. Doorways stay passable. The result is seeded, so a ruin is reproducible.

---

## Plans: sites, villages, towns

*Experimental.* A **plan** describes a whole site as nested data — a fortress with a keep and corner towers, a farm, a hamlet,
a street, a district, a cluster of huts — and builds it for you. Open **Level Architect > Plans** in the sidebar and choose **Add a plan at the 3D cursor**; the kinds are grouped into buildings, places, cities on hills and in rock, and ground.

1. Pick a **Style** (the look of the buildings), a **Shape** (regular, round or organic outlines and streets) and, for terrain, a **Biome**.
2. Press one of the buttons — **Tower, Castle, Grounds, Fortress, Farm, Hamlet, Street, Block, House, Chapel, Stable, Hut, Huts, Town, Terrain**.
   A plan is created at the 3D cursor and listed below the buttons with a one-line summary.
3. Press **Build** on the plan. Everything the plan describes appears in a `Built_<name>` collection; **Build** again after any
   change replaces it. **Freeze** writes the automatically laid-out buildings into the plan as ordinary entries (so you can
   move them); **Save** writes the plan to a `.plan.json` file, **Load Plan...** reads one back, the bin removes the plan and
   what it built.

The plan itself is plain data — see [PLAN_FORMAT.md](PLAN_FORMAT.md) for every field. In the .blend it lives in `Plan_<name>`
collections (one Empty per node, with the node's JSON as a custom property), so it survives saving and can be inspected or edited
by script.

### Styles

| Style | Look |
|---|---|
| **Medieval** | Brick and dressed stone (tintable per building), terracotta or slate tiles, chimneys |
| **Egyptian** | Sandstone blocks, flat roofs with parapets, narrow openings, a broad temple in place of the chapel |
| **Mexican adobe** | Plastered adobe, arched doors and windows, low hipped terracotta roofs |
| **Chinese** | Red timber walls, sweeping curved roofs with upturned eaves in grey tile, wooden fences |
| **Inca** | Fitted grey stone, steep thatched gables, small rectangular openings |
| **Modern** (`futuristic`) | White panel walls with dark seams, flat metal roofs, big windows, two-storey houses |
| **Alpine chalet** | Log walls, low shingled roofs with wide overhangs, two storeys, chimneys, wooden fences |
| **Mixed** | Every building, fence and road picks its own pack (deterministic from its seed) |

A child plan can override its parent's style (`"style": "chinese"` on one house in a medieval village). Parameters you set explicitly
always win over what the style would choose.

### Shapes

* **Regular** — rectangular enclosures, straight street grids.
* **Round** — circular enclosures (the gate snaps to the outline), ring-and-spoke streets; a round Fortress gets about six towers.
* **Organic** — free-form (noise-based) outlines for fences and districts, and winding streets whose segments bend with Perlin-like noise.
  Everything is seeded, so the same plan always gives the same shape.

### Buildings

House, chapel, stable, barn: masonry walls on a rectangular footprint with doors (arched, pointed, rectangular; an open leaf stands
beside the doorway), windows, floors with a straight stair, a stone floor, and a roof — gable, hip, curved, flat (with a parapet) or none;
overhang, pitch, chimney, ruin and brick colour are parameters. A house can have **floors + basement up to five levels** and stand on **stilts**.
Also available: **well**, **keep** (a free-standing keep), **tower** and **castle** (the existing builders), **trees** (cone or round
crown, several leaf colours) and small props (**barrel, crate, haystack**).

### Huts

A **hut** is a small modular building, 3-5 × 4-8 m by default, in a *construction method*:

| `construction` | Walls | Roof |
|---|---|---|
| `straw` | straw bales | thatch |
| `branch` | woven branches | thatch |
| `timber` | logs | shingles |
| `earth` | cob / rammed earth | sod, flat |
| `earthbag` | earthbag courses | sod, flat |
| `aircrete` | smooth aircrete | aircrete, flat |

and a `form`: **BOX** (gable or flat), **DOME**, **TUNNEL** (barrel vault), **SILO** (round, up to three levels with a spiral stair)
or **AFRAME**. BOX huts can have `levels` (1-3) and a `basement` (0-2); every form can stand on `stilts` (up to 2.5 m, with steps up to
the door); `use` is `dwelling` or `storage` (storage has no windows). Use a layout rule with `"near": "attach"` to join huts wall to wall:
each new module touches one already placed and the shared wall gets a passage (`doors`), so huts grow into larger buildings.

### Automatic layout

A compound (a farm, a hamlet, castle grounds...) can place buildings for you with `layout` rules, for example *one chapel on the wall,
one or two stables on the wall, three houses anywhere*. Rule fields: `kind`, `count` (a number or `[min, max]`), `near` (`free`, `wall`,
`ring` with `ring: [inner, outer]`, or `attach`), `at: "corners"` (one on every vertex, e.g. corner towers; `every: N` for every Nth),
`min_gap`, `params`, and `vary` (a list of choices per parameter — brick colour, roof colour, width, construction...). Buildings keep a
margin from the fence, never overlap, leave a corridor from each gate to the castle or keep free, and turn their doors toward it (or toward
the middle of the compound). What does not fit is skipped with a warning in the report.

### Streets and blocks

A **block** has a road graph (nodes and straight edges, or a generator: `grid`, `organic`, `ring`) and builds the stone roads with kerbs.
Buildings are generated along both sides of every road — `fill` rules choose the kind with a weight, with random size ranges, colours
and roofs — with their doors toward the road; lots that would touch a road, another building or the block's outline are skipped.
A block with only `from` and `to` anchor references (for example `"farm/gate"` to `"castle/gate"`) becomes a straight road between those
two anchors, wherever the plans are placed or turned. Such a block gets houses along it unless it says `"fill": []` (a bare road).

### Terrain and biomes

A **terrain** plan is a ground sheet with the other plans standing on it. The **Terrain** button makes a 240 x 240 m meadow (or whichever
**Biome** you chose) with a hamlet, a farm, a watchtower and a path between the farm and the hamlet; put any plan inside a terrain
(as its child) and the ground is flattened under it, at the plan's own height (`z`), easing back into the relief over a few metres.
A path between two plans on different heights slopes from one to the other.

| Biome | Look |
|---|---|
| Meadow | rolling grass, lakes in the hollows, scattered trees, bushes and stones |
| Forest | dense dark conifers and round trees, bushes, small lakes |
| Desert | dunes of sand, cacti and stones, no water |
| Tundra | snow and moss, a few small conifers, many stones, ponds |
| Mountains | tall relief, forest in the valleys, rock and snow above |
| Island | land in the middle, sea all around, beach, trees and bushes |

Roads that cross a river get a **bridge** automatically; `ridged` (0..1) gives the relief crest lines — dunes in the desert, sharp ridges in the mountains.

Set `region_biome` (for example `"mountain"` on a meadow) to mix two biomes on one terrain: hills and plains, forest edges, an oasis in a desert.
`region_scale` sets the size of the patches, `region_bias` how much of the terrain each biome gets and `region_blend` how soft the border is.

Meadow, forest and mountain terrains get a **river** by default (`rivers`: `"auto"`, `"none"`, or your own paths with a width); it meanders
around your plans, always runs downhill and keeps trees off its banks.

The relief is made by a **Geometry Nodes** modifier on the terrain object (`GLA Terrain`): change *Amplitude, Feature Size, Detail,
Roughness, Seed, Base, Sea Level* or *Island* in the modifier panel and the ground, colours and water-line react at once (the water plane
and the vegetation are placed at build time, so press **Build** again after big changes). In the plan itself you can set `biome`, `width`,
`depth`, `resolution` (grid cell, smaller = finer and slower), `scatter` (vegetation density, 0 = none), and override the biome's numbers
(`amplitude`, `feature_size`, `sea_level`, `island`, ...) — see [PLAN_FORMAT.md](PLAN_FORMAT.md).

### Importing a picture

A PNG or JPG works too, coloured by a legend: **red** house, **magenta** chapel, **orange** barn, **yellow** stable, **purple** tower, **green** tree, **brown** wooden yard,
**blue-grey** stone yard, **dark grey** road (any thickness — it is thinned to a centre line), and for regions **sand** desert, **dark green** forest, **pale blue** tundra,
**light grey** mountain. Colours need not be exact (about 55 levels of tolerance), white is empty. Set *Metres per pixel*; try `docs/examples/village_plan.png` with 0.15.

### Big cities: instancing

Put `"instancing": true` (or a number of variants) in the plan's root `params`: houses and huts of the same kind and parameters then share a few meshes
(their sizes snap to whole metres), so a city of hundreds of buildings stays light. The City example has it on.

### Importing a floor plan (SVG / DXF)

Draw the site in Inkscape (or any CAD that exports DXF) and press **Import SVG/DXF...** in the Plans panel; set *Metres per unit* so one drawing unit is
the right size. Give each shape a label — in Inkscape the *Object ID* or *Label*, in DXF the layer name:

| Shape | Label | Becomes |
|---|---|---|
| closed outline | `house`, `chapel`, `stable`, `barn`, `hut`, `keep`, `well`, `tower` (default `house`) | a building of that kind, sized and turned like the outline |
| closed outline | `yard`, `farm`, `fence`, `ward`, `wall`, `compound` (+ `wood` / `stone` / `none`) | a compound with a fence and a gate that adopts the buildings inside |
| closed outline | a biome: `desert`, `forest`, `tundra`, `mountain`, `island`, `meadow` | a terrain region of that biome (the plan becomes a terrain) |
| open line / polyline | anything | roads (one bare-road block; crossing lines join) |
| circle | `tree`, `tower` (small circles default to trees) | a tree or a tower |

Then press **Build**. Edit the stored plan like any other (the *Edit a parameter* box), pick a **Style**, or add a terrain around it.

### Heightmaps

Give a terrain real relief from a picture: `"heightmap": {"file": "map.png", "height": 40}` (a path next to your .blend, or `"image": "name"` for an image already loaded
in Blender). Dark pixels are low and bright ones high, `height` is the metres between them, `mix` (0..1) blends the picture with the biome's noise (1 = picture only),
`invert` flips it. The top of the image is north (+y). Pads still flatten the ground under your plans, rivers cut through it and the palette follows the real heights.

With a heightmap you usually want `"pad_mode": "terrain"`: the plans are then lifted onto the ground where they stand instead of the ground being cut to the plans' height.

### Biome regions

Use `regions` for several biomes at once — `[{"biome": "desert", "polygon": [...]}, {"biome": "mountain", "polygon": [...]}, {"biome": "tundra", "noise": true}]` — up to three
besides the terrain's own; a drawing with several differently labelled biome shapes does the same on import. Besides the noise mask, `region_polygons` puts the second biome exactly where you want it: a list of polygons (terrain coordinates, metres) or
`{"polygon": [[x, y], ...], "blend": 12}` entries; the border fades over `blend` metres. Use it for a desert patch, a forest around a village or a
mountain range along an edge.

### Cities and districts

The **City** button makes a walled city: a ring-and-spoke market centre, a grid craft quarter, an organic old town, gardens and a harbour road, joined by two
avenues, inside a 250 m wall with four gates. Every district is a block of its own — give it another `road_generator`, `fill` rules, `style` or `infill` —
and blocks keep their houses clear of each other's streets and houses, so you can add a district anywhere in the plan.

The **Terraces** button makes a stepped hill city that you can walk round on all sides: five stone terraces (4 m apart), each a ring round the next, **irregular**, **off-centre** and of **mixed shapes**
(`irregular` 0..1: corners cut diagonally or stepped, bays bitten out of the sides, every terrace pulled in by a different amount so the summit sits to one side; `shapes`: `mixed` gives each terrace its
own shape — rectangle, ellipse, a 6-12 sided polygon, a capsule with half-round ends or a rectangle with a half-round end — or `rect` / `round` / `polygon` keep them all alike) and joined by flights of real steps (0.18 m
risers, stepped cheek walls): one to three flights up to each terrace, on different sides and at different places (`flights` is the most), so the way up winds round the hill. A ring holds domed
houses, open domed pavilions, eight-sided houses with double doors, tower houses with pointed roofs, ruins (broken walls, column stumps, rubble; `ruins` is their share) and slim minarets at the corners,
with fountains (`fountains`), trees and bushes along the edges and the flights kept clear. About 70 % of the houses are furnished (a dwelling, a library or a shrine) and their door opens; on the summit stands a
domed palace with four spired turrets and a hall (columns, a dais with a throne, a runner, a chandelier). In front are a plaza with fountains, a pool with an arched bridge and a gate house.
The base is closed by a **crenellated wall** with towers and a gate across the pool (`walls`), **waterfalls** (`waterfalls`) spill from a terrace edge over the retaining wall into a stone-rimmed pool below, and the ring holds, besides the domed houses,
**houses, chapels and huts made by the village generator** (`village`: gabled, hipped, flat or curved roofs, domes, silos, tunnels, A-frames, with the textures of the plan's `style` — `egyptian`, `chinese`,
`mexican`, `inca`, `alpine`, `futuristic` ...), arcades, belfries and summer-houses. The **Land** button builds the city in a heightmap terrain: a valley with forested hills that grow into mountains behind
(`terrace_city_heightmap()` makes the picture; any other heightmap works the same). The **Twin** button makes **two summits** (`peaks: 2`) on a shared base, each with its own palace and rings, joined by an arched viaduct.
Parameters: `tiers` (2-7), `peaks` (1-2), `flights` (1-3 per terrace), `irregular`, `shapes`, `width` / `depth` (0 = the smallest that fits), `rise`, `density` (buildings), `bushes`, `trees`, `interiors` (share
of houses with a room, 0..1), `ruins`, `fountains`, `village`, `waterfalls`, `walls`, `lights` (a warm point light in every room), `roof_color`. `terrace_city_size(params)` returns the width and depth that fit (more irregular = larger).

### The Swan castle

The **Swan** button builds a tall castle in the manner of a "Swan Lake" cutaway, put together from the plugin's own parts: a **round stair tower in the middle** (the round tower builder, with a floor and
one turn of spiral stairs per storey and a lantern under every floor), **outer walls with tall pointed windows** and an arched front door (the wall-run builder of the village houses), **gable roofs** over the two halls (the house roof
builder), a ribbed **dome over the stair tower** and **four corner turrets with spires** (more round towers). Behind the front door is a lobby with a fountain; on every floor there is a great hall on each side of the stair tower, joined to it
by a doorway, furnished in a theme — banquet hall, ballroom, throne room, library, treasury, salon, gallery and then bedrooms — and lit. Parameters: `floors` (3-10), `floor_h` (4.5-6.5 m), `width` (36-70),
`depth` (24-50), `interiors`, `spires`, `lights`, `roof_color`, and the node's `style`. The front door is two separate `..._Panel_NNN` leaves. `swan_castle_walk_check(layout)` walks every hall from the stair tower's doorway, the lobby from the front
door, and checks the tower has a storey and a doorway for every floor. In a terrace city, `palace: "castle"` puts the Swan castle on the first summit instead of the dome palace (the **Land** example does).

### The mansion — a house from a floor plan

The **Mansion** button builds a big country house from a **floor plan given as data**, the way a plan like the Bear Wood one is drawn: rooms (a name, a floor, a rectangle in metres, a kind) on up to three floors.

The **Villa** button builds a house from a **generated plan** (`plan: "random"`): square junction halls joined by wings, laid out as a bar, an L, a U, a T or a ring round a courtyard (`plan_shape`, `plan_seed`, `floors`, `wing`, `depth`), with stair towers and entrances found by the generator and the same walk check as the Bear Wood plan. The Swan castle takes `shuffle`, `roof_pitch`, `turret_r` and `top` (`dome` / `spire` / `lantern`) for different silhouettes.
Walls come from the village houses' wall-run builder (pointed windows every 3 m, arched doors), floors and ceilings from the rooms' rectangles, gable and hip roofs from the house roof builders with chimneys, and the
**doors are found from the plan**: circulation rooms (`circ: true`: halls, corridors, galleries) join each other, every other room joins the circulation room it touches (or a room already joined), wide archways open between halls,
and the plan can ask for more (`extra_doors`). **Round stair towers** (the plugin's tower builder: a storey and a turn of spiral stairs per floor) are put where the plan says (`towers`, with the rooms and floors they serve),
and the plan's `entrances` become doors to the outside with a porch on the south side. Rooms are furnished by `kind` (hall, gallery, dining, drawing, library, billiard, kitchen, servants, bedroom, nursery, bath, storage, corridor) —
a piece stays only if the room remains walkable — and lit; every door leaf is a separate `..._Panel_NNN` object. `params.plan` is `"bearwood"` (the built-in plan: public rooms round a top-lit picture gallery, a stair hall with a tower,
a long servants' wing, 48 rooms on three floors) or **your own dict** `{"heights": [4.4, 3.8], "rooms": [{"name", "floor", "rect": [x0, y0, x1, y1], "kind", "circ", "tall"}], "towers": [...], "entrances": [...], "extra_doors": [...], "roofs": [...]}`
(`tall: true` makes a room two floors high, like the gallery). `mansion_walk_check(layout)` proves every room can be reached from the front door through doors and stair towers and every room can be walked between its doors.

Doors are separate objects named `..._Panel_NNN` with their origin on the hinge, the convention game engines already swing. Everything is walkable by
construction and `terrace_city_walk_check(layout)` proves it on a height grid (steps of at most two risers): from the gate to every palace door, over the viaduct, into every
furnished room and over 97 % of the free terrace cells. The layout is stored on the mesh object as `gla_walk_layout` (JSON). Export as glTF and give the mesh a collision shape.

### A house from a picture of its floor plan

Press **House from Floor-Plan Picture...** in the Plans panel and choose a picture of an architect's floor plan: black walls on a light background, furniture and text as thin lines, doors drawn as swing arcs. Set **House width (m)** to the real width of the whole drawing (it gives the scale) and the storey height, then press **Build**. Walls, windows (gaps in outside walls), doors (swing arcs, each with a leaf that opens; a door-width gap between two rooms whose arc is not found gets a guessed door), floor and roof come out; the opening lowest in the picture is the front entrance.

For a house with several floors choose the ground floor and list the pictures of the floors above in *Upper floors* (separated by `;`, drawn to the same scale). Then add the stairs with *Edit a parameter* on `stairs`, e.g. `[{"floor": 0, "x": -3.5, "y": 2.4, "dir": "-y", "width": 1.0}]` (the flight starts at x, y and runs in `dir`; the floor above gets a hole over it). Walls must be straight and square to the picture; a door whose arc is not recognised stays an open doorway.

### A level from a tile map picture

Press **Level from Tile Map...** in the Plans panel and choose a picture of a whole level drawn from square tiles (the kind of map 16-bit action games used). Set **Tile size (px)** (usually 16) and **Tile size (m)**, then press **Build**.
Each tile gets a role from its colour and texture: **floor** (flat), **green mass** (raised, for foliage) or **rough grey mass** (raised, for stone walls and machinery). The picture itself is the texture, read pixel-sharp, so the 3D level keeps the look of the tiles.
In a plan, `params.roles` = `{"x,y": 0|1|2}` overrides single tiles, and `params.green` / `params.rough` move the thresholds (green share of the colour 0.375, texture roughness 22). **Objects and trees**: a small clump of stone tiles standing alone on the floor becomes a **prop** — its own object (custom property `gla_prop`) so it can be replaced by a model — and the forest becomes real 3D trees over a low mound (`trees: false` keeps the textured mounds only, `props: false` keeps everything as walls). The build also runs a **walk check**: floor tiles are walkable, forest, walls, water and props block; the result (regions, share reached, pockets) is stored on the mesh as `gla_walk_layout`.
**For a game**: **Export Tile Map Package (glb + json)** (Plans panel) exports the built level as glTF plus a JSON in the same `gla-export/1` format as the other packages: the floor tiles as exact walkable rectangles, an entrance, an exit (the floor tile farthest from the entrance by walking), the props and the tree positions.
A fourth role, **water**, sits a little lower and the ground slopes into it; green masses swell into rounded mounds (`params.smooth: false` makes everything flat-topped blocks).
With a **tileset** (`params.tileset` = `{"image": sheet.png, "json": roles.json}`; the JSON has `tile`, `cols` and a `roles` list, one of floor / canopy / stone / water / prop per tile in sheet order; optional `margin` and `gutter` in px for sheets with a border and lines between the tiles) every map tile that equals a tileset tile pixel for pixel takes that tile's role; others are read from colour and texture.
`tools/make_tileset.py` draws an original example tileset and map. **Two heights**: tiles with the role `upper` form raised platforms (default 1.2 m) with cliff faces, `stairs` tiles are flights of steps up to the upper tile they touch; the walk check lets you cross between the levels only over stairs, and the game package has a second floor and a `stairs` list. A tileset JSON may also list **`prop_kinds`** (`{"12": "apse"}`): a prop tile of kind `apse` becomes a half column against the neighbouring wall, bulging into the room. A tileset JSON may name a **`wall_side`** tile: the wall faces then show that tile instead of the map's own one (the map and the sheet are put in one atlas picture), so a wall tile can have a bricks-only-on-the-edge top and still brick faces. `tools/make_ink_tileset.py` draws an ink-on-paper dungeon tileset and generates a dungeon map (rooms, corridors, pillar halls, a chasm); a tile with the role `prop` in a tileset's JSON becomes a prop (a single tile a pillar). `tools/reskin_map.py` re-skins a map: it replaces every tile by a tile of the same role from another tileset, so the same layout can wear different art. The maps and tilesets of commercial games are not included; use pictures you are allowed to use.

### The ink style

Choose **Ink on paper** as the Plans panel's **Style** (and a **Paper**: white, old, grey or cream) before pressing **Build**. Buildings get pale blocks outlined in black, and the whole scene is drawn in ink: the ground and leaves in stipple (green where there is grass), water in wave lines on blue paper, rock in cracks. The ink look is also a good blockout. Tick **Image textures (export-ready)** when the level is going to a game engine: the ink materials then use tileable pictures instead of shaders (glTF cannot carry shaders), so the exported .glb keeps the look. The **Ink Blockout (toggle)** button in the Plans panel gives the same look to anything already in the scene, whatever style it was built in (also the Structures mode's towers, castles and dungeons, and imported tile maps are left alone): every recognised material is swapped for its ink counterpart, and a second click restores the originals. A plan *built* in the Ink style gets the look from the start, with the paper of your choice.

### Big worlds

*Add a plan > World (3 x 3 chunks)* makes a world of nine terrain sheets (160 m each, so about 480 m across; `plan_world(chunks=(n, m), chunk_size=...)` makes others, up to 16 x 16). Every chunk reads the same noise at its place in the world, so the ground and the water line continue across the seams; only the outer edge of the world has a skirt. Build it like any plan, then **Export World Chunks (glb + manifest)** writes one .glb per chunk and a `.world.json` listing them (id, file, centre, size) for an engine that streams the pieces. Each chunk is also an ordinary terrain node: put plans (towns, villages) under it to flatten pads and place them.

### Walled towns

The **Town** button makes a round town: a stone wall with towers (none in the gateway) and a gate with an approach road, and inside
it a ring-and-spoke street pattern lined with houses, chapels and stables. Put it inside a terrain to see it on the ground. Use the
**Style** dropdown for another culture, or change `params.shape` / the block's `road_generator` for another layout.

### Editing a plan from the panel

Under the plan list there is an **Edit a parameter** box: type the node (leave empty for the plan itself, or `farm`, `land/hamlet`), the key
(`biome`, `scatter`, `fence_height`, `floors`, `style`, `seed`, `transform.z` ...) and the value (a number, a word, `true`/`false`, or JSON like `[1, 2]`),
press **Set on <plan>**, then **Build**. A value that would break the plan is refused with the reason.

A block's `infill` (for example `"infill": 2.0`) places extra houses between the streets, not only along them — the Town example uses it.

### Tips for plans

* Change a parameter in the saved JSON (or in the plan's custom property), then press **Build** — rebuilds are cheap and exact.
* Press **Freeze** once a layout is right; from then on the buildings are fixed and can be moved by hand in the plan.
* Seeds are derived per node from the parent's seed and the node's id, so adding a building never reshuffles the others.
* Large plans: heavy parts (towers with interiors, many windows) cost vertices; set `detail` to `LOW` and drop interiors for big sites.

## World generator

![The world generator in the workspace](img/workspace_world.png)

An island world made as maps first: height, rivers, lakes, biomes, then the add-on's towns, castles, farms and other places on
levelled ground, joined by roads. Switch to the **World** mode, set the size, seed and effects, and press **Generate World**; generating again replaces the
previous world and its places. **Export World** writes one `.glb` per chunk, `world.json` and the maps (only for a world
generated since Blender was started). It can also run from the command line in the repo folder:

```
blender --factory-startup -b -P tools/generate_world.py -- <out folder> [size m] [cell m] [seed] [options]
```

Size is 400-8000 m (default 2000), cell size 1-16 m (default 4). The same seed and settings give the same world.

| Option | Effect |
|---|---|
| `--erosion=0..1` | Rain cuts gullies and lays debris down, steep slopes slide |
| `--strata=0..10` | Steps the land into rock layers |
| `--meander=0..1` | Bends the rivers, more on flat ground |
| `--build` | Also builds the world in Blender and exports one `.glb` per chunk |
| `--ink` | With `--build`: the ink-on-paper look |

Without `--build` the folder gets `world.json`, `height16.png`, `height.f32`, `biome.png` and `overview.png`.
From Python: `generate_world(size, res, seed, erosion=0.5, meander=0.8)`, then `world_build` and `world_export_chunks`.

## Exporting

**Export** mode (or the workspace panel in that mode).

* **Export Level (glTF/GLB)** — everything generated, as one binary `.glb` or `.gltf` + textures, optionally with the real lights.
* **Export Collision Mesh** — Floor + Walls + Stairs only, ready to use as a level's collision geometry.
* **Export Game Package (glb + json)** — the glTF plus a JSON ("gla-export/1") with what an engine has to know: walkable tiles
  merged into a few rectangles, entrance and exit, rooms, stairs, torch lights and decoration placements, in engine
  coordinates (x right, y up, z = −Blender y).
* **Export Package per Floor** — one `<name>_f0`, `_f1`… package per floor (or per sub-level), each with floor-relative
  positions and stair links to its neighbours. Needs Wall/Door/Stair grouping = Per Floor and *Separate by Floor/Room* run first.
* **Export Castle Package** (Structures mode, Castle) — the same format for a castle: walkable courtyard, gate passage, apron, the furnished
  keep hall and its props.

Worked example: the sibling game project *Vampire Adventure* loads these packages as playable locations (rectangle-based
walking, torches as real lights, doors that swing open as the player approaches, stairs that fade between floors).

### Game-ready export

In **Export** mode, **Game-Ready (LOD + collision)** writes everything visible (or only the selection) to one `.glb`:

| Setting | Effect |
|---|---|
| Collision | `-colonly` nodes (Godot makes static bodies from them), `_col` meshes for other engines, or none. Doors, torches, grass and water get none. |
| LOD levels | Meshes of 200 triangles or more get `_LOD0`, `_LOD1` (50 %) and `_LOD2` (25 %). Thin walls can look rough in LOD2. |
| Include lights | Torch and lantern lights |

Collision meshes keep the shape of what you see, so brick walls give heavy collision. The scene itself is not changed.

### Gameplay data

**Export Game Package** also writes a `gameplay` block into the `.json` (switch and settings under **Export** mode). The same
seed and settings give the same data. Positions use the package's engine coordinates.

| Entry | Contents |
|---|---|
| `player_spawn` | The entrance |
| `enemy_spawns` | Points in rooms, none close to the entrance; **Enemies** is points per room cell |
| `loot` | At most one per room (**Loot** is the chance); `tier` is `rare` in locked rooms, which always have it |
| `locks` | Rooms to shut: each lists its `doors` (`pos`, `dir`); `required_for_exit` marks the ones on the way |
| `keys` | One per lock (`opens` = lock id), placed so it can be reached |
| `triggers` | `enter_room` with the room's cells, and `level_exit` |

For physics-based characters tick **Godot collision** in the export dialog and set the stair **Mesh Style** to *Ramp*: the
step boxes rise 0.5 m or more, higher than usual controllers climb. `examples/godot_dungeon_demo` plays such a package.

The package only describes these: your game places the doors, keys, loot and enemies. **Locked rooms** is an upper limit; a
level with no suitable room gets fewer. In per-floor packages each file lists what is on its floor.

### Godot addon

[godot/](../godot/README.md) holds an addon that turns a game package into a scene: collision, a baked navmesh, spawn, exit, enemy, loot and key markers, locked doors and torch lights; plus helpers for the models of **Models** mode. Copy `godot/addons/gla_import` into your project and follow its README.

### Playing a package in Godot

`examples/godot_dungeon_demo` loads a package with collision, doors, keys, loot, enemies and the exit. In the repo folder:

```
blender --factory-startup -b -P tools/make_godot_demo.py
godot --path examples/godot_dungeon_demo --import
godot --path examples/godot_dungeon_demo
```

![The demo level in Godot](img/godot_dungeon_demo.png)

---

## Animations

**Animations** mode turns clips you downloaded yourself into GLB libraries for the game. The add-on ships **no** animation files and downloads nothing.

![Animations mode](img/gui_animations.png)

### 1. Make the animation folder

Create a folder **outside any repository or shared project**, for example `Animations`. In Blender pick **Animations** mode, choose that folder as **Folder** and press **Check Downloads** once. It creates `downloads/` inside.

```
Animations/
  downloads/          you fill this: .zip packs and .fbx files, sub-folders allowed
  clean/              made by the add-on from downloads/ (do not edit)
  library/            the finished .glb libraries
  NEEDED_<set>.md     what a clip set still misses
  LIBRARIES.md        what "Everything" put where
  clips.json          optional, your own clip lists
```

### 2. Download from Mixamo

Sign in at [mixamo.com](https://www.mixamo.com) with your own (free Adobe) account.

**The skeleton (once):** *Characters* tab, pick a character (for example *X Bot*), **Download**, format *FBX Binary (.fbx)*, pose *T-pose*. Keep it anywhere; it is the file you give as **Skeleton**. Use clips downloaded for the same character.

**A pack:** *Animations* tab, search for the pack (for example *Pro Rifle Pack*), **Download**. You get a zip. Put it into `downloads/` as it is and **do not rename it**: the pack's name is how the clip sets find their clips (watch for a browser adding `(1)`).

**A single clip:** search for it, **Download** with format *FBX Binary*, skin *Without Skin*, 30 frames per second, no keyframe reduction. Tick *In Place* where it is offered. Keep the file name Mixamo gives it.

### 3. Check what you have

Pick a **Clip set** and press **Check Downloads**.

| clip set | what it builds | needs |
|---|---|---|
| **Shooter** | `library/shooter.glb`: idle, aim, walk and run in four directions, sprint, jump, crouch, deaths, hang, climb | *Pro Rifle Pack*, *Hanging Idle*, *Climbing Up Wall* |
| **RTS infantry** | `library/rts_infantry.glb`: idle, walk, run, aim, crouch, deaths, cheer, salute | *Pro Rifle Pack*, *Cheering*, *Salute* |
| **Everything** | one library per pack or sub-folder, with every clip | nothing in particular |

For the first two, `NEEDED_<set>.md` lists each missing clip with what to search for. Download, add to `downloads/`, check again. Names must match exactly; nothing is guessed.

### 4. Build

Pick your character `.fbx` as **Skeleton**, decide about **Walk and run in place** and press **Build Animation Library**. Blender is busy until it finishes: a clip set takes seconds, **Everything** with hundreds of clips several minutes. Your scene is left as it was.

* Missing clips do not stop a set: it is built from what is there.
* Of two identical files in one group only one is used; where there is an in-place and a travelling version of a clip, the in-place one wins.
* **Walk and run in place** removes the steady travel from clips whose names start with `walk`, `run`, `sprint` or `crouch_walk`; the game moves the character itself. Falls, deaths and jumps keep their movement.
* **Everything** skips files without an animation (for example a character in T-pose) and lists them in `LIBRARIES.md`.

### 5. Use the library

* **On a generated character:** **Models** mode > **Humanoid**, pick the `.glb` as **Library**, press **Add Animations**. Large libraries take long to retarget; pick the one you need.
* **In Godot:** copy the `.glb` into your project. It holds a skeleton and one animation per clip, named as in the set, in an `AnimationPlayer`. Set looping for walk, run and idle in Godot's import settings.
* **Look inside in Blender:** *File > Import > glTF 2.0*.

### Your own clip lists

`clips.json` in the animation folder replaces a built-in set:

```json
{"SHOOTER": [["idle", ["pro_rifle_pack/idle"], "Pro Rifle Pack: idle"],
             ["wave", ["loose/waving", "waving"], "Waving"]]}
```

Each entry: the clip's name in the game, accepted files (`group/file` or just a file name), what to search for. Group and file names are written in lower case with `_` for spaces, as in `clean/`; single files directly in `downloads/` are the group `loose`.

### When something goes wrong

| problem | what to do |
|---|---|
| a clip is "missing" although you downloaded it | compare with the name in `clean/`; the pack zip may have been renamed |
| *No skeleton* / *No animation* | the file is a model without animation, or damaged; download it again |
| the character's limbs twist in the library | the clips were made for another character than the **Skeleton** |
| *clean/ was not made by this add-on* | you have your own `clean` folder there; move it away |

Check the licence of whatever you download. Mixamo clips may be used in a game, but not passed on as files, so do not put the folder into a public repository.

## Models: characters and vehicles

**Models** mode has three kinds: **Humanoid**, **Vehicle** and **Item**.

![Models mode with a generated humanoid](img/gui_models.png)

### Humanoids

**Humanoid** generates a humanoid: a skeleton with Mixamo bone names in T-pose and a rigid part on every bone, like an action figure. Nothing is skinned.

* Set height, bulk, shoulders, hips, head, legs and arms, optionally **Four arms**, and press **Generate Humanoid**. With a character selected the same button rebuilds it with the new settings.
* Left and right limbs mirror each other. **Gear** (shoulder pad, arm gun, backpack, antenna, holster) goes on the chosen side; backpack sits on the back.
* **Own parts:** model a mesh in place, select it, choose the **Part** and press **Use Selected as Part**. It replaces the generated part and survives regeneration. It keeps its size and position relative to the character, so adjust it after large proportion changes.
* **Animations:** pick a library `.glb` made in Animations mode and press **Add Animations**. Each clip is retargeted onto the character (the extra arms copy the first pair). Add them again after regenerating.
* **Export Character** writes one GLB with the parts and animations; in Godot the parts hang on the skeleton's bones.

**Textures:** with **Texture** on, the character gets one 1024 px atlas and one material, painted from the four colours in a **Pattern** (plain, panels, stripes, camouflage) with a simple face; **Texture seed** varies the wear and blotches. Left and right limbs share their pixels (mirrored), one-sided gear has its own. Paint over it in Blender's Texture Paint; with **Keep painted texture** on, regeneration reuses your painting (every part keeps its cell). Save the image yourself if you want it as a file. Own parts keep their own materials.

Fingers are not animated.

![Generated characters](img/models_characters.png)

### Vehicles

Tank, armoured carrier, jeep, truck and artillery, with scale, width, length, turret and barrel factors, a paint pattern, a paint colour and a **team** colour.

* The parts are separate objects with their pivot where the game turns them: `Turret` about the vertical axis, `Barrel` (child of the turret) tilting about X, each `Wheel_*` about its axle. Tracks are fixed bands.
* One painted atlas, both sides mirrored. The team colour is a material of its own (`GLA_Team_…`), so a game can swap it per player.
* **Own parts:** select your mesh, then the vehicle part (active), and press **Replace Active Part**. The mesh stays where you modelled it, takes the old part's name and pivot, keeps its children and survives regeneration.
* **Export Vehicle** writes a GLB with those named nodes. Vehicles and characters face Blender's -Y, which is +Z in Godot.

![Generated vehicles](img/models_vehicles.png)

### Weapons and pickups

Pistol, submachine gun, rifle, rocket launcher, sword, grenade, health pack, ammo box, armour, key and crate, each with a scale and an accent colour, painted from a small shared atlas.

* A weapon's origin is its grip, the barrel points along -Y, and the empty `Muzzle_…` marks the tip. A pickup stands on its origin.
* **Right Hand / Left Hand** puts the selected weapon into a generated character's hand. It follows the animations, stays when the character is regenerated and is exported with it.
* **Export Item** writes one GLB with the item at the origin.

![Generated weapons and pickups](img/models_items.png)

## Tips

* **Reproduce a bug:** *Debug: Last Generation Params* > *Copy Parameters* copies every setting behind the last generation.
* **Polycount:** Masonry walls and towers are cheap thanks to the textured shell; *Brick Detail: Low* and switching off
  *Stair Railing* trim a tower further.
* **Collision and navigation:** export the collision mesh and let the engine bake its own navmesh; the game package's walk
  rectangles are for engines with rectangle-based navigation.
* **Ruins and rooms:** doorways never get blocked by ruin or rubble — passages are checked by ray casts in the test suite.
* **Regenerating:** towers and castles replace their previous version; their lights and furniture are rebuilt with them.
