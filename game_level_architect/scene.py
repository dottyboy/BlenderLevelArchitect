"""Object and collection helpers, torches and decoration."""

import math

import bpy

from .common import HORIZONTAL_NEIGHBORS, WALKABLE


def _add_planar_uv_map(mesh, uv_tile_size=1.0):
    """Every baked-mesh builder below (walls/doors/stairs/ramps/torches/
    decoration) builds its own geometry directly via from_pydata(), which
    never carries UV data -- same gap the Blueprint's GN graph and
    Separate by Floor/Room's _mesh_from_faces() had. Used to be patched
    with a flat constant (0.5, 0.5) UV on every corner: fine for a Simple
    Viewport Colors swatch (a single flat color across the whole image, so
    the actual UV value never mattered), but it meant a REAL tiling
    texture -- a trim sheet, a tileable brick/rock material -- sampled one
    single pixel across an entire wall run instead of repeating across it.

    This is real box mapping instead: each quad projects onto whichever of
    the XY/XZ/YZ planes its face normal is most aligned with, using the
    vertex's own world position -- already in meters, e.g.
    _build_wall_mesh's `x * tile_size` -- divided by uv_tile_size.
    uv_tile_size is meters-per-UV-tile (how large the artist's texture is
    meant to read in-world); 1.0 means "one texture tile per meter," the
    common trim-sheet/tiling-texture convention. Solid Shading's "Texture"
    color mode (a separate, simpler display path from "Material" that
    needs a real UV map and has no Generated-coordinates fallback the way
    EEVEE does) reads this the same as it read the old flat placeholder --
    nothing about that gap changes, only what the UV coordinates actually
    encode.

    Every box this file builds is axis-aligned in the space it's finally
    placed in EXCEPT one: _build_decoration_mesh's CRATE prop, rotated by
    an arbitrary `random.uniform(0.0, 2*pi)` angle (stairs/ramps also
    rotate their local geometry, but only by the four cardinal
    STAIR_EXIT_ROTATION values -- 0/90/180/270 degrees -- which stay
    axis-aligned in world space). Box mapping still produces a valid,
    fully-covered UV for a freely-rotated crate (picking the best-fit
    plane per face never fails), just with a slight per-face shear/stretch
    proportional to how far that face's real orientation has drifted from
    the projection axes -- imperceptible for a small placeholder prop, but
    worth knowing about before assuming every face here reads texture
    seams perfectly square."""
    uv_layer = mesh.uv_layers.new(name="UVMap")
    inv_scale = 1.0 / uv_tile_size if uv_tile_size else 1.0
    for poly in mesh.polygons:
        normal = poly.normal
        ax, ay, az = abs(normal.x), abs(normal.y), abs(normal.z)
        if az >= ax and az >= ay:
            axis_a, axis_b = 0, 1  # top/bottom-facing -- project onto XY
        elif ay >= ax:
            axis_a, axis_b = 0, 2  # front/back-facing -- project onto XZ
        else:
            axis_a, axis_b = 1, 2  # left/right-facing -- project onto YZ
        for loop_index in poly.loop_indices:
            co = mesh.vertices[mesh.loops[loop_index].vertex_index].co
            uv_layer.data[loop_index].uv = (co[axis_a] * inv_scale, co[axis_b] * inv_scale)


class OBJECT_OT_CopyLevelArchitectParams(bpy.types.Operator):
    bl_idname = "object.copy_level_architect_params"
    bl_label = "Copy Parameters"
    bl_description = "Copy the settings behind the most recent generation step to the clipboard"

    def execute(self, context):
        text = context.scene.wfc_debug_params
        if not text:
            self.report({'WARNING'}, "Nothing generated yet -- run a step first.")
            return {'CANCELLED'}
        context.window_manager.clipboard = text
        self.report({'INFO'}, "Parameters copied to clipboard.")
        return {'FINISHED'}


