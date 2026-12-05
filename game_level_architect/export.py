"""Game and castle package export."""

import json
import math
import os
import re

import bpy
from bpy.props import BoolProperty, StringProperty
from bpy_extras.io_utils import ExportHelper

from . import bl_info
from .common import (HORIZONTAL_NEIGHBORS,
    BLUEPRINT_OBJECT_NAME, CASTLE_OBJECT_NAME, DOORS_OBJECT_NAME, DOORS_ROUND_OBJECT_NAME,
    PROPS_DECORATION_OBJECT_NAME, PROPS_LIGHT_NAME_PREFIX, PROPS_TORCH_OBJECT_NAME,
    ROUND_FLOOR_OBJECT_NAME, STAIRS_OBJECT_NAME, TILE_ENTRANCE, TILE_EXIT, TILE_STAIR,
    WALLS_OBJECT_NAME, WALLS_ROUND_OBJECT_NAME, WINDOWS_OBJECT_NAME, _direction_for_rotation,
    _fine_level_height,
)
from .scene import _objects_matching_prefix, _prop_local_bounds, _read_blueprint_points
from .blueprint import _gltf_export_targets, _run_gltf_export
from .structures import _keep_hall_layout
from .plan_ops import GAME_PACKAGE_FORMAT, _merge_cells_to_rects
from .gameplay import build_gameplay
from .game_ready import game_ready_export


def _to_engine(x, y, z):
    """Blender world (x, y, z-up) -> engine/glTF (x, y-up, z)."""
    return [round(x, 4), round(z, 4), round(-y, 4)]


def _package_source(scene, blueprint_obj):
    """(walkable, extra, room_meta) from the live Blueprint, or from the copy stored at generation time
    when Separate by Floor/Room has already consumed the Blueprint object."""
    ts = scene.wfc_tile_size
    fine_h = _fine_level_height(scene)
    if blueprint_obj is not None and blueprint_obj.data.attributes.get("tile_id") is not None:
        walkable, extra = _read_blueprint_points(
            blueprint_obj, ts, fine_h, ("tile_id", "tile_rotation", "room_id", "z_offset"))
        return walkable, extra, json.loads(blueprint_obj.get("gla_room_meta", "[]"))
    cache = json.loads(scene["gla_package_cache"])
    walkable = {(c[0], c[1], c[2]) for c in cache["cells"]}
    extra = {"tile_id": {}, "tile_rotation": {}, "room_id": {}, "z_offset": {}}
    for x, y, z, tid, rot, rid, zo in cache["cells"]:
        extra["tile_id"][(x, y, z)] = tid
        extra["tile_rotation"][(x, y, z)] = rot
        extra["room_id"][(x, y, z)] = rid
        extra["z_offset"][(x, y, z)] = zo
    return walkable, extra, json.loads(cache["rooms"])


def _stair_links(walkable, extra, ts, fine_h):
    """One record per stairwell: the cell it starts on (floor z), where it arrives
    (the cell the run points at, one floor up), and the way back down (the cell
    above the stair cell, arriving at the cell behind it)."""
    tile_ids = extra.get("tile_id", {})
    rotations = extra.get("tile_rotation", {})
    links = []
    for c in sorted(walkable):
        if tile_ids.get(c) != TILE_STAIR:
            continue
        x, y, z = c
        dx, dy = _direction_for_rotation(rotations.get(c, 0.0))
        top = (x + dx, y + dy, z + 1)
        bottom = (x - dx, y - dy, z)
        if top not in walkable or (x, y, z + 1) not in walkable:
            continue  # a stair that does not reach a walkable landing is decoration only
        links.append({"cell": [x, y], "from_z": z, "to_z": z + 1, "dir": [dx, -dy],
                      "up": {"trigger": _to_engine(x * ts, y * ts, z * fine_h), "arrive": _to_engine(top[0] * ts, top[1] * ts, (z + 1) * fine_h)},
                      "down": {"trigger": _to_engine(x * ts, y * ts, (z + 1) * fine_h), "arrive": _to_engine(bottom[0] * ts, bottom[1] * ts, z * fine_h)}})
    return links


