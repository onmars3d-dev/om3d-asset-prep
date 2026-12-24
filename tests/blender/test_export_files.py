# SPDX-License-Identifier: GPL-3.0-or-later
"""Batch Export: which files are written, and which objects are left out."""
import os
import stat
import unittest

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

    def test_a_collection_with_and_one_without_the_prefix_stop_the_export(self):
        helpers.cube("SM_A_low", col=helpers.add_collection("Crate"))
        helpers.cube("SM_B_low", col=helpers.add_collection("SM_Crate"))
        self.check_stopped(self.export(group_by="COLLECTION"), "Crate", "SM_Crate")

    def test_the_dry_run_says_so_too(self):
        helpers.cube("SM_Crate_Body_low")
        helpers.cube("SM_crate_Lid_low", (3, 0, 0))
        self.check_stopped(self.export(dry_run=True), "Crate", "crate")

    def test_a_low_and_high_suffix_that_differ_only_in_case_stop_the_export(self):
        self.convention(low_suffix="lo", high_suffix="LO")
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

    def test_a_collection_that_is_named_with_the_prefix(self):
        self.gun("SM_Gun")
        helpers.cube("strap", col=bpy.data.collections["SM_Gun"])
        files = {"Gun/SM_Gun.fbx": "4 meshes, 48 tris"}
        self.assertEqual(self.planned(), files)
        self.make_groups(groups_move=True)   # only the strap and the collision mesh stay in SM_Gun
        self.assertEqual(self.planned(), files)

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


class HighsOffTheConvention(helpers.SceneTest):
    """With Group By Collection a mesh can have any name. One that says high, hi, hp or highpoly
    is still a high: it has no place in a game file or in the low file of a bake."""

    def setUp(self):
        super().setUp()
        col = helpers.add_collection("Crate")
        for name in ("lid", "lid_high", "Crate_Body_HP.001"):
            helpers.cube(name, col=col)

    def meshes(self, rel):
        return sorted(helpers.import_fbx(self.path(rel)))

    def test_the_unreal_preset_skips_and_lists_them(self):
        lines = self.export(group_by="COLLECTION")
        for name in ("lid_high", "Crate_Body_HP.001"):
            self.assertIn(f"SKIP {name}: high poly by its name (highs off in this preset)", lines)
        self.assertEqual(self.files(), ["Crate/SM_Crate.fbx"])
        self.assertEqual(self.meshes("Crate/SM_Crate.fbx"), ["lid"])

    def test_a_low_of_something_high_is_not_one(self):
        helpers.cube("high_shelf_low", col=bpy.data.collections["Crate"])
        self.export(group_by="COLLECTION")
        self.assertEqual(self.meshes("Crate/SM_Crate.fbx"), ["high_shelf", "lid"])

    def test_the_bake_presets_put_them_in_the_high_file_under_their_own_name(self):
        for merge in (True, False):
            with self.subTest(merge=merge):
                self.setUp()
                self.export("SUBSTANCE", group_by="COLLECTION", merge_highs=merge)
                self.assertEqual(self.files(), ["Crate/SM_Crate_high.fbx", "Crate/SM_Crate_low.fbx"])
                self.assertEqual(self.meshes("Crate/SM_Crate_low.fbx"), ["lid"])
                self.assertEqual(self.meshes("Crate/SM_Crate_high.fbx"), ["Crate_Body_HP", "lid_high"])


class OwnConvention(helpers.SceneTest):
    """Another separator or other suffixes in the add-on preferences."""

    def test_lods_and_collision_go_with_their_asset_whatever_the_separator(self):
        self.convention(separator="-")
        for name in ("SM_Crate-low", "SM_Crate-low-LOD1", "UCX_SM_Crate_01", "UCX_SM_Crate-low_02"):
            helpers.cube(name)
        lines = self.export()
        self.assertEqual([l for l in lines if l.startswith(("SKIP ", "WARN "))], [])
        self.assertEqual(self.files(), ["Crate/SM_Crate-LOD1.fbx", "Crate/SM_Crate.fbx"])
        self.assertEqual(sorted(helpers.import_fbx(self.path("Crate/SM_Crate.fbx"))),
                         ["SM_Crate", "UCX_SM_Crate_01", "UCX_SM_Crate_02"])

    def test_a_high_is_known_by_your_own_suffix(self):
        self.convention(low_suffix="lowres", high_suffix="highres")
        col = helpers.add_collection("Crate")
        for name in ("lid_lowres", "lid_highres"):
            helpers.cube(name, col=col)
        lines = self.export(group_by="COLLECTION")
        self.assertIn("SKIP lid_highres: high poly by its name (highs off in this preset)", lines)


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


