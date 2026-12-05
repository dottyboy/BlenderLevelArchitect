"""Masonry, ink and style textures and materials."""

import math

import bpy

from .common import TOWER_TILE_W, _set_input, _set_prop
from .materials import _get_or_create_named_material, _hex_to_rgba


TOWER_ROW_H = 0.26


TOWER_ROWS = 8


ROOF_SOURCE_SLOT = 2                 # material slot the building builders give roof faces (maps to the roof slot)


def _masonry_images(prefix, rows, row_h, lens_choices, palette, seed, joint_m=0.011, bevel_m=0.016, wear=0.12, contrast=1.0, ink=False):
    """(albedo, normal) procedural masonry images, generated once per session
    with numpy and packed into the .blend so glTF export embeds them. rows *
    row_h must equal the brick tile height so every material shares one UV
    scale. `palette(np, tint, tint2, hv)` returns the (H, W, 3) display-space
    base colour. Returns None when numpy is unavailable (callers fall back to
    a flat colour) -- Blender ships numpy, so that only happens offline."""
    alb = bpy.data.images.get(prefix + "_Albedo")
    nrm = bpy.data.images.get(prefix + "_Normal")
    if alb is not None and nrm is not None:
        return alb, nrm
    try:
        import numpy as np
    except ImportError:
        return None
    W = 1024
    tile_h = rows * row_h
    H = int(round(W * tile_h / TOWER_TILE_W))
    ppm = W / TOWER_TILE_W
    rng = np.random.default_rng(seed)
    bid = np.zeros((H, W), dtype=np.int32)
    d_edge = np.zeros((H, W), dtype=np.float32)
    yy, xx = np.mgrid[0:H, 0:W]
    vals = []
    for r in range(rows):
        y0, y1 = int(round(r * row_h * ppm)), int(round((r + 1) * row_h * ppm))
        lens, tot = [], 0.0
        while tot < TOWER_TILE_W - 0.25:
            l = float(rng.choice(lens_choices))
            lens.append(l)
            tot += l
        lens = np.array(lens) * TOWER_TILE_W / sum(lens)
        edges = np.concatenate([[0], np.cumsum(lens)]) * ppm
        shift = rng.uniform(0, TOWER_TILE_W) * ppm
        for k in range(len(lens)):
            x0, x1 = edges[k] + shift, edges[k + 1] + shift
            xs = (xx[y0:y1] - x0) % W  # wraps, so every row tiles horizontally
            inside = xs < (x1 - x0)
            bid_rows, d_rows = bid[y0:y1], d_edge[y0:y1]
            bid_rows[inside] = len(vals)
            dx = np.minimum(xs, (x1 - x0) - 1 - xs)
            dy = np.minimum(yy[y0:y1] - y0, y1 - 1 - yy[y0:y1])
            d_rows[inside] = np.minimum(dx, dy)[inside]
            vals.append((rng.uniform(0.82, 1.0), rng.uniform(-1, 1), rng.uniform(-1, 1)))
    vals = np.array(vals, dtype=np.float32)
    hv, tint, tint2 = vals[bid, 0], vals[bid, 1], vals[bid, 2]
    joint, bevel = joint_m * ppm, bevel_m * ppm
    t = np.clip((d_edge - joint) / bevel, 0, 1)
    height = t * t * (3 - 2 * t) * hv

    def blur(a, n):
        for _ in range(n):
            a = (a + np.roll(a, 1, 0) + np.roll(a, -1, 0) + np.roll(a, 1, 1) + np.roll(a, -1, 1)) / 5
        return a
    noise = blur(rng.normal(0, 1, (H, W)).astype(np.float32), 2)
    height = height + noise * 0.15
    # large soft weathering blotches (tileable: a coarse random grid, blurred with wrap-around)
    grid = rng.random((9, 8)).astype(np.float32)
    gy, gx = np.arange(H) * 9.0 / H, np.arange(W) * 8.0 / W
    iy, ix = gy.astype(int), gx.astype(int)
    fy, fx = gy - iy, gx - ix
    fy, fx = (fy * fy * (3 - 2 * fy))[:, None], (fx * fx * (3 - 2 * fx))[None, :]
    g00, g01 = grid[iy % 9][:, ix % 8], grid[iy % 9][:, (ix + 1) % 8]
    g10, g11 = grid[(iy + 1) % 9][:, ix % 8], grid[(iy + 1) % 9][:, (ix + 1) % 8]
    blotch = (g00 * (1 - fx) + g01 * fx) * (1 - fy) + (g10 * (1 - fx) + g11 * fx) * fy - 0.5
    base = palette(np, tint, tint2, hv)
    base = base * (1.0 + contrast * (0.80 + 0.40 * (hv[..., None] - 0.82) / 0.18 - 1.0)) * (1 + noise[..., None] * 0.5)
    base = base * (1.0 + blotch[..., None] * wear * 2.6)
    mortar = np.array([0.20, 0.19, 0.17])
    albedo = np.where((d_edge < joint + 0.5)[..., None], mortar, base)
    albedo = np.clip(albedo * (0.55 + 0.45 * np.clip(height * 1.6, 0, 1))[..., None], 0, 1)
    if ink:                                  # ink on paper: pale blocks, a black line round every block, a little stipple, no relief shading
        line = d_edge < joint + 7.0
        dots = rng.random((H, W)) < 0.012
        albedo = np.where(line[..., None], np.array([0.05, 0.05, 0.07]), np.clip(base, 0, 1))
        albedo = np.where(dots[..., None], np.array([0.12, 0.12, 0.15]), albedo)
        height = height * 0.0 + 0.5
    dhx = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) * 0.5
    dhy = (np.roll(height, -1, 0) - np.roll(height, 1, 0)) * 0.5
    nrm_arr = np.stack([-dhx * 5.0, -dhy * 5.0, np.ones_like(height)], -1)
    nrm_arr /= np.linalg.norm(nrm_arr, axis=-1, keepdims=True)
    nrm_arr = nrm_arr * 0.5 + 0.5

    def make(name, arr, colorspace):
        img = bpy.data.images.new(name, W, H, alpha=True)
        # Colorspace first: changing it AFTER writing pixels regenerates a
        # generated image back to blank black.
        img.colorspace_settings.name = colorspace
        if colorspace == 'sRGB':
            arr = np.power(arr, 2.2)  # pixels[] is linear; the palette is display-space
        rgba = np.concatenate([arr, np.ones((H, W, 1))], -1).astype(np.float32)
        img.pixels.foreach_set(rgba.ravel())
        img.update()
        img.pack()
        return img
    return make(prefix + "_Albedo", albedo, 'sRGB'), make(prefix + "_Normal", nrm_arr, 'Non-Color')


