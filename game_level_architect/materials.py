"""Textures and basic materials."""

import os
import random

import bpy

from .common import _set_input, _set_prop


# ==============================================================================
# 3. PROTOTYPE MATERIAL ENGINE (procedural, zero image textures)
# ==============================================================================
def _make_ao_readability_chain(node_tree, base_color_socket, x, y):
    """AO -> high-contrast ColorRamp -> multiply into base color. Darkens
    corners/deep edges so geometry stays readable from a top-down isometric
    camera where lighting cues alone are too subtle."""
    links = node_tree.links
    nodes = node_tree.nodes

    ao_node = nodes.new(type="ShaderNodeAmbientOcclusion")
    ao_node.location = (x, y)
    ao_node.samples = 8
    _set_input(ao_node, 'Distance', 0.5)

    ramp = nodes.new(type="ShaderNodeValToRGB")
    ramp.location = (x + 200, y)
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (0.15, 0.15, 0.15, 1.0)  # crushed shadow
    ramp.color_ramp.elements[1].position = 0.6
    ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
    links.new(ao_node.outputs['AO'], ramp.inputs['Fac'])

    mix = nodes.new(type="ShaderNodeMixRGB")
    _set_prop(mix, 'blend_type', 'MULTIPLY')
    mix.inputs['Fac'].default_value = 1.0
    mix.location = (x + 420, y)
    links.new(base_color_socket, mix.inputs['Color1'])
    links.new(ramp.outputs['Color'], mix.inputs['Color2'])
    return mix.outputs['Color']


def _finish_material(node_tree, color_socket, roughness=0.7, tint=None, mat=None):
    """tint, if given, is a literal RGBA constant multiplied into the base
    color -- used to bake a distinct "room" variant of each style material.
    A literal constant (rather than a shader-side attribute read) means this
    works regardless of whether Blender's Instance On Points -> Realize
    Instances pipeline propagates a given point attribute through to the
    final mesh, which is what makes the room/corridor split reliable: which
    material slot a face uses is decided in the GN graph via Set Material
    Index, not by this shader trying to read per-face state itself.

    When both tint and mat are given, also sets mat.diffuse_color = tint --
    style materials otherwise never set it at all (their look comes purely
    from the node tree), which left them invisible to anything reading
    diffuse_color directly: Solid Shading's "Material" color mode, and the
    "viewport_color" Color Attribute palette (see _add_viewport_color_
    attribute) built from it for "Attribute" color mode."""
    links = node_tree.links
    nodes = node_tree.nodes

    if tint is not None:
        tint_mix = nodes.new(type="ShaderNodeMixRGB")
        _set_prop(tint_mix, 'blend_type', 'MULTIPLY')
        tint_mix.inputs['Fac'].default_value = 1.0
        tint_mix.location = (700, 0)
        links.new(color_socket, tint_mix.inputs['Color1'])
        tint_mix.inputs['Color2'].default_value = tint
        color_socket = tint_mix.outputs['Color']
        if mat is not None:
            mat.diffuse_color = tint

    bsdf = nodes.new(type="ShaderNodeBsdfPrincipled")
    bsdf.location = (900, 0)
    links.new(color_socket, bsdf.inputs['Base Color'])
    _set_input(bsdf, 'Roughness', roughness)

    out = nodes.new(type="ShaderNodeOutputMaterial")
    out.location = (1150, 0)
    links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])