def _holes(scene, blueprint_obj):
    """Cells above stairwells that have no floor."""
    if blueprint_obj is not None and blueprint_obj.data.attributes.get("floor_opening") is not None:
        _, extra = _read_blueprint_points(blueprint_obj, scene.wfc_tile_size, _fine_level_height(scene), ("floor_opening",))
        return {c for c, is_hole in extra["floor_opening"].items() if is_hole}
    return {tuple(c) for c in json.loads(scene["gla_package_cache"]).get("holes", [])}


def _prop_cells():
    """Positions of the placed decoration props (Blender world coordinates)."""
    deco = bpy.data.objects.get(PROPS_DECORATION_OBJECT_NAME)
    return [p[:3] for p in json.loads(deco["gla_props"])] if deco is not None and deco.get("gla_props") else []


def _build_game_package(scene, blueprint_obj, glb_name="", floor=None):
    """The JSON description of the generated level (see the section comment).
    Pure data: reads the blueprint's attributes and the generated light objects.
    floor=k makes a package of ONE floor (grid level z == k): positions are
    relative to that floor's level (the loader shifts the scene down by
    `floor_y`), stairs become links to the neighbouring floors' packages."""
    ts = scene.wfc_tile_size
    fine_h = _fine_level_height(scene)
    walkable, extra, room_meta = _package_source(scene, blueprint_obj)
    tile_ids = extra.get("tile_id", {})
    rotations = extra.get("tile_rotation", {})
    room_ids = extra.get("room_id", {})
    by_z = {}
    for cell in walkable:
        by_z.setdefault(cell[2], set()).add((cell[0], cell[1]))
    all_levels = sorted(by_z)
    floors = []
    for z in all_levels:
        if floor is not None and z != floor:
            continue
        rects = []
        for x0, y0, x1, y1 in _merge_cells_to_rects(by_z[z]):
            ex0, ex1 = (x0 - 0.5) * ts, (x1 + 0.5) * ts
            ey0, ey1 = (y0 - 0.5) * ts, (y1 + 0.5) * ts
            rects.append([round(ex0, 4), round(-ey1, 4), round(ex1, 4), round(-ey0, 4)])  # [x0, z0, x1, z1]
        floors.append({"z": z, "y": round(z * fine_h, 4), "cells": len(by_z[z]), "walk_rects": rects})

    def marker(tile):
        found = [c for c in sorted(walkable) if tile_ids.get(c) == tile and (floor is None or c[2] == floor)]
        if not found:
            return None
        c = found[0]
        y = c[2] * fine_h + extra.get("z_offset", {}).get(c, 0.0)
        return {"floor": c[2], "cell": [c[0], c[1]], "pos": _to_engine(c[0] * ts, c[1] * ts, y - (floor or 0) * fine_h)}

    stairs = []
    for c in sorted(walkable):
        if tile_ids.get(c) == TILE_STAIR:
            dx, dy = _direction_for_rotation(rotations.get(c, 0.0))
            y = c[2] * fine_h + extra.get("z_offset", {}).get(c, 0.0)
            stairs.append({"floor": c[2], "cell": [c[0], c[1]], "pos": _to_engine(c[0] * ts, c[1] * ts, y),
                           "dir": [dx, -dy]})
    links_all = _stair_links(walkable, extra, ts, fine_h)
    rooms = []
    for i, r in enumerate(room_meta):
        if floor is not None and r['z'] != floor:
            continue
        ex0, ex1 = (r['x'] - 0.5) * ts, (r['x'] + r['w'] - 0.5) * ts
        ey0, ey1 = (r['y'] - 0.5) * ts, (r['y'] + r['l'] - 0.5) * ts
        rooms.append({"id": i, "shape": r['shape'], "floor": r['z'],
                      "rect": [round(ex0, 4), round(-ey1, 4), round(ex1, 4), round(-ey0, 4)],
                      "center": [round((ex0 + ex1) / 2, 4), round(-(ey0 + ey1) / 2, 4)]})
    lights = []
    for obj in _objects_matching_prefix(PROPS_LIGHT_NAME_PREFIX):
        if obj.type != 'LIGHT':
            continue
        loc = obj.matrix_world.translation
        if floor is not None and abs(loc.z - floor * fine_h) > fine_h * 0.5 + 0.01:
            continue
        lights.append({"pos": _to_engine(loc.x, loc.y, loc.z - (floor or 0) * fine_h), "color": [round(c, 4) for c in obj.data.color],
                       "energy_w": round(obj.data.energy, 3), "radius": round(obj.data.shadow_soft_size, 3)})
    props = []
    deco = bpy.data.objects.get(PROPS_DECORATION_OBJECT_NAME)
    if deco is not None and deco.get("gla_props"):
        for x, y, z, kind, rot in json.loads(deco["gla_props"]):
            if floor is not None and abs(z - floor * fine_h) > fine_h * 0.5 + 0.01:
                continue
            props.append({"kind": kind, "pos": _to_engine(x, y, z - (floor or 0) * fine_h), "yaw": rot})
    rooms_z = {i: r["z"] for i, r in enumerate(room_meta)}
    gameplay = None
    if scene.gla_gameplay:
        def spot(c):
            return _to_engine(c[0] * ts, c[1] * ts, c[2] * fine_h + extra.get("z_offset", {}).get(c, 0.0) - (floor or 0) * fine_h)
        ends = [next((c for c in sorted(walkable) if tile_ids.get(c) == tile), None) for tile in (TILE_ENTRANCE, TILE_EXIT)]
        taken = {(int(round(p_[0] / ts)), int(round(p_[1] / ts)), int(round(p_[2] / fine_h))) for p_ in _prop_cells()}
        gameplay = build_gameplay(walkable, room_meta, links_all, ends[0], ends[1], scene.wfc_seed, spot,
                                  scene.gla_enemy_density, scene.gla_loot_chance, scene.gla_locked_rooms, taken, _holes(scene, blueprint_obj),
                                  {c for c in walkable if room_ids.get(c, -1) < 0 and extra.get("z_offset", {}).get(c, 0.0) > 0.01
                                   and any(tile_ids.get((c[0] + dx, c[1] + dy, c[2])) == TILE_STAIR for dx, dy in HORIZONTAL_NEIGHBORS)})
        if gameplay is not None and floor is not None:       # the level is solved as a whole, each file lists its own floor
            for key in ("enemy_spawns", "loot", "keys", "triggers"):
                gameplay[key] = [item for item in gameplay[key] if item["floor"] == floor]
            gameplay["locks"] = [l for l in gameplay["locks"] if rooms_z.get(l["room"]) == floor]
            if gameplay["player_spawn"]["floor"] != floor:
                gameplay["player_spawn"] = None
    return {
        "format": GAME_PACKAGE_FORMAT,
        "generator": "Game Level Architect " + ".".join(str(v) for v in bl_info["version"]),
        "seed": scene.wfc_seed,
        "glb": glb_name,
        "gameplay": gameplay,
        "tile_size": ts,
        "level_height": fine_h,
        "wall_height": scene.wfc_wall_height,
        "props": props,
        "floor_index": floor,
        "floor_count": len(all_levels),
        "floor_y": round((floor or 0) * fine_h, 4),
        "stair_links": [dict(l, **{"direction": "up", "to_floor": l["to_z"]}) for l in links_all if floor is not None and l["from_z"] == floor]
                       + [dict(l, **{"direction": "down", "to_floor": l["from_z"]}) for l in links_all if floor is not None and l["to_z"] == floor],
        "coordinates": "engine: x right, y up, z = -blender_y",
        "floors": floors,
        "entrance": marker(TILE_ENTRANCE),
        "exit": marker(TILE_EXIT),
        "stairs": stairs,
        "rooms": rooms,
        "lights": lights,
    }