def _brick_palette(np, tint, tint2, hv):
    # muted fired-clay reds and browns, much less saturated than the first version
    return np.stack([0.50 + 0.07 * tint + 0.03 * tint2, 0.42 + 0.05 * tint, 0.37 + 0.045 * tint - 0.02 * tint2], -1)


def _stone_palette(np, tint, tint2, hv):
    # warm grey limestone with the odd cooler or yellower block
    return np.stack([0.56 + 0.05 * tint + 0.02 * tint2, 0.54 + 0.045 * tint, 0.50 + 0.04 * tint - 0.03 * tint2], -1)


def _tower_brick_images():
    return _masonry_images("LA_Tower_Brick", TOWER_ROWS, TOWER_ROW_H, [0.45, 0.6, 0.75, 0.9, 1.1], _brick_palette, 3)


def _tower_stone_images():
    # 4 rows of 0.52 m: the same 2.08 m tile as the bricks, but large dressed blocks
    return _masonry_images("LA_Tower_Stone", TOWER_ROWS // 2, TOWER_ROW_H * 2, [0.7, 0.9, 1.1, 1.4], _stone_palette, 7,
                           joint_m=0.014, bevel_m=0.02, wear=0.10)


def _terracotta_palette(np, tint, tint2, hv):
    # fired clay: orange-red tiles, the odd darker or paler one
    return np.stack([0.50 + 0.05 * tint + 0.03 * tint2, 0.31 + 0.035 * tint, 0.22 + 0.03 * tint2], -1)


def _slate_palette(np, tint, tint2, hv):
    # blue-grey slate with the odd greener or browner slab
    return np.stack([0.40 + 0.04 * tint + 0.02 * tint2, 0.45 + 0.04 * tint, 0.52 + 0.04 * tint - 0.02 * tint2], -1)


ROOF_ROWS = 10                       # 10 courses of 0.208 m = the same 2.08 m tile height as the bricks


def _roof_images(color):
    palette = _terracotta_palette if color == 'TERRACOTTA' else _slate_palette
    return _masonry_images("LA_Roof_" + color.capitalize(), ROOF_ROWS, TOWER_ROWS * TOWER_ROW_H / ROOF_ROWS,
                           [0.26, 0.3, 0.34], palette, 19, joint_m=0.012, bevel_m=0.03, wear=0.14)


def _flat_palette(base, jitter=0.05):
    """A palette function for _masonry_images: a base colour with per-block lightness/hue jitter."""
    def palette(np, tint, tint2, hv):
        return np.stack([base[0] + jitter * tint + 0.4 * jitter * tint2,
                         base[1] + 0.9 * jitter * tint,
                         base[2] + 0.8 * jitter * tint - 0.4 * jitter * tint2], -1)
    return palette


