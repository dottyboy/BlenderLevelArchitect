"""Plan, tilemap, ink blockout and world chunk operators."""

import json
import os
import re

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper
from collections import deque

from . import bl_info
from . import styles as _styles
from .styles import _ink_material, get_style_material
from .blueprint import _run_gltf_export
from .plan_format import (
    PlanError, plan_clear_built, plan_clear_stored, plan_expand_layout, plan_import_file,
    plan_list_ids, plan_load_file, plan_read_from_blend, plan_save_file, plan_set_param,
    plan_summary, plan_write_to_blend,
)
from .floor_plan import plan_from_floorplan_picture
from .tilemap import tilemap_size
from .world import plan_from_tilemap_picture, world_chunk_groups
from .terrain import plan_apply_shape
from .plan_build import plan_build, plan_new_example


class OBJECT_OT_PlanCreate(bpy.types.Operator):
    """Creates a starter plan at the 3D cursor from the current Tower/Castle settings."""
    bl_idname = "object.gla_plan_create"
    bl_label = "New Plan"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(items=[('TOWER', "Tower", ""), ('CASTLE', "Castle", ""), ('GROUNDS', "Castle Grounds", ""),
                              ('HOUSE', "House", ""), ('CHAPEL', "Chapel", ""), ('STABLE', "Stable", ""),
                              ('FORTRESS', "Fortress", ""), ('FARM', "Farm", ""), ('HAMLET', "Hamlet", ""),
                              ('STREET', "Street", ""), ('BLOCK', "Block", ""),
                              ('HUT', "Hut", ""), ('HUTS', "Hut cluster", ""), ('TERRAIN', "Terrain", ""), ('TOWN', "Walled town", ""), ('CITY', "City", ""), ('TERRACES', "Terrace city", ""), ('TWIN', "Twin peaks", ""), ('LAND', "City on land", ""), ('SWAN', "Swan castle", ""), ('MANSION', "Mansion", ""), ('VILLA', "Villa (random plan)", ""), ('ROCK', "Rock city", ""), ('WORLD', "World (chunks)", "")])

    def execute(self, context):
        plan = plan_new_example(context.scene, self.kind, set(plan_list_ids()))
        plan_apply_shape(plan, context.scene.wfc_plan_shape)
        if context.scene.wfc_plan_style != 'medieval':
            plan["style"] = context.scene.wfc_plan_style
        if context.scene.wfc_plan_style == 'ink':
            plan["paper"] = context.scene.wfc_plan_paper
            plan["ink_textures"] = bool(context.scene.wfc_ink_images)
        plan_write_to_blend(context.scene, plan)
        self.report({'INFO'}, "Created plan '%s'." % plan["id"])
        return {'FINISHED'}


class OBJECT_OT_PlanBuild(bpy.types.Operator):
    """Builds (or rebuilds) a stored plan."""
    bl_idname = "object.gla_plan_build"
    bl_label = "Build Plan"
    bl_options = {'REGISTER', 'UNDO'}

    plan_id: StringProperty()

    def execute(self, context):
        try:
            result = plan_build(context, plan_read_from_blend(self.plan_id))
        except PlanError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        for path, why in result["skipped"]:
            self.report({'WARNING'}, "%s skipped: %s" % (path, why))
        for line in result["warnings"]:
            self.report({'WARNING'}, line)
        self.report({'INFO'}, "Built %d part(s)." % len(result["built"]))
        return {'FINISHED'}


class OBJECT_OT_PlanFreezeLayout(bpy.types.Operator):
    """Writes the automatic layout of a stored plan into it as ordinary child plans (and drops the layout rules)."""
    bl_idname = "object.gla_plan_freeze_layout"
    bl_label = "Freeze Layout"
    bl_options = {'REGISTER', 'UNDO'}

    plan_id: StringProperty()

    def execute(self, context):
        try:
            root = plan_read_from_blend(self.plan_id)
            expanded, warnings = plan_expand_layout(root)
        except PlanError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        plan_write_to_blend(context.scene, expanded)
        for line in warnings:
            self.report({'WARNING'}, line)
        self.report({'INFO'}, "Layout frozen into the plan.")
        return {'FINISHED'}


