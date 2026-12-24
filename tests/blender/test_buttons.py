# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings a button must not remember from the last time it ran.

A click passes True as the second argument, which is what makes Blender fill in the
settings that aren't given from the operator's last run. A plain call from a script doesn't.
"""
import bmesh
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


class UndoSteps(helpers.SceneTest):
    """The lists are part of the scene, so a button that fills one has to add an undo step.
    Without it, Ctrl+Z after the next change goes back to before the list was made."""

    def setUp(self):
        super().setUp()
        self.low = helpers.cube("SM_A_low")
        helpers.cube("SM_A_high")
        self.low.scale = (2, 2, 2)
        self.prep.scope = self.scene.om3d_bake_prep.scope = "ALL"
        bpy.ops.ed.undo_push(message="Scale")

    def issues(self):
        return {i.key: i.object_count for i in bpy.context.scene.om3d_scene_prep.issues}

    def change(self):
        """Any later change, as a step of its own."""
        bpy.context.scene.objects["SM_A_high"].location.x += 1
        bpy.ops.ed.undo_push(message="Move")

    def test_check_scene(self):
        bpy.ops.om3d.scene_prep_check(*CLICK)
        listed = self.issues()
        bpy.ops.om3d.scene_prep_fix_issue(*CLICK, key="scale_unapplied")
        self.assertNotEqual(self.issues(), listed)
        bpy.ops.ed.undo()
        self.assertEqual(self.issues(), listed)
        self.assertEqual(bpy.context.scene.objects["SM_A_low"].scale[:], (2, 2, 2))

    def test_the_refresh_icon_of_one_issue(self):
        bpy.ops.om3d.scene_prep_check(*CLICK)
        bpy.context.scene.objects["SM_A_high"].scale = (2, 2, 2)
        bpy.ops.ed.undo_push(message="Scale")
        bpy.ops.om3d.scene_prep_refresh_issue(*CLICK, key="scale_unapplied")
        self.assertEqual(self.issues()["scale_unapplied"], 2)
        self.change()
        bpy.ops.ed.undo()
        self.assertEqual(self.issues()["scale_unapplied"], 2)

    def test_reset_brings_the_list_back(self):
        bpy.ops.om3d.scene_prep_check(*CLICK)
        listed = self.issues()
        bpy.ops.om3d.scene_prep_clear(*CLICK, full=True)
        self.assertEqual(self.issues(), {})
        bpy.ops.ed.undo()
        self.assertEqual(self.issues(), listed)

    def test_find_pairs(self):
        bpy.ops.om3d.bake_pair(*CLICK)
        self.change()
        bpy.ops.ed.undo()
        self.assertEqual([p.base for p in bpy.context.scene.om3d_bake_prep.pairs], ["SM_A"])
        bpy.ops.om3d.bake_clear(*CLICK)
        self.assertEqual(len(bpy.context.scene.om3d_bake_prep.pairs), 0)
        bpy.ops.ed.undo()
        self.assertEqual(len(bpy.context.scene.om3d_bake_prep.pairs), 1)

    def test_name_pairs_preview(self):
        lows, highs = (bpy.data.collections.new(n) for n in ("lows", "highs"))
        for c, name in ((lows, "SM_A_low"), (highs, "SM_A_high")):
            self.scene.collection.children.link(c)
            c.objects.link(bpy.data.objects[name])
        self.scene.om3d_bake_prep.name_low, self.scene.om3d_bake_prep.name_high = lows, highs
        bpy.ops.ed.undo_push(message="Collections")
        self.assertEqual(bpy.ops.om3d.bake_name_preview(*CLICK), {"FINISHED"})
        lines = bpy.context.scene.om3d_bake_prep.name_lines
        self.assertTrue(lines)
        self.change()
        bpy.ops.ed.undo()
        self.assertEqual(bpy.context.scene.om3d_bake_prep.name_lines, lines)

    def test_the_report_of_an_export(self):
        self.export("UNREAL", dry_run=True)
        for run in (lambda: bpy.ops.om3d.export_batch(*CLICK, dry_run=True),
                    lambda: bpy.ops.om3d.bake_export(*CLICK, target="MARMOSET", dry_run=True)):
            bpy.context.scene.om3d_export.lines = bpy.context.scene.om3d_bake_prep.export_lines = ""
            bpy.ops.ed.undo_push(message="Empty")
            run()
            lines = self.reports()
            self.assertTrue(any(lines))
            self.change()
            bpy.ops.ed.undo()
            self.assertEqual(self.reports(), lines)

    def reports(self):
        scene = bpy.context.scene
        return scene.om3d_export.lines, scene.om3d_bake_prep.export_lines


class PreviewInAnotherMode(helpers.SceneTest):
    """Preview says that nothing is changed, and that goes for the mode you are in too."""

    def setUp(self):
        super().setUp()
        self.obj = helpers.cube("SM_A_low")
        self.obj.scale = (2, 2, 2)
        self.obj.select_set(True)
        bpy.context.view_layer.objects.active = self.obj
        self.prep.scope = "ALL"

    def test_you_stay_in_the_mode(self):
        for mode in ("EDIT", "SCULPT", "WEIGHT_PAINT", "OBJECT"):
            with self.subTest(mode=mode):
                bpy.ops.object.mode_set(mode=mode)
                bpy.ops.om3d.scene_prep_fix(dry_run=True)
                self.assertEqual(self.obj.mode, mode)
                self.assertIn("SM_A_low: applied scale", self.prep.fix_lines)

    def test_it_sees_what_you_did_in_edit_mode(self):
        bpy.ops.object.mode_set(mode="EDIT")
        bmesh.from_edit_mesh(self.obj.data).verts.new((5, 5, 5))
        self.prep.fix_loose = True
        bpy.ops.om3d.scene_prep_fix(dry_run=True)
        self.assertIn("deleted 1 loose verts/edges", self.prep.fix_lines)
        self.assertEqual(len(bmesh.from_edit_mesh(self.obj.data).verts), 9)