class OBJECT_OT_ExportGamePackage(bpy.types.Operator, ExportHelper):
    """Exports the level as glTF AND a JSON description (walkable rectangles,
    entrance/exit, rooms, stairs, lights) next to it, so an engine loader does
    not have to guess where a character may walk."""
    bl_idname = "object.export_game_package"
    bl_label = "Export Game Package (glb + json)"
    bl_description = "Export the level as glTF plus a JSON file describing walkable areas, entrance/exit, rooms and lights"
    bl_options = {'REGISTER'}

    filename_ext = ".glb"
    filter_glob: StringProperty(default="*.glb", options={'HIDDEN'})
    collision: BoolProperty(
        name="Godot collision", default=False,
        description="Add simplified collision meshes (-colonly nodes) to the glb; Godot makes static bodies of them on import. "
                    "Single package only")
    per_floor: BoolProperty(
        name="One package per floor", default=False,
        description="Write <name>_f0.glb/.json, <name>_f1.glb/.json ... one self-contained package per floor, linked "
                    "by stair records. Needs Wall/Door/Stair grouping = Per Floor and Separate by Floor/Room run on the Blueprint")

    @staticmethod
    def _band_copy(obj, z_lo, z_hi, label):
        """A temporary copy of obj keeping only the faces whose centre lies in [z_lo, z_hi). None when nothing
        is left. Used to cut one grid level out of an object that holds several (sub-levels per floor)."""
        import bmesh
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        drop = [f for f in bm.faces if not (z_lo <= f.calc_center_median().z < z_hi)]
        bmesh.ops.delete(bm, geom=drop, context='FACES')
        if not bm.faces:
            bm.free()
            return None
        mesh = bpy.data.meshes.new(obj.name + label + "_Mesh")
        bm.to_mesh(mesh)
        bm.free()
        for mat in obj.data.materials:
            mesh.materials.append(mat)
        temp = bpy.data.objects.new(obj.name + label, mesh)
        bpy.context.collection.objects.link(temp)
        return temp

    def _floor_targets(self, z, fine_h, sub):
        """Objects of grid level z. With one level per logical floor that is simply the floor's own objects; with
        several (Sub-Levels per Floor) every floor object is cut down to the faces of this level, door panels are
        taken whole by their hinge height, and the Round-room floor overlay is cut by height."""
        floor = z // sub
        pattern = re.compile(r"_Floor%d(_|$)" % floor)
        z_lo, z_hi = z * fine_h - 0.15, (z + 1) * fine_h - 0.15
        targets, temps = [], []
        candidates = [o for o in bpy.data.objects
                      if o.type == 'MESH' and o.name.startswith("Procedural_Level_") and pattern.search(o.name)
                      and not o.name.startswith(PROPS_TORCH_OBJECT_NAME)]
        for o in candidates:
            if sub == 1:
                targets.append(o)
            elif "_Panel_" in o.name:
                if z_lo <= o.matrix_world.translation.z < z_hi:
                    targets.append(o)
            else:
                t = self._band_copy(o, z_lo, z_hi, f"_Z{z}")
                if t is not None:
                    targets.append(t)
                    temps.append(t)
        rf = bpy.data.objects.get(ROUND_FLOOR_OBJECT_NAME)
        if rf is not None:
            t = self._band_copy(rf, z_lo, z_hi, f"_Z{z}")
            if t is not None:
                targets.append(t)
                temps.append(t)
        return targets, temps

    def _export_floors(self, context, stem, blueprint_obj):
        scene = context.scene
        sub = max(1, scene.wfc_sub_levels_per_floor)
        fine_h = _fine_level_height(scene)
        base = _build_game_package(scene, blueprint_obj, "")
        levels = [f["z"] for f in base["floors"]]
        written = []
        previous = scene.wfc_export_binary
        scene.wfc_export_binary = True
        try:
            for z in levels:
                targets, temps = self._floor_targets(z, fine_h, sub)
                if not any(o.name.startswith(BLUEPRINT_OBJECT_NAME) for o in targets):
                    self.report({'ERROR'}, f"Floor {z}: no per-floor Blueprint object. Set Wall/Door/Stair grouping to Per Floor, "
                                           f"generate them, and run Separate by Floor/Room on the Blueprint first.")
                    return {'CANCELLED'}
                glb = f"{stem}_f{z}.glb"
                try:
                    _run_gltf_export(context, glb, targets, False)
                finally:
                    for temp in temps:
                        mesh = temp.data
                        bpy.data.objects.remove(temp, do_unlink=True)
                        bpy.data.meshes.remove(mesh)
                package = _build_game_package(scene, blueprint_obj, os.path.basename(glb), floor=z)
                with open(f"{stem}_f{z}.json", "w", encoding="utf-8") as fh:
                    json.dump(package, fh, indent=1)
                written.append(os.path.basename(glb))
        finally:
            scene.wfc_export_binary = previous
        self.report({'INFO'}, "Exported per-floor packages: " + ", ".join(written))
        return {'FINISHED'}

    def execute(self, context):
        scene = context.scene
        blueprint_obj = bpy.data.objects.get(BLUEPRINT_OBJECT_NAME)
        if (blueprint_obj is None or blueprint_obj.data.attributes.get("tile_id") is None) and not scene.get("gla_package_cache"):
            self.report({'ERROR'}, "Generate a Game Blueprint first.")
            return {'CANCELLED'}
        if not hasattr(bpy.ops.export_scene, "gltf"):
            self.report({'ERROR'}, "glTF exporter isn't available -- enable Import-Export: glTF 2.0.")
            return {'CANCELLED'}
        if self.per_floor:
            return self._export_floors(context, os.path.splitext(self.filepath)[0], blueprint_obj)
        base_names = (
            BLUEPRINT_OBJECT_NAME, ROUND_FLOOR_OBJECT_NAME, WALLS_OBJECT_NAME, WALLS_ROUND_OBJECT_NAME,
            STAIRS_OBJECT_NAME, DOORS_OBJECT_NAME, DOORS_ROUND_OBJECT_NAME, PROPS_TORCH_OBJECT_NAME,
            PROPS_DECORATION_OBJECT_NAME, WINDOWS_OBJECT_NAME,
        )
        targets = _gltf_export_targets(base_names, False)
        stem = os.path.splitext(self.filepath)[0]
        glb_path = stem + ".glb"
        scene_binary = scene.wfc_export_binary
        scene.wfc_export_binary = True  # the package always references one self-contained .glb
        try:
            if self.collision:
                game_ready_export(context, glb_path, targets, 'GODOT', 0, False)
            else:
                _run_gltf_export(context, glb_path, targets, False)
        finally:
            scene.wfc_export_binary = scene_binary
        package = _build_game_package(scene, blueprint_obj, os.path.basename(glb_path))
        json_path = stem + ".json"
        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump(package, fh, indent=1)
        if package["gameplay"] and not package["gameplay"]["exit_reachable"]:
            self.report({'WARNING'}, "Exported, but the exit cannot be walked to: try another seed.")
        self.report({'INFO'}, f"Exported '{glb_path}' and '{json_path}' ({sum(len(f['walk_rects']) for f in package['floors'])} walk rectangles).")
        return {'FINISHED'}