def _objects_matching_prefix(base_name):
    """Every object whose name is exactly base_name, or base_name +
    "_..." (a grouped variant -- e.g. "_Floor0", "_Floor0_02" -- from
    Per Floor/Per Stair grouping, which can change between generations).
    Shared by _remove_objects_by_prefix (what a fresh generation deletes)
    and OBJECT_OT_FreezeForTextureWork (what a freeze protects) so both
    agree on exactly the same set with no risk of the two definitions
    drifting apart."""
    return [
        obj for obj in bpy.data.objects
        if obj.name == base_name or obj.name.startswith(base_name + "_")
    ]


def _remove_objects_by_prefix(base_name):
    """Removes the exact single base_name object from an older generation,
    plus any grouped variant (base_name + "_...") from a previous run --
    grouping mode and floor/stair count can both change between
    generations, so matching by prefix is what actually clears everything
    a prior run could have created, not just today's object names.

    Data-block cleanup follows the object's own type -- LIGHT objects
    (see PROPS_LIGHT_NAME_PREFIX) own a Light data-block, not a Mesh, and
    removing the wrong one would either error or silently leak."""
    for obj in _objects_matching_prefix(base_name):
        data = obj.data
        obj_type = obj.type
        bpy.data.objects.remove(obj, do_unlink=True)
        if data and data.users == 0:
            if obj_type == 'LIGHT':
                bpy.data.lights.remove(data)
            else:
                bpy.data.meshes.remove(data)


def _collection_contains(ancestor, candidate):
    """True if `candidate` is `ancestor` itself, or lives anywhere inside
    it (searched recursively through child collections)."""
    if candidate is ancestor:
        return True
    return any(_collection_contains(child, candidate) for child in ancestor.children)


def _get_or_create_collection(name, parent):
    """Returns the collection with this name, creating and linking a new
    one under `parent` if it doesn't exist yet -- re-running props/split
    generation reuses the same collection tree instead of spawning
    duplicate nested collections each time.

    If linking the existing collection under `parent` would create a
    cycle (`parent` IS that collection, or already lives somewhere inside
    it), leave it where it already is instead of trying to relink it --
    Blender raises a RuntimeError for that relink attempt otherwise.
    Found from a real crash: `context.collection` is whatever collection
    is currently ACTIVE in the outliner, which Blender itself moves to the
    last one a previous operator run created/linked into -- running
    Separate by Floor/Room a second time with the active collection still
    sitting inside last time's own "Floor 0 - Rooms" tried to link this
    call's top-level "Procedural Level Blueprint (Split)" collection
    (found by name, from the FIRST run) as a child of its own descendant,
    which Blender correctly refuses. Generate Props builds an equally
    nested tree (Level Props > Torches/Lights/Decoration) the same way and
    was equally exposed to this, just not yet hit by a report."""
    existing = bpy.data.collections.get(name)
    if existing is not None:
        if _collection_contains(existing, parent):
            return existing
        if not any(c is existing for c in parent.children):
            parent.children.link(existing)
        return existing
    new_collection = bpy.data.collections.new(name)
    parent.children.link(new_collection)
    return new_collection