def create_dungeon_material(tint=None):
    """Brick Texture + Voronoi-driven micro-cracks along tile edges, for
    first-person close-up read."""
    mat = bpy.data.materials.new(name="LA_Dungeon_Bricks")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    links, nodes = nt.links, nt.nodes

    coord = nodes.new(type="ShaderNodeTexCoord")
    coord.location = (-800, 0)

    brick = nodes.new(type="ShaderNodeTexBrick")
    brick.location = (-500, 100)
    _set_input(brick, 'Color1', (0.35, 0.22, 0.18, 1.0))
    _set_input(brick, 'Color2', (0.28, 0.17, 0.14, 1.0))
    _set_input(brick, 'Mortar', (0.05, 0.05, 0.05, 1.0))
    _set_input(brick, 'Scale', 2.0)
    _set_input(brick, 'Mortar Size', 0.02)
    links.new(coord.outputs['Object'], brick.inputs['Vector'])

    voronoi = nodes.new(type="ShaderNodeTexVoronoi")
    _set_prop(voronoi, 'feature', 'DISTANCE_TO_EDGE')
    voronoi.location = (-500, -150)
    _set_input(voronoi, 'Scale', 18.0)
    links.new(coord.outputs['Object'], voronoi.inputs['Vector'])

    crack_ramp = nodes.new(type="ShaderNodeValToRGB")
    crack_ramp.location = (-260, -150)
    crack_ramp.color_ramp.elements[0].position = 0.0
    crack_ramp.color_ramp.elements[0].color = (0.05, 0.05, 0.05, 1.0)
    crack_ramp.color_ramp.elements[1].position = 0.08
    crack_ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
    links.new(voronoi.outputs['Distance'], crack_ramp.inputs['Fac'])

    crack_mix = nodes.new(type="ShaderNodeMixRGB")
    _set_prop(crack_mix, 'blend_type', 'MULTIPLY')
    crack_mix.inputs['Fac'].default_value = 0.6
    crack_mix.location = (-40, 0)
    links.new(brick.outputs['Color'], crack_mix.inputs['Color1'])
    links.new(crack_ramp.outputs['Color'], crack_mix.inputs['Color2'])

    final_color = _make_ao_readability_chain(nt, crack_mix.outputs['Color'], 200, 0)
    _finish_material(nt, final_color, roughness=0.85, tint=tint, mat=mat)
    return mat


def create_cave_material(tint=None):
    """Simplified triplanar: Object-space coordinates sampled on two axis
    pairs and blended by the surface normal's dominant axis, driving a
    high-frequency Noise texture (fBM-style, since Musgrave was folded into
    the Noise node) for a chiseled organic rock look without UV seams."""
    mat = bpy.data.materials.new(name="LA_Cave_Rock")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    links, nodes = nt.links, nt.nodes

    coord = nodes.new(type="ShaderNodeTexCoord")
    coord.location = (-900, 0)

    normal = nodes.new(type="ShaderNodeNewGeometry")
    normal.location = (-900, -250)
    abs_normal = nodes.new(type="ShaderNodeVectorMath")
    _set_prop(abs_normal, 'operation', 'ABSOLUTE')
    abs_normal.location = (-700, -250)
    links.new(normal.outputs['Normal'], abs_normal.inputs[0])
    sep_normal = nodes.new(type="ShaderNodeSeparateXYZ")
    sep_normal.location = (-500, -250)
    links.new(abs_normal.outputs['Vector'], sep_normal.inputs['Vector'])

    noise_a = nodes.new(type="ShaderNodeTexNoise")
    noise_a.location = (-600, 200)
    _set_prop(noise_a, 'noise_dimensions', '3D')
    _set_prop(noise_a, 'noise_type', 'RIDGED_MULTIFRACTAL')
    _set_input(noise_a, 'Scale', 12.0)
    _set_input(noise_a, 'Detail', 8.0)
    links.new(coord.outputs['Object'], noise_a.inputs['Vector'])

    noise_b = nodes.new(type="ShaderNodeTexNoise")
    noise_b.location = (-600, 20)
    _set_prop(noise_b, 'noise_dimensions', '3D')
    _set_prop(noise_b, 'noise_type', 'HETERO_TERRAIN')
    _set_input(noise_b, 'Scale', 20.0)
    _set_input(noise_b, 'Detail', 6.0)
    links.new(coord.outputs['Object'], noise_b.inputs['Vector'])

    triplanar_mix = nodes.new(type="ShaderNodeMixRGB")
    triplanar_mix.location = (-300, 100)
    links.new(sep_normal.outputs['Z'], triplanar_mix.inputs['Fac'])
    links.new(noise_a.outputs['Fac'], triplanar_mix.inputs['Color1'])
    links.new(noise_b.outputs['Fac'], triplanar_mix.inputs['Color2'])

    displaced_ramp = nodes.new(type="ShaderNodeValToRGB")
    displaced_ramp.location = (-60, 100)
    displaced_ramp.color_ramp.elements[0].color = (0.10, 0.10, 0.11, 1.0)
    displaced_ramp.color_ramp.elements[1].color = (0.45, 0.43, 0.40, 1.0)
    links.new(triplanar_mix.outputs['Color'], displaced_ramp.inputs['Fac'])

    final_color = _make_ao_readability_chain(nt, displaced_ramp.outputs['Color'], 200, 100)
    _finish_material(nt, final_color, roughness=0.95, tint=tint, mat=mat)

    # Bump the raw noise into the surface normal for a chiseled feel (the
    # displacement-free version of what Musgrave Displacement used to do).
    bump = nt.nodes.new(type="ShaderNodeBump")
    bump.location = (700, -200)
    _set_input(bump, 'Strength', 0.4)
    links.new(triplanar_mix.outputs['Color'], bump.inputs['Height'])
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    links.new(bump.outputs['Normal'], bsdf.inputs['Normal'])
    return mat


