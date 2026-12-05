"""Animation library: the user's own downloads (Mixamo or other FBX) cleaned, checked against a clip list and
built into one GLB for the game. No animation files come with the add-on.

The animation folder, picked by the user:
    downloads/   zips and .fbx files as downloaded
    clean/       made by organize(): <group>/<name>.fbx, a group per zip, single files in "loose"
    library/     the built <set>.glb
    clips.json   optional own clip sets: {"set": [["name", ["group/file", "file"], "search hint"], ...]}
"""

import hashlib
import json
import os
import re
import shutil
import zipfile

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from mathutils import Vector


def _rifle(name, stem):
    return (name, ("pro_rifle_pack/" + stem,), "Pro Rifle Pack: " + stem.replace("_", " "))


def _single(name, search, *accept):
    return (name, accept, search)


CLIP_SETS = {
    'SHOOTER': (
        _rifle("idle", "idle"), _rifle("aim", "idle_aiming"), _rifle("walk", "walk_forward"), _rifle("walk_back", "walk_backward"),
        _rifle("walk_left", "walk_left"), _rifle("walk_right", "walk_right"), _rifle("run", "run_forward"), _rifle("run_back", "run_backward"),
        _rifle("run_left", "run_left"), _rifle("run_right", "run_right"), _rifle("sprint", "sprint_forward"), _rifle("jump_up", "jump_up"),
        _rifle("jump_loop", "jump_loop"), _rifle("jump_down", "jump_down"), _rifle("crouch", "idle_crouching"),
        _rifle("crouch_walk", "walk_crouching_forward"), _rifle("die_front", "death_from_the_front"), _rifle("die_back", "death_from_the_back"),
        _single("hang", "Hanging Idle", "hanging_idle"), _single("climb_up", "Climbing Up Wall", "climbing_up_wall"),
    ),
    'RTS_INFANTRY': (
        _rifle("idle", "idle"), _rifle("walk", "walk_forward"), _rifle("run", "run_forward"), _rifle("aim", "idle_aiming"),
        _rifle("crouch", "idle_crouching"), _rifle("crouch_walk", "walk_crouching_forward"),
        _rifle("die_front", "death_from_the_front"), _rifle("die_back", "death_from_the_back"), _rifle("die_right", "death_from_right"),
        _single("cheer", "Cheering", "cheering"), _single("salute", "Salute", "salute"),
    ),
}
_SET_ITEMS = (('SHOOTER', "Shooter", "Third-person action with a rifle"),
              ('RTS_INFANTRY', "RTS infantry", "Foot soldiers of a strategy game"),
              ('ALL', "Everything", "Every download: one library per pack, no clip list"))
_MAX_FBX_BYTES = 200 * 1024 * 1024
_LOCOMOTION = ("walk", "run", "sprint", "crouch_walk")          # loops the game moves itself


def clip_key(stem):
    """'Walk Forward (2)' -> 'walk_forward_2'; the in-place marker is not part of the name."""
    key = re.sub(r"[^A-Za-z0-9]+", "_", stem).strip("_").lower()
    return re.sub(r"_(in_place|inplace)(?=_|$)", "", key)


def _is_in_place(stem):
    return bool(re.search(r"in[\s_-]*place", stem, re.IGNORECASE))


def _downloads(folder):
    """(group, file stem, function returning the bytes) for every .fbx under downloads/, inside zips too."""
    root = os.path.join(folder, "downloads")
    for path, _dirs, files in sorted(os.walk(root)):
        for name in sorted(files, key=lambda n: (len(n), n)):       # of two identical files the shorter name stays
            full = os.path.join(path, name)
            if name.lower().endswith(".fbx"):
                group = clip_key(os.path.relpath(path, root)) if path != root else "loose"
                yield group, name[:-4], lambda full=full: open(full, "rb").read()
            elif name.lower().endswith(".zip"):
                with zipfile.ZipFile(full) as archive:
                    for info in sorted(archive.infolist(), key=lambda i: (len(i.filename), i.filename)):
                        # only the file's own name is used, so a path inside the zip cannot lead outside
                        base = info.filename.replace("\\", "/").rsplit("/", 1)[-1]
                        if base.lower().endswith(".fbx") and info.file_size <= _MAX_FBX_BYTES:
                            yield clip_key(name[:-4]), base[:-4], lambda info=info: archive.read(info)