class OBJECT_OT_PlanSetParam(bpy.types.Operator):
    """Changes one parameter of a stored plan (see the Edit fields in the Plans panel), then press Build."""
    bl_idname = "object.gla_plan_set_param"
    bl_label = "Set Plan Parameter"
    bl_options = {'REGISTER', 'UNDO'}

    plan_id: StringProperty()

    def execute(self, context):
        scene = context.scene
        try:
            root = plan_read_from_blend(self.plan_id)
            old = plan_set_param(root, scene.wfc_plan_edit_node, scene.wfc_plan_edit_key, scene.wfc_plan_edit_value)
        except PlanError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        plan_write_to_blend(scene, root)
        self.report({'INFO'}, "%s: %s was %r, now %s." % (self.plan_id, scene.wfc_plan_edit_key, old, scene.wfc_plan_edit_value))
        return {'FINISHED'}


class OBJECT_OT_PlanRemove(bpy.types.Operator):
    """Removes a stored plan and everything built from it."""
    bl_idname = "object.gla_plan_remove"
    bl_label = "Remove Plan"
    bl_options = {'REGISTER', 'UNDO'}

    plan_id: StringProperty()

    def execute(self, context):
        plan_clear_built(self.plan_id)
        plan_clear_stored(self.plan_id)
        return {'FINISHED'}


class OBJECT_OT_PlanSave(bpy.types.Operator, ExportHelper):
    """Writes a stored plan to a .plan.json file."""
    bl_idname = "object.gla_plan_save"
    bl_label = "Save Plan"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})
    plan_id: StringProperty(options={'HIDDEN'})

    def invoke(self, context, event):
        self.filepath = self.plan_id + ".plan.json"
        return super().invoke(context, event)

    def execute(self, context):
        try:
            revision = plan_save_file(self.plan_id, self.filepath)
        except (PlanError, OSError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, "Saved revision %d." % revision)
        return {'FINISHED'}


class OBJECT_OT_PlanLoad(bpy.types.Operator, ImportHelper):
    """Loads a .plan.json into this file (replacing a stored plan with the same id)."""
    bl_idname = "object.gla_plan_load"
    bl_label = "Load Plan"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def execute(self, context):
        try:
            root = plan_load_file(context.scene, self.filepath)
        except (PlanError, OSError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, "Loaded plan '%s'." % root["id"])
        return {'FINISHED'}