def create_open_area_material(tint=None):
    """Flat ground/barrier material: subtle noise variation plus the same
    AO readability boost, kept cheap since Open Area levels favor large
    unbroken surfaces read from a distance."""
    mat = bpy.data.materials.new(name="LA_Open_Area")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    links, nodes = nt.links, nt.nodes

    coord = nodes.new(type="ShaderNodeTexCoord")
    coord.location = (-700, 0)
    noise = nodes.new(type="ShaderNodeTexNoise")
    noise.location = (-450, 0)
    _set_prop(noise, 'noise_dimensions', '3D')
    _set_input(noise, 'Scale', 6.0)
    _set_input(noise, 'Detail', 3.0)
    links.new(coord.outputs['Object'], noise.inputs['Vector'])

    ramp = nodes.new(type="ShaderNodeValToRGB")
    ramp.location = (-220, 0)
    ramp.color_ramp.elements[0].color = (0.42, 0.42, 0.40, 1.0)
    ramp.color_ramp.elements[1].color = (0.55, 0.55, 0.52, 1.0)
    links.new(noise.outputs['Fac'], ramp.inputs['Fac'])

    final_color = _make_ao_readability_chain(nt, ramp.outputs['Color'], 0, 0)
    _finish_material(nt, final_color, roughness=0.6, tint=tint, mat=mat)
    return mat


STYLE_MATERIAL_FACTORY = {
    '0': create_dungeon_material,
    '1': create_cave_material,
    '2': create_open_area_material,
}


STYLE_MATERIAL_NAME = {
    '0': "LA_Dungeon_Bricks",
    '1': "LA_Cave_Rock",
    '2': "LA_Open_Area",
}


def get_or_create_style_material(style_key):
    name = STYLE_MATERIAL_NAME[style_key]
    existing = bpy.data.materials.get(name)
    if existing is not None:
        return existing
    mat = STYLE_MATERIAL_FACTORY[style_key](tint=None)
    mat.name = name
    return mat


# ==============================================================================
# 3b. SIMPLE VIEWPORT-COLOR MATERIALS (for blockout / layout work)
# ==============================================================================
# Solid viewport shading's default "Material" color mode reads each
# material's flat Viewport Display color, not its shader node tree -- so for
# fast modeling/layout iteration (no need for the procedural brick/rock
# shaders above) these materials drive an Image Texture -> Base Color chain
# when a matching file exists in Textures/, and ALSO set diffuse_color from
# that same image so Solid shading and Material Preview/Rendered agree
# without any manual tweaking. Falls back to a flat hex color (no node
# graph beyond a bare Principled BSDF) when the Textures folder or a
# specific file is missing, so generation never breaks for want of an
# image -- this is what lets the addon travel without its Textures/ folder,
# or run before that folder exists at all.
#
# Palette layout (agreed with the user, see the "Palette Assignment"
# artifact from this same session): 8 floor-level colors (cycled every 8
# stories), 18 pooled room colors, and one fixed color each for walls,
# stairs, doors (not generated yet), entrance and exit.
FLOOR_RAMP_HEX = ["7b334c", "c77369", "d37b86", "af5d8b", "5b3374", "4e6679", "89d9d9", "b1d480"]