# Wall / trim / roof materials of the style packs: key -> (rows, row_h, block lengths, base colour, jitter, joint, bevel, wear,
# roughness). rows * row_h is always the 2.08 m tile height so every material shares one UV scale.
_STYLE_TEXTURES = {
    'SANDSTONE': (4, 0.52, [0.9, 1.2, 1.5], (0.80, 0.66, 0.44), 0.025, 0.012, 0.025, 0.06, 0.9),
    'SANDSTONE_DARK': (4, 0.52, [0.9, 1.2, 1.5], (0.62, 0.48, 0.32), 0.03, 0.012, 0.025, 0.07, 0.9),
    'ADOBE': (4, 0.52, [1.2, 1.6, 2.0], (0.88, 0.72, 0.52), 0.035, 0.004, 0.06, 0.03, 0.95),
    'ADOBE_TRIM': (4, 0.52, [1.2, 1.6, 2.0], (0.58, 0.34, 0.20), 0.04, 0.006, 0.05, 0.04, 0.9),
    'TIMBER': (8, 0.26, [2.4], (0.58, 0.13, 0.10), 0.015, 0.01, 0.01, 0.02, 0.6),
    'TIMBER_DARK': (8, 0.26, [2.4], (0.26, 0.16, 0.11), 0.015, 0.01, 0.01, 0.02, 0.8),
    'FITTED': (4, 0.52, [0.6, 0.9, 1.3, 1.1], (0.52, 0.51, 0.48), 0.05, 0.008, 0.03, 0.07, 0.9),
    'FITTED_DARK': (4, 0.52, [0.6, 0.9, 1.3, 1.1], (0.38, 0.38, 0.37), 0.05, 0.008, 0.03, 0.08, 0.9),
    'PANEL': (4, 0.52, [1.2, 2.4], (0.80, 0.82, 0.85), 0.02, 0.022, 0.008, 0.015, 0.35),
    'PANEL_DARK': (4, 0.52, [1.2, 2.4], (0.22, 0.25, 0.30), 0.02, 0.022, 0.008, 0.015, 0.4),
    'ALPINE_LOG': (8, 0.26, [2.4], (0.56, 0.38, 0.22), 0.02, 0.014, 0.035, 0.04, 0.8),
    'STRAW': (16, 0.13, [0.3, 0.5, 0.7], (0.74, 0.62, 0.32), 0.05, 0.004, 0.01, 0.08, 1.0),
    'BRANCH': (16, 0.13, [0.4, 0.7, 1.0], (0.36, 0.26, 0.15), 0.05, 0.01, 0.015, 0.08, 1.0),
    'EARTH': (2, 1.04, [2.4], (0.68, 0.52, 0.37), 0.015, 0.002, 0.004, 0.14, 1.0),
    'EARTHBAG': (8, 0.26, [1.2, 1.6, 2.4], (0.62, 0.50, 0.36), 0.05, 0.007, 0.035, 0.08, 1.0),
    'AIRCRETE': (2, 1.04, [2.4], (0.86, 0.85, 0.82), 0.01, 0.002, 0.004, 0.03, 0.7),
    # roofs
    'SHINGLE': (12, 0.1733, [0.2, 0.25, 0.3], (0.52, 0.37, 0.23), 0.04, 0.006, 0.02, 0.07, 0.9),
    'SOD': (2, 1.04, [2.4], (0.30, 0.40, 0.16), 0.05, 0.002, 0.004, 0.1, 1.0),
    'THATCH': (20, 0.104, [0.12, 0.16, 0.2], (0.70, 0.58, 0.30), 0.06, 0.004, 0.012, 0.08, 1.0),
    'SANDROOF': (2, 1.04, [1.2, 2.4], (0.74, 0.62, 0.42), 0.03, 0.01, 0.02, 0.05, 0.95),
    'TILE_GREY': (10, 0.208, [0.22, 0.26], (0.34, 0.38, 0.42), 0.04, 0.012, 0.03, 0.08, 0.7),
    'METAL': (2, 1.04, [1.2, 2.4], (0.24, 0.27, 0.32), 0.02, 0.016, 0.006, 0.015, 0.35),
    # the ink-on-paper pack: pale blocks outlined in black
    'INK_WALL': (4, 0.52, [0.9, 1.2, 1.5], (0.91, 0.91, 0.94), 0.012, 0.010, 0.0, 0.0, 0.95),
    'INK_TRIM': (2, 1.04, [1.1, 1.6], (0.86, 0.86, 0.90), 0.012, 0.012, 0.0, 0.0, 0.95),
    'INK_ROOF': (8, 0.26, [0.35, 0.45, 0.55], (0.93, 0.93, 0.96), 0.01, 0.008, 0.0, 0.0, 0.95),
    'INK_WOOD': (8, 0.26, [2.4], (0.88, 0.87, 0.88), 0.01, 0.008, 0.0, 0.0, 0.95),
}


_STYLE_CONTRAST = {'ALPINE_LOG': 0.5, 'STRAW': 0.5, 'BRANCH': 0.5, 'EARTH': 0.25, 'EARTHBAG': 0.35, 'AIRCRETE': 0.15, 'SHINGLE': 0.5, 'SOD': 0.4,
                   'SANDSTONE': 0.45, 'SANDSTONE_DARK': 0.5, 'ADOBE': 0.2, 'ADOBE_TRIM': 0.3, 'TIMBER': 0.4, 'TIMBER_DARK': 0.4,
                   'FITTED': 0.6, 'FITTED_DARK': 0.6, 'PANEL': 0.25, 'PANEL_DARK': 0.25, 'THATCH': 0.55, 'SANDROOF': 0.4,
                   'TILE_GREY': 0.6, 'METAL': 0.25, 'INK_WALL': 0.0, 'INK_TRIM': 0.0, 'INK_ROOF': 0.0, 'INK_WOOD': 0.0}