def _castle_walk_cells(width, depth, wall_t, tower_r, gate, keep, step=0.5, apron=8.0, tower_wall=0.55,
                       hall_furniture=True):
    """Walkable ground of a castle (see _build_castle_mesh), in castle-local
    Blender XY, as grid cells of `step` metres centred on multiples of step:
    the courtyard inside the curtain walls minus the corner towers and the
    keep, the gate passage, and an apron of open ground in front of the
    gate. Every cell keeps >= 0.45 m clear of masonry. Returns a set of (i, j)."""
    hx, hy = width / 2.0, depth / 2.0
    m = 0.45
    ks = max(6.0, min(width, depth) * 0.38)
    kt = max(wall_t, 1.0)
    kcx, kcy = 0.0, depth * 0.12
    kb = ks / 2.0 + kt / 2.0 + 0.5
    towers = [(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)]
    furniture = []   # (x, y, half-extent x, half-extent y) incl. a 0.35 m walking margin, axis-aligned boxes
    if keep and hall_furniture:
        for fx, fy, _z, kind, rot in _keep_hall_layout(ks, kt, kcx, kcy):
            xmin, xmax, ymin, ymax = _prop_local_bounds(kind, 2.0)
            c_, s_ = math.cos(rot), math.sin(rot)
            pts = [(fx + lx * c_ - ly * s_, fy + lx * s_ + ly * c_) for lx in (xmin, xmax) for ly in (ymin, ymax)]
            cxm, cym = (min(p_[0] for p_ in pts) + max(p_[0] for p_ in pts)) / 2.0, (min(p_[1] for p_ in pts) + max(p_[1] for p_ in pts)) / 2.0
            furniture.append((cxm, cym, (max(p_[0] for p_ in pts) - min(p_[0] for p_ in pts)) / 2.0 + 0.35,
                              (max(p_[1] for p_ in pts) - min(p_[1] for p_ in pts)) / 2.0 + 0.35))
    cells = set()
    nx, ny = int(math.ceil((hx + apron) / step)) + 1, int(math.ceil((hy + apron) / step)) + 1
    for i in range(-nx, nx + 1):
        for j in range(-ny, ny + 1):
            x, y = i * step, j * step
            inside = abs(x) <= hx - wall_t / 2.0 - m and abs(y) <= hy - wall_t / 2.0 - m
            if inside:
                if any(math.hypot(x - tx, y - ty) < tower_r + m for tx, ty in towers):
                    inside = False
                if keep and abs(x - kcx) <= kb and abs(y - kcy) <= kb:
                    inside = False
            passage = gate and abs(x) <= 1.1 and -hy - apron <= y <= -hy + wall_t / 2.0 + m
            if keep:
                kin = ks / 2.0 - kt / 2.0 - m
                if abs(x - kcx) <= kin and abs(y - kcy) <= kin:
                    passage = not any(abs(x - fx) <= fhx and abs(y - fy) <= fhy for fx, fy, fhx, fhy in furniture)   # inside the keep's hall, clear of furniture
                if abs(x - kcx) <= 0.8 and kcy - ks / 2.0 - kt / 2.0 - m <= y <= kcy - ks / 2.0 + kt / 2.0 + m:
                    passage = True   # through the keep's south door
            outside_apron = gate and abs(x) <= 6.0 and -hy - apron <= y <= -hy - wall_t / 2.0 - m
            if inside or passage or outside_apron:
                cells.add((i, j))
    return cells