FLOOR_RAMP_FILES = [f"Floor{i + 1}.png" for i in range(8)]


ROOM_POOL_HEX = [
    "a14d55", "e3a084", "f2cb9b", "804085", "412051", "5c486a",
    "dcdac9", "ffffe0", "b6f5db", "5c8ba8", "464969", "44355d",
    "3d003d", "621748", "942c4b", "e06b51", "fcef8d", "658d78",
]


ROOM_POOL_FILES = [f"Room{i + 1}.png" for i in range(18)]


WALL_HEX = "887d8d"


WALL_FILE = "Wall0.png"


STAIR_HEX = "f2a561"


STAIR_FILE = "Stairs.png"


DOOR_HEX = "72b6cf"


DOOR_FILES = ("Doors.png",)


ENTRANCE_HEX = "80b878"


ENTRANCE_FILES = ("Enterance.png", "Entrance.png")  # tolerate the common misspelling either way


EXIT_HEX = "c7424f"


EXIT_FILE = "Exit.png"


TORCH_HEX = "5c4326"


TORCH_FILE = "Torch.png"


TORCH_FLAME_HEX = "ff8c3d"


TORCH_FLAME_FILE = "TorchFlame.png"


PROP_HEX = "a97c50"


PROP_FILE = "Prop.png"


SIMPLE_ROOM_MATERIAL_PREFIX = "LA_Room_"


def _hex_to_rgba(hex_str):
    hex_str = hex_str.lstrip('#')
    return (
        int(hex_str[0:2], 16) / 255.0,
        int(hex_str[2:4], 16) / 255.0,
        int(hex_str[4:6], 16) / 255.0,
        1.0,
    )


