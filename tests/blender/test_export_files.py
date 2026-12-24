# SPDX-License-Identifier: GPL-3.0-or-later
"""Batch Export: which files are written, and which objects are left out."""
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

    def test_different_assets_still_export(self):
        helpers.cube("SM_Crate_low")
        helpers.cube("SM_Barrel_low", (3, 0, 0))
        self.export()
        self.assertEqual(self.files(), ["Barrel/SM_Barrel.fbx", "Crate/SM_Crate.fbx"])