def _read_blueprint_points(blueprint_obj, tile_size, level_height, extra_attrs=()):
    """Bulk-reads the blueprint's point cloud with foreach_get instead of
    per-vertex Python attribute access -- Walls/Doors/Stairs/Props each
    used to do `for i, vert in enumerate(mesh.vertices): vert.co.x, ...`,
    which touches Blender's Python/RNA wrapper once per vertex per
    attribute. foreach_get instead does one bulk C-level array copy per
    attribute regardless of vertex count, which is the standard fix for
    this exact pattern and matters once a level has thousands of tiles.

    Returns (walkable_cells, extra) -- walkable_cells is a set of
    (gx, gy, gz) grid tuples, extra is {attr_name: {cell: value}} for
    every name in extra_attrs that actually exists on this blueprint
    (older blueprints predating a given attribute just get an empty dict
    for that name, same graceful-degradation the per-vertex version had).
    Grid Z prefers the exact baked "level_z" attribute over inferring it
    from vertex position, same reasoning as every other caller of this
    pattern already used."""
    mesh = blueprint_obj.data
    n = len(mesh.vertices)

    coords = [0.0] * (n * 3)
    mesh.vertices.foreach_get("co", coords)

    tile_id_layer = mesh.attributes.get("tile_id")
    tile_ids = [0] * n
    tile_id_layer.data.foreach_get("value", tile_ids)

    level_z_layer = mesh.attributes.get("level_z")
    level_zs = [0] * n
    if level_z_layer is not None:
        level_z_layer.data.foreach_get("value", level_zs)

    extra_buffers = {}
    for name in extra_attrs:
        layer = mesh.attributes.get(name)
        if layer is None:
            continue
        buf = [0] * n
        layer.data.foreach_get("value", buf)
        extra_buffers[name] = buf

    walkable_cells = set()
    extra = {name: {} for name in extra_attrs}
    for i in range(n):
        if tile_ids[i] not in WALKABLE:
            continue
        gx = round(coords[i * 3] / tile_size)
        gy = round(coords[i * 3 + 1] / tile_size)
        gz = level_zs[i] if level_z_layer is not None else round(coords[i * 3 + 2] / level_height)
        cell = (gx, gy, gz)
        walkable_cells.add(cell)
        for name, buf in extra_buffers.items():
            extra[name][cell] = buf[i]

    return walkable_cells, extra