def _castle_package_rooms(scene, cells, step, ox, oy):
    """Named open areas a loader can anchor story props to: the yard inside the gate, the ground in front of the keep,
    the west and east yards (snapped to walkable cells; towers and the keep interior are not reachable)."""
    W, D = scene.wfc_castle_width, scene.wfc_castle_depth
    ks = max(6.0, min(W, D) * 0.38)
    kt = max(scene.wfc_castle_wall_thickness, 1.0)
    kcy = D * 0.12
    spots = [("COURTYARD", 0.0, -D / 2.0 + 4.5), ("KEEP_FRONT", 0.0, kcy - ks / 2.0 - kt / 2.0 - 1.1),
             ("WEST_YARD", -W * 0.3, D * 0.12), ("EAST_YARD", W * 0.3, D * 0.12)]
    if not scene.wfc_castle_keep:
        spots[1] = ("KEEP_FRONT", 0.0, 0.0)
    else:
        spots.append(("KEEP_HALL", 0.0, kcy))
    rooms = []
    for i, (name, x, y) in enumerate(spots):
        # cells here are already shifted by (ox, oy); snap in that frame
        gx, gy = round(x / step) + ox, round(y / step) + oy
        near = min(cells, key=lambda c: (c[0] - gx) ** 2 + (c[1] - gy) ** 2)
        cx, cy = near[0] * step, near[1] * step
        rooms.append({"id": i, "shape": name, "floor": 0,
                      "rect": [round(cx - 1.5, 4), round(-cy - 1.5, 4), round(cx + 1.5, 4), round(-cy + 1.5, 4)],
                      "center": [round(cx, 4), round(-cy, 4)]})
    return rooms