class OBJECT_OT_PlanImportHouse(bpy.types.Operator, ImportHelper):
    """Builds a house from a picture of an architect's floor plan (black walls on white): walls, windows, doors, floor and roof slabs. Pick the ground floor; upper floors are further pictures drawn to the same scale."""
    bl_idname = "object.gla_plan_import_house"
    bl_label = "House from Floor-Plan Picture"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = ".png"
    filter_glob: StringProperty(default="*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff;*.webp", options={'HIDDEN'})
    width: FloatProperty(name="House width (m)", default=12.0, min=3.0, max=200.0,
                         description="The real width of the whole drawing (outer wall to outer wall); sets the scale")
    height: FloatProperty(name="Storey height (m)", default=2.7, min=2.2, max=6.0)
    upper: StringProperty(name="Upper floors", default="",
                          description="Pictures of the floors above, in order, separated by ; (same scale as the ground floor). Add stairs afterwards in params.stairs")

    def execute(self, context):
        try:
            extra = [q.strip() for q in self.upper.split(";") if q.strip()]
            root = plan_from_floorplan_picture(self.filepath, "house", None, self.width, extra, (self.height,))
            base = re.sub(r"[^a-z0-9_]+", "_", os.path.splitext(os.path.basename(self.filepath))[0].lower()).strip("_") or "house"
            ids = set(plan_list_ids())
            n, root["id"] = 1, base
            while root["id"] in ids:
                n += 1
                root["id"] = "%s_%d" % (base, n)
            plan_write_to_blend(context.scene, root)
        except (PlanError, OSError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        f = root["params"]["floors"][0]
        self.report({'INFO'}, "House '%s': %d wall pieces, %d windows, %d doors found on %d floor(s). Press Build." % (root["id"], len(f["walls"]), len(f["windows"]), len(f["doors"]), len(root["params"]["floors"])))
        return {'FINISHED'}


def _tilemap_far_tile(rows, start):
    """The floor tile farthest from `start` by walking (4-neighbour breadth first search over floor, stairs and upper tiles; floor and upper touch only through
    stairs); None without a start."""
    if start is None:
        return None
    ty, tx = len(rows), len(rows[0])
    seen = {tuple(start): 0}
    queue = deque([tuple(start)])
    far = tuple(start)
    while queue:
        x, y = queue.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx_, ny_ = x + dx, y + dy
            if 0 <= nx_ < tx and 0 <= ny_ < ty and rows[ny_][nx_] in "056" and (nx_, ny_) not in seen and {rows[y][x], rows[ny_][nx_]} != {"0", "5"}:
                seen[(nx_, ny_)] = seen[(x, y)] + 1
                queue.append((nx_, ny_))
                if rows[ny_][nx_] != "5":
                    far = (nx_, ny_)
    return list(far)


def tilemap_game_package(data, glb_name=""):
    """gla-export/1 description of a tile-map level from the `gla_tilemap` data of its ground object: the floor tiles merged into walkable rectangles,
    the entrance at the start of the biggest floor region, the exit at the tile farthest from it, props (statues, bushes) and tree positions.
    Engine coordinates: x right, y up, z = -blender y; the origin is the middle of the map."""
    tm, (tx, ty) = float(data["tile_m"]), data["tiles"]
    rows = data["rows"]
    ox, oy = tx * tm / 2.0, ty * tm / 2.0
    cells = {(i, j) for j, row in enumerate(rows) for i, ch in enumerate(row) if ch in "06"}
    upper_cells = {(i, j) for j, row in enumerate(rows) for i, ch in enumerate(row) if ch == "5"}
    to_rects = lambda cs: [[round(x0 * tm - ox, 4), round(-(oy - y0 * tm), 4), round((x1 + 1) * tm - ox, 4), round(-(oy - (y1 + 1) * tm), 4)]
                           for x0, y0, x1, y1 in (_merge_cells_to_rects(cs) if cs else [])]       # tile columns/rows, inclusive, rows counted from the top (north)
    rects = to_rects(cells)
    H = float(data.get("upper", 0.0))
    floors = [{"z": 0, "y": 0.0, "cells": len(cells), "walk_rects": rects}]
    stairs = []
    if upper_cells:
        floors.append({"z": 1, "y": round(H, 4), "cells": len(upper_cells), "walk_rects": to_rects(upper_cells)})
        for j, row in enumerate(rows):
            for i, ch in enumerate(row):
                if ch == "6":
                    d = next((k_ for k_, (di, dj) in {"north": (0, -1), "east": (1, 0), "south": (0, 1), "west": (-1, 0)}.items()
                              if 0 <= j + dj < len(rows) and 0 <= i + di < len(row) and rows[j + dj][i + di] == "5"), None)
                    if d:
                        stairs.append({"from": 0, "to": 1, "pos": [round((i + 0.5) * tm - ox, 4), round(H / 2.0, 4), round(-(oy - (j + 0.5) * tm), 4)], "up": d, "rise": round(H, 4)})
    centre = lambda t_: [round((t_[0] + 0.5) * tm - ox, 4), 0.0, round(-(oy - (t_[1] + 0.5) * tm), 4)] if t_ else None
    start = data["walk"].get("start")
    far = _tilemap_far_tile(rows, start)
    props = [{"kind": pr["kind"], "pos": centre([(pr["rect"][0] + pr["rect"][2]) / 2.0, (pr["rect"][1] + pr["rect"][3]) / 2.0]), "tiles": len(pr["tiles"])} for pr in data["props"]]
    return {
        "format": GAME_PACKAGE_FORMAT,
        "generator": "Game Level Architect " + ".".join(str(v) for v in bl_info["version"]),
        "kind": "tilemap",
        "glb": glb_name,
        "tile_size": tm,
        "interior": False,
        "coordinates": "engine: x right, y up, z = -blender_y",
        "floors": floors,
        "entrance": {"floor": 0, "pos": centre(start)},
        "exit": {"floor": 0, "pos": centre(far)},
        "stairs": stairs, "rooms": [], "lights": [],
        "props": props,
        "trees": [[t_[0], t_[2], -t_[1]] for t_ in data["trees"]],
        "walk": data["walk"],
        "tilemap": {"tiles": [tx, ty], "tile_m": tm},
    }


class OBJECT_OT_ExportTilemapPackage(bpy.types.Operator, ExportHelper):
    """Exports the selected tile-map level (its ground, props and trees) as glTF plus a JSON description (walkable rectangles, entrance, exit, props, trees) in the "gla-export/1" format."""
    bl_idname = "object.export_tilemap_package"
    bl_label = "Export Tile Map Package (glb + json)"
    bl_options = {'REGISTER'}

    filename_ext = ".glb"
    filter_glob: StringProperty(default="*.glb", options={'HIDDEN'})

    def execute(self, context):
        scene = context.scene
        ground = next((o for o in ([context.active_object] if context.active_object else []) + list(scene.objects) if "gla_tilemap" in o.keys()), None)
        if ground is None:
            self.report({'ERROR'}, "Build a tile-map level first (Plans panel: Level from Tile Map).")
            return {'CANCELLED'}
        if not hasattr(bpy.ops.export_scene, "gltf"):
            self.report({'ERROR'}, "glTF exporter isn't available -- enable Import-Export: glTF 2.0.")
            return {'CANCELLED'}
        data = json.loads(ground["gla_tilemap"])
        targets = [o for o in scene.objects if o.get("gla_tilemap_id") == data["id"] and o.type == 'MESH']
        stem = os.path.splitext(self.filepath)[0]
        previous = scene.wfc_export_binary
        scene.wfc_export_binary = True
        try:
            _run_gltf_export(context, stem + ".glb", targets, False)
        finally:
            scene.wfc_export_binary = previous
        package = tilemap_game_package(data, os.path.basename(stem) + ".glb")
        with open(stem + ".json", "w", encoding="utf-8") as fh:
            json.dump(package, fh, indent=1)
        self.report({'INFO'}, "Exported '%s.glb' and '%s.json' (%d walk rectangles, %d props, %d trees)." % (stem, stem, len(package["floors"][0]["walk_rects"]), len(package["props"]), len(package["trees"])))
        return {'FINISHED'}


def _ink_blockout_material(mat, paper, images=False):
    """The ink material that stands in for `mat` (None = leave it alone), judged by the material's name: leaves, water, terrain, rock, wood, roofs, metal and
    masonry. The masonry replacements share the 2.08 m tile of the masonry textures, so existing UVs keep working."""
    if mat is None:
        return None
    n = mat.name.lower()
    saved = (_styles._ACTIVE_SKIN, _styles._INK_PAPER, _styles._INK_IMAGES)
    _styles._ACTIVE_SKIN, _styles._INK_PAPER, _styles._INK_IMAGES = "ink", paper, images
    try:
        if "ink" in n and not images or "tilemap" in n:                              # already ink, or a map picture that is its own texture
            return None
        if "leaf" in n or "bush" in n:
            return _ink_material("leaf")
        if "cactus" in n:
            return _ink_material("cactus")
        if "water" in n or "river" in n or "lake" in n:
            return _ink_material("water")
        if "terrain" in n or "grass" in n or "open_area" in n or "ground" in n:
            return _ink_material("terrain")
        if "rock" in n or "cave" in n:
            return _ink_material("rock")
        if "gold" in n or "metal" in n:
            return _ink_material("metal")
        if "wood" in n or "door" in n or "plank" in n:
            return get_style_material("INK_WOOD")
        if "roof" in n or "shingle" in n or "thatch" in n or "tile" in n:
            return get_style_material("INK_ROOF")
        if "stone" in n or "trim" in n or "frame" in n:
            return get_style_material("INK_TRIM")
        if any(k in n for k in ("brick", "style", "wall", "tower", "masonry", "castle", "dungeon", "stair", "floor", "plain", "paving", "slab")):
            return get_style_material("INK_WALL")
        return None
    finally:
        _styles._ACTIVE_SKIN, _styles._INK_PAPER, _styles._INK_IMAGES = saved


def ink_blockout(scene, paper="white", only_selected=False, images=False):
    """Toggles the ink look over the scene's meshes: the first call replaces every recognised material by an ink one (the originals' names are kept on the
    object as `gla_ink_restore`), the next call puts the originals back. Returns ("on" | "off", number of objects changed)."""
    objs = [o for o in (scene.objects if not only_selected else [o for o in scene.objects if o.select_get()]) if o.type == 'MESH']
    restoring = any("gla_ink_restore" in o.keys() for o in objs)
    changed = 0
    for o in objs:
        if restoring:
            raw = o.get("gla_ink_restore")
            if raw is None:
                continue
            for slot, name in zip(o.material_slots, json.loads(raw)):
                if name:
                    slot.material = bpy.data.materials.get(name) or slot.material
            del o["gla_ink_restore"]
            changed += 1
        else:
            names, did = [], False
            for slot in o.material_slots:
                names.append(slot.material.name if slot.material else None)
                new = _ink_blockout_material(slot.material, paper, images)
                if new is not None:
                    slot.material = new
                    did = True
            if did:
                o["gla_ink_restore"] = json.dumps(names)
                changed += 1
    return ("off" if restoring else "on"), changed


class OBJECT_OT_InkBlockout(bpy.types.Operator):
    """Toggles an ink-on-paper blockout look over the whole scene (or the selection): every recognised material is replaced by its ink counterpart on the chosen paper; press again to restore the originals."""
    bl_idname = "object.gla_ink_blockout"
    bl_label = "Ink Blockout (toggle)"
    bl_options = {'REGISTER', 'UNDO'}
    only_selected: BoolProperty(name="Selected only", default=False)

    def execute(self, context):
        state, n = ink_blockout(context.scene, context.scene.wfc_plan_paper, self.only_selected, context.scene.wfc_ink_images)
        self.report({'INFO'}, "Ink blockout %s: %d object(s)." % (state, n))
        return {'FINISHED'}


class OBJECT_OT_ExportWorldChunks(bpy.types.Operator, ExportHelper):
    """Exports a built world plan (a grid of terrain chunks) as one glTF per chunk plus a manifest (gla-world/1: the chunks, their centres and size), so an engine can stream the pieces."""
    bl_idname = "object.export_world_chunks"
    bl_label = "Export World Chunks (glb + manifest)"
    bl_options = {'REGISTER'}
    filename_ext = ".world.json"
    filter_glob: StringProperty(default="*.world.json", options={'HIDDEN'})
    plan_id: StringProperty(name="Plan", default="", description="The world plan to export (empty: the first built world in the file)")

    def execute(self, context):
        scene = context.scene
        if not hasattr(bpy.ops.export_scene, "gltf"):
            self.report({'ERROR'}, "glTF exporter isn't available -- enable Import-Export: glTF 2.0.")
            return {'CANCELLED'}
        pid = self.plan_id or next((i for i in plan_list_ids() if world_chunk_groups(scene, i)), "")
        groups = world_chunk_groups(scene, pid) if pid else {}
        if not groups:
            self.report({'ERROR'}, "Build a world plan first (Plans panel: Add a plan > World).")
            return {'CANCELLED'}
        root = plan_read_from_blend(pid)
        nodes = {c["id"]: c for c in root.get("children", [])}
        stem = self.filepath[:-len(".world.json")] if self.filepath.endswith(".world.json") else os.path.splitext(self.filepath)[0]
        previous = scene.wfc_export_binary
        scene.wfc_export_binary = True
        chunks = []
        try:
            for cid in sorted(groups):
                glb = "%s_%s.glb" % (stem, cid)
                _run_gltf_export(context, glb, groups[cid], False)
                n = nodes.get(cid, {})
                tr = n.get("transform", {})
                chunks.append({"id": cid, "glb": os.path.basename(glb), "x": tr.get("x", 0.0), "y": tr.get("y", 0.0),
                               "size": (n.get("params") or {}).get("width", 0.0)})
        finally:
            scene.wfc_export_binary = previous
        manifest = {"format": "gla-world/1", "generator": "Game Level Architect " + ".".join(str(v) for v in bl_info["version"]), "plan": pid,
                    "coordinates": "blender: x east, y north (z up), chunk centres in metres", "chunks": chunks}
        with open(stem + ".world.json", "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, indent=1)
        self.report({'INFO'}, "Exported %d chunk(s) and '%s.world.json'." % (len(chunks), stem))
        return {'FINISHED'}


class OBJECT_OT_PlanImportTilemap(bpy.types.Operator, ImportHelper):
    """Builds a 3D level from a picture of a tile map (a whole level drawn from square tiles): floor stays flat, green masses and rough grey masses are raised, and the picture itself is the pixel-sharp texture."""
    bl_idname = "object.gla_plan_import_tilemap"
    bl_label = "Level from Tile Map"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = ".png"
    filter_glob: StringProperty(default="*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff;*.webp", options={'HIDDEN'})
    tile: IntProperty(name="Tile size (px)", default=16, min=4, max=128, description="Width of one tile in the picture")
    tile_m: FloatProperty(name="Tile size (m)", default=1.0, min=0.1, max=20.0, description="How many metres one tile is in 3D")
    canopy: FloatProperty(name="Green mass height (m)", default=2.4, min=0.0, max=30.0)
    stone: FloatProperty(name="Rough mass height (m)", default=3.2, min=0.0, max=30.0)

    def execute(self, context):
        try:
            root = plan_from_tilemap_picture(self.filepath, "tilemap", self.tile, self.tile_m, canopy=self.canopy, stone=self.stone)
            tilemap_size(root["params"])
            base = re.sub(r"[^a-z0-9_]+", "_", os.path.splitext(os.path.basename(self.filepath))[0].lower()).strip("_") or "tilemap"
            ids = set(plan_list_ids())
            n, root["id"] = 1, base
            while root["id"] in ids:
                n += 1
                root["id"] = "%s_%d" % (base, n)
            plan_write_to_blend(context.scene, root)
        except (PlanError, OSError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, "Tile map '%s' ready. Press Build." % root["id"])
        return {'FINISHED'}


class OBJECT_OT_PlanImport(bpy.types.Operator, ImportHelper):
    """Imports a floor-plan drawing (.svg or .dxf) as a plan: closed shapes become buildings or yards, lines roads, circles trees or towers."""
    bl_idname = "object.gla_plan_import"
    bl_label = "Import Floor Plan"
    bl_options = {'REGISTER', 'UNDO'}
    filename_ext = ".svg"
    filter_glob: StringProperty(default="*.svg;*.dxf;*.png;*.jpg;*.jpeg;*.bmp;*.tif;*.tiff;*.webp", options={'HIDDEN'})
    scale: FloatProperty(name="Metres per unit", default=1.0, min=0.001, max=1000.0,
                         description="Size of one drawing unit in metres (SVG pixels / DXF units)")

    def execute(self, context):
        try:
            root = plan_import_file(self.filepath, None, self.scale,
                                    context.scene.wfc_plan_style if context.scene.wfc_plan_style != 'medieval' else None)
            if context.scene.wfc_plan_style == 'ink':
                root["paper"] = context.scene.wfc_plan_paper
            ids = set(plan_list_ids())
            n, base = 1, root["id"]
            while root["id"] in ids:
                n += 1
                root["id"] = "%s_%d" % (base, n)
            plan_write_to_blend(context.scene, root)
        except (PlanError, OSError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, "Imported plan '%s': %s." % (root["id"], plan_summary(root)))
        return {'FINISHED'}


# ==============================================================================
# 8. GAME PACKAGE EXPORT (glb + JSON description)
# ==============================================================================
# glTF carries the visuals; an engine also needs to know where a character may
# walk, where the entrance and exit are, which rooms exist and where the
# lights hang. The JSON ("gla-export/1") describes exactly that, in the
# engine's own coordinates: x right, y up, z = -Blender y (what the glTF
# importer produces). Walkable cells are merged into a few rectangles so an
# engine with rectangle-based navigation (Vampire Adventure) can use them
# as they are; engines with a navmesh can ignore them and bake from the
# collision export.
GAME_PACKAGE_FORMAT = "gla-export/1"


def _merge_cells_to_rects(cells):
    """Greedy rectangle cover of a set of (x, y) grid cells: horizontal runs per
    row, then equal runs on consecutive rows are stacked. Returns [(x0, y0, x1, y1)]
    in INCLUSIVE cell units. Exact (no cell is lost or double counted)."""
    rows = {}
    for x, y in cells:
        rows.setdefault(y, []).append(x)
    runs = {}
    for y, xs in rows.items():
        xs.sort()
        start = prev = xs[0]
        out = []
        for x in xs[1:]:
            if x == prev + 1:
                prev = x
            else:
                out.append((start, prev))
                start = prev = x
        out.append((start, prev))
        runs[y] = out
    rects, active = [], {}
    for y in sorted(runs):
        row = set(runs[y])
        for key in list(active):
            y_start, y_end = active[key]
            if key in row and y_end == y - 1:
                active[key][1] = y
                row.discard(key)
            else:
                rects.append((key[0], y_start, key[1], y_end))
                del active[key]
        for key in row:
            active[key] = [y, y]
    for key, (y_start, y_end) in active.items():
        rects.append((key[0], y_start, key[1], y_end))
    return sorted(rects, key=lambda r: (r[1], r[0]))
