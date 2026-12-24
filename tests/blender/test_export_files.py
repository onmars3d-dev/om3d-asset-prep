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


class GroupByCollection(helpers.SceneTest):
    """The file is named after the collection the artist made. Other collections an object
    can be in don't count, even when their name comes first in the alphabet."""

    def gun(self, collection):
        col = helpers.add_collection(collection)
        for part in ("Grip", "Barrel"):
            for role in ("low", "high"):
                helpers.cube(f"SM_Gun_{part}_{role}", col=col)
        helpers.cube("UCX_SM_Gun_01", col=col)

    def planned(self):
        """{file: what the dry run says is in it}"""
        lines = self.export(dry_run=True, group_by="COLLECTION")
        return dict(line[5:].replace("\\", "/").split("|") for line in lines if line.startswith("FILE "))

    def make_groups(self, **settings):
        for key, value in settings.items():
            setattr(self.scene.om3d_bake_prep, key, value)
        self.scene.om3d_bake_prep.scope = "ALL"
        helpers.update()
        bpy.ops.om3d.bake_groups()

    def test_making_bake_groups_does_not_change_the_files(self):
        for name in ("Weapons", "Armory"):   # after and before SM_Gun... in the alphabet
            with self.subTest(collection=name):
                helpers.empty_scene(self)
                self.gun(name)
                before = self.planned()
                self.assertEqual(list(before), [f"{name}/SM_{name}.fbx"])
                self.make_groups()
                self.assertEqual(self.planned(), before)

    def test_objects_that_are_only_in_bake_groups_go_by_the_asset_in_their_name(self):
        self.gun("Weapons")
        self.make_groups(groups_move=True)   # the collision mesh stays behind in Weapons
        self.assertEqual(self.planned(), {"Gun/SM_Gun.fbx": "3 meshes, 36 tris"})

    def test_the_collection_of_the_physics_simulation_does_not_count(self):
        self.gun("Weapons")
        before = self.planned()
        obj = self.scene.objects["SM_Gun_Grip_low"]
        bpy.context.view_layer.objects.active = obj
        bpy.ops.rigidbody.object_add()
        self.assertIn("RigidBodyWorld", [c.name for c in obj.users_collection])
        self.assertEqual(self.planned(), before)

    def test_objects_outside_any_collection_are_skipped_and_listed(self):
        helpers.cube("SM_Gun_Grip_low")
        helpers.cube("SM_Gun_Grip_high")
        self.make_groups()
        lines = self.export(dry_run=True, group_by="COLLECTION")
        self.assertIn("SKIP SM_Gun_Grip_low: not in a collection", lines)


class ExplodedPairs(helpers.SceneTest):
    """Explode is meant for the bake. A game asset must not go out in pieces unnoticed."""

    def setUp(self):
        super().setUp()
        for part, z in (("Body", 0), ("Lid", 1)):
            for role in ("low", "high"):
                helpers.cube(f"SM_Crate_{part}_{role}", (0, 0, z))
        self.scene.om3d_bake_prep.scope = "ALL"

    def warned(self, preset, dry_run=True):
        return any(line.startswith("WARN ") and "exploded" in line
                   for line in self.export(preset, dry_run=dry_run))

    def test_the_unreal_preset_warns_until_reset(self):
        self.assertFalse(self.warned("UNREAL"))
        bpy.ops.om3d.bake_explode()
        self.assertTrue(self.warned("UNREAL"))
        self.assertTrue(self.warned("UNREAL", dry_run=False))
        self.assertEqual(self.files(), ["Crate/SM_Crate.fbx"])   # a warning, not a stop
        bpy.ops.om3d.bake_reset()
        self.assertFalse(self.warned("UNREAL"))

    def test_the_bake_presets_do_not_warn(self):
        bpy.ops.om3d.bake_explode()
        for preset in ("SUBSTANCE", "MARMOSET"):
            self.assertFalse(self.warned(preset), preset)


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
