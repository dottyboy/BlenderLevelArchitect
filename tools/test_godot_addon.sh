#!/usr/bin/env bash
# Checks the Godot addon in a throwaway project, on the demo level and a freshly generated tank.
# Usage: tools/test_godot_addon.sh <godot> <blender>
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
GODOT="$1"; BLENDER="$2"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
cp -r "$ROOT/godot/addons" "$WORK/"
cp -r "$ROOT/examples/godot_dungeon_demo/level" "$WORK/"
rm -f "$WORK"/level/*.import
cp "$ROOT/tests/godot/test.gd" "$WORK/"
printf 'config_version=5\n' > "$WORK/project.godot"
cat > "$WORK/tank.py" <<PY
import sys, bpy
sys.path.insert(0, "$ROOT")
import game_level_architect as g
g.register()
g.export_vehicle(bpy.context, g.build_vehicle(bpy.context, 'TANK'), "$WORK/tank.glb")
PY
"$BLENDER" -b --factory-startup -P "$WORK/tank.py" > /dev/null
"$GODOT" --headless --path "$WORK" --import > /dev/null 2>&1
"$GODOT" --headless --path "$WORK" -s test.gd
