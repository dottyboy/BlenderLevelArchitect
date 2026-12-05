# ==============================================================================
# Separate by Floor/Room -- runs directly on the Blueprint with its GN
# modifier still live; no manual "Apply Modifier" step needed (that step
# used to be required, and used to silently break per-room materials --
# see the operator's own docstring and the check below).
# ==============================================================================
bpy.ops.object.select_all(action='DESELECT')
bpy.context.view_layer.objects.active = blueprint_obj
blueprint_obj.select_set(True)
check("Separate by Floor/Room: source object still has its live GN modifier", any(m.type == 'NODES' for m in blueprint_obj.modifiers))

# Regression check for a real bug found from user feedback: manually
# applying the GN modifier first (the OLD, pre-0.13.1 documented
# precondition -- see the operator's own docstring) collapses the material
# slot list down to 1 (a real Blender Apply Modifier behavior), which used
# to silently give split Room objects an empty (None) material slot for
# any room whose real material_index wasn't in that collapsed list. Rather
# than silently degrading, the operator now refuses to run at all when its
# GN modifier isn't present live. Tested on a throwaway duplicate so it
# doesn't disturb the real blueprint_obj used below.
dup_obj = blueprint_obj.copy()
dup_obj.data = blueprint_obj.data.copy()
bpy.context.collection.objects.link(dup_obj)
bpy.ops.object.select_all(action='DESELECT')
bpy.context.view_layer.objects.active = dup_obj
dup_obj.select_set(True)
bpy.ops.object.convert(target='MESH')
check(
    "Separate by Floor/Room: manual pre-apply test object no longer has a live GN modifier",
    not any(m.type == 'NODES' for m in dup_obj.modifiers),
)
try:
    result = bpy.ops.object.separate_level_by_floor()
except RuntimeError as exc:
    # bpy.ops.* raises RuntimeError from Python when the operator reports
    # an 'ERROR'-level message and cancels, rather than just returning
    # {'CANCELLED'} the way a plain WARNING/INFO cancellation would.
    result = {'CANCELLED'}
    check(
        "Separate by Floor/Room: the refusal's error message explains why (modifier missing / already applied)",
        "Geometry Nodes modifier" in str(exc),
        str(exc),
    )
check(
    "Separate by Floor/Room: refuses to run on an object whose GN modifier was already applied, instead of silently producing empty material slots",
    result == {'CANCELLED'},
    str(result),
)
bpy.data.objects.remove(dup_obj, do_unlink=True)
bpy.ops.object.select_all(action='DESELECT')
bpy.context.view_layer.objects.active = blueprint_obj
blueprint_obj.select_set(True)

result = bpy.ops.object.separate_level_by_floor()
check("Separate by Floor/Room: operator FINISHED", result == {'FINISHED'}, str(result))

split_objs = [o for o in bpy.data.objects if o.name.startswith(addon.BLUEPRINT_OBJECT_NAME + "_Floor")]
room_objs = [o for o in split_objs if "_Room" in o.name]
corridor_objs = [o for o in split_objs if o.name.endswith("_Corridors")]
ceiling_objs = [o for o in split_objs if o.name.endswith("_Ceilings")]
check(
    "Separate by Floor/Room: produced per-room and per-floor-corridor objects",
    len(room_objs) > 0 and len(corridor_objs) > 0,
    f"rooms={len(room_objs)} corridors={len(corridor_objs)}",
)
# Regression check for the ceiling-fragmentation bug found right after the
# reroute-to-Corridors fix above: this scenario has Add Ceiling on, so every
# room should have contributed a ceiling face into a dedicated per-floor
# Ceilings object instead of making the room itself look "fragmented".
check(
    "Separate by Floor/Room: Add Ceiling is on in this scenario, so Ceilings objects were produced",
    len(ceiling_objs) > 0,
    f"ceiling_objs={len(ceiling_objs)}",
)
check(
    "Separate by Floor/Room: rooms weren't swept into Corridors just because Add Ceiling made them look fragmented",
    len(room_objs) >= scene.wfc_height,
    f"room_objs={len(room_objs)} across {scene.wfc_height} floors",
)

floor_indices_seen = {int(o.name.split("_Floor")[1].split("_")[0]) for o in split_objs}
check(
    "Separate by Floor/Room: every logical floor represented",
    floor_indices_seen == set(range(scene.wfc_height)),
    f"floors seen={sorted(floor_indices_seen)} expected 0..{scene.wfc_height - 1}",
)

