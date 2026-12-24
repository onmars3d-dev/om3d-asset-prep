# SPDX-License-Identifier: GPL-3.0-or-later
"""While OM3D Retopo Draw runs it works on the edit mesh. A button that leaves Edit Mode,
even for a moment, would take that mesh away from under it."""
import bmesh
import bpy

import helpers


class WhileRetopoDrawRuns(helpers.SceneTest):
    def setUp(self):
        super().setUp()
        for i, name in enumerate("AB"):
            for kind in ("low", "high"):
                helpers.cube(f"SM_{name}_{kind}", (i * 3, 0, 0), 1 if kind == "low" else 1.01)
        self.obj = bpy.data.objects["SM_A_low"]
        self.obj.scale = (2, 2, 2)
        lows, highs = helpers.add_collection("Lows"), helpers.add_collection("Highs")
        for obj in self.scene.objects:
            (lows if obj.name.endswith("low") else highs).objects.link(obj)
        bake = self.scene.om3d_bake_prep
        bake.name_low, bake.name_high = lows, highs
        self.scene.om3d_export.root = self.folder
        helpers.update()
        bpy.ops.om3d.scene_prep_check()
        bpy.ops.om3d.bake_pair()
        # Retopo Draw sets this flag; the add-on itself isn't needed
        bpy.types.WindowManager.om3d_topo_running = bpy.props.BoolProperty()
        self.addCleanup(self.remove_flag)

    def remove_flag(self):
        bpy.context.window_manager.om3d_topo_running = False
        del bpy.types.WindowManager.om3d_topo_running
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")

    def run_all(self, expected, *buttons):
        """Press each button during a session and check that the session's mesh is still there."""
        for name, settings in buttons:
            bpy.context.window_manager.om3d_topo_running = False
            if bpy.context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            bpy.context.view_layer.objects.active = self.obj
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.context.window_manager.om3d_topo_running = True
            held = bmesh.from_edit_mesh(self.obj.data)
            with self.subTest(name, **settings):
                self.assertEqual(getattr(bpy.ops.om3d, name)(**settings), {expected})
                self.assertTrue(held.is_valid)
                self.assertEqual((self.obj.mode, len(held.verts)), ("EDIT", 8))

    def test_buttons_that_leave_edit_mode_wait(self):
        self.run_all("CANCELLED",
                     ("export_batch", {}), ("bake_export", {}),
                     ("bake_select", {"what": "ALL_PAIRS"}),
                     ("scene_prep_select", {"key": "scale_unapplied"}),
                     ("scene_prep_select_elements", {"key": "ngons"}),
                     ("scene_prep_fix_issue", {"key": "scale_unapplied"}),
                     ("scene_prep_fix", {}), ("bake_pair", {}), ("bake_name_apply", {}))
        self.assertEqual(self.files(), [])

    def test_the_others_work(self):
        self.run_all("FINISHED",
                     ("export_batch", {"dry_run": True}), ("bake_export", {"dry_run": True}),
                     ("bake_explode", {}), ("bake_reset", {}), ("bake_groups", {}),
                     ("bake_name_preview", {}), ("scene_prep_check", {}))