def _textures_dir():
    """The Textures/ folder this addon expects to sit right beside its own
    .py file -- travels with the addon if the whole folder is copied or
    shared, rather than depending on a fixed absolute path."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "Textures")


def _load_texture_image(filename):
    """Loads (or reuses an already-loaded) image from Textures/. Returns
    None if the folder or file doesn't exist, so callers can fall back to
    a flat hex color instead of failing generation outright."""
    path = os.path.join(_textures_dir(), filename)
    if not os.path.isfile(path):
        return None
    try:
        return bpy.data.images.load(path, check_existing=True)
    except RuntimeError as exc:
        print(f"[Level Architect] Could not load texture '{filename}': {exc}")
        return None


def _sample_image_color(image):
    """Center-pixel color of an image -- these are solid-color swatches, so
    one sample is exactly representative, and far cheaper than averaging
    every pixel for a texture that might not stay tiny forever."""
    w, h = image.size
    if w == 0 or h == 0:
        return (0.8, 0.8, 0.8, 1.0)
    channels = image.channels or 4
    pixels = image.pixels
    idx = (h // 2 * w + w // 2) * channels
    r = pixels[idx]
    g = pixels[idx + 1] if channels > 1 else r
    b = pixels[idx + 2] if channels > 2 else r
    a = pixels[idx + 3] if channels > 3 else 1.0
    return (r, g, b, a)


def _new_textured_material(name, filenames, fallback_hex):
    """filenames may be a single string or a tuple of candidates tried in
    order (used for Entrance, where the file on disk is misspelled) --
    the first one found in Textures/ wins."""
    if isinstance(filenames, str):
        filenames = (filenames,)
    fallback_color = _hex_to_rgba(fallback_hex)

    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    bsdf = nodes.new(type="ShaderNodeBsdfPrincipled")
    bsdf.location = (0, 0)
    out_node = nodes.new(type="ShaderNodeOutputMaterial")
    out_node.location = (300, 0)
    links.new(bsdf.outputs['BSDF'], out_node.inputs['Surface'])

    image = None
    for filename in filenames:
        image = _load_texture_image(filename)
        if image is not None:
            break

    if image is not None:
        tex_node = nodes.new(type="ShaderNodeTexImage")
        tex_node.image = image
        _set_prop(tex_node, 'interpolation', 'Closest')
        tex_node.location = (-300, 0)
        links.new(tex_node.outputs['Color'], bsdf.inputs['Base Color'])
        mat.diffuse_color = _sample_image_color(image)
    else:
        _set_input(bsdf, 'Base Color', fallback_color)
        mat.diffuse_color = fallback_color

    return mat


def _get_or_create_named_material(name, filenames, fallback_hex):
    existing = bpy.data.materials.get(name)
    if existing is not None:
        return existing
    return _new_textured_material(name, filenames, fallback_hex)


def get_or_create_floor_level_materials():
    """One material per ramp position -- corridors take their level's color
    directly (level index MOD 8), so height reads at a glance without
    needing a separate per-room scheme to also carry that information."""
    return [
        _get_or_create_named_material(f"LA_Floor_Level_{i}", FLOOR_RAMP_FILES[i], FLOOR_RAMP_HEX[i])
        for i in range(len(FLOOR_RAMP_HEX))
    ]


def get_or_create_simple_wall_material():
    return _get_or_create_named_material("LA_Simple_Wall", WALL_FILE, WALL_HEX)


def get_or_create_simple_stair_material():
    return _get_or_create_named_material("LA_Simple_Stair", STAIR_FILE, STAIR_HEX)


def get_or_create_door_material():
    return _get_or_create_named_material("LA_Door", DOOR_FILES, DOOR_HEX)


def get_or_create_entrance_material():
    return _get_or_create_named_material("LA_Entrance", ENTRANCE_FILES, ENTRANCE_HEX)


def get_or_create_exit_material():
    return _get_or_create_named_material("LA_Exit", EXIT_FILE, EXIT_HEX)


def get_or_create_torch_material():
    return _get_or_create_named_material("LA_Torch", TORCH_FILE, TORCH_HEX)


def get_or_create_torch_flame_material():
    return _get_or_create_named_material("LA_Torch_Flame", TORCH_FLAME_FILE, TORCH_FLAME_HEX)


def get_or_create_prop_material():
    return _get_or_create_named_material("LA_Prop", PROP_FILE, PROP_HEX)


def create_simple_room_materials(room_count):
    """One material per room, cycling through the 18-texture room pool in a
    freshly shuffled order each generation -- guarantees no two of the
    first 18 rooms repeat a color (independent random-per-room could
    collide even with 18 options available), and keeps any repeats past
    that as spread out as possible. Room materials from a previous
    generation that are no longer used by any object (users == 0) are
    purged first so they don't pile up across repeated Generate clicks."""
    for mat in list(bpy.data.materials):
        if mat.name.startswith(SIMPLE_ROOM_MATERIAL_PREFIX) and mat.users == 0:
            bpy.data.materials.remove(mat)

    pool_order = list(range(len(ROOM_POOL_HEX)))
    random.shuffle(pool_order)

    materials = []
    for i in range(room_count):
        pool_idx = pool_order[i % len(pool_order)]
        materials.append(_new_textured_material(
            f"{SIMPLE_ROOM_MATERIAL_PREFIX}{i:04d}", ROOM_POOL_FILES[pool_idx], ROOM_POOL_HEX[pool_idx]
        ))
    return materials


# ==============================================================================
# 3c. STYLE-MODE PER-FLOOR/PER-ROOM COLORING
# ==============================================================================
# Style mode (the procedural dungeon/cave/open-area shaders) used to be a
# flat 2-slot system -- one corridor look, one room look, both the exact
# same color for the whole level regardless of floor or which room -- while
# Simple Viewport Colors got real per-room/per-floor variety. Same idea as
# Simple mode's palette (FLOOR_RAMP_HEX cycling per floor-level, ROOM_POOL_HEX
# per room), just multiplied onto the procedural shader as a tint
# (`_finish_material`'s `tint` param, already used for the single flat
# "Room" variant every style had) instead of driving a flat Image Texture --
# so a Style room STILL has its brick/rock/noise pattern, it's just also
# colored distinctly like a Simple-mode one. Naming/caching/shuffle
# conventions deliberately mirror get_or_create_floor_level_materials /
# create_simple_room_materials exactly, one style-material-factory call
# away from being the same function.
STYLE_ROOM_MATERIAL_PREFIX_FMT = "{}_Room_"