def _castle_package_props(scene, loc):
    if not (scene.wfc_castle_keep and scene.wfc_castle_hall_props):
        return []
    W, D = scene.wfc_castle_width, scene.wfc_castle_depth
    ks = max(6.0, min(W, D) * 0.38)
    kt = max(scene.wfc_castle_wall_thickness, 1.0)
    return [{"kind": kind, "pos": _to_engine(loc.x + x, loc.y + y, loc.z + z), "yaw": round(rot, 4)}
            for x, y, z, kind, rot in _keep_hall_layout(ks, kt, 0.0, D * 0.12)]


def _castle_package_lights(scene, loc):
    """Torches beside the gate and in the courtyard corners (the glTF itself carries no lights)."""
    hx, hy = scene.wfc_castle_width / 2.0, scene.wfc_castle_depth / 2.0
    spots = [(-2.2, -hy - 0.9), (2.2, -hy - 0.9)]
    spots += [(sx * (hx - 5.0), sy * (hy - 4.5)) for sx in (-1, 1) for sy in (-1, 1)]
    if scene.wfc_castle_keep:
        spots.append((0.0, hy * 0.24))   # the keep's hall (its centre, as in _build_castle_mesh)
    return [{"pos": _to_engine(loc.x + x, loc.y + y, loc.z + 2.6), "color": [1.0, 0.55, 0.24], "energy_w": 80.0, "radius": 0.25}
            for x, y in spots]