ROOF_COLORS = ('TERRACOTTA', 'SLATE', 'STONE', 'THATCH', 'SANDROOF', 'TILE_GREY', 'METAL', 'SHINGLE', 'SOD', 'AIRCRETE', 'INK_ROOF')


_INK_IMAGES = False                                              # True: ink materials use tileable images (exportable to glTF) instead of shaders


_ACTIVE_SKIN = ""                                              # "ink" while a plan node of the ink style is being built: grass, leaves, water, rock and wood take the ink look too


INK_PAPERS = {"white": (0.91, 0.91, 0.94), "old": (0.89, 0.84, 0.70), "grey": (0.74, 0.76, 0.80), "cream": (0.95, 0.93, 0.85)}


_INK_PAPER = "white"                                            # the paper of the plan being built (plan field "paper")


# how each kind of surface tints the paper: green things greenish, water bluish, wood brownish ... (multiplied with the paper colour)
INK_TINTS = {"leaf": (0.80, 0.98, 0.72), "cactus": (0.80, 0.98, 0.72), "water": (0.78, 0.88, 1.00), "wood": (1.0, 0.90, 0.78), "rock": (0.93, 0.93, 0.96),
             "metal": (0.90, 0.93, 1.00), "terrain": (1.0, 1.0, 1.0), "INK_WALL": (1.0, 1.0, 1.0), "INK_TRIM": (0.96, 0.96, 0.97),
             "INK_ROOF": (1.0, 0.97, 0.94), "INK_WOOD": (1.0, 0.93, 0.84)}


def _ink_paper(kind):
    """The paper colour of an ink surface of this kind: the plan's paper times the kind's tint."""
    base = INK_PAPERS.get(_INK_PAPER, INK_PAPERS["white"])
    tint = INK_TINTS.get(kind, (1.0, 1.0, 1.0))
    return tuple(min(1.0, b * t) for b, t in zip(base, tint))


def _skin_ink():
    return _ACTIVE_SKIN == "ink"