class ScenePrepWarnings(helpers.SceneTest):
    def test_they_are_only_about_objects_that_are_exported(self):
        helpers.cube("SM_Crate_low")
        helpers.cube("SM_Crate_high").scale = (2, 2, 1)
        helpers.update()
        bpy.ops.om3d.scene_prep_check()
        for preset, listed in (("UNREAL", False), ("MARMOSET", True)):
            with self.subTest(preset=preset):
                lines = self.export(preset, dry_run=True)
                self.assertEqual(any(line.startswith("WARN Scene Prep") for line in lines), listed,
                                 lines)


class PresetSettings(helpers.SceneTest):
    """They live in the add-on preferences. Blender only saves those on exit when they are
    marked as changed."""

    def setUp(self):
        super().setUp()
        self.preset = helpers.prefs().preset_unreal
        self.addCleanup(setattr, self.preset, "triangulate", False)

    def test_an_edit_in_the_panel_is_saved(self):
        bpy.context.preferences.is_dirty = False
        self.preset.triangulate = True
        self.assertTrue(bpy.context.preferences.is_dirty)

    def test_reset_preset_is_saved(self):
        self.preset.triangulate = True
        bpy.context.preferences.is_dirty = False
        bpy.ops.om3d.export_reset_preset()
        self.assertFalse(self.preset.triangulate)
        self.assertTrue(bpy.context.preferences.is_dirty)


def add_instancing(obj, realize=False):
    """Give obj a Geometry Nodes modifier that turns its geometry into an instance, and with
    realize back into real geometry."""
    group = bpy.data.node_groups.new("Links", "GeometryNodeTree")
    for in_out in ("INPUT", "OUTPUT"):
        group.interface.new_socket("Geometry", in_out=in_out, socket_type="NodeSocketGeometry")
    last = group.nodes.new("NodeGroupInput")
    for kind in ["GeometryNodeGeometryToInstance", *["GeometryNodeRealizeInstances"] * realize,
                 "NodeGroupOutput"]:
        node = group.nodes.new(kind)
        group.links.new(last.outputs[0], node.inputs[0])
        last = node
    obj.modifiers.new("Links", "NODES").node_group = group