def organize(folder):
    """Rebuilds clean/ from downloads/: tidy names, no duplicates, the in-place version where there are two.
    -> {"group/name": path}. The downloads are not changed."""
    if not os.path.isdir(os.path.join(folder, "downloads")):
        raise ValueError("No 'downloads' folder in %s" % folder)
    clean = os.path.join(folder, "clean")
    marker = os.path.join(clean, ".gla")
    if os.path.isdir(clean):
        if os.listdir(clean) and not os.path.exists(marker):
            raise ValueError("%s was not made by this add-on; move it away first" % clean)
        shutil.rmtree(clean)
    os.makedirs(clean)
    open(marker, "w").close()
    found, in_place, hashes = {}, set(), set()
    for group, stem, read in _downloads(folder):
        key = group + "/" + clip_key(stem)
        if key in found and (key in in_place or not _is_in_place(stem)):
            continue
        data = read()
        digest = (group, hashlib.sha256(data).hexdigest())
        if digest in hashes:
            continue
        hashes.add(digest)
        path = os.path.join(clean, group, clip_key(stem) + ".fbx")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)
        found[key] = path
        if _is_in_place(stem):
            in_place.add(key)
    return found


def clip_set(folder, name):
    """The clip list of a set: the user's clips.json wins over the built-in ones."""
    path = os.path.join(folder, "clips.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            own = json.load(handle)
        if name in own:
            return tuple((c[0], tuple(c[1]), c[2] if len(c) > 2 else c[1][0]) for c in own[name])
    if name not in CLIP_SETS:
        raise ValueError("Unknown clip set %r" % name)
    return CLIP_SETS[name]


def match_clips(found, clips):
    """-> ({clip name: path}, [(clip name, search hint)] still missing). Names must match exactly: nothing is guessed."""
    have, missing = {}, []
    order = sorted(found, key=lambda k: (not k.startswith("loose/"), k))
    for name, accept, hint in clips:
        for want in accept:
            hit = found.get(want) if "/" in want else next((found[k] for k in order if k.split("/", 1)[1] == want), None)
            if hit:
                have[name] = hit
                break
        else:
            missing.append((name, hint))
    return have, missing


def write_report(folder, set_name, have, missing):
    path = os.path.join(folder, "NEEDED_%s.md" % set_name.lower())
    lines = ["# Clip set %s: %d of %d found" % (set_name, len(have), len(have) + len(missing)), ""]
    if missing:
        lines += ["Download these yourself (mixamo.com, your own account): format *FBX Binary*, *Without Skin*, 30 fps,",
                  "tick *In Place* where offered. Put the zips or files into `downloads/`.", "",
                  "| clip | search for |", "|---|---|"]
        lines += ["| %s | %s |" % row for row in missing]
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return path


_COLLECTIONS = ("objects", "armatures", "meshes", "materials", "images", "actions")


def _snapshot():
    return {name: set(getattr(bpy.data, name)) for name in _COLLECTIONS}


def _remove_new(before):
    for name in _COLLECTIONS:
        data = getattr(bpy.data, name)
        for block in [b for b in data if b not in before[name]]:
            data.remove(block)


def _import_armature(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=path, use_anim=True)
    rigs = [o for o in bpy.data.objects if o not in before and o.type == 'ARMATURE']
    if not rigs:
        raise ValueError("No skeleton in %s" % os.path.basename(path))
    return rigs[0]


def _fcurves(action):
    if hasattr(action, "layers"):
        return [c for layer in action.layers for strip in layer.strips for bag in strip.channelbags for c in bag.fcurves]
    return list(action.fcurves)


def _short_names(names):
    """{name: unique name of at most 63 characters}: Blender cuts longer ones, and equal tracks merge into one."""
    out, used = {}, set()
    for name in sorted(names):
        short, number = name[:63], 1
        while short in used:
            number += 1
            short = "%s_%d" % (name[:62 - len(str(number))], number)
        used.add(short)
        out[name] = short
    return out


def _keep_in_place(action, rig):
    """Takes the steady travel over the ground out of the hips; the sway and the bobbing stay."""
    hips = next((b for b in rig.data.bones if b.name.split(":")[-1] == "Hips"), None)
    if hips is None:
        return
    path = 'pose.bones["%s"].location' % hips.name
    curves = {c.array_index: c for c in _fcurves(action) if c.data_path == path}
    if len(curves) != 3:
        return
    to_world = (rig.matrix_world @ hips.matrix_local).to_3x3()
    to_bone = to_world.inverted()
    first, last = action.frame_range
    if last <= first:
        return
    travel = to_world @ Vector([curves[i].evaluate(last) - curves[i].evaluate(first) for i in range(3)])
    travel.z = 0.0
    step = to_bone @ travel
    for index, curve in curves.items():
        for key in curve.keyframe_points:
            shift = step[index] * (key.co.x - first) / (last - first)
            key.co.y -= shift
            key.handle_left.y -= shift
            key.handle_right.y -= shift
        curve.update()


def build_library(context, rig_path, clips, out_path, in_place=True, skipped=None):
    """One GLB: the rig's skeleton with an animation per clip. -> names written. The scene is left as it was.
    A file without a skeleton or an animation stops the build, unless a `skipped` list is given to collect them."""
    if not clips:
        raise ValueError("No clips to build")
    scene = context.scene
    fps = scene.render.fps
    before = _snapshot()
    selected = [o for o in context.view_layer.objects if o.select_get()]
    active = context.view_layer.objects.active
    written = []
    try:
        rig = _import_armature(rig_path)
        for obj in [o for o in bpy.data.objects if o not in before["objects"] and o.type == 'MESH']:
            bpy.data.objects.remove(obj)
        rig.animation_data_clear()
        rig.animation_data_create()
        bones = {b.name.split(":")[-1]: b.name for b in rig.data.bones}
        titles = _short_names(clips)
        for name in sorted(clips):
            seen = _snapshot()
            try:
                source = _import_armature(clips[name])
                if not (source.animation_data and source.animation_data.action):
                    raise ValueError("No animation in %s" % os.path.basename(clips[name]))
            except (ValueError, RuntimeError):
                scene.render.fps = fps
                _remove_new(seen)
                if skipped is None:
                    raise
                skipped.append(name)
                continue
            clip_fps = scene.render.fps                      # the importer takes over the file's frame rate
            scene.render.fps = fps
            action = source.animation_data.action
            for curve in _fcurves(action):                   # "mixamorig1:Hips" and the like -> the rig's own names
                match = re.match(r'pose\.bones\["([^"]+)"\](.*)', curve.data_path)
                if match:
                    own = bones.get(match.group(1).split(":")[-1])
                    if own and own != match.group(1):
                        curve.data_path = 'pose.bones["%s"]%s' % (own, match.group(2))
            if in_place and name.startswith(_LOCOMOTION):
                _keep_in_place(action, rig)
            title = titles[name]
            action.name = title
            track = rig.animation_data.nla_tracks.new()
            track.name = title
            strip = track.strips.new(title, int(action.frame_range[0]), action)
            if hasattr(strip, "action_slot") and action.slots:
                strip.action_slot = action.slots[0]
            if clip_fps != fps:
                strip.scale = fps / clip_fps
            seen["actions"].add(action)
            _remove_new(seen)
            written.append(title)
        for obj in context.view_layer.objects:
            obj.select_set(obj == rig)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        bpy.ops.export_scene.gltf(filepath=out_path, export_format='GLB', use_selection=True, export_animations=True,
                                  export_animation_mode='NLA_TRACKS', export_force_sampling=True)
    finally:
        scene.render.fps = fps
        _remove_new(before)
        for obj in selected:
            obj.select_set(True)
        context.view_layer.objects.active = active
    return written


def build_all(context, rig_path, found, library_dir, in_place=True):
    """One GLB per download group (pack), every file in it. -> ({group: names}, [files skipped])."""
    groups = {}
    for key, path in found.items():
        group, name = key.split("/", 1)
        groups.setdefault(group, {})[name] = path
    done, skipped = {}, []
    for group, clips in sorted(groups.items()):
        bad = []
        try:
            done[group] = build_library(context, rig_path, clips, os.path.join(library_dir, group + ".glb"), in_place, skipped=bad)
        finally:
            skipped += [group + "/" + name for name in bad]
    return done, skipped


def _folder(scene):
    folder = bpy.path.abspath(scene.gla_anim_folder)
    if not folder or not os.path.isdir(folder):
        raise ValueError("Pick the animation folder first")
    return folder


def _collect(scene):
    folder = _folder(scene)
    have, missing = match_clips(organize(folder), clip_set(folder, scene.gla_anim_set))
    write_report(folder, scene.gla_anim_set, have, missing)
    return folder, have, missing


_ERRORS = (ValueError, OSError, RuntimeError, zipfile.BadZipFile, KeyError, IndexError, TypeError)


class OBJECT_OT_GLAAnimCheck(bpy.types.Operator):
    """Tidy the downloads and list which clips of the set are still missing"""
    bl_idname = "object.gla_anim_check"
    bl_label = "Check Downloads"

    def execute(self, context):
        try:
            folder = _folder(context.scene)
            os.makedirs(os.path.join(folder, "downloads"), exist_ok=True)
            if context.scene.gla_anim_set == 'ALL':
                found = organize(folder)
                self.report({'INFO'}, "%d clips in %d packs" % (len(found), len({k.split("/")[0] for k in found})))
                return {'FINISHED'}
            _folder_, have, missing = _collect(context.scene)
        except _ERRORS as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, "%d clips found, %d missing (see NEEDED_%s.md)" % (len(have), len(missing), context.scene.gla_anim_set.lower()))
        return {'FINISHED'}


