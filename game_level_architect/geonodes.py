"""Geometry Nodes modifier for the blueprint."""

import bpy

from .common import TILE_ENTRANCE, TILE_EXIT, _set_input, _set_prop


# ==============================================================================
# 2. AUTOMATIC GEOMETRY NODES GENERATOR
# ==============================================================================
# Design notes:
#   - Tile selection is built as a chain of Compare(==) -> Switch nodes rather
#     than a single Index Switch. Index Switch's Python item-collection API has
#     changed across Blender versions; a Compare/Switch chain uses socket names
#     that have been stable since GN's introduction, which matters more for a
#     "production-ready" addon than saving four nodes.
#   - "Isometric Mode", "Color Rooms/Corridors", "Floor Thickness" and "Merge
#     Distance" are all exposed as inputs *on the node group itself* (not
#     baked in at generation time), so users can tweak them live on the
#     modifier without regenerating the level.
#   - Rooms vs. corridors are told apart with real MATERIAL SLOTS driven by
#     Set Material Index, not a color-attribute multiply -- an earlier
#     approach relied on a point-domain attribute surviving Instance On
#     Points -> Realize Instances -> a shader Attribute node, which turned
#     out fragile (and invisible in Solid viewport shading regardless, since
#     Solid shading's default "Material" color mode reads each material's
#     flat Viewport Display color, not its node tree). Material slots read
#     correctly under both Solid and rendered shading.
def create_geometry_nodes_modifier(
    obj, iso_mode_default, materials,
    tile_size=4.0, level_height=4.0, color_rooms_default=False, floor_thickness_default=0.0,
    add_ceiling_default=False, ceiling_thickness_default=0.1,
    floor_level_count=1, entrance_material_index=None, exit_material_index=None,
):
    """materials[0 : floor_level_count] are corridor/structure slots, one
    per floor-level ramp position (and for rooms when the Color
    Rooms/Corridors toggle is off) -- floor_level_count=1 reproduces the
    original single-shared-corridor-slot behavior exactly, since a cell's
    level index MOD 1 is always 0. materials[floor_level_count:] are room
    slots -- either a single shared "room" tint, or one material per room
    for a distinct color per room; either way the GN graph clamps a room's
    computed index to the last available slot, so any length >= 1 works.
    entrance_material_index/exit_material_index, if given, override every
    other rule for entrance/exit cells -- those two markers should always
    read as themselves regardless of level or room."""
    for mod in list(obj.modifiers):
        if mod.type == 'NODES' and mod.name == "GN_Game_Renderer":
            old_group = mod.node_group
            obj.modifiers.remove(mod)
            if old_group is not None and old_group.users == 0:
                bpy.data.node_groups.remove(old_group)

    mod = obj.modifiers.new(name="GN_Game_Renderer", type='NODES')

    # modifiers.new() does NOT auto-create a node group when called from
    # Python (only the UI's "New" button does, via its own operator) -- build
    # one explicitly and give it the Geometry in/out sockets every GN modifier
    # needs.
    #
    # Deliberately NOT assigning `mod.node_group = node_group` yet: doing so
    # before every interface socket (and its default_value) exists syncs the
    # modifier's own per-input storage to each socket type's built-in zero
    # value (False / 0.0) at assignment time -- a LATER `.default_value`
    # write on the interface only updates the node group's own stored
    # default (relevant for a future/different modifier instance), it does
    # NOT retroactively re-sync THIS already-linked modifier's stored
    # override. Concretely: Color Rooms/Corridors defaults to True in the
    # UI, but every freshly-generated level silently rendered with it OFF
    # regardless, because the modifier's own Socket_3 override got stuck at
    # Blender's built-in False the moment it was created -- confirmed by
    # reading `mod.properties.inputs.Socket_3.value` directly (False) even
    # though `node_group.interface.items_tree` showed the intended True.
    # Assigning `mod.node_group` only once every socket exists with its real
    # default already set sidesteps the whole class of bug, for every
    # current and future GN input, not just this one.
    node_group = bpy.data.node_groups.new(name="GN_Game_Renderer_Tree", type='GeometryNodeTree')
    node_group.interface.new_socket(name="Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    node_group.interface.new_socket(name="Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')

    obj.data.materials.clear()
    for m in materials:
        obj.data.materials.append(m)
    max_material_index = max(len(materials) - 1, 0)

    iso_socket = node_group.interface.new_socket(
        name="Isometric Mode", in_out='INPUT', socket_type='NodeSocketBool'
    )
    iso_socket.default_value = iso_mode_default

    color_rooms_socket = node_group.interface.new_socket(
        name="Color Rooms/Corridors", in_out='INPUT', socket_type='NodeSocketBool'
    )
    color_rooms_socket.default_value = color_rooms_default

    floor_thickness_socket = node_group.interface.new_socket(
        name="Floor Thickness", in_out='INPUT', socket_type='NodeSocketFloat'
    )
    floor_thickness_socket.default_value = floor_thickness_default
    _set_prop(floor_thickness_socket, 'min_value', 0.0)
    _set_prop(floor_thickness_socket, 'max_value', 0.5)

    # A zero-thickness floor cube degenerates into two coincident faces
    # (its top and bottom collapse onto the same plane) -- Merge Distance
    # welds those, and also welds ordinary seams between adjacent tiles.
    # 0.001m is tight enough for the exactly-coincident zero-thickness case;
    # 0.01m has slack for normal floating-point tile-boundary gaps.
    merge_distance_default = 0.009 if floor_thickness_default <= 0.0 else 0.01
    merge_distance_socket = node_group.interface.new_socket(
        name="Merge Distance", in_out='INPUT', socket_type='NodeSocketFloat'
    )
    merge_distance_socket.default_value = merge_distance_default
    _set_prop(merge_distance_socket, 'min_value', 0.0)
    _set_prop(merge_distance_socket, 'max_value', 0.1)

    # Ceiling: same cube-instanced-per-point idea as the floor, flipped to
    # sit at the TOP of this point's level band instead of the bottom --
    # see step 3b below. Off by default (Add Ceiling = False), since the
    # open-top "dollhouse" view is what every level generated before this
    # existed looked like; Isometric Mode's existing top-slice cull (step
    # 5) already strips anything in this band, so turning Isometric Mode
    # on hides the ceiling automatically with no extra wiring needed.
    add_ceiling_socket = node_group.interface.new_socket(
        name="Add Ceiling", in_out='INPUT', socket_type='NodeSocketBool'
    )
    add_ceiling_socket.default_value = add_ceiling_default

    ceiling_thickness_socket = node_group.interface.new_socket(
        name="Ceiling Thickness", in_out='INPUT', socket_type='NodeSocketFloat'
    )
    ceiling_thickness_socket.default_value = ceiling_thickness_default
    _set_prop(ceiling_thickness_socket, 'min_value', 0.0)
    _set_prop(ceiling_thickness_socket, 'max_value', 0.5)

    links = node_group.links
    nodes = node_group.nodes

    input_node = nodes.new(type="NodeGroupInput")
    input_node.location = (-800, 0)
    output_node = nodes.new(type="NodeGroupOutput")
    output_node.location = (1500, 0)

    # 1. Pull the Python-authored point attributes back into the graph.
    attr_id = nodes.new(type="GeometryNodeInputNamedAttribute")
    attr_id.data_type = 'INT'
    _set_input(attr_id, 'Name', "tile_id")
    attr_id.location = (-800, 300)

    attr_rot = nodes.new(type="GeometryNodeInputNamedAttribute")
    attr_rot.data_type = 'FLOAT'
    _set_input(attr_rot, 'Name', "tile_rotation")
    attr_rot.location = (-800, 100)

    attr_opening = nodes.new(type="GeometryNodeInputNamedAttribute")
    attr_opening.data_type = 'BOOLEAN'
    _set_input(attr_opening, 'Name', "floor_opening")
    attr_opening.location = (-800, -60)

    not_opening = nodes.new(type="FunctionNodeBooleanMath")
    _set_prop(not_opening, 'operation', 'NOT')
    not_opening.location = (-620, -60)
    attr_no_floor = nodes.new(type="GeometryNodeInputNamedAttribute")
    attr_no_floor.data_type = 'BOOLEAN'
    _set_input(attr_no_floor, 'Name', "no_floor")
    attr_no_floor.location = (-980, -60)
    floor_hidden = nodes.new(type="FunctionNodeBooleanMath")
    _set_prop(floor_hidden, 'operation', 'OR')
    floor_hidden.location = (-800, -220)
    links.new(attr_opening.outputs['Attribute'], floor_hidden.inputs[0])
    links.new(attr_no_floor.outputs['Attribute'], floor_hidden.inputs[1])
    links.new(floor_hidden.outputs['Boolean'], not_opening.inputs[0])

    # ceiling_opening (baked in Python as "does the point directly above
    # mine have floor_opening set") -- skipped the same way floor_opening
    # skips a floor cube, so a stairwell hole stays open from above too
    # instead of Add Ceiling silently sealing it shut.
    attr_ceiling_opening = nodes.new(type="GeometryNodeInputNamedAttribute")
    attr_ceiling_opening.data_type = 'BOOLEAN'
    _set_input(attr_ceiling_opening, 'Name', "ceiling_opening")
    attr_ceiling_opening.location = (-800, -140)

    not_ceiling_opening = nodes.new(type="FunctionNodeBooleanMath")
    _set_prop(not_ceiling_opening, 'operation', 'NOT')
    not_ceiling_opening.location = (-620, -140)
    links.new(attr_ceiling_opening.outputs['Attribute'], not_ceiling_opening.inputs[0])

    ceiling_select_and = nodes.new(type="FunctionNodeBooleanMath")
    _set_prop(ceiling_select_and, 'operation', 'AND')
    ceiling_select_and.location = (-440, -140)
    links.new(input_node.outputs['Add Ceiling'], ceiling_select_and.inputs[0])
    links.new(not_ceiling_opening.outputs['Boolean'], ceiling_select_and.inputs[1])

    # 2. Master Tile primitives, sized off the single tile_size parameter so
    #    the whole kit stays proportional at any scale. Pivots are offset so
    #    each primitive sits correctly on the point it is instanced onto.
    marker_size = tile_size * 0.25
    marker_height = level_height * 0.625

    # Floor is a cube whose Z size is the live "Floor Thickness" input --
    # clamped to never fall below ~3x the live Merge Distance (below), so
    # top and bottom can NEVER land within welding range of each other, no
    # matter how thin Floor Thickness or how generous Merge Distance is set.
    # An exact 0.0 (or anything close enough to 0 relative to Merge
    # Distance) used to make the cube's top and bottom faces fully
    # coincident -- Merge Distance then welds ALL their vertices together,
    # and Blender's own de-duplication of the resulting fully-overlapping
    # faces silently kept only ONE of the two (confirmed: consistently the
    # downward-facing one, never the upward one) instead of the intended
    # "still reads as flat, but correctly two-sided" result the comment
    # above used to promise. That produced a floor that renders fine with
    # backface culling off (Blender's default) but reads as completely
    # transparent from directly above with it on -- confirmed directly: at
    # Floor Thickness 0.0, ALL 684 floor faces in one stress-tested level
    # pointed -Z, none pointing +Z. The clamped thickness below is still
    # visually flat at any normal viewing distance (a few centimeters at
    # most, tile sizes are meters), but keeps both faces distinct through
    # the merge, so both survive with their correct, independent winding --
    # exactly like the already-verified nonzero-thickness case. The pivot
    # (below) is offset so the floor's TOP surface stays flush with the
    # point either way, matching where the wall/stair/marker primitives
    # start.
    min_floor_thickness_math = nodes.new(type="ShaderNodeMath")
    _set_prop(min_floor_thickness_math, 'operation', 'MULTIPLY')
    min_floor_thickness_math.location = (-860, 500)
    links.new(input_node.outputs['Merge Distance'], min_floor_thickness_math.inputs[0])
    min_floor_thickness_math.inputs[1].default_value = 3.0

    clamped_floor_thickness_math = nodes.new(type="ShaderNodeMath")
    _set_prop(clamped_floor_thickness_math, 'operation', 'MAXIMUM')
    clamped_floor_thickness_math.location = (-780, 500)
    links.new(input_node.outputs['Floor Thickness'], clamped_floor_thickness_math.inputs[0])
    links.new(min_floor_thickness_math.outputs['Value'], clamped_floor_thickness_math.inputs[1])

    floor_size_combine = nodes.new(type="ShaderNodeCombineXYZ")
    floor_size_combine.location = (-680, 560)
    _set_input(floor_size_combine, 'X', tile_size)
    _set_input(floor_size_combine, 'Y', tile_size)
    links.new(clamped_floor_thickness_math.outputs['Value'], floor_size_combine.inputs['Z'])

    cube_floor = nodes.new(type="GeometryNodeMeshCube")
    cube_floor.location = (-500, 560)
    links.new(floor_size_combine.outputs['Vector'], cube_floor.inputs['Size'])

    floor_drop_math = nodes.new(type="ShaderNodeMath")
    _set_prop(floor_drop_math, 'operation', 'MULTIPLY')
    floor_drop_math.location = (-680, 440)
    links.new(clamped_floor_thickness_math.outputs['Value'], floor_drop_math.inputs[0])
    floor_drop_math.inputs[1].default_value = -0.5

    floor_translate_combine = nodes.new(type="ShaderNodeCombineXYZ")
    floor_translate_combine.location = (-500, 440)
    links.new(floor_drop_math.outputs['Value'], floor_translate_combine.inputs['Z'])

    transform_floor = nodes.new(type="GeometryNodeTransform")
    transform_floor.location = (-260, 500)
    links.new(cube_floor.outputs['Mesh'], transform_floor.inputs['Geometry'])
    links.new(floor_translate_combine.outputs['Vector'], transform_floor.inputs['Translation'])

    # Ceiling mirrors the floor exactly, just flipped: sized off "Ceiling
    # Thickness" instead of "Floor Thickness" (same clamp-against-Merge-
    # Distance treatment as the floor above, for the identical reason -- a
    # truly coincident top/bottom pair gets welded together and Blender
    # keeps only one of the two resulting duplicate faces, so an exact 0.0
    # Ceiling Thickness would risk the same "half the ceiling faces wound
    # backwards" bug the floor had), and its pivot is offset so its BOTTOM
    # surface sits at local Z = level_height -- i.e. flush with the FLOOR
    # of the point directly above (one whole level_height up, matching the
    # "z mod level_height" frame Isometric Mode's cull step already uses),
    # so multi-story levels get a seamless ceiling/floor sandwich between
    # stories with no extra per-point math needed.
    min_ceiling_thickness_math = nodes.new(type="ShaderNodeMath")
    _set_prop(min_ceiling_thickness_math, 'operation', 'MULTIPLY')
    min_ceiling_thickness_math.location = (-860, 700)
    links.new(input_node.outputs['Merge Distance'], min_ceiling_thickness_math.inputs[0])
    min_ceiling_thickness_math.inputs[1].default_value = 3.0

    clamped_ceiling_thickness_math = nodes.new(type="ShaderNodeMath")
    _set_prop(clamped_ceiling_thickness_math, 'operation', 'MAXIMUM')
    clamped_ceiling_thickness_math.location = (-780, 700)
    links.new(input_node.outputs['Ceiling Thickness'], clamped_ceiling_thickness_math.inputs[0])
    links.new(min_ceiling_thickness_math.outputs['Value'], clamped_ceiling_thickness_math.inputs[1])

    ceiling_size_combine = nodes.new(type="ShaderNodeCombineXYZ")
    ceiling_size_combine.location = (-680, 700)
    _set_input(ceiling_size_combine, 'X', tile_size)
    _set_input(ceiling_size_combine, 'Y', tile_size)
    links.new(clamped_ceiling_thickness_math.outputs['Value'], ceiling_size_combine.inputs['Z'])

    cube_ceiling = nodes.new(type="GeometryNodeMeshCube")
    cube_ceiling.location = (-500, 700)
    links.new(ceiling_size_combine.outputs['Vector'], cube_ceiling.inputs['Size'])

    ceiling_half_math = nodes.new(type="ShaderNodeMath")
    _set_prop(ceiling_half_math, 'operation', 'MULTIPLY')
    ceiling_half_math.location = (-680, 640)
    links.new(clamped_ceiling_thickness_math.outputs['Value'], ceiling_half_math.inputs[0])
    ceiling_half_math.inputs[1].default_value = 0.5

    ceiling_lift_math = nodes.new(type="ShaderNodeMath")
    _set_prop(ceiling_lift_math, 'operation', 'SUBTRACT')
    ceiling_lift_math.location = (-560, 640)
    ceiling_lift_math.inputs[0].default_value = level_height
    links.new(ceiling_half_math.outputs['Value'], ceiling_lift_math.inputs[1])

    ceiling_translate_combine = nodes.new(type="ShaderNodeCombineXYZ")
    ceiling_translate_combine.location = (-500, 640)
    links.new(ceiling_lift_math.outputs['Value'], ceiling_translate_combine.inputs['Z'])

    transform_ceiling = nodes.new(type="GeometryNodeTransform")
    transform_ceiling.location = (-260, 640)
    links.new(cube_ceiling.outputs['Mesh'], transform_ceiling.inputs['Geometry'])
    links.new(ceiling_translate_combine.outputs['Vector'], transform_ceiling.inputs['Translation'])

    # Entrance/Exit get a distinct low beacon marker instead of reusing the
    # wall mesh, so playtesters can actually see them from a distance.
    cube_marker = nodes.new(type="GeometryNodeMeshCube")
    cube_marker.location = (-500, -40)
    _set_input(cube_marker, 'Size', (marker_size, marker_size, marker_height))
    transform_marker = nodes.new(type="GeometryNodeTransform")
    transform_marker.location = (-260, -40)
    _set_input(transform_marker, 'Translation', (0.0, 0.0, marker_height / 2.0))
    links.new(cube_marker.outputs['Mesh'], transform_marker.inputs['Geometry'])

    # 3. Tile-select chain: default to Floor, then override per tile_id.
    def compare_id(value):
        cmp_node = nodes.new(type="FunctionNodeCompare")
        cmp_node.data_type = 'INT'
        cmp_node.operation = 'EQUAL'
        cmp_node.location = (-40, -200 - 60 * value)
        links.new(attr_id.outputs['Attribute'], cmp_node.inputs['A'])
        _set_input(cmp_node, 'B', value)
        return cmp_node

    def switch_geo(condition_socket, false_geo, true_geo, y):
        sw = nodes.new(type="GeometryNodeSwitch")
        sw.input_type = 'GEOMETRY'
        sw.location = (160, y)
        links.new(condition_socket, sw.inputs[0])       # Switch
        links.new(false_geo, sw.inputs[1])              # False
        links.new(true_geo, sw.inputs[2])                # True
        return sw.outputs[0]

    result = transform_floor.outputs['Geometry']  # covers TILE_FLOOR
    entrance_cmp = compare_id(TILE_ENTRANCE)
    exit_cmp = compare_id(TILE_EXIT)
    result = switch_geo(entrance_cmp.outputs['Result'], result, transform_marker.outputs['Geometry'], 380)
    result = switch_geo(exit_cmp.outputs['Result'], result, transform_marker.outputs['Geometry'], 320)

    # 4. Instancing engine: one primitive per point, rotated about local Z.
    combine_rot = nodes.new(type="ShaderNodeCombineXYZ")
    combine_rot.location = (160, -400)
    links.new(attr_rot.outputs['Attribute'], combine_rot.inputs['Z'])

    instance_node = nodes.new(type="GeometryNodeInstanceOnPoints")
    instance_node.location = (420, 0)
    links.new(input_node.outputs['Geometry'], instance_node.inputs['Points'])
    links.new(not_opening.outputs['Boolean'], instance_node.inputs['Selection'])  # skip stairwell openings
    links.new(result, instance_node.inputs['Instance'])
    links.new(combine_rot.outputs['Vector'], instance_node.inputs['Rotation'])

    realize_node = nodes.new(type="GeometryNodeRealizeInstances")
    realize_node.location = (620, 0)
    links.new(instance_node.outputs['Instances'], realize_node.inputs['Geometry'])

    # Ceiling gets its own Instance on Points, straight off the ORIGINAL
    # point cloud (not the tile_id-selected `result` chain above, since
    # every point is eligible for a ceiling regardless of which floor/wall
    # primitive it also got) -- gated entirely by ceiling_select_and, so
    # when Add Ceiling is off no ceiling geometry is created at all.
    ceiling_instance_node = nodes.new(type="GeometryNodeInstanceOnPoints")
    ceiling_instance_node.location = (420, -560)
    links.new(input_node.outputs['Geometry'], ceiling_instance_node.inputs['Points'])
    links.new(ceiling_select_and.outputs['Boolean'], ceiling_instance_node.inputs['Selection'])
    links.new(transform_ceiling.outputs['Geometry'], ceiling_instance_node.inputs['Instance'])

    ceiling_realize_node = nodes.new(type="GeometryNodeRealizeInstances")
    ceiling_realize_node.location = (620, -560)
    links.new(ceiling_instance_node.outputs['Instances'], ceiling_realize_node.inputs['Geometry'])

    # Isometric Mode: strip the top slice of the CEILING (only) so a
    # top-down camera can see into the rooms below, on every story at once
    # (modulo against level height, not a single global Z threshold).
    # Deliberately scoped to ceiling alone, applied BEFORE the floor+
    # ceiling join below -- walls used to live in this same graph and get
    # culled here too (hence "top slice of every level's walls" in this
    # step's original design), but they were split out into their own
    # separately-baked object (_build_wall_mesh) at some point and this
    # cull was never re-scoped to match. Left applying to the WHOLE
    # post-join geometry, it also culled FLOOR -- invisible for an
    # ordinary flat floor tile sitting at the very bottom of its band, but
    # a room shifted down by continuous elevation (Elevation Chance/Split
    # Level Chance) can land close enough to a sub-level boundary that a
    # small negative offset wraps the modulo around to just under the TOP
    # of the previous band, landing inside the cull zone -- confirmed
    # directly: an elevated room's entire floor (all 30 of its points)
    # silently deleted this way, visible as both "missing floor tiles"
    # under an elevated area and a round room's floor disc reading as
    # floating on nothing once its own supporting blocky floor vanished
    # underneath it. Floor should never be culled anyway -- the whole
    # point of Isometric Mode is seeing INTO the room, not through the
    # thing you're trying to look at.
    ceiling_band = level_height * 0.95  # local Z within a level above which ceiling geometry is culled

    ceiling_pos_node = nodes.new(type="GeometryNodeInputPosition")
    ceiling_pos_node.location = (620, -700)
    ceiling_sep_xyz = nodes.new(type="ShaderNodeSeparateXYZ")
    ceiling_sep_xyz.location = (620, -780)
    links.new(ceiling_pos_node.outputs['Position'], ceiling_sep_xyz.inputs['Vector'])

    ceiling_mod_z = nodes.new(type="ShaderNodeMath")
    _set_prop(ceiling_mod_z, 'operation', 'MODULO')
    ceiling_mod_z.location = (620, -860)
    links.new(ceiling_sep_xyz.outputs['Z'], ceiling_mod_z.inputs[0])
    ceiling_mod_z.inputs[1].default_value = level_height

    ceiling_compare_band = nodes.new(type="FunctionNodeCompare")
    ceiling_compare_band.data_type = 'FLOAT'
    ceiling_compare_band.operation = 'GREATER_THAN'
    ceiling_compare_band.location = (780, -860)
    links.new(ceiling_mod_z.outputs['Value'], ceiling_compare_band.inputs['A'])
    _set_input(ceiling_compare_band, 'B', ceiling_band)

    ceiling_delete_geom = nodes.new(type="GeometryNodeDeleteGeometry")
    ceiling_delete_geom.location = (780, -700)
    _set_prop(ceiling_delete_geom, 'domain', 'FACE')
    _set_prop(ceiling_delete_geom, 'mode', 'ALL')
    links.new(ceiling_realize_node.outputs['Geometry'], ceiling_delete_geom.inputs['Geometry'])
    links.new(ceiling_compare_band.outputs['Result'], ceiling_delete_geom.inputs['Selection'])

    # Live toggle: pick full ceiling or the top-slice-culled variant --
    # floor+markers (realize_node, below) never pass through this switch
    # at all, so Isometric Mode can no longer touch floor geometry.
    iso_switch = nodes.new(type="GeometryNodeSwitch")
    iso_switch.input_type = 'GEOMETRY'
    iso_switch.location = (940, -560)
    links.new(input_node.outputs['Isometric Mode'], iso_switch.inputs[0])
    links.new(ceiling_realize_node.outputs['Geometry'], iso_switch.inputs[1])  # False -> untouched
    links.new(ceiling_delete_geom.outputs['Geometry'], iso_switch.inputs[2])   # True  -> culled

    join_geo = nodes.new(type="GeometryNodeJoinGeometry")
    join_geo.location = (1100, -280)
    links.new(realize_node.outputs['Geometry'], join_geo.inputs['Geometry'])
    links.new(iso_switch.outputs[0], join_geo.inputs['Geometry'])

    # Snapshot room_id/logical_floor/level_z to FACE domain BEFORE the merge
    # below welds boundary vertices together. These are still POINT-domain
    # here, one clean value per point broadcast uniformly across its own
    # cube instance's corners -- unambiguous, since merging hasn't happened
    # yet. Merge By Distance welds a shared corner between TWO DIFFERENT
    # tiles' cubes (e.g. a room and its neighboring corridor, or two
    # adjacent rooms) into ONE vertex, and for a non-blendable INT
    # attribute it keeps only one of the colliding source values -- reading
    # room_id/level_z per-vertex AFTER that point (as both the material
    # Color Rooms/Corridors switch below and Separate-by-Floor/Room's
    # Python-side per-face read do) can silently pick up a face's
    # NEIGHBOR's value instead of its own. Confirmed directly: 484/1402
    # faces (35%) in one stress-tested level had inconsistent room_id
    # across their own 4 corner vertices post-merge, e.g. one single quad
    # face reading [9, 6, 4, 9] -- three different rooms' worth of corner
    # data on what should be one room's own floor tile. Storing each
    # attribute as FACE domain here captures the correct value once, before
    # any welding can contaminate it; the SAME-named GeometryNodeInputNamed
    # Attribute reads further down the graph (and Python's
    # _read_polygon_values, which already prefers the FACE-domain branch
    # when present) automatically pick up this protected value instead --
    # no other code needed to change for either consumer.
    pre_merge_geo = join_geo.outputs['Geometry']
    for snapshot_name in ("room_id", "logical_floor", "level_z"):
        snapshot_reader = nodes.new(type="GeometryNodeInputNamedAttribute")
        snapshot_reader.data_type = 'INT'
        snapshot_reader.location = (700, -360 - 60 * ("room_id", "logical_floor", "level_z").index(snapshot_name))
        _set_input(snapshot_reader, 'Name', snapshot_name)
        snapshot_store = nodes.new(type="GeometryNodeStoreNamedAttribute")
        snapshot_store.domain = 'FACE'
        snapshot_store.data_type = 'INT'
        snapshot_store.location = (
            860, -360 - 60 * ("room_id", "logical_floor", "level_z").index(snapshot_name)
        )
        _set_input(snapshot_store, 'Name', snapshot_name)
        links.new(pre_merge_geo, snapshot_store.inputs['Geometry'])
        links.new(snapshot_reader.outputs['Attribute'], snapshot_store.inputs['Value'])
        pre_merge_geo = snapshot_store.outputs['Geometry']

    # A UV map so Solid Shading's "Texture" color mode (a separate, simpler
    # display path from "Material" that samples an image directly instead
    # of reading a material's Viewport Display Color -- and unlike EEVEE,
    # has no Generated-coordinates fallback, so it shows nothing useful
    # without one) can actually display these materials' Image Texture.
    # Every Simple Viewport Colors swatch (Room1-18/Floor1-8/Wall0/Stairs/
    # Doors/Entrance/Exit .png) is a single flat color across the whole
    # image, so the exact UV value carried by a face genuinely doesn't
    # matter for correctness -- any coordinate samples the same pixel --
    # a constant (0.5, 0.5) for every corner is enough, no per-tile
    # mapping needed.
    uv_store = nodes.new(type="GeometryNodeStoreNamedAttribute")
    uv_store.domain = 'CORNER'
    uv_store.data_type = 'FLOAT2'
    uv_store.location = (700, -540)
    _set_input(uv_store, 'Name', "UVMap")
    links.new(pre_merge_geo, uv_store.inputs['Geometry'])
    _set_input(uv_store, 'Value', (0.5, 0.5, 0.0))
    pre_merge_geo = uv_store.outputs['Geometry']

    # Weld coincident/near-coincident verts -- required to clean up the
    # zero-thickness floor case, and generally good hygiene for the seams
    # between adjacent tile primitives (now including the ceiling's own
    # zero-thickness case, and the ceiling/floor seam between stories).
    merge_node = nodes.new(type="GeometryNodeMergeByDistance")
    merge_node.location = (1040, 0)
    links.new(pre_merge_geo, merge_node.inputs['Geometry'])
    links.new(input_node.outputs['Merge Distance'], merge_node.inputs['Distance'])

    # 6. Material index, three layers of priority:
    #      base:     corridor/structure slot = this cell's level index MOD
    #                floor_level_count (read from the "level_z" point
    #                attribute exported in Python, not re-derived via GN
    #                math -- floor_level_count=1 makes this always slot 0,
    #                reproducing the original single-corridor-slot behavior
    #                exactly, since anything MOD 1 is 0).
    #      room:     overrides the base slot when this cell belongs to a
    #                room (room_id >= 0) AND the live Color Rooms/Corridors
    #                toggle is on -- same "room_id" attribute read as
    #                before, just offset by floor_level_count instead of a
    #                fixed +1 now that the base layer can be more than one
    #                slot wide.
    #      entrance/exit: overrides everything else when given -- these two
    #                markers should always read as themselves regardless of
    #                level or room, reusing the SAME tile_id comparisons
    #                already computed for geometry selection above.
    attr_level_z = nodes.new(type="GeometryNodeInputNamedAttribute")
    attr_level_z.data_type = 'INT'
    _set_input(attr_level_z, 'Name', "level_z")
    attr_level_z.location = (1460, -520)

    level_slot_mod = nodes.new(type="ShaderNodeMath")
    _set_prop(level_slot_mod, 'operation', 'MODULO')
    level_slot_mod.location = (1620, -520)
    links.new(attr_level_z.outputs['Attribute'], level_slot_mod.inputs[0])
    level_slot_mod.inputs[1].default_value = float(floor_level_count)

    attr_room_id = nodes.new(type="GeometryNodeInputNamedAttribute")
    attr_room_id.data_type = 'INT'
    _set_input(attr_room_id, 'Name', "room_id")
    attr_room_id.location = (1460, -260)

    is_room = nodes.new(type="FunctionNodeCompare")
    is_room.data_type = 'INT'
    is_room.operation = 'GREATER_EQUAL'
    is_room.location = (1620, -260)
    links.new(attr_room_id.outputs['Attribute'], is_room.inputs['A'])
    _set_input(is_room, 'B', 0)

    room_slot_add = nodes.new(type="ShaderNodeMath")
    _set_prop(room_slot_add, 'operation', 'ADD')
    room_slot_add.location = (1620, -400)
    links.new(attr_room_id.outputs['Attribute'], room_slot_add.inputs[0])
    room_slot_add.inputs[1].default_value = float(floor_level_count)

    room_slot_clamp = nodes.new(type="ShaderNodeMath")
    _set_prop(room_slot_clamp, 'operation', 'MINIMUM')
    room_slot_clamp.location = (1780, -400)
    links.new(room_slot_add.outputs['Value'], room_slot_clamp.inputs[0])
    room_slot_clamp.inputs[1].default_value = float(max_material_index)

    show_rooms_and = nodes.new(type="FunctionNodeBooleanMath")
    _set_prop(show_rooms_and, 'operation', 'AND')
    show_rooms_and.location = (1780, -260)
    links.new(input_node.outputs['Color Rooms/Corridors'], show_rooms_and.inputs[0])
    links.new(is_room.outputs['Result'], show_rooms_and.inputs[1])

    material_index_switch = nodes.new(type="GeometryNodeSwitch")
    material_index_switch.input_type = 'INT'
    material_index_switch.location = (1940, -260)
    links.new(show_rooms_and.outputs['Boolean'], material_index_switch.inputs[0])
    links.new(level_slot_mod.outputs['Value'], material_index_switch.inputs[1])  # False -> level/corridor slot
    links.new(room_slot_clamp.outputs['Value'], material_index_switch.inputs[2])  # True -> room slot

    final_index_socket = material_index_switch.outputs[0]
    next_x = 2100

    if entrance_material_index is not None:
        entrance_index_switch = nodes.new(type="GeometryNodeSwitch")
        entrance_index_switch.input_type = 'INT'
        entrance_index_switch.location = (next_x, -260)
        links.new(entrance_cmp.outputs['Result'], entrance_index_switch.inputs[0])
        links.new(final_index_socket, entrance_index_switch.inputs[1])
        entrance_index_switch.inputs[2].default_value = entrance_material_index
        final_index_socket = entrance_index_switch.outputs[0]
        next_x += 160

    if exit_material_index is not None:
        exit_index_switch = nodes.new(type="GeometryNodeSwitch")
        exit_index_switch.input_type = 'INT'
        exit_index_switch.location = (next_x, -260)
        links.new(exit_cmp.outputs['Result'], exit_index_switch.inputs[0])
        links.new(final_index_socket, exit_index_switch.inputs[1])
        exit_index_switch.inputs[2].default_value = exit_material_index
        final_index_socket = exit_index_switch.outputs[0]
        next_x += 160

    set_material_index = nodes.new(type="GeometryNodeSetMaterialIndex")
    set_material_index.location = (next_x, 0)
    links.new(merge_node.outputs['Geometry'], set_material_index.inputs['Geometry'])
    links.new(final_index_socket, set_material_index.inputs['Material Index'])

    links.new(set_material_index.outputs['Geometry'], output_node.inputs['Geometry'])

    # See the long comment above, by node_group's creation: only assign the
    # modifier's node_group once every interface socket's real default is
    # already in place, so the modifier's own per-input storage initializes
    # from the correct values instead of each socket type's built-in zero.
    mod.node_group = node_group
    return mod
