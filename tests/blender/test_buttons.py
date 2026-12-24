# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings a button must not remember from the last time it ran.

A click passes True as the second argument, which is what makes Blender fill in the
settings that aren't given from the operator's last run. A plain call from a script doesn't.
"""
import bpy

import helpers

CLICK = ("EXEC_DEFAULT", True)


class RememberedSettings(helpers.SceneTest):
    def test_fix_goes_back_to_the_panels_scope(self):
        a = helpers.cube("SM_A_low")
        b = helpers.cube("SM_B_low", (3, 0, 0))
        a.scale = b.scale = (2, 2, 2)
        a.select_set(True)
        self.prep.scope = "SELECTED"
        bpy.ops.om3d.scene_prep_fix(*CLICK, scope="ALL")      # changed in Adjust Last Operation
        a.scale = b.scale = (2, 2, 2)
        helpers.update()
        bpy.ops.om3d.scene_prep_fix(*CLICK)
        self.assertEqual(tuple(a.scale), (1, 1, 1))
        self.assertEqual(tuple(b.scale), (2, 2, 2))           # not selected

    def test_fix_after_a_preview_changes_things(self):
        a = helpers.cube("SM_A_low")
        a.scale = (2, 2, 2)
        self.prep.scope = "ALL"
        bpy.ops.om3d.scene_prep_fix(*CLICK, dry_run=True)
        bpy.ops.om3d.scene_prep_fix(*CLICK)
        self.assertEqual(tuple(a.scale), (1, 1, 1))

    def test_check_goes_back_to_the_panels_scope(self):
        helpers.cube("SM_A_low").select_set(True)
        helpers.cube("bad name", (3, 0, 0))
        self.prep.scope = "SELECTED"
        bpy.ops.om3d.scene_prep_check(*CLICK, scope="ALL")
        self.assertIn("name_convention", [i.key for i in self.prep.issues])
        bpy.ops.om3d.scene_prep_check(*CLICK)
        self.assertNotIn("name_convention", [i.key for i in self.prep.issues])

    def test_export_after_a_dry_run_writes_files(self):
        helpers.cube("SM_Crate_low")
        self.export("UNREAL", dry_run=True)
        bpy.ops.om3d.export_batch(*CLICK, dry_run=True)
        self.assertEqual(self.files(), [])
        bpy.ops.om3d.export_batch(*CLICK)
        self.assertEqual(len(self.files()), 1)

    def test_export_for_baking_after_a_dry_run_writes_files(self):
        helpers.cube("SM_Crate_low")
        helpers.cube("SM_Crate_high")
        self.scene.om3d_export.root = self.folder
        self.scene.om3d_bake_prep.scope = "ALL"
        bpy.ops.om3d.bake_export(*CLICK, target="MARMOSET", dry_run=True)
        self.assertEqual(self.files(), [])
        bpy.ops.om3d.bake_export(*CLICK, target="MARMOSET")
        self.assertTrue(self.files())