class OBJECT_OT_GLAAnimBuild(bpy.types.Operator):
    """Build library/<set>.glb from the clips that were found"""
    bl_idname = "object.gla_anim_build"
    bl_label = "Build Animation Library"

    def execute(self, context):
        scene = context.scene
        try:
            rig = bpy.path.abspath(scene.gla_anim_rig)
            if not os.path.isfile(rig):
                raise ValueError("Pick a character .fbx for the skeleton")
            if scene.gla_anim_set == 'ALL':
                folder = _folder(scene)
                done, skipped = build_all(context, rig, organize(folder), os.path.join(folder, "library"), scene.gla_anim_in_place)
                with open(os.path.join(folder, "LIBRARIES.md"), "w", encoding="utf-8") as handle:
                    handle.write("\n\n".join("## %s.glb (%d)\n\n%s" % (g, len(n), ", ".join(n)) for g, n in done.items()))
                    handle.write("\n\nSkipped (no animation): %s\n" % (", ".join(skipped) or "none"))
                self.report({'INFO'}, "%d libraries, %d animations, %d files skipped" % (len(done), sum(map(len, done.values())), len(skipped)))
                return {'FINISHED'}
            folder, have, missing = _collect(scene)
            out = os.path.join(folder, "library", scene.gla_anim_set.lower() + ".glb")
            written = build_library(context, rig, have, out, scene.gla_anim_in_place)
        except _ERRORS as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, "%d animations -> %s (%d missing)" % (len(written), out, len(missing)))
        return {'FINISHED'}