class FilesThatCannotBeWritten(helpers.SceneTest):
    """The panel, the message and the log say what is wrong in one line. The rest is exported."""

    CRATE = os.path.join("Crate", "SM_Crate.fbx")

    def setUp(self):
        super().setUp()
        helpers.cube("SM_Barrel_low", (3, 0, 0))
        helpers.cube("SM_Crate_low")

    def result(self):
        """(the panel's line about SM_Crate.fbx, the message) of an export that fails."""
        try:
            os.remove(self.path("Barrel/SM_Barrel.fbx"))
        except FileNotFoundError:
            pass
        lines = self.export()
        self.assertEqual([line.split(" ")[0] for line in lines], ["ASSET", "FILE", "ASSET", "FAIL", "LOG"])
        self.assertTrue(os.path.exists(self.path("Barrel/SM_Barrel.fbx")))
        with open(self.path("om3d_export_log.txt"), encoding="utf-8") as fh:
            self.assertNotIn("Traceback", fh.read())
        with self.assertRaises(RuntimeError) as stopped:   # scripts get the message as an exception
            bpy.ops.om3d.export_batch()
        return lines[3], str(stopped.exception).strip()

    def assert_blocked(self):
        with open(self.path(self.CRATE), "rb") as fh:
            before = fh.read()
        why = "read-only or open in another program"
        self.assertEqual(self.result(), (f"FAIL {self.CRATE}|{why}",
                                         f"Error: 1 of 2 files failed. {self.CRATE}: {why}"))
        with open(self.path(self.CRATE), "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_a_read_only_file(self):
        self.export()
        os.chmod(self.path(self.CRATE), stat.S_IREAD)
        self.addCleanup(os.chmod, self.path(self.CRATE), stat.S_IWRITE)
        self.assert_blocked()

    @unittest.skipUnless(os.name == "nt", "only Windows keeps others from writing an open file")
    def test_a_file_that_is_open_in_another_program(self):
        import _winapi
        self.export()
        handle = _winapi.CreateFile(self.path(self.CRATE), _winapi.GENERIC_READ, 1, 0,   # 1: others may read
                                    _winapi.OPEN_EXISTING, 0, 0)
        self.addCleanup(_winapi.CloseHandle, handle)
        self.assert_blocked()

    def test_another_error_is_one_line_too(self):
        os.makedirs(self.path(self.CRATE))   # a folder where the file should be
        line, message = self.result()
        self.assertIn("Permission", line)
        self.assertEqual(len(message.split("\n")), 1, message)


class Instances(helpers.SceneTest):
    """The FBX holds the object's own mesh. Instances it shows are not part of that."""

    def warnings(self, lines):
        return [line for line in lines if line.startswith("WARN ")]

    def warning(self, name):
        return (f"WARN {name}: its instances are not in the file. Add a Realize Instances node, "
                "or use Make Instances Real")

    @helpers.since_4_5
    def test_objects_that_show_instances_are_named(self):
        for part in ("Body", "Bolts", "Hidden", "Real"):
            helpers.cube(f"SM_Lamp_{part}_low")
        objs = bpy.data.objects
        add_instancing(objs["SM_Lamp_Bolts_low"])
        add_instancing(objs["SM_Lamp_Hidden_low"])
        objs["SM_Lamp_Hidden_low"].hide_set(True)
        add_instancing(objs["SM_Lamp_Real_low"], realize=True)
        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run):
                self.assertEqual(self.warnings(self.export(dry_run=dry_run)), [
                    self.warning("SM_Lamp_Bolts_low"), self.warning("SM_Lamp_Hidden_low")])
        self.assertEqual(self.files(), ["Lamp/SM_Lamp.fbx"])

    @helpers.since_4_5
    def test_instances_on_verts_count_too(self):
        helpers.cube("SM_Lamp_low").instance_type = "VERTS"
        helpers.cube("Spike", size=0.1).parent = bpy.data.objects["SM_Lamp_low"]
        self.assertEqual(self.warnings(self.export(dry_run=True)), [self.warning("SM_Lamp_low")])

    def test_an_object_that_is_turned_off_does_not_stop_the_export(self):
        helpers.cube("SM_Lamp_low").hide_viewport = True
        self.assertEqual(self.warnings(self.export()), [])
        self.assertEqual(self.files(), ["Lamp/SM_Lamp.fbx"])

    @helpers.since_4_5
    def test_a_high_is_only_named_when_highs_are_exported(self):
        helpers.cube("SM_Lamp_low")
        add_instancing(helpers.cube("SM_Lamp_high"))
        for preset, expected in (("UNREAL", []), ("MARMOSET", [self.warning("SM_Lamp_high")])):
            with self.subTest(preset=preset):
                self.assertEqual(self.warnings(self.export(preset, dry_run=True)), expected)