def _ink_tile_array(kind, paper, size=512):
    """A tileable ink-on-paper picture of one kind of surface (display-space RGB floats): stipple (leaf, cactus, terrain), wave lines (water), cracks and stipple (rock),
    grain lines (wood) or fine lines (metal), black marks on the given paper colour."""
    import numpy as np
    rng = np.random.default_rng(7 + len(kind))
    img = np.empty((size, size, 3))
    img[:] = np.array(paper)
    ink = np.array((0.05, 0.05, 0.07))
    yy, xx = np.mgrid[0:size, 0:size].astype(float)
    if kind in ("leaf", "cactus", "terrain"):
        dens = {"leaf": 0.07, "cactus": 0.06, "terrain": 0.08}[kind]
        dots = rng.random((size // 2, size // 2)) < dens
        mask = np.kron(dots, np.ones((2, 2), bool)) | np.roll(np.kron(dots, np.ones((2, 2), bool)), (1, 1), (0, 1))
    elif kind == "water":
        warp = 0.10 * np.sin(2 * np.pi * xx / size * 3) + 0.05 * np.sin(2 * np.pi * (xx / size * 7 + yy / size * 2))
        mask = np.mod(yy / size * 16 + warp, 1.0) < 0.07
    elif kind == "wood":
        warp = 0.18 * np.sin(2 * np.pi * yy / size * 2) + 0.06 * np.sin(2 * np.pi * (yy / size * 5 + xx / size))
        mask = np.mod(xx / size * 12 + warp, 1.0) < 0.06
    elif kind == "metal":
        mask = np.mod(xx / size * 28, 1.0) < 0.05
    else:                                                          # rock: cell edges of a tiling Voronoi pattern plus stipple
        pts = rng.random((26, 2)) * size
        d1 = np.full((size, size), 1e9)
        d2 = np.full((size, size), 1e9)
        for ox in (-size, 0, size):
            for oy in (-size, 0, size):
                for px, py in pts:
                    d = np.hypot(xx - (px + ox), yy - (py + oy))
                    d2 = np.minimum(d2, np.maximum(d, d1))
                    d1 = np.minimum(d1, d)
        mask = ((d2 - d1) < 3.5) | (rng.random((size, size)) < 0.015)
    img[mask] = ink
    return img


def _ink_texture_image(kind, paper_name):
    """The tileable ink picture of `kind` on the named paper as a packed Blender image (generated once)."""
    name = "LA_InkTex_%s_%s" % (kind.title(), paper_name.title())
    img = bpy.data.images.get(name)
    if img is not None:
        return img
    import numpy as np
    arr = _ink_tile_array(kind, _ink_paper(kind))
    h, w = arr.shape[:2]
    img = bpy.data.images.new(name, w, h, alpha=True)
    img.colorspace_settings.name = 'sRGB'
    rgba = np.concatenate([np.power(arr, 2.2), np.ones((h, w, 1))], -1).astype(np.float32)
    img.pixels.foreach_set(rgba.ravel())
    img.update()
    img.pack()
    return img


def _ink_material_images(kind):
    """The image-textured twin of an ink material: the tileable ink picture sampled by the object's UVs, so glTF export carries it. Terrain also takes a hint of its baked
    colour (grass greenish) from the `Col` attribute."""
    name = "LA_InkTex_" + kind.title() + ("" if _INK_PAPER == "white" else "_" + _INK_PAPER.title())
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = _ink_texture_image(kind, _INK_PAPER)
    tex.interpolation = 'Linear'
    tex.location = (-300, 0)
    zoom = {"leaf": 0.15, "cactus": 0.15, "rock": 0.2, "wood": 0.3, "metal": 0.3}.get(kind)      # small meshes carry a 0..1 UV per face: zoom into the picture so the marks stay visible
    if zoom is not None:
        uvn = nt.nodes.new("ShaderNodeTexCoord")
        uvn.location = (-700, 0)
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.location = (-500, 0)
        mp.inputs["Scale"].default_value = (zoom, zoom, 1.0)
        nt.links.new(uvn.outputs["UV"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], tex.inputs["Vector"])
    last = tex.outputs["Color"]
    if kind == "terrain":
        attr = nt.nodes.new("ShaderNodeAttribute")
        attr.attribute_name = "Col"
        _set_prop(attr, 'attribute_type', 'GEOMETRY')
        attr.location = (-500, -200)
        mixn = nt.nodes.new("ShaderNodeMix")
        mixn.data_type = 'RGBA'
        mixn.blend_type = 'MULTIPLY'
        mixn.location = (-100, 0)
        mixn.inputs[0].default_value = 0.35
        nt.links.new(tex.outputs["Color"], mixn.inputs[6])
        nt.links.new(attr.outputs["Color"], mixn.inputs[7])
        last = mixn.outputs[2]
    nt.links.new(last, bsdf.inputs["Base Color"])
    _set_input(bsdf, "Roughness", 1.0)
    _set_input(bsdf, "Specular IOR Level", 0.0)
    if kind == "water":
        _set_input(bsdf, "Alpha", 0.93)
    mat.diffuse_color = (*_ink_paper(kind), 1.0)
    return mat


def _ink_material(kind):
    """Ink-on-paper surface materials (shader only): pale paper with black marks -- `leaf` stipple, `wood` grain lines, `rock` cracks and stipple, `metal` fine lines,
    `water` wave lines on a pale blue paper (slightly see-through), `terrain` stipple that is denser on grass (read from the baked colour) over paper that darkens
    with height."""
    if _INK_IMAGES:
        return _ink_material_images(kind)
    name = "LA_Ink_" + kind.title() + ("" if _INK_PAPER == "white" else "_" + _INK_PAPER.title())
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    N, L = nt.nodes, nt.links
    bsdf = next(n for n in N if n.type == 'BSDF_PRINCIPLED')

    def node(t, x, y):
        n = N.new(t)
        n.location = (x, y)
        return n

    def math(op, a, b, x, y):
        n = node("ShaderNodeMath", x, y)
        n.operation = op
        for k_, v in ((0, a), (1, b)):
            if isinstance(v, (int, float)):
                n.inputs[k_].default_value = float(v)
            elif v is not None:
                L.new(v, n.inputs[k_])
        return n.outputs[0]
    tc = node("ShaderNodeTexCoord", -900, 0)
    paper = (*_ink_paper(kind), 1.0)
    ink = (0.04, 0.04, 0.06, 1.0)
    mask = None
    if kind in ("leaf", "terrain", "cactus"):
        nz = node("ShaderNodeTexNoise", -700, 0)
        nz.inputs["Scale"].default_value, nz.inputs["Detail"].default_value, nz.inputs["Roughness"].default_value = {"leaf": 7.0, "terrain": 2.6, "cactus": 6.0}[kind], 2.0, 0.55
        L.new(tc.outputs["Object"], nz.inputs["Vector"])
        thr = 0.62
        if kind == "terrain":                                      # grass (green-dominant colour) gets dense stipple, bare ground sparse
            attr = node("ShaderNodeAttribute", -900, 250)
            attr.attribute_name = "Col"
            _set_prop(attr, 'attribute_type', 'GEOMETRY')
            sep = node("ShaderNodeSeparateColor", -700, 250)
            L.new(attr.outputs["Color"], sep.inputs["Color"])
            green = math("SUBTRACT", sep.outputs["Green"], math("MULTIPLY", math("ADD", sep.outputs["Red"], sep.outputs["Blue"], -560, 300), 0.5, -480, 300), -400, 300)
            thr = math("SUBTRACT", 0.72, math("MULTIPLY", math("MAXIMUM", green, 0.0, -320, 300), 1.4, -240, 300), -160, 300)
            lum = math("ADD", math("ADD", sep.outputs["Red"], sep.outputs["Green"], -560, 150), sep.outputs["Blue"], -480, 150)
        mask = math("GREATER_THAN", nz.outputs["Fac"], thr, -400, 0)
    elif kind in ("wood", "metal", "water"):
        wv = node("ShaderNodeTexWave", -700, 0)
        wv.wave_type = 'BANDS'
        wv.bands_direction = 'Z' if kind == "wood" else 'X'
        wv.inputs["Scale"].default_value = {"wood": 3.0, "metal": 5.0, "water": 0.35}[kind]
        wv.inputs["Distortion"].default_value = {"wood": 4.0, "metal": 0.0, "water": 6.0}[kind]
        wv.inputs["Detail"].default_value = 1.0
        L.new(tc.outputs["Object"], wv.inputs["Vector"])
        mask = math("GREATER_THAN", wv.outputs["Fac"], 0.93 if kind != "water" else 0.9, -400, 0)
    elif kind == "rock":
        vr = node("ShaderNodeTexVoronoi", -700, 0)
        vr.feature = 'DISTANCE_TO_EDGE'
        vr.inputs["Scale"].default_value = 1.4
        L.new(tc.outputs["Object"], vr.inputs["Vector"])
        crack = math("LESS_THAN", vr.outputs["Distance"], 0.05, -500, 100)
        nz = node("ShaderNodeTexNoise", -700, -200)
        nz.inputs["Scale"].default_value = 7.0
        L.new(tc.outputs["Object"], nz.inputs["Vector"])
        dots = math("GREATER_THAN", nz.outputs["Fac"], 0.66, -500, -100)
        mask = math("MAXIMUM", crack, dots, -300, 0)
    mix = node("ShaderNodeMix", -100, 0)
    mix.data_type = 'RGBA'
    L.new(mask, mix.inputs[0])
    mix.inputs[6].default_value, mix.inputs[7].default_value = paper, ink
    if kind == "terrain":                                          # the paper darkens a little with the baked colour's brightness
        shade = math("ADD", 0.78, math("MULTIPLY", lum, 0.075, -240, 200), -100, 250)
        tint = node("ShaderNodeMix", 100, 0)
        tint.data_type = 'RGBA'
        tint.blend_type = 'MULTIPLY'
        tint.inputs[0].default_value = 1.0
        L.new(mix.outputs[2], tint.inputs[6])
        L.new(shade, tint.inputs[7])
        grass = node("ShaderNodeMix", 100, -250)                      # grass-coloured ground gets greenish paper, bare ground and rock stay plain
        grass.data_type = 'RGBA'
        L.new(math("MINIMUM", math("MAXIMUM", math("MULTIPLY", green, 6.0, -80, 450), 0.0, -40, 450), 1.0, 0.0, 450), grass.inputs[0])
        grass.inputs[6].default_value = (1.0, 1.0, 1.0, 1.0)
        grass.inputs[7].default_value = (0.82, 0.97, 0.72, 1.0)
        tint2 = node("ShaderNodeMix", 300, 0)
        tint2.data_type = 'RGBA'
        tint2.blend_type = 'MULTIPLY'
        tint2.inputs[0].default_value = 1.0
        L.new(tint.outputs[2], tint2.inputs[6])
        L.new(grass.outputs[2], tint2.inputs[7])
        L.new(tint2.outputs[2], bsdf.inputs["Base Color"])
    else:
        L.new(mix.outputs[2], bsdf.inputs["Base Color"])
    _set_input(bsdf, "Roughness", 1.0)
    _set_input(bsdf, "Specular IOR Level", 0.0)
    if kind == "water":
        _set_input(bsdf, "Alpha", 0.93)
    mat.diffuse_color = paper
    return mat


def get_style_material(key):
    """A style-pack wall/trim/roof material by key (procedural, packed like the masonry textures)."""
    name = "LA_Style_" + key.title().replace("_", "") + ("_" + _INK_PAPER.title() if key.startswith("INK_") and _INK_PAPER != "white" else "")
    existing = bpy.data.materials.get(name)
    if existing is not None:
        return existing
    rows, row_h, lens, base, jitter, joint, bevel, wear, rough = _STYLE_TEXTURES[key]
    if key.startswith("INK_"):                                      # the ink pack's block colour is the plan's paper (times the surface's tint)
        pr = _ink_paper(key)
        base = tuple(min(1.0, c * (pr[i] / 0.92)) for i, c in enumerate(base))
    images = _masonry_images(name, rows, row_h, lens, _flat_palette(base, jitter), 31 + len(key), joint_m=joint,
                             bevel_m=bevel, wear=wear, contrast=_STYLE_CONTRAST.get(key, 1.0), ink=key.startswith('INK_'))
    return _masonry_material(name, images, name + ".png", "%02x%02x%02x" % tuple(int(c * 255) for c in base), roughness=rough)


def get_or_create_roof_material(color):
    """Roof material: terracotta / slate tiles, thatch, sand slab, grey tiles, metal; 'STONE' (and anything
    unknown) gives the dressed-stone material, i.e. the earlier stone roof."""
    if color in ('TERRACOTTA', 'SLATE'):
        name = "LA_Roof_" + color.capitalize()
        return _masonry_material(name, _roof_images(color) if bpy.data.materials.get(name) is None else None,
                                 name + ".png", "8a4a2e" if color == 'TERRACOTTA' else "3a4048", roughness=0.8)
    if color in _STYLE_TEXTURES:
        return get_style_material(color)
    return get_or_create_tower_stone_material()


def _masonry_material(name, images, fallback_file, fallback_hex, roughness=0.9):
    existing = bpy.data.materials.get(name)
    if existing is not None:
        return existing
    if images is None:
        return _get_or_create_named_material(name, fallback_file, fallback_hex)
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    out_node = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    tex_a = nodes.new("ShaderNodeTexImage")
    tex_a.image = images[0]
    tex_n = nodes.new("ShaderNodeTexImage")
    tex_n.image = images[1]
    nmap = nodes.new("ShaderNodeNormalMap")
    _set_input(bsdf, 'Roughness', roughness)
    links.new(tex_a.outputs['Color'], bsdf.inputs['Base Color'])
    links.new(tex_n.outputs['Color'], nmap.inputs['Color'])
    links.new(nmap.outputs['Normal'], bsdf.inputs['Normal'])
    links.new(bsdf.outputs['BSDF'], out_node.inputs['Surface'])
    mat.diffuse_color = _hex_to_rgba(fallback_hex)
    return mat


def get_or_create_tower_brick_material():
    return _masonry_material("LA_Tower_Brick", _tower_brick_images() if bpy.data.materials.get("LA_Tower_Brick") is None else None,
                             "TowerBrick.png", "3a3028")


# Per-room brick tints as Hue/Saturation/Value adjustments of the brick albedo (a plain multiply cannot move
# red-brown bricks toward blue or green): (hue, saturation, value) with Blender's convention, hue 0.5 = no shift.
# Index 0 is the untinted brick used for corridors; rooms cycle through 1..N-1. The brick hue sits near 0.05,
# so a hue parameter h shifts it by (h - 0.5).
BRICK_TINTS = [
    (0.50, 1.00, 1.00),   # 0 corridors / default
    (0.53, 0.90, 1.25),   # 1 warm ochre
    (0.05, 0.55, 1.05),   # 2 slate blue-grey
    (0.75, 0.60, 1.00),   # 3 mossy green-grey
    (0.44, 0.85, 1.00),   # 4 rosy red
    (0.50, 0.70, 0.55),   # 5 dark umber
    (0.52, 0.45, 1.35),   # 6 pale sandy
]


BRICK_COLOR_ITEMS = [
    ('PLAIN', "Plain", "The plain brick colour"),
    ('OCHRE', "Warm Ochre", ""),
    ('SLATE', "Slate", ""),
    ('MOSS', "Moss", ""),
    ('ROSE', "Rose", ""),
    ('UMBER', "Dark Umber", ""),
    ('SAND', "Pale Sand", ""),
]


BRICK_COLOR_INDEX = {key: i for i, (key, _, _) in enumerate(BRICK_COLOR_ITEMS)}


def room_tint_map(room_ids, near=2):
    """{room_id: tint slot} giving rooms that stand within `near` tiles of each other (same level, Chebyshev
    distance between any two of their cells) different tints whenever the palette allows. Greedy in room order, each
    room trying slots from its own preferred one (1 + id % (N-1)) so the colours still vary level to level."""
    n = len(BRICK_TINTS) - 1
    by_room = {}
    for cell, rid in room_ids.items():
        if rid >= 0:
            by_room.setdefault(rid, []).append(cell)
    neighbours = {rid: set() for rid in by_room}
    owner = {c: rid for rid, cells in by_room.items() for c in cells}
    for cell, rid in owner.items():
        x, y, z = cell
        for dx in range(-near, near + 1):
            for dy in range(-near, near + 1):
                other = owner.get((x + dx, y + dy, z))
                if other is not None and other != rid:
                    neighbours[rid].add(other)
    chosen = {}
    for rid in sorted(by_room):
        used = [chosen[o] for o in neighbours[rid] if o in chosen]
        pref = rid % n
        order = [1 + (pref + k) % n for k in range(n)]
        free = [slot for slot in order if slot not in used]
        chosen[rid] = free[0] if free else min(order, key=lambda sl: used.count(sl))
    return chosen


def brick_tint_slot(room_id):
    """Material slot for a room's bricks: corridors (room_id < 0) stay untinted."""
    return 0 if room_id < 0 else 1 + room_id % (len(BRICK_TINTS) - 1)


def get_or_create_tower_brick_tint_material(index):
    """The brick material with BRICK_TINTS[index] applied (Hue/Saturation node between the albedo image and the
    shader). Index 0 is the plain brick material."""
    if index == 0:
        return get_or_create_tower_brick_material()
    name = f"LA_Tower_Brick_Tint{index}"
    existing = bpy.data.materials.get(name)
    if existing is not None:
        return existing
    base = get_or_create_tower_brick_material()
    mat = base.copy()
    mat.name = name
    hue, sat, val = BRICK_TINTS[index]
    import colorsys
    h0, s0, v0 = colorsys.rgb_to_hsv(*mat.diffuse_color[:3])
    r, g, b = colorsys.hsv_to_rgb((h0 + hue - 0.5) % 1.0, max(0.0, min(1.0, s0 * sat)), max(0.0, min(1.0, v0 * val)))
    mat.diffuse_color = (r, g, b, 1.0)
    if mat.use_nodes and mat.node_tree is not None:
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        bsdf = next((n for n in nodes if n.type == 'BSDF_PRINCIPLED'), None)
        tex = next((n for n in nodes if n.type == 'TEX_IMAGE' and n.image is not None and "Albedo" in n.image.name), None)
        if bsdf is not None and tex is not None:
            hs = nodes.new("ShaderNodeHueSaturation")
            hs.inputs['Hue'].default_value = hue
            hs.inputs['Saturation'].default_value = sat
            hs.inputs['Value'].default_value = val
            hs.inputs['Fac'].default_value = 1.0
            links.new(tex.outputs['Color'], hs.inputs['Color'])
            links.new(hs.outputs['Color'], bsdf.inputs['Base Color'])
        elif bsdf is not None:
            bsdf.inputs['Base Color'].default_value = (r, g, b, 1.0)
    return mat


WOOD_SOURCE_SLOT = 3                 # material slot of wooden parts (fences); needs the roof slot before it


WOOD_COLORS = {'BROWN': (0.34, 0.22, 0.12), 'RED': (0.56, 0.10, 0.07), 'DARK': (0.17, 0.11, 0.07)}


def _wood_images(variant='BROWN'):
    """(albedo, normal): weathered planks with a long vertical grain, tileable, generated once and packed."""
    pre = "LA_Wood" if variant == 'BROWN' else "LA_Wood_" + variant.title()
    alb, nrm = bpy.data.images.get(pre + "_Albedo"), bpy.data.images.get(pre + "_Normal")
    if alb is not None and nrm is not None:
        return alb, nrm
    try:
        import numpy as np
    except ImportError:
        return None
    W = H = 512
    rng = np.random.default_rng(23)
    grain = rng.normal(0, 1, (H // 16, W)).astype(np.float32)
    grain = np.repeat(grain, 16, axis=0)[:H]                       # long streaks along y
    for _ in range(3):
        grain = (grain + np.roll(grain, 1, 1) + np.roll(grain, -1, 1)) / 3.0
    plank = (np.arange(W) // 64)[None, :]
    tone = 0.85 + 0.15 * np.sin(plank * 12.9898) * np.ones((H, 1))
    seam = ((np.arange(W) % 64) < 2)[None, :] * np.ones((H, 1))
    base = np.array(WOOD_COLORS[variant])[None, None, :] * (tone * (1.0 + grain * 0.25))[..., None]
    base = base * (1.0 - 0.5 * seam[..., None])
    albedo = np.clip(base, 0.0, 1.0)
    height = grain * 0.4 - seam * 1.0
    dhx = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) * 0.5
    nrm_arr = np.stack([-dhx * 3.0, np.zeros_like(dhx), np.ones_like(dhx)], -1)
    nrm_arr /= np.linalg.norm(nrm_arr, axis=-1, keepdims=True)
    nrm_arr = nrm_arr * 0.5 + 0.5

    def make(name, arr, colorspace):
        img = bpy.data.images.new(name, W, H, alpha=True)
        img.colorspace_settings.name = colorspace
        if colorspace == 'sRGB':
            arr = np.power(arr, 2.2)
        rgba = np.concatenate([arr, np.ones((H, W, 1))], -1).astype(np.float32)
        img.pixels.foreach_set(rgba.ravel())
        img.update()
        img.pack()
        return img
    return make(pre + "_Albedo", albedo, 'sRGB'), make(pre + "_Normal", nrm_arr, 'Non-Color')


def get_or_create_wood_material(variant='BROWN'):
    """Weathered wood (procedural planks, packed like the masonry textures); BROWN, RED (lacquer) or DARK."""
    if _skin_ink():
        return _ink_material("wood")
    name = "LA_Wood" if variant == 'BROWN' else "LA_Wood_" + variant.title()
    return _masonry_material(name, _wood_images(variant) if bpy.data.materials.get(name) is None else None,
                             name + ".png", "3a2616", roughness=0.85)


def masonry_material_list(room_colors, roof=None, wood=False):
    """Material slots for masonry meshes: [brick] + [stone], or with per-room colours
    [tint0 .. tintN-1] + [stone] (see _TowerMesh.append's mat_map). `roof` ('TERRACOTTA' / 'SLATE' / 'STONE')
    appends one more slot with the roof material (source slot ROOF_SOURCE_SLOT)."""
    if room_colors:
        slots = [get_or_create_tower_brick_tint_material(i) for i in range(len(BRICK_TINTS))] + [get_or_create_tower_stone_material()]
    else:
        slots = [get_or_create_tower_brick_material(), get_or_create_tower_stone_material()]
    if roof is not None or wood:
        slots.append(get_or_create_roof_material(roof or 'STONE'))
    if wood:
        slots.append(get_or_create_wood_material())
    return slots


def get_or_create_tower_stone_material():
    return _masonry_material("LA_Tower_Stone", _tower_stone_images() if bpy.data.materials.get("LA_Tower_Stone") is None else None,
                             "TowerStone.png", "3a3632", roughness=0.85)


def _cyl_point(a, r, z):
    return (r * math.cos(a), r * math.sin(a), z)