def _draw_animations(layout, scene):
    col = layout.column(align=True)
    col.prop(scene, "gla_anim_folder", text="Folder")
    col.prop(scene, "gla_anim_set", text="Clip set")
    col.operator("object.gla_anim_check", icon='VIEWZOOM')
    col.separator()
    col.prop(scene, "gla_anim_rig", text="Skeleton")
    col.prop(scene, "gla_anim_in_place")
    col.operator("object.gla_anim_build", icon='ARMATURE_DATA')


ANIMATION_CLASSES = (OBJECT_OT_GLAAnimCheck, OBJECT_OT_GLAAnimBuild)
ANIMATION_PROPS = {
    "gla_anim_folder": lambda: StringProperty(name="Animation folder", subtype='DIR_PATH',
                                              description="Your folder with downloads/, outside any shared repository"),
    "gla_anim_set": lambda: EnumProperty(name="Clip set", items=_SET_ITEMS, default='SHOOTER'),
    "gla_anim_in_place": lambda: BoolProperty(name="Walk and run in place", default=True,
                                              description="Take the travel out of walk, run and sprint clips: the game moves the character"),
    "gla_anim_rig": lambda: StringProperty(name="Skeleton", subtype='FILE_PATH', description="A character .fbx with the skeleton the clips are for"),
}
