# SPDX-License-Identifier: GPL-3.0-or-later
"""Batch Export: which files are written, and which objects are left out."""
import bpy

import helpers


class SameFile(helpers.SceneTest):
    """Two assets that would land in the same file on disk."""

    def check_stopped(self, lines, a, b):
        self.assertTrue(lines[0].startswith("ERR "), lines)
        self.assertIn(a, lines[0])
        self.assertIn(b, lines[0])
        self.assertEqual(self.files(), [])

    def test_names_that_differ_only_in_case_stop_the_export(self):
        helpers.cube("SM_Crate_Body_low")
        helpers.cube("SM_crate_Lid_low", (3, 0, 0))
        self.check_stopped(self.export(), "Crate", "crate")

    def test_collections_with_the_same_disk_name_stop_the_export(self):
        helpers.cube("SM_A_low", col=helpers.add_collection("Props/Old"))
        helpers.cube("SM_B_low", col=helpers.add_collection("Props_Old"))
        self.check_stopped(self.export(group_by="COLLECTION"), "Props/Old", "Props_Old")

    def test_the_dry_run_says_so_too(self):
        helpers.cube("SM_Crate_Body_low")
        helpers.cube("SM_crate_Lid_low", (3, 0, 0))
        self.check_stopped(self.export(dry_run=True), "Crate", "crate")

    def test_a_low_and_high_suffix_that_differ_only_in_case_stop_the_export(self):
        p = helpers.prefs()
        for key, value in (("low_suffix", "lo"), ("high_suffix", "LO")):
            setattr(p, key, value)
            self.addCleanup(p.property_unset, key)
        helpers.cube("SM_Box_lo")
        helpers.cube("SM_Box_LO")
        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run):
                self.check_stopped(self.export("SUBSTANCE", dry_run=dry_run), "low", "high")

    def test_different_assets_still_export(self):
        helpers.cube("SM_Crate_low")
        helpers.cube("SM_Barrel_low", (3, 0, 0))
        self.export()
        self.assertEqual(self.files(), ["Barrel/SM_Barrel.fbx", "Crate/SM_Crate.fbx"])


class TurnedOffObjects(helpers.SceneTest):
    """Blender doesn't evaluate objects that are disabled in viewports or in an excluded
    collection, so their modifiers can't be exported."""

    def build(self, excluded=True):
        helpers.cube("SM_Crate_low")
        col = helpers.add_collection("Highs")
        high = helpers.cube("SM_Crate_high", col=col)
        high.modifiers.new("Subdivision", "SUBSURF").levels = 3
        if excluded:
            bpy.context.view_layer.layer_collection.children["Highs"].exclude = True
        return high

    def skipped(self, lines, name):
        return any(line.startswith(f"SKIP {name}: ") and "excluded" in line for line in lines)

    def test_a_high_in_an_excluded_collection_is_skipped_and_listed(self):
        self.build()
        lines = self.export("MARMOSET")
        self.assertTrue(self.skipped(lines, "SM_Crate_high"), lines)
        self.assertEqual(self.files(), ["Crate/SM_Crate_low.fbx"])

    def test_a_high_disabled_in_viewports_is_skipped_and_listed(self):
        self.build(excluded=False).hide_viewport = True
        lines = self.export("MARMOSET")
        self.assertTrue(self.skipped(lines, "SM_Crate_high"), lines)
        self.assertEqual(self.files(), ["Crate/SM_Crate_low.fbx"])

    def test_export_for_baking_skips_it_too(self):
        self.build()
        self.scene.om3d_bake_prep.scope = "ALL"
        self.scene.om3d_export.root = self.folder
        helpers.update()
        bpy.ops.om3d.bake_export(target="SUBSTANCE", dry_run=True)
        lines = self.scene.om3d_bake_prep.export_lines.split("\n")
        self.assertTrue(self.skipped(lines, "SM_Crate_high"), lines)

    def test_a_hidden_high_still_exports_with_its_modifiers(self):
        self.build(excluded=False).hide_set(True)
        lines = self.export("MARMOSET")
        self.assertFalse(self.skipped(lines, "SM_Crate_high"), lines)
        (copy,) = helpers.import_fbx(self.path("Crate/SM_Crate_high.fbx")).values()
        self.assertEqual(len(copy.data.polygons), 768)

    def test_an_excluded_mesh_without_modifiers_still_exports(self):
        self.build().modifiers.clear()
        self.export("MARMOSET")
        self.assertEqual(self.files(), ["Crate/SM_Crate_high.fbx", "Crate/SM_Crate_low.fbx"])

    def test_the_unreal_preset_does_not_list_highs_it_leaves_out_anyway(self):
        self.build()
        lines = self.export("UNREAL")
        self.assertFalse(self.skipped(lines, "SM_Crate_high"), lines)
