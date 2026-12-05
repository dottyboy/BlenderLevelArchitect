"""Painted texture atlases for generated models.

One atlas and one material per model. Every part has a fixed cell, so a texture painted by hand stays valid after
regeneration. Left and right limbs share a cell (mirrored); one-sided gear has cells of its own.

Inside a cell the lower strip holds the two end caps, the rest is the side surface unrolled (u around, v along).
"""

import math

import bpy
import numpy as np

GRID = 6
CELLS = ("Hips", "Spine", "Spine1", "Spine2", "Neck", "Head", "Shoulder", "Arm", "ForeArm", "Hand", "UpLeg", "Leg", "Foot",
         "ShoulderPad", "ArmGun", "Backpack", "Antenna", "Holster")
CAP_STRIP = 0.2
_MARGIN = 0.02
PATTERN_ITEMS = (('PLAIN', "Plain", "One colour with a little wear"), ('PANELS', "Panels", "Armour panels with seams and rivets"),
                 ('STRIPES', "Stripes", "A band in the gear colour"), ('CAMO', "Camouflage", "Blotches in darker and lighter tones"))


def cell_name(part):
    """'ExtraLeftArm', 'RightArm' -> 'Arm'."""
    name = part[5:] if part.startswith("Extra") else part
    for side in ("Left", "Right"):
        if name.startswith(side):
            name = name[len(side):]
    return name


def cell_uv(part, u, v):
    """A part's own 0..1 coordinates -> the atlas."""
    index = CELLS.index(cell_name(part))
    column, row = index % GRID, index // GRID
    inner = 1.0 - 2 * _MARGIN
    return ((column + _MARGIN + u * inner) / GRID, (row + _MARGIN + v * inner) / GRID)


def _to_srgb(colour):
    return np.array([c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055 for c in colour], dtype=np.float32)


def _noise(rng, size, cells):
    """Smooth value noise in -1..1."""
    grid = rng.random((cells + 1, cells + 1)).astype(np.float32) * 2 - 1
    t = np.linspace(0, cells, size, endpoint=False, dtype=np.float32)
    i = t.astype(int)
    f = t - i
    f = f * f * (3 - 2 * f)
    top = grid[i][:, i] * (1 - f) + grid[i][:, i + 1] * f
    bottom = grid[i + 1][:, i] * (1 - f) + grid[i + 1][:, i + 1] * f
    return top * (1 - f[:, None]) + bottom * f[:, None]


def paint_atlas(parts, colours, pattern='PANELS', seed=0, size=1024):
    """parts = {part name: slot}; colours = linear colours per slot. -> (size, size, 4) floats, row 0 at the bottom."""
    atlas = np.zeros((size, size, 4), dtype=np.float32)
    atlas[..., 3] = 1.0
    step = size // GRID
    rng = np.random.default_rng(seed)
    cells = {}
    for part, slot in parts.items():
        cells.setdefault(cell_name(part), slot)
    for name, slot in sorted(cells.items(), key=lambda c: CELLS.index(c[0])):
        index = CELLS.index(name)
        column, row = index % GRID, index // GRID
        u = np.tile((np.arange(step) + 0.5) / step, (step, 1))
        v = u.T
        base = _to_srgb(colours[slot])
        tile = np.ones((step, step, 3), dtype=np.float32) * base
        shade = 1.0 + 0.05 * _noise(rng, step, 24) + 0.04 * _noise(rng, step, 6)
        side = v > CAP_STRIP
        along = np.clip((v - CAP_STRIP) / (1 - CAP_STRIP), 0, 1)
        if slot != 'skin':
            if pattern == 'CAMO':
                blot = _noise(rng, step, 7)
                tile[blot > 0.2] = base * 0.55
                tile[blot < -0.25] = np.clip(base * 1.5 + 0.04, 0, 1)
            elif pattern == 'PANELS':
                seam = side & ((np.abs(along - 0.12) < 0.012) | (np.abs(along - 0.82) < 0.012) | (np.abs((u * 4) % 1 - 0.5) < 0.016))
                shade[seam] *= 0.55
                shade[side & (np.abs(along - 0.135) < 0.006)] *= 1.35
                rivet = (((u * 8) % 1 - 0.5) / 8) ** 2 + (along - 0.88) ** 2 < 0.018 ** 2
                shade[side & rivet] *= 1.5
            elif pattern == 'STRIPES' and slot == 'primary':
                tile[side & (np.abs(along - 0.62) < 0.09)] = _to_srgb(colours['accent'])
        shade[side] *= (0.82 + 0.18 * np.minimum(1.0, np.minimum(along, 1 - along) * 6))[side]       # darker at the joints
        shade[~side] *= 0.8
        if name == "Head":
            # the face looks along -Y; the head has ten sides, so u = 0 sits half a side past the +X axis
            for eye in (0.65, 0.75):
                white = ((u - eye) / 0.035) ** 2 + ((along - 0.55) / 0.045) ** 2 < 1
                tile[white] = (0.9, 0.9, 0.88)
                tile[((u - eye) / 0.014) ** 2 + ((along - 0.55) / 0.028) ** 2 < 1] = (0.06, 0.05, 0.05)
                shade[(np.abs(u - eye) < 0.045) & (np.abs(along - 0.64) < 0.016)] *= 0.45
            tile[(np.abs(u - 0.70) < 0.06) & (np.abs(along - 0.24) < 0.016)] = base * 0.45
            tile[side & (along > 0.8)] = base * 0.28                                                   # hair
        atlas[row * step:(row + 1) * step, column * step:(column + 1) * step, :3] = np.clip(tile * shade[..., None], 0, 1)
    return atlas


def atlas_material(name, pixels):
    """A material showing the atlas; the image is packed into the .blend."""
    size = pixels.shape[0]
    image = bpy.data.images.new(name, size, size, alpha=True)
    image.pixels.foreach_set(pixels.ravel())
    image.pack()
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    nodes = material.node_tree.nodes
    bsdf = next(n for n in nodes if n.type == 'BSDF_PRINCIPLED')
    bsdf.inputs["Roughness"].default_value = 0.8
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = image
    texture.location = (-320, 300)
    material.node_tree.links.new(texture.outputs["Color"], bsdf.inputs["Base Color"])
    nodes.active = texture                                       # Texture Paint picks it up
    return material


def material_image(material):
    if material is None or not material.use_nodes:
        return None
    return next((n.image for n in material.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image), None)
