# ==============================================================================
# Export Level (glTF/GLB) -- one-click export of every generated object.
# The real correctness question isn't "did the operator return FINISHED"
# but "does the exported file actually contain the level's geometry" --
# checked by round-tripping the export back through Blender's own
# import_scene.gltf (also core-bundled) and counting what comes back,
# rather than just trusting a nonzero file size.
# ==============================================================================
export_dir = tempfile.mkdtemp(prefix="wfc_export_test_")
export_path = os.path.join(export_dir, "level.glb")
pre_export_object_names = {o.name for o in bpy.data.objects}

result = bpy.ops.object.export_level_gltf(filepath=export_path)
check("Export: operator FINISHED", result == {'FINISHED'}, str(result))
check(
    "Export: .glb file was actually written with real content",
    os.path.isfile(export_path) and os.path.getsize(export_path) > 0,
    f"exists={os.path.isfile(export_path)} size={os.path.getsize(export_path) if os.path.isfile(export_path) else 0}",
)

bpy.ops.object.select_all(action='DESELECT')
result = bpy.ops.import_scene.gltf(filepath=export_path)
check("Export: round-trip import FINISHED", result == {'FINISHED'}, str(result))
imported_objects = [o for o in bpy.data.objects if o.name not in pre_export_object_names]
imported_meshes = [o for o in imported_objects if o.type == 'MESH']
imported_lights = [o for o in imported_objects if o.type == 'LIGHT']
imported_vert_count = sum(len(o.data.vertices) for o in imported_meshes)
check(
    "Export: round-trip contains real mesh geometry (not an empty/near-empty file)",
    len(imported_meshes) > 0 and imported_vert_count > 0,
    f"mesh_objects={len(imported_meshes)} verts={imported_vert_count}",
)
check(
    "Export: round-trip contains lights when Include Lights is on (default)",
    len(imported_lights) > 0, f"lights={len(imported_lights)}",
)
for obj in imported_objects:
    data = obj.data
    obj_type = obj.type
    bpy.data.objects.remove(obj, do_unlink=True)
    if data and data.users == 0:
        if obj_type == 'MESH':
            bpy.data.meshes.remove(data)
        elif obj_type == 'LIGHT':
            bpy.data.lights.remove(data)

# Include Lights off -- round-trip should carry meshes but no lights.
scene.wfc_export_include_lights = False
export_path_no_lights = os.path.join(export_dir, "level_no_lights.glb")
pre_export_object_names = {o.name for o in bpy.data.objects}
result = bpy.ops.object.export_level_gltf(filepath=export_path_no_lights)
check("Export: Include Lights off, operator FINISHED", result == {'FINISHED'}, str(result))
bpy.ops.import_scene.gltf(filepath=export_path_no_lights)
imported_objects = [o for o in bpy.data.objects if o.name not in pre_export_object_names]
imported_lights = [o for o in imported_objects if o.type == 'LIGHT']
check(
    "Export: Include Lights off, round-trip has no lights",
    len(imported_lights) == 0, f"lights={len(imported_lights)}",
)
for obj in imported_objects:
    data = obj.data
    obj_type = obj.type
    bpy.data.objects.remove(obj, do_unlink=True)
    if data and data.users == 0:
        if obj_type == 'MESH':
            bpy.data.meshes.remove(data)
        elif obj_type == 'LIGHT':
            bpy.data.lights.remove(data)
scene.wfc_export_include_lights = True

# Export Collision Mesh -- a filtered re-export (Floor + Walls + Stairs
# only, no Doors/Torches/Decoration/Lights) of the SAME already-verified
# objects the main export just checked above. The real thing worth
# checking isn't just "did it export something" but that the EXCLUSION
# actually took effect -- a collision mesh that accidentally still
# carries Doors/Torches/Decoration would be the whole point of this
# feature silently not working.
collision_path = os.path.join(export_dir, "level_collision.glb")
pre_export_object_names = {o.name for o in bpy.data.objects}
result = bpy.ops.object.export_level_collision_gltf(filepath=collision_path)
check("Export Collision: operator FINISHED", result == {'FINISHED'}, str(result))
check(
    "Export Collision: .glb file was actually written with real content",
    os.path.isfile(collision_path) and os.path.getsize(collision_path) > 0,
    f"exists={os.path.isfile(collision_path)}",
)