def _build_torch_mesh(torches, tile_size, torch_height, name, uv_tile_size=1.0):
    """Fully-baked wall-mounted torch placeholder: a thin bracket box
    protruding from the wall face, capped by a slightly larger "flame"
    box at its outer end -- two material slots (bracket, flame), same
    per-polygon material_index assignment pattern as
    OBJECT_OT_SeparateLevelByFloor uses for its own rebuilt meshes. Real
    illumination comes from a separate Point light placed at each flame
    position (see OBJECT_OT_GenerateLevelProps) -- this mesh is only the
    visual placeholder.

    torches: list of (x, y, z0, dx, dy) -- (x, y) is the wall-adjacent
    walkable cell's grid position, z0 is that cell's own WORLD floor Z
    (already includes any continuous-elevation offset -- see
    WFC_Level_Solver._apply_continuous_elevation), (dx, dy) points from
    the cell TOWARD the wall it's mounted on (the same convention
    _build_wall_mesh's own neighbor checks use), so the torch protrudes
    into the room along the opposite direction."""
    haft_len = 0.3
    haft_half_w = 0.045
    flame_half = 0.09

    verts = []
    faces = []
    material_indices = []

    def add_box(cx0, cy0, cx1, cy1, z0, z1, mat_idx):
        # Same winding fix as _build_wall_mesh's add_box -- see its
        # comment. Unlike Walls/Doors/Stairs/Ramps/Decoration, NEITHER box
        # this builds (haft or flame) is floor-touching -- both are wall-
        # mounted, floating at roughly torch_height above the actual
        # floor -- so there's no always-hidden bottom face to drop here;
        # the haft's underside in particular is genuinely visible to
        # anyone standing beneath it. Deliberately left as a full 6-face
        # box, unlike the other builders' hidden-face cleanup.
        i = len(verts)
        verts.extend([
            (cx0, cy0, z0), (cx1, cy0, z0), (cx1, cy1, z0), (cx0, cy1, z0),
            (cx0, cy0, z1), (cx1, cy0, z1), (cx1, cy1, z1), (cx0, cy1, z1),
        ])
        faces.append((i + 3, i + 2, i + 1, i + 0))
        faces.append((i + 4, i + 5, i + 6, i + 7))
        faces.append((i + 5, i + 4, i + 0, i + 1))
        faces.append((i + 6, i + 5, i + 1, i + 2))
        faces.append((i + 7, i + 6, i + 2, i + 3))
        faces.append((i + 4, i + 7, i + 3, i + 0))
        material_indices.extend([mat_idx] * 6)

    def add_oriented(x0, y0, x1, y1, half_w, z0, z1, mat_idx):
        # same face layout as add_box, along an arbitrary horizontal direction
        dx_, dy_ = x1 - x0, y1 - y0
        ln = math.hypot(dx_, dy_)
        px_, py_ = -dy_ / ln * half_w, dx_ / ln * half_w
        i = len(verts)
        c4 = [(x0 - px_, y0 - py_), (x1 - px_, y1 - py_), (x1 + px_, y1 + py_), (x0 + px_, y0 + py_)]
        verts.extend((cx_, cy_, z0) for cx_, cy_ in c4)
        verts.extend((cx_, cy_, z1) for cx_, cy_ in c4)
        faces.append((i + 3, i + 2, i + 1, i + 0))
        faces.append((i + 4, i + 5, i + 6, i + 7))
        faces.append((i + 5, i + 4, i + 0, i + 1))
        faces.append((i + 6, i + 5, i + 1, i + 2))
        faces.append((i + 7, i + 6, i + 2, i + 3))
        faces.append((i + 4, i + 7, i + 3, i + 0))
        material_indices.extend([mat_idx] * 6)

    for torch in torches:
        x, y, z0, dx, dy = torch[:5]
        top_z = z0 + torch_height
        haft_z0 = top_z - haft_half_w * 2.0
        if len(torch) == 7:
            # mounted on a curved ring: (dx, dy) points toward the wall, (wx, wy) is where it touches
            wx, wy = torch[5], torch[6]
            ox, oy = wx - dx * haft_len, wy - dy * haft_len
            add_oriented(wx, wy, ox, oy, haft_half_w, haft_z0, top_z, 0)
            add_box(ox - flame_half, oy - flame_half, ox + flame_half, oy + flame_half,
                    top_z - flame_half, top_z + flame_half, 1)
            continue
        if dx != 0:
            wall_x = (x + 0.5 * dx) * tile_size
            outer_x = wall_x - dx * haft_len  # protrudes opposite the wall direction
            cy_center = y * tile_size
            x0, x1 = sorted((wall_x, outer_x))
            add_box(x0, cy_center - haft_half_w, x1, cy_center + haft_half_w, haft_z0, top_z, 0)
            flame_cx, flame_cy = outer_x, cy_center
        else:
            wall_y = (y + 0.5 * dy) * tile_size
            outer_y = wall_y - dy * haft_len
            cx_center = x * tile_size
            y0, y1 = sorted((wall_y, outer_y))
            add_box(cx_center - haft_half_w, y0, cx_center + haft_half_w, y1, haft_z0, top_z, 0)
            flame_cx, flame_cy = cx_center, outer_y

        add_box(
            flame_cx - flame_half, flame_cy - flame_half, flame_cx + flame_half, flame_cy + flame_half,
            top_z - flame_half, top_z + flame_half, 1,
        )

    mesh = bpy.data.meshes.new(name + "_Mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    _add_planar_uv_map(mesh, uv_tile_size)
    for poly, mat_idx in zip(mesh.polygons, material_indices):
        poly.material_index = mat_idx
    return mesh


# Composite decoration kinds beyond the original CRATE/BARREL/CONE. Each is
# a short list of box/cylinder parts (see _build_decoration_mesh.add_part)
# sized in meters for a 2 m tile and scaled by tile_size / 2. Front faces +X
# in the prop's local frame. The idea for these shapes (and the theme
# groupings below) comes from the sibling Dracula adventure project's prop
# library, rebuilt here as plain primitives so the addon stays dependency-
# free and everything stays in one baked mesh.
PROP_THEMES = {
    # theme -> (floor kinds, wall kinds); kinds picked uniformly
    'CRYPT': (('COFFIN', 'TOMB', 'COLUMN', 'CANDLESTAND', 'CRATE'), ('COLUMN',)),
    'LIBRARY': (('TABLE', 'CHAIR', 'CANDLESTAND', 'CHEST'), ('BOOKSHELF', 'BOOKSHELF', 'CHEST')),
    'HALL': (('TABLE', 'CHAIR', 'CHAIR', 'BARREL', 'CANDLESTAND'), ('CHEST', 'BARREL')),
    'BEDROOM': (('BED', 'CHEST', 'CHAIR', 'CANDLESTAND'), ('BED', 'BOOKSHELF', 'CHEST')),
    'STORAGE': (('CRATE', 'BARREL', 'BARREL', 'CHEST'), ('CRATE', 'BARREL')),
}


def _composite_prop_parts(kind, k):
    """Parts list for a composite prop kind; k = tile_size / 2.0. A part's
    material is not tracked -- decoration shares one slot."""
    def box(lx, ly, dz, hx, hy, h):
        return ('box', lx * k, ly * k, dz * k, hx * k, hy * k, h * k)

    def cyl(lx, ly, dz, r, h):
        return ('cyl', lx * k, ly * k, dz * k, r * k, h * k)

    if kind == 'TABLE':
        parts = [box(0, 0, 0.7, 0.55, 0.3, 0.06)]
        parts += [box(sx * 0.48, sy * 0.24, 0, 0.04, 0.04, 0.7) for sx in (-1, 1) for sy in (-1, 1)]
        return parts
    if kind == 'CHAIR':
        parts = [box(0, 0, 0.42, 0.2, 0.2, 0.05), box(-0.18, 0, 0.47, 0.025, 0.2, 0.45)]
        parts += [box(sx * 0.16, sy * 0.16, 0, 0.025, 0.025, 0.42) for sx in (-1, 1) for sy in (-1, 1)]
        return parts
    if kind == 'CHEST':
        return [box(0, 0, 0, 0.35, 0.22, 0.32), box(0, 0, 0.32, 0.37, 0.24, 0.1),
                box(0.35, 0, 0.18, 0.02, 0.05, 0.1)]
    if kind == 'BOOKSHELF':
        # back at -X, open front at +X; shelves + a few book blocks
        parts = [box(-0.17, 0, 0, 0.03, 0.45, 2.0),
                 box(0, -0.43, 0, 0.2, 0.03, 2.0), box(0, 0.43, 0, 0.2, 0.03, 2.0)]
        parts += [box(0, 0, z, 0.2, 0.43, 0.04) for z in (0.0, 0.5, 1.0, 1.5, 1.96)]
        for z in (0.04, 0.54, 1.04, 1.54):
            for i, ly in enumerate((-0.33, -0.2, -0.05, 0.1, 0.26)):
                parts.append(box(0.0, ly, z, 0.15, 0.05, 0.28 + 0.04 * (i % 3)))
        return parts
    if kind == 'COLUMN':
        return [box(0, 0, 0, 0.26, 0.26, 0.18), cyl(0, 0, 0.18, 0.18, 2.4), box(0, 0, 2.58, 0.27, 0.27, 0.18)]
    if kind == 'COFFIN':
        return [box(0, 0, 0.0, 0.85, 0.38, 0.1), box(0, 0, 0.1, 0.8, 0.34, 0.38),
                box(0.05, 0, 0.48, 0.82, 0.36, 0.06)]
    if kind == 'TOMB':
        return [box(0, 0, 0, 0.8, 0.45, 0.5), box(0, 0, 0.5, 0.85, 0.5, 0.1)]
    if kind == 'BED':
        # head at -X
        parts = [box(0, 0, 0.2, 0.8, 0.5, 0.18), box(0.05, 0, 0.38, 0.72, 0.46, 0.14),
                 box(-0.8, 0, 0.0, 0.05, 0.5, 0.8)]
        parts += [box(sx * 0.75, sy * 0.46, 0, 0.04, 0.04, 0.2) for sx in (-1, 1) for sy in (-1, 1)]
        parts.append(box(-0.6, 0, 0.52, 0.15, 0.35, 0.1))
        return parts
    if kind == 'CANDLESTAND':
        return [cyl(0, 0, 0, 0.14, 0.04), cyl(0, 0, 0.04, 0.03, 1.0),
                cyl(0, 0, 1.04, 0.1, 0.03)] + [cyl(dx * 0.07, dy * 0.07, 1.07, 0.02, 0.18)
                                                 for dx, dy in ((1, 0), (-1, 0), (0, 1))]
    return []


def _prop_fits(kind, rot, ox, oy, wall_dirs, half_room, tile_size):
    """True if a prop at offset (ox, oy) from its cell centre, rotated by
    rot (any angle; extents come from the rotated local bounding box),
    stays inside half_room on every side that has a wall and inside the
    cell on every open side (so it never pokes into a distant wall)."""
    xmin, xmax, ymin, ymax = _prop_local_bounds(kind, tile_size)
    c, s_ = math.cos(rot), math.sin(rot)
    pts = [(lx * c - ly * s_, lx * s_ + ly * c) for lx in (xmin, xmax) for ly in (ymin, ymax)]
    for dx, dy in HORIZONTAL_NEIGHBORS:
        reach = max(px * dx + py * dy for px, py in pts) + ox * dx + oy * dy
        limit = half_room if (dx, dy) in wall_dirs else tile_size / 2.0
        if reach > limit + 1e-6:
            return False
    return True


def _prop_local_bounds(kind, tile_size):
    """(xmin, xmax, ymin, ymax) of a prop in its local frame (front = +X),
    from the same parts _build_decoration_mesh emits -- lets placement keep
    a prop clear of the wall without hand-tuned depth constants."""
    if kind == 'CRATE':
        r = tile_size * 0.22
        return (-r, r, -r, r)
    if kind in ('BARREL', 'CONE'):
        r = tile_size * (0.18 if kind == 'BARREL' else 0.2)
        return (-r, r, -r, r)
    xs0, xs1, ys0, ys1 = [], [], [], []
    for part in _composite_prop_parts(kind, tile_size / 2.0):
        hx = part[4]
        hy = part[5] if part[0] == 'box' else part[4]
        xs0.append(part[1] - hx)
        xs1.append(part[1] + hx)
        ys0.append(part[2] - hy)
        ys1.append(part[2] + hy)
    return (min(xs0), max(xs1), min(ys0), max(ys1))


def _build_decoration_mesh(props, tile_size, name, uv_tile_size=1.0):
    """Fully-baked placeholder decoration -- crates, barrels, and simple
    cone-topped props (chests/furniture/dressing in general), scattered
    per room by OBJECT_OT_GenerateLevelProps. One shared material slot;
    variety comes from which primitive kind, its rotation, and where it
    lands, not from per-piece detail -- these are explicitly placeholders
    for whatever real asset kit eventually replaces them.

    props: list of (cx, cy, z0, kind, rot) -- (cx, cy, z0) is the WORLD
    position to place the base of the prop at (z0 already includes any
    continuous-elevation offset), kind is 'CRATE' / 'BARREL' / 'CONE',
    rot is a random Z-rotation in radians (only meaningful for CRATE,
    since barrel/cone are rotationally symmetric about Z). Any other kind
    is a composite from _composite_prop_parts (see PROP_THEMES)."""
    verts = []
    faces = []

    def add_box(cx, cy, z0, half_w, half_d, height, angle, bottom=False):
        # Same winding fix as _build_wall_mesh's add_box -- see its
        # comment. No bottom face: z0 is always the prop's real resting
        # floor level (its own docstring above), so the base is always
        # coincident with, and hidden behind, the floor underneath it --
        # same reasoning/fix as _build_wall_mesh's add_box.
        c, s = math.cos(angle), math.sin(angle)
        local = [(-half_w, -half_d), (half_w, -half_d), (half_w, half_d), (-half_w, half_d)]
        i = len(verts)
        for lx, ly in local:
            verts.append((cx + lx * c - ly * s, cy + lx * s + ly * c, z0))
        for lx, ly in local:
            verts.append((cx + lx * c - ly * s, cy + lx * s + ly * c, z0 + height))
        faces.append((i + 4, i + 5, i + 6, i + 7))
        if bottom:  # raised composite parts (table tops, bed frames) show their underside
            faces.append((i + 3, i + 2, i + 1, i + 0))
        faces.append((i + 5, i + 4, i + 0, i + 1))
        faces.append((i + 6, i + 5, i + 1, i + 2))
        faces.append((i + 7, i + 6, i + 2, i + 3))
        faces.append((i + 4, i + 7, i + 3, i + 0))

    def add_cylinder(cx, cy, z0, radius, height, sides=10, bottom=False):
        # No bottom cap, same reasoning as add_box above -- a barrel always
        # rests directly on real floor geometry.
        i = len(verts)
        for k in range(sides):
            a = 2.0 * math.pi * k / sides
            verts.append((cx + radius * math.cos(a), cy + radius * math.sin(a), z0))
        for k in range(sides):
            a = 2.0 * math.pi * k / sides
            verts.append((cx + radius * math.cos(a), cy + radius * math.sin(a), z0 + height))
        faces.append(tuple(range(i + sides, i + 2 * sides)))
        if bottom:
            faces.append(tuple(reversed(range(i, i + sides))))
        for k in range(sides):
            a0, a1 = i + k, i + (k + 1) % sides
            b0, b1 = i + sides + k, i + sides + (k + 1) % sides
            faces.append((a0, a1, b1, b0))

    def add_cone(cx, cy, z0, radius, height, sides=10):
        # No base cap, same reasoning as add_box above -- a cone prop
        # always rests directly on real floor geometry.
        i = len(verts)
        for k in range(sides):
            a = 2.0 * math.pi * k / sides
            verts.append((cx + radius * math.cos(a), cy + radius * math.sin(a), z0))
        apex = len(verts)
        verts.append((cx, cy, z0 + height))
        for k in range(sides):
            a0, a1 = i + k, i + (k + 1) % sides
            faces.append((a0, a1, apex))

    def add_part(cx, cy, z0, rot, part):
        # Composite props: ('box', lx, ly, dz, half_x, half_y, h) or
        # ('cyl', lx, ly, dz, r, h), in the prop's local frame (front = +X),
        # rotated by rot about the prop origin and lifted dz above z0.
        # Parts of a composite overlap on purpose (legs into tops, etc.),
        # so nothing relies on exact face contact and no bottom-face
        # culling is needed between them; the whole prop still rests on
        # the floor, so the lowest parts keep the usual hidden base.
        c, s_ = math.cos(rot), math.sin(rot)
        lx, ly = part[1], part[2]
        px, py = cx + lx * c - ly * s_, cy + lx * s_ + ly * c
        if part[0] == 'box':
            add_box(px, py, z0 + part[3], part[4], part[5], part[6], rot, bottom=part[3] > 1e-6)
        else:
            add_cylinder(px, py, z0 + part[3], part[4], part[5], bottom=part[3] > 1e-6)

    for cx, cy, z0, kind, rot in props:
        if kind == 'CRATE':
            add_box(cx, cy, z0, tile_size * 0.22, tile_size * 0.22, tile_size * 0.4, rot)
        elif kind == 'BARREL':
            add_cylinder(cx, cy, z0, tile_size * 0.18, tile_size * 0.45)
        elif kind == 'CONE':
            add_cone(cx, cy, z0, tile_size * 0.2, tile_size * 0.5)
        else:
            for part in _composite_prop_parts(kind, tile_size / 2.0):
                add_part(cx, cy, z0, rot, part)

    mesh = bpy.data.meshes.new(name + "_Mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    _add_planar_uv_map(mesh, uv_tile_size)
    return mesh


def _style_for_logical_floor(floor_profiles, logical_floor, default_style):
    """Step function (style isn't numeric, so no interpolation): the LAST
    floor_profiles breakpoint at or before this logical floor wins; falls
    back to default_style before the first breakpoint or when
    floor_profiles is empty. floor_profiles is a plain list of dicts (see
    OBJECT_OT_GenerateGameBlueprint.execute(), built once per generation
    from scene.wfc_floor_profiles) -- same shape WFC_Level_Solver takes,
    reused here so both the room-shape/size side and the material-style
    side read the identical breakpoint data."""
    chosen = default_style
    for p in sorted(floor_profiles, key=lambda p: p['floor_index']):
        if p['floor_index'] <= logical_floor:
            chosen = p['style']
        else:
            break
    return chosen