# Regression check: _mesh_from_faces() only copies the material(s) a split
# object's own faces actually use, in a freshly compacted slot list (not
# the WHOLE source material list, which every earlier version copied in
# full -- a Room object only ever needs one room material, but used to
# inherit every OTHER room's color too, plus every floor-level/entrance/
# exit slot, commonly 30-50+ entries for a real level). Confirms every
# split object's slot count matches the number of distinct materials its
# own faces actually reference -- no leftover unused slots.
slot_count_mismatches = [
    o.name for o in room_objs + corridor_objs + ceiling_objs
    if len(o.data.materials) != len({p.material_index for p in o.data.polygons})
]
check(
    "Separate by Floor/Room: split objects' material slot list is compacted to only what their faces use",
    len(slot_count_mismatches) == 0,
    f"mismatched objects: {slot_count_mismatches}",
)
sample_room = room_objs[0]
sample_poly = sample_room.data.polygons[0]
sample_mat = sample_room.data.materials[sample_poly.material_index]
check(
    "Separate by Floor/Room: a room object's face resolves to a real room-pool material specifically, not a floor-level default",
    sample_mat is not None and sample_mat.name.startswith("LA_Room_"),
    f"material_index={sample_poly.material_index} resolves to {sample_mat.name if sample_mat else None}",
)

# Regression check for a real bug found from user feedback: "we get
# Procedural_Level_Blueprint_Floor2_Room04 but material field is empty on
# this object, material should be LA_Room_0004" -- because the FULL source
# material list used to be copied onto every split object, Blender's
# Properties > Material tab's "Material" field (always the OBJECT's active
# slot, index 0 by default, never touched by this operator) showed
# whatever slot 0 of that full list happened to be (a floor-level color)
# instead of the room's own material, even though the room's faces
# rendered with the correct color. With the slot list compacted to just
# what a room's own faces use, its default active slot is that room's own
# material.
check(
    "Separate by Floor/Room: a room object's default active material slot is its own real room material, not a leftover default",
    all(o.active_material is not None and o.active_material.name.startswith("LA_Room_") for o in room_objs),
    f"active materials: {[(o.name, o.active_material.name if o.active_material else None) for o in room_objs]}",
)

# Regression check for a real bug found from user feedback ("floors are
# still only distinct when in random"): mesh.materials.clear() -- used just
# above to rebuild the evaluated mesh's material slot list -- silently
# resets EVERY polygon's material_index to 0 as a side effect, before any
# per-room splitting even runs. Re-appending the same materials afterward
# does not restore it; that per-face data is already gone. The check above
# alone couldn't catch this: room_objs[0] happening to read material_index
# 0 (a floor-level material) is indistinguishable from a genuinely
# floor-colored room UNLESS a second, different room is also checked and
# found to resolve to the exact same material -- which is what actually
# happened (every room pointed at slot 0 uniformly) until this was fixed
# by saving material_index before clearing the slot list and restoring it
# after.
room_face_materials = {o.name: o.data.materials[o.data.polygons[0].material_index].name for o in room_objs}
check(
    "Separate by Floor/Room: different rooms actually resolve to different materials, not all the same one",
    len(set(room_face_materials.values())) > 1,
    f"per-room materials: {room_face_materials}",
)

# Regression check: _mesh_from_faces() didn't carry the UV map over at all
# (from_pydata never does), so a split object had no UV map -- Solid
# Shading's "Texture" color mode showed nothing useful on it even though
# the underlying material/color data was completely correct.
check(
    "Separate by Floor/Room: split objects kept their UV map, every loop covered",
    all(
        len(o.data.uv_layers) > 0 and len(o.data.uv_layers[0].data) == len(o.data.loops)
        for o in room_objs + corridor_objs
    ),
    f"uv_layers per object: {[(o.name, list(o.data.uv_layers.keys())) for o in room_objs + corridor_objs if not o.data.uv_layers]}",
)

# Attribute-based alternative to the material-slot coloring above: a
# "viewport_color" Color Attribute (_add_viewport_color_attribute), read
# directly by Solid Shading's "Attribute" color mode with no dependency on
# UV data or material_index at all. Same two-room-comparison shape as the
# material check above -- checking only one room's color can't distinguish
# "genuinely working" from "every room happens to read the same color".
color_uncovered_split = [
    o.name for o in room_objs + corridor_objs
    if "viewport_color" not in o.data.color_attributes
    or len(o.data.color_attributes["viewport_color"].data) != len(o.data.loops)
]
check(
    "Separate by Floor/Room: split objects have a viewport_color attribute, every loop covered",
    len(color_uncovered_split) == 0,
    f"uncovered={color_uncovered_split}",
)
check(
    "Separate by Floor/Room: split objects' viewport_color is the active color attribute",
    all(o.data.color_attributes.active_color_name == "viewport_color" for o in room_objs + corridor_objs),
)
room_face_colors = {
    o.name: tuple(round(c, 3) for c in o.data.color_attributes["viewport_color"].data[0].color)
    for o in room_objs
}
check(
    "Separate by Floor/Room: different rooms' viewport_color attribute actually differs, not all the same one",
    len(set(room_face_colors.values())) > 1,
    f"per-room viewport_color: {room_face_colors}",
)