class NotAMesh(helpers.SceneTest):
    """Curves, text and the like can't go into the FBX as they are."""

    def curve(self, name, bevel, **kw):
        data = bpy.data.curves.new(name, "CURVE")
        data.dimensions, data.bevel_depth = "3D", bevel
        spline = data.splines.new("POLY")
        spline.points.add(1)
        spline.points[1].co = (0, 0, 3, 1)
        return helpers.add_object(name, data, **kw)

    def skipped(self, lines):
        return sorted(line for line in lines if line.startswith("SKIP "))

    def test_curves_text_metaballs_and_instances_are_listed(self):
        helpers.cube("SM_Lamp_low")
        self.curve("SM_Lamp_Cable_low", bevel=0.1)
        logo = bpy.data.curves.new("Logo", "FONT")
        logo.body = "OM3D"
        helpers.add_object("Logo", logo)
        for name in ("Glue", "Glue.001"):   # one shape for Blender, held by the first
            glue = bpy.data.metaballs.new(name)
            glue.elements.new()
            helpers.add_object(name, glue)
        bulbs = bpy.data.collections.new("Bulbs")
        helpers.cube("Bulb", col=bulbs)
        bulb = helpers.add_object("SM_Lamp_Bulb_low", None)
        bulb.instance_type, bulb.instance_collection = "COLLECTION", bulbs
        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run):
                lines = self.export(dry_run=dry_run)
                self.assertEqual(self.skipped(lines), [
                    "SKIP Glue: metaball, not a mesh: convert it to a mesh first",
                    "SKIP Logo: text, not a mesh: convert it to a mesh first",
                    "SKIP SM_Lamp_Bulb_low: collection instance: use Make Instances Real first",
                    "SKIP SM_Lamp_Cable_low: curve, not a mesh: convert it to a mesh first"])
        self.assertEqual(self.files(), ["Lamp/SM_Lamp.fbx"])

    def test_a_curve_that_only_carries_instances_is_listed(self):
        helpers.cube("SM_Lamp_low")
        add_instancing(self.curve("SM_Lamp_Chain_low", bevel=0))
        self.assertEqual(self.skipped(self.export(dry_run=True)), [
            "SKIP SM_Lamp_Chain_low: curve, not a mesh: convert it to a mesh first"])

    def test_a_curve_that_is_turned_off_is_listed_too(self):
        helpers.cube("SM_Lamp_low")
        self.curve("SM_Lamp_Cable_low", bevel=0.1).hide_viewport = True
        self.assertEqual(self.skipped(self.export(dry_run=True)), [
            "SKIP SM_Lamp_Cable_low: curve, not a mesh: convert it to a mesh first"])

    def test_a_high_is_only_listed_when_highs_are_exported(self):
        helpers.cube("SM_Lamp_low")
        self.curve("SM_Lamp_Cable_high", bevel=0.1)
        for preset, listed in (("UNREAL", 0), ("MARMOSET", 1)):
            with self.subTest(preset=preset):
                self.assertEqual(len(self.skipped(self.export(preset, dry_run=True))), listed)

    def test_a_high_with_a_free_name_is_listed_in_every_preset(self):
        """Its name only suggests that it is a high, so it doesn't disappear without a word."""
        helpers.cube("SM_Lamp_low")
        self.curve("cable_high", bevel=0.1)
        for preset in ("UNREAL", "MARMOSET"):
            with self.subTest(preset=preset):
                self.assertEqual(self.skipped(self.export(preset, dry_run=True)), [
                    "SKIP cable_high: curve, not a mesh: convert it to a mesh first"])

    def test_export_for_baking_lists_them_too(self):
        for name in ("SM_Lamp_low", "SM_Lamp_high", "SM_Lamp_Cable_low"):
            helpers.cube(name)
        self.curve("SM_Lamp_Cable_high", bevel=0.1)
        self.scene.om3d_bake_prep.scope = "ALL"
        self.scene.om3d_export.root = self.folder
        helpers.update()
        bpy.ops.om3d.bake_export(target="MARMOSET", dry_run=True)
        self.assertEqual(self.skipped(self.scene.om3d_bake_prep.export_lines.split("\n")), [
            "SKIP SM_Lamp_Cable_high: curve, not a mesh: convert it to a mesh first",
            "SKIP SM_Lamp_Cable_low: no high to bake from"])

    def test_objects_without_a_surface_are_not_listed(self):
        helpers.cube("SM_Lamp_low")
        self.curve("Path for an array", bevel=0)
        helpers.add_object("Group", None)
        helpers.add_object("Camera", bpy.data.cameras.new("Camera"))
        helpers.add_object("Sun", bpy.data.lights.new("Sun", "SUN"))
        helpers.add_object("Rig", bpy.data.armatures.new("Rig"))
        helpers.add_object("Lattice", bpy.data.lattices.new("Lattice"))
        self.assertEqual(self.skipped(self.export(dry_run=True)), [])


class ExportForBaking(helpers.SceneTest):
    """Only complete pairs go into the files. What stays out must not go unnoticed."""

    def test_what_has_no_counterpart_is_listed_in_the_panel_and_in_the_log(self):
        for name in ("SM_Crate_Body_low", "SM_Crate_Body_high", "pCube3", "SM_Crate_Bolts_high",
                     "SM_Crate_Handle_low"):
            helpers.cube(name)
        self.scene.om3d_bake_prep.scope = "ALL"
        self.scene.om3d_export.root = self.folder
        helpers.update()
        left_out = ["SM_Crate_Handle_low: no high to bake from", "SM_Crate_Bolts_high: no low to bake onto",
                    "pCube3: not named for baking"]
        for dry_run in (True, False):
            with self.subTest(dry_run=dry_run):
                bpy.ops.om3d.bake_export(target="SUBSTANCE", dry_run=dry_run)
                lines = self.scene.om3d_bake_prep.export_lines.split("\n")
                self.assertEqual([line[5:] for line in lines if line.startswith("SKIP ")], left_out)
        with open(self.path("om3d_export_log.txt"), encoding="utf-8") as log:
            self.assertIn("\n".join(["Skipped"] + [f"  {text}" for text in left_out]), log.read())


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

    def test_one_with_a_child_that_is_on_is_skipped_too(self):
        """Blender works out where it is for the child, but still not its modifiers."""
        child = helpers.cube("Child")
        child.parent = self.build()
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