bpy.ops.import_scene.gltf(filepath=collision_path)
imported_objects = [o for o in bpy.data.objects if o.name not in pre_export_object_names]
imported_meshes = [o for o in imported_objects if o.type == 'MESH']
imported_lights = [o for o in imported_objects if o.type == 'LIGHT']
imported_vert_count = sum(len(o.data.vertices) for o in imported_meshes)
check(
    "Export Collision: round-trip contains real mesh geometry",
    len(imported_meshes) > 0 and imported_vert_count > 0,
    f"mesh_objects={len(imported_meshes)} verts={imported_vert_count}",
)
check(
    "Export Collision: round-trip has no lights (never included in collision export)",
    len(imported_lights) == 0, f"lights={len(imported_lights)}",
)
excluded_prefixes = (
    addon.DOORS_OBJECT_NAME, addon.PROPS_TORCH_OBJECT_NAME, addon.PROPS_DECORATION_OBJECT_NAME,
)
leaked = [
    o.name for o in imported_meshes
    if any(o.name.startswith(p) for p in excluded_prefixes)
]
check(
    "Export Collision: Doors/Torches/Decoration are actually excluded, not just 'some geometry exists'",
    len(leaked) == 0, f"leaked={leaked}",
)
for obj in imported_objects:
    data = obj.data
    obj_type = obj.type
    bpy.data.objects.remove(obj, do_unlink=True)
    if data and data.users == 0:
        if obj_type == 'MESH':
            bpy.data.meshes.remove(data)
        elif obj_type == 'LIGHT':
            bpy.data.lights.remove(data)

# ==============================================================================
# Freeze for Texture Work -- renames the current generation out of the
# fixed-name pattern every Step operator's own _remove_objects_by_prefix
# matches against, so a later regeneration can't touch it. Verifies both
# the rename/collection-move itself and the independence it's supposed to
# guarantee: a regeneration afterward creates a genuinely fresh object
# under the normal name, while the frozen one survives untouched.
# ==============================================================================
pre_freeze_names = set()
for base_name in (
    addon.BLUEPRINT_OBJECT_NAME, addon.ROUND_FLOOR_OBJECT_NAME, addon.WALLS_OBJECT_NAME,
    addon.WALLS_ROUND_OBJECT_NAME, addon.STAIRS_OBJECT_NAME, addon.DOORS_OBJECT_NAME,
    addon.DOORS_ROUND_OBJECT_NAME, addon.PROPS_TORCH_OBJECT_NAME, addon.PROPS_DECORATION_OBJECT_NAME,
    addon.PROPS_LIGHT_NAME_PREFIX,
):
    pre_freeze_names.update(o.name for o in addon._objects_matching_prefix(base_name))
check(
    "Freeze: something exists to freeze before running the operator",
    len(pre_freeze_names) > 0, f"count={len(pre_freeze_names)}",
)

expected_debug_params = scene.wfc_debug_params
expected_seed = scene.wfc_seed

result = bpy.ops.object.freeze_level_for_texture_work()
check("Freeze: operator FINISHED", result == {'FINISHED'}, str(result))
check(
    "Freeze: Blueprint object no longer exists under its normal name",
    bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME) is None,
)

# Nothing exists under any of the addon's normal names right after a
# freeze (everything got renamed away) -- the one moment in this whole
# script with a real "nothing generated" state to check Export's own
# refusal path against, instead of a fresh scene at the very start where
# no other section's assumptions have run yet.
try:
    result = bpy.ops.object.export_level_gltf(filepath=os.path.join(export_dir, "unused.glb"))
except RuntimeError as exc:
    result = {'CANCELLED'}
    check(
        "Export: refusal error message explains why (nothing to export)",
        "Nothing to export" in str(exc), str(exc),
    )
check(
    "Export: refuses to run with nothing generated under the normal names",
    result == {'CANCELLED'}, str(result),
)
try:
    result = bpy.ops.object.export_level_collision_gltf(
        filepath=os.path.join(export_dir, "unused_collision.glb")
    )
except RuntimeError as exc:
    result = {'CANCELLED'}
    check(
        "Export Collision: refusal error message explains why (nothing to export)",
        "Nothing to export" in str(exc), str(exc),
    )
check(
    "Export Collision: refuses to run with nothing generated under the normal names",
    result == {'CANCELLED'}, str(result),
)