# Regression check for a second real bug found right after the first fix
# above: a room-based stairwell's entry/exit landing tiles share one
# room_id but sit on opposite ends of the stair itself (a separate tile_id,
# not floor), so they share no vertex with each other -- without the
# reroute-to-Corridors logic, that room_id would become one Room object
# made of two disconnected single-tile islands. Confirms no Room object
# here is ever fragmented, whatever caused it.
fragmented_rooms = [
    o for o in room_objs
    if len(addon._face_connected_components(o.data, list(range(len(o.data.polygons))))) > 1
]
check(
    "Separate by Floor/Room: no Room object is fragmented into disconnected pieces",
    len(fragmented_rooms) == 0,
    f"fragmented: {[o.name for o in fragmented_rooms]}",
)

split_top_collection = bpy.data.collections.get(addon.BLUEPRINT_SPLIT_COLLECTION_NAME)
check("Separate by Floor/Room: split collection tree created", split_top_collection is not None)
if split_top_collection:
    check(
        "Separate by Floor/Room: one sub-collection per floor",
        len(split_top_collection.children) == scene.wfc_height,
        f"count={len(split_top_collection.children)}",
    )
    for floor_collection in split_top_collection.children:
        has_rooms = any(c.name.endswith("- Rooms") for c in floor_collection.children)
        has_corridors = any(c.name.endswith("- Corridors") for c in floor_collection.children)
        has_ceilings = any(c.name.endswith("- Ceilings") for c in floor_collection.children)
        check(
            f"Separate by Floor/Room: {floor_collection.name} has Rooms + Corridors + Ceilings sub-collections",
            has_rooms and has_corridors and has_ceilings,
        )

# Regression check for a real crash found from user feedback, running the
# now-recommended direct workflow (regenerate, then Separate by Floor/Room
# with no manual Apply Modifier): Blender moves the outliner's ACTIVE
# collection to the last one an operator run created/linked into -- so
# after one Separate by Floor/Room run, re-running it with the active
# collection still sitting inside last time's own nested "Floor 0 - Rooms"
# tried to re-link the (found-by-name, from the first run) top-level
# "Procedural Level Blueprint (Split)" collection as a child of its own
# descendant. Blender raises RuntimeError for that. Reproduces it exactly:
# point the active collection at a real leftover sub-collection from the
# split above, regenerate the blueprint fresh, and run the operator again.
def _find_layer_collection(layer_collection, name):
    if layer_collection.collection.name == name:
        return layer_collection
    for child in layer_collection.children:
        found = _find_layer_collection(child, name)
        if found is not None:
            return found
    return None

if split_top_collection is not None:
    nested_name = next(
        (c.name for fc in split_top_collection.children for c in fc.children if c.name.endswith("- Rooms")),
        None,
    )
    if nested_name is not None:
        target_layer_collection = _find_layer_collection(
            bpy.context.view_layer.layer_collection, nested_name
        )
        if target_layer_collection is not None:
            bpy.context.view_layer.active_layer_collection = target_layer_collection
            result = bpy.ops.object.generate_game_blueprint()
            check("Cyclic-collection repro: Blueprint regenerate FINISHED", result == {'FINISHED'}, str(result))
            blueprint_obj = bpy.data.objects.get(addon.BLUEPRINT_OBJECT_NAME)
            bpy.ops.object.select_all(action='DESELECT')
            bpy.context.view_layer.objects.active = blueprint_obj
            blueprint_obj.select_set(True)
            try:
                result = bpy.ops.object.separate_level_by_floor()
                crash = None
            except RuntimeError as exc:
                result = {'CANCELLED'}
                crash = exc
            check(
                "Separate by Floor/Room: running it again with the active collection left inside "
                "a previous run's nested tree doesn't crash",
                crash is None and result == {'FINISHED'},
                f"result={result} crash={crash}",
            )
            # Restore a normal active collection for anything after this.
            bpy.context.view_layer.active_layer_collection = bpy.context.view_layer.layer_collection
