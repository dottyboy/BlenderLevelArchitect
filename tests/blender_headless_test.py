# Headless Blender verification for Game Level Architect.
#
# Runs the addon inside a REAL Blender process -- unlike the stub_bpy mock
# harness used during normal development (fast, but can't construct or
# evaluate a Geometry Nodes graph at all), this actually builds and
# evaluates the GN modifier, so it's the only thing in this project that
# can catch GN node-type/socket-name mistakes, mesh winding problems, and
# collection-linking issues before a human ever opens the file.
#
# Usage:
#   blender --background --factory-startup --python tests/blender_headless_test.py
#
# Exits with a non-zero status if any check fails, so it's safe to use in
# a script/CI context, not just interactively.

import importlib.util
import json
import math
from mathutils import Vector
import os
import sys
import tempfile

import bpy

ADDON_PATH = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "game_level_architect", "__init__.py")
)

failures = []


def check(name, condition, detail=""):
    if condition:
        print(f"[PASS] {name}")
    else:
        msg = f"[FAIL] {name}" + (f" -- {detail}" if detail else "")
        print(msg)
        failures.append(name)


def evaluated_counts(obj):
    """Realizes obj's modifier stack (Geometry Nodes included) through the
    active depsgraph and returns (vertex_count, face_count) of the actual
    result a viewport/render would show -- reading obj.data directly would
    only see the sparse pre-modifier point cloud, not what the GN graph
    actually produced."""
    deps = bpy.context.evaluated_depsgraph_get()
    eval_obj = obj.evaluated_get(deps)
    mesh = eval_obj.to_mesh()
    counts = (len(mesh.vertices), len(mesh.polygons))
    eval_obj.to_mesh_clear()
    return counts


def per_box_aabbs(obj, n_verts_per_box=8):
    """Every add_box-style builder in this file emits vertices in
    sequential 8-per-box groups (regardless of how many logical
    tiles/runs got merged into that box) -- this reads them back as a
    list of (x0,x1,y0,y1,z0,z1) world-space bounding boxes, one per box,
    for geometric sanity checks a pure vertex/face COUNT can't catch."""
    aabbs = []
    verts = obj.data.vertices
    n_boxes = len(verts) // n_verts_per_box
    for b in range(n_boxes):
        base = b * n_verts_per_box
        coords = [obj.matrix_world @ verts[base + k].co for k in range(n_verts_per_box)]
        xs = [c.x for c in coords]
        ys = [c.y for c in coords]
        zs = [c.z for c in coords]
        aabbs.append((min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)))
    return aabbs


def aabb_overlap(a, b, eps=0.02):
    """eps shrinks each box slightly before testing -- two boxes that are
    merely flush/touching (e.g. a stair's walkway edge against a wall's
    inner face, which is completely normal) shouldn't count as
    overlapping; only genuine interpenetration should."""
    ax0, ax1, ay0, ay1, az0, az1 = a
    bx0, bx1, by0, by1, bz0, bz1 = b
    return (
        ax0 < bx1 - eps and ax1 > bx0 + eps
        and ay0 < by1 - eps and ay1 > by0 + eps
        and az0 < bz1 - eps and az1 > bz0 + eps
    )


print(f"Loading addon from: {ADDON_PATH}")
spec = importlib.util.spec_from_file_location("game_level_architect", ADDON_PATH)
addon = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = addon
spec.loader.exec_module(addon)
addon.register()

scene = bpy.context.scene

# The checks live in tests/suite/. The parts run in name order in this one namespace:
# later parts build on the scene and variables of earlier ones.
SUITE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "suite")
for _part in sorted(f for f in os.listdir(SUITE_DIR) if f.endswith(".py")):
    _path = os.path.join(SUITE_DIR, _part)
    with open(_path, encoding="utf-8") as _f:
        exec(compile(_f.read(), _path, "exec"), globals())

# ==============================================================================
print()
if failures:
    print(f"{len(failures)} CHECK(S) FAILED:")
    for name in failures:
        print(f"  - {name}")
    sys.exit(1)
else:
    print("ALL CHECKS PASSED")
    sys.exit(0)