frozen_collection_name = f"{addon.FROZEN_COLLECTION_PREFIX} - Seed{expected_seed}"
frozen_collection = bpy.data.collections.get(frozen_collection_name)
check(
    "Freeze: frozen collection created with the expected name",
    frozen_collection is not None, frozen_collection_name,
)
if frozen_collection is not None:
    expected_frozen_names = {f"Frozen_Seed{expected_seed}_" + n for n in pre_freeze_names}
    check(
        "Freeze: frozen collection contains exactly every object that was renamed",
        {o.name for o in frozen_collection.objects} == expected_frozen_names,
        f"expected_count={len(expected_frozen_names)} actual_count={len(frozen_collection.objects)}",
    )
    check(
        "Freeze: frozen collection carries a copy of the generation's debug params",
        frozen_collection.get("debug_params") == expected_debug_params,
    )

try:
    result = bpy.ops.object.freeze_level_for_texture_work()
except RuntimeError as exc:
    # bpy.ops.* raises RuntimeError from Python when the operator reports
    # an 'ERROR'-level message and cancels (same convention documented at
    # Separate by Floor/Room's own refusal check above), rather than just
    # returning {'CANCELLED'} the way a plain WARNING/INFO cancellation
    # would -- Freeze's own "nothing to freeze" report is ERROR-level.
    result = {'CANCELLED'}
    check(
        "Freeze: the re-freeze refusal's error message explains why (nothing to freeze)",
        "Nothing to freeze" in str(exc), str(exc),
    )
check(
    "Freeze: running it again immediately (nothing regenerated) reports nothing to freeze",
    result == {'CANCELLED'}, str(result),
)

result = bpy.ops.object.generate_game_blueprint()
check("Freeze: regenerating after a freeze FINISHED (proves independence)", result == {'FINISHED'}, str(result))
blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)
check("Freeze: a genuinely fresh Blueprint object exists under the normal name again", blueprint_obj is not None)
check(
    "Freeze: the frozen collection/its objects were untouched by the Blueprint regeneration",
    frozen_collection is not None and len(frozen_collection.objects) == len(pre_freeze_names),
)

# Targeted regression check for the actual bug this whole block was built
# to catch: _remove_objects_by_prefix (what every Walls/Stairs/Doors/Props
# regeneration calls, unlike Blueprint's own exact-name lookup above) once
# matched a frozen Per Floor/Per Stair object anyway, because appending a
# suffix to an already-prefix-matching name like
# "Procedural_Level_Walls_Floor1" doesn't stop it from still starting with
# "Procedural_Level_Walls_" -- silently deleting the "frozen" object right
# along with the fresh batch. Regenerating Walls specifically (the
# operator that actually calls _remove_objects_by_prefix) is the one
# real-world action that would have caught this; regenerating Blueprint
# alone (above) does not, since Blueprint's own cleanup is an exact-name
# lookup, not a prefix match, and would have passed even with the bug
# still present.
result = bpy.ops.object.generate_level_walls()
check("Freeze: regenerating Walls after a freeze FINISHED", result == {'FINISHED'}, str(result))
check(
    "Freeze: the frozen collection/its objects were untouched by the Walls regeneration",
    frozen_collection is not None and len(frozen_collection.objects) == len(pre_freeze_names),
)
check(
    "Freeze: a genuinely fresh Walls object exists under the normal name again",
    bpy.data.objects.get(addon.WALLS_OBJECT_NAME) is not None,
)

# Targeted regression check for a second, separate bug this same block
# also caught: Freeze renamed each frozen OBJECT (to escape future
# _remove_objects_by_prefix matching, see above) but never its underlying
# mesh/light DATA-block -- so a frozen object's mesh kept sitting on the
# exact name the next regeneration tries to create a fresh one under,
# silently bumping the new one to a numeric ".001" suffix instead (Blender
# auto-disambiguates bpy.data.meshes.new() name collisions rather than
# erroring). Confirmed directly: every object type this operator touches
# drifted this way after a single freeze+regenerate cycle before the fix.
import re as _re
fresh_walls_obj = bpy.data.objects.get(addon.WALLS_OBJECT_NAME)
if fresh_walls_obj is not None and fresh_walls_obj.data is not None:
    check(
        "Freeze: the fresh Walls object's mesh data has no numeric collision suffix",
        not _re.search(r"\.\d{3}$", fresh_walls_obj.data.name),
        f"mesh name={fresh_walls_obj.data.name!r}",
    )
frozen_mismatched = [
    o for o in (frozen_collection.objects if frozen_collection is not None else [])
    if o.data is not None and not o.data.name.startswith("Frozen_")
]
check(
    "Freeze: every frozen object's data-block also carries the Frozen_ tag, not just the object",
    len(frozen_mismatched) == 0,
    f"{len(frozen_mismatched)} frozen object(s) with untagged data, e.g. {frozen_mismatched[0].name if frozen_mismatched else None}",
)