def _build_castle_package(scene, castle_obj, glb_name=""):
    """gla-export/1 description of a castle: walkable rectangles of its
    ground (see _castle_walk_cells), an entrance at the far end of the apron
    (or inside the courtyard when there is no gate), no lights. Positions
    include the object's location, like the exported glTF."""
    step = 0.5
    loc = castle_obj.location
    cells = _castle_walk_cells(
        scene.wfc_castle_width, scene.wfc_castle_depth, scene.wfc_castle_wall_thickness,
        scene.wfc_castle_tower_radius, scene.wfc_castle_gate, scene.wfc_castle_keep, step,
        hall_furniture=scene.wfc_castle_hall_props)
    # the exported cell grid is in the glTF's world space: shift by the object's location (a multiple of step)
    ox, oy = round(loc.x / step), round(loc.y / step)
    cells = {(i + ox, j + oy) for i, j in cells}
    rects = []
    for x0, y0, x1, y1 in _merge_cells_to_rects(cells):
        ex0, ex1 = (x0 - 0.5) * step, (x1 + 0.5) * step
        ey0, ey1 = (y0 - 0.5) * step, (y1 + 0.5) * step
        rects.append([round(ex0, 4), round(-ey1, 4), round(ex1, 4), round(-ey0, 4)])
    hy = scene.wfc_castle_depth / 2.0
    if scene.wfc_castle_gate:
        entrance = (loc.x, loc.y - hy - 7.0)
        exit_pt = (loc.x, loc.y - hy - 7.5)
    else:
        entrance = (loc.x, loc.y - hy / 2.0)
        exit_pt = (loc.x, loc.y - hy / 2.0 - 0.5)
    snap = lambda v: round(v / step) * step
    return {
        "format": GAME_PACKAGE_FORMAT,
        "generator": "Game Level Architect " + ".".join(str(v) for v in bl_info["version"]),
        "kind": "castle",
        "seed": scene.wfc_seed,
        "glb": glb_name,
        "tile_size": step,
        "interior": False,
        "coordinates": "engine: x right, y up, z = -blender_y",
        "floors": [{"z": 0, "y": round(loc.z, 4), "cells": len(cells), "walk_rects": rects}],
        "entrance": {"floor": 0, "pos": _to_engine(snap(entrance[0]), snap(entrance[1]), loc.z)},
        "exit": {"floor": 0, "pos": _to_engine(snap(exit_pt[0]), snap(exit_pt[1]), loc.z)},
        "stairs": [], "rooms": _castle_package_rooms(scene, cells, step, ox, oy), "lights": _castle_package_lights(scene, loc),
        "props": _castle_package_props(scene, loc), "wall_height": scene.wfc_castle_wall_height,
        "castle": {"width": scene.wfc_castle_width, "depth": scene.wfc_castle_depth,
                   "ruin": scene.wfc_castle_ruin, "gate": scene.wfc_castle_gate, "keep": scene.wfc_castle_keep},
    }


class OBJECT_OT_ExportCastlePackage(bpy.types.Operator, ExportHelper):
    """Exports the generated castle as glTF plus its JSON description (walkable
    courtyard, gate passage and apron), the same "gla-export/1" format as a
    level package."""
    bl_idname = "object.export_castle_package"
    bl_label = "Export Castle Package (glb + json)"
    bl_options = {'REGISTER'}

    filename_ext = ".glb"
    filter_glob: StringProperty(default="*.glb", options={'HIDDEN'})

    def execute(self, context):
        scene = context.scene
        castle = bpy.data.objects.get(CASTLE_OBJECT_NAME)
        if castle is None:
            self.report({'ERROR'}, "Generate a Castle first.")
            return {'CANCELLED'}
        if not hasattr(bpy.ops.export_scene, "gltf"):
            self.report({'ERROR'}, "glTF exporter isn't available -- enable Import-Export: glTF 2.0.")
            return {'CANCELLED'}
        stem = os.path.splitext(self.filepath)[0]
        previous = scene.wfc_export_binary
        scene.wfc_export_binary = True
        try:
            _run_gltf_export(context, stem + ".glb", [castle], False)
        finally:
            scene.wfc_export_binary = previous
        package = _build_castle_package(scene, castle, os.path.basename(stem) + ".glb")
        with open(stem + ".json", "w", encoding="utf-8") as fh:
            json.dump(package, fh, indent=1)
        self.report({'INFO'}, f"Exported '{stem}.glb' and '{stem}.json' ({len(package['floors'][0]['walk_rects'])} walk rectangles).")
        return {'FINISHED'}