STYLE_ROOM_MATERIAL_PREFIXES = [STYLE_ROOM_MATERIAL_PREFIX_FMT.format(name) for name in STYLE_MATERIAL_NAME.values()]


def get_or_create_style_floor_level_materials(style_for_slot):
    """Style-mode equivalent of get_or_create_floor_level_materials(): one
    tinted variant of a style's shader per ramp position, reused across
    generations like the Simple-mode floor materials are (level 0 is
    always the same color, nothing to shuffle).

    style_for_slot(i) resolves which style ('0'/'1'/'2') ramp slot i uses
    -- with Per-Floor Overrides (see WFC_FloorProfile / _style_for_
    logical_floor), different slots can now use different styles, not
    just a single one shared by the whole level. Slot i and logical floor
    i are treated as the same axis here (correct whenever Sub-Levels per
    Floor is 1, the common case; an accepted approximation otherwise,
    same granularity Simple mode's own floor-level coloring already has)."""
    materials = []
    for i, hex_color in enumerate(FLOOR_RAMP_HEX):
        style_key = style_for_slot(i)
        name = f"{STYLE_MATERIAL_NAME[style_key]}_FloorLevel_{i}"
        existing = bpy.data.materials.get(name)
        if existing is None:
            existing = STYLE_MATERIAL_FACTORY[style_key](tint=_hex_to_rgba(hex_color))
            existing.name = name
        materials.append(existing)
    return materials


def get_or_create_style_room_materials(style_for_room, room_count):
    """Style-mode equivalent of create_simple_room_materials(): one tinted
    variant of a style's shader per actual room, freshly created and
    shuffled each generation exactly like the Simple-mode room materials
    are (relies on the same orphaned-material purge, not name reuse, so
    each generation's shuffle can differ).

    style_for_room(i) resolves which style room index i uses -- with
    Per-Floor Overrides, this is that room's own logical floor, so (unlike
    the floor-level slots above) there's no ramp-slot-cycling ambiguity:
    every room already gets its own individual material regardless."""
    for mat in list(bpy.data.materials):
        if mat.users == 0 and any(mat.name.startswith(p) for p in STYLE_ROOM_MATERIAL_PREFIXES):
            bpy.data.materials.remove(mat)

    pool_order = list(range(len(ROOM_POOL_HEX)))
    random.shuffle(pool_order)

    materials = []
    for i in range(room_count):
        pool_idx = pool_order[i % len(pool_order)]
        style_key = style_for_room(i)
        prefix = STYLE_ROOM_MATERIAL_PREFIX_FMT.format(STYLE_MATERIAL_NAME[style_key])
        mat = STYLE_MATERIAL_FACTORY[style_key](tint=_hex_to_rgba(ROOM_POOL_HEX[pool_idx]))
        mat.name = f"{prefix}{i:04d}"
        materials.append(mat)
    return materials


def get_or_create_style_entrance_material(style_key):
    name = f"{STYLE_MATERIAL_NAME[style_key]}_Entrance"
    existing = bpy.data.materials.get(name)
    if existing is not None:
        return existing
    mat = STYLE_MATERIAL_FACTORY[style_key](tint=_hex_to_rgba(ENTRANCE_HEX))
    mat.name = name
    return mat


def get_or_create_style_exit_material(style_key):
    name = f"{STYLE_MATERIAL_NAME[style_key]}_Exit"
    existing = bpy.data.materials.get(name)
    if existing is not None:
        return existing
    mat = STYLE_MATERIAL_FACTORY[style_key](tint=_hex_to_rgba(EXIT_HEX))
    mat.name = name
    return mat
