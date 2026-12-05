# ==============================================================================
# Work modes, the workflow panel and the world generator operator.
print("\n--- Work modes and world panel ---")
for mode, tab in (('STRUCTURES', 'STRUCTURES'), ('EXPORT', 'EXPORT'), ('LEVEL', 'SETUP')):
    scene.gla_mode = mode
    check("Modes: %s opens its sidebar tab" % mode, scene.wfc_active_tab == tab, scene.wfc_active_tab)
scene.wfc_active_tab = 'WALLS'
scene.gla_mode = 'PLANS'
scene.gla_mode = 'LEVEL'
check("Modes: going back to Level keeps the tab that was open", scene.wfc_active_tab == 'WALLS')
for mode, _tab in addon.MODES:
    scene.gla_mode = mode[0]
    log = {"props": [], "ops": [], "sections": []}
    try:
        _draw_panel(_FakeLayout(log, False))
        addon._draw_actions(_FakeLayout(log, False), scene)
        drew = True
    except Exception as exc:  # noqa
        drew = False
        print("   draw error:", repr(exc))
    check("Modes: %s draws the sidebar and the workflow actions" % mode[0], drew and bool(log["ops"]))
    check("Modes: %s shows the Plans sub-panel only in Plans" % mode[0],
          addon.VIEW3D_PT_GLAPlans.poll(bpy.context) == (mode[0] == 'PLANS')
          and addon.VIEW3D_PT_GLAWorld.poll(bpy.context) == (mode[0] == 'WORLD'))

scene.gla_mode = 'WORLD'
scene.gla_world_size, scene.gla_world_res, scene.gla_world_chunk = 400.0, 8.0, 32
scene.gla_world_monuments, scene.gla_world_erosion, scene.gla_world_meander = False, 0.3, 0.5
check("World panel: Generate World builds a world", bpy.ops.object.gla_world_generate() == {'FINISHED'})
_count = len([o for c in bpy.data.collections if c.get("gla_world") for o in c.objects])
bpy.ops.object.gla_world_generate()
check("World panel: generating again replaces the world instead of stacking a second one",
      len([c for c in bpy.data.collections if c.get("gla_world")]) == 1
      and len([o for c in bpy.data.collections if c.get("gla_world") for o in c.objects]) == _count and _count > 0)
_dir = os.path.join(tempfile.mkdtemp(), "world") + os.sep
check("World panel: Export World writes the chunks and the manifest",
      bpy.ops.object.gla_world_export('EXEC_DEFAULT', directory=_dir) == {'FINISHED'} and os.path.exists(os.path.join(_dir, "world.json")))
scene.gla_world_size, scene.gla_world_seed, scene.gla_world_monuments = 800.0, 3, True
bpy.ops.object.gla_world_generate()
_first = {i for i in addon.plan_list_ids() if i.startswith("wg_")}
scene.gla_world_monuments = False
bpy.ops.object.gla_world_generate()
check("World panel: the previous world's monuments are removed on regeneration",
      bool(_first) and not any(i.startswith("wg_") for i in addon.plan_list_ids())
      and not any(o.name.startswith("PB_wg_") for o in bpy.data.objects), str(sorted(_first))[:200])
scene.gla_world_size, scene.gla_world_res = 8000.0, 1.0
try:
    _refused = bpy.ops.object.gla_world_generate() == {'CANCELLED'}
except RuntimeError:
    _refused = True
check("World panel: an oversized map is refused", _refused)
scene.gla_mode = 'LEVEL'
