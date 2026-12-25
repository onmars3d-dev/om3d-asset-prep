# SPDX-License-Identifier: GPL-3.0-or-later
"""Rename to Convention and Name Pairs: the names objects end up with."""
import os
from unittest import mock

import bpy

import helpers
from om3d_asset_prep import bake_ops
from om3d_asset_prep import name_rows
from om3d_asset_prep import operators
from om3d_asset_prep import report


class RenameTest(helpers.SceneTest):
    def rename(self, names, collection="Crate"):
        """Make a mesh per name in one collection, run Rename to Convention, and return
        {old name: new name}."""
        col = helpers.add_collection(collection)
        objs = [helpers.cube(n, (i * 3, 0, 0), col=col) for i, n in enumerate(names)]
        self.fix_only(fix_rename=True)
        return {n: o.name for n, o in zip(names, objs)}


class LodNames(RenameTest):
    def test_an_lod_with_a_good_name_is_not_flagged(self):
        helpers.cube("SM_Crate_low")
        helpers.cube("SM_Crate_low_LOD1")
        helpers.cube("Lid_LOD1")
        rep = report.run(bpy.context, "ALL")
        self.assertEqual(set(rep["issues"]["name_convention"]["objects"]), {"Lid_LOD1"})

    def test_rename_leaves_a_good_lod_name_alone(self):
        names = ["SM_Crate_low", "SM_Crate_low_LOD1", "SM_Crate_Lid_low_LOD2"]
        self.assertEqual(self.rename(names), {n: n for n in names})
        files = [l for l in self.export("UNREAL", dry_run=True) if l.startswith("FILE ")]
        self.assertEqual(len(files), 3, files)

    def test_rename_keeps_the_lod_level(self):
        self.assertEqual(self.rename(["lid", "lid_LOD1", "lid.LOD2"]),
                         {"lid": "SM_Crate_Lid_low", "lid_LOD1": "SM_Crate_Lid_low_LOD1",
                          "lid.LOD2": "SM_Crate_Lid_low_LOD2"})

    def test_lods_with_another_separator_and_other_suffixes(self):
        prefs = helpers.prefs()
        for key, value in (("prefix", "GEO-"), ("separator", "-"), ("low_suffix", "lo"), ("high_suffix", "hi")):
            self.addCleanup(setattr, prefs, key, getattr(prefs, key))
            setattr(prefs, key, value)
        names = {"lid": "GEO-Crate-Lid-lo", "lid_LOD1": "GEO-Crate-Lid-lo-LOD1"}
        self.assertEqual(self.rename(list(names)), names)
        self.assertNotIn("name_convention", report.run(bpy.context, "ALL")["issues"])
        self.fix_only(fix_rename=True)      # nothing left to rename
        self.assertEqual({o.name for o in bpy.data.objects}, set(names.values()))
        files = [l[5:].split("|")[0] for l in self.export("UNREAL", dry_run=True) if l.startswith("FILE ")]
        self.assertEqual([os.path.basename(f) for f in files], ["GEO-Crate.fbx", "GEO-Crate-LOD1.fbx"])


class RenamedPairs(RenameTest):
    """A low and a high whose old names match still match after Rename to Convention."""

    def check(self, names, collection="Crate"):
        """names: {old name: expected new name}"""
        self.assertEqual(self.rename(list(names), collection), names)
        self.scene.om3d_bake_prep.scope = "ALL"
        bpy.ops.om3d.bake_pair()
        st = self.scene.om3d_bake_prep
        self.assertEqual((st.lone_lows, st.lone_highs), ("", ""))
        return [(p.base, len(p.highs.split("\n"))) for p in st.pairs]

    def test_objects_named_like_their_collection(self):
        pairs = self.check({"Crate_low": "SM_Crate_low", "Crate_high": "SM_Crate_high"})
        self.assertEqual(pairs, [("SM_Crate", 1)])

    def test_an_extra_high_keeps_its_tag(self):
        pairs = self.check({
            "SM_Crate_Lid_Left_high_Bolts": "SM_Crate_LidLeft_high_Bolts",
            "SM_Crate_Lid_Left_high": "SM_Crate_LidLeft_high",
            "SM_Crate_Lid_Left_low": "SM_Crate_LidLeft_low"})
        self.assertEqual(pairs, [("SM_Crate_LidLeft", 2)])

    def test_an_extra_high_of_the_whole_asset(self):
        pairs = self.check({"crate_low": "SM_Crate_low", "crate_hp": "SM_Crate_high",
                            "crate_hp_bolts": "SM_Crate_high_Bolts",
                            "crate_hp_bolts.001": "SM_Crate_high_Bolts02"})
        self.assertEqual(pairs, [("SM_Crate", 3)])

    def test_words_after_low_and_high_that_match_stay_in_the_part(self):
        pairs = self.check({"lid_high_left": "SM_Crate_LidLeft_high", "lid_low_left": "SM_Crate_LidLeft_low",
                            "lid_high_01": "SM_Crate_Lid01_high", "lid_low_01": "SM_Crate_Lid01_low"})
        self.assertEqual(pairs, [("SM_Crate_Lid01", 1), ("SM_Crate_LidLeft", 1)])

    def test_a_low_of_something_high(self):
        pairs = self.check({"high_shelf_low": "SM_Crate_Shelf_low", "high_shelf_high": "SM_Crate_Shelf_high"})
        self.assertEqual(pairs, [("SM_Crate_Shelf", 1)])

    def test_junk_names_still_get_numbered_parts(self):
        self.assertEqual(self.rename(["Cube", "pCube3", "hi_lid"]),
                         {"Cube": "SM_Crate_Part01_low", "pCube3": "SM_Crate_Part02_low",
                          "hi_lid": "SM_Crate_Lid_high"})

    def test_a_second_object_named_like_the_collection_gets_a_part(self):
        self.assertEqual(self.rename(["Crate", "Crate.001"]),
                         {"Crate": "SM_Crate_low", "Crate.001": "SM_Crate_Part01_low"})


class PrefixInTheAssetName(RenameTest):
    """A collection called SM_Crate, or SM_Crate typed as the asset, is the asset Crate."""

    def test_rename_to_convention(self):
        self.assertEqual(self.rename(["lid", "SM_Crate_Body"], collection="SM_Crate"),
                         {"lid": "SM_Crate_Lid_low", "SM_Crate_Body": "SM_Crate_Body_low"})

    def test_rename_to_convention_with_a_typed_asset(self):
        self.prep.fix_asset_name = "SM_Crate"
        self.assertEqual(self.rename(["lid"], collection="Props"), {"lid": "SM_Crate_Lid_low"})

    def test_name_pairs(self):
        st = self.scene.om3d_bake_prep
        st.name_low, st.name_high = helpers.add_collection("SM_Crate_low"), helpers.add_collection("SM_Crate_high")
        for typed in ("", "SM_Crate"):
            with self.subTest(typed=typed):
                st.name_asset = typed
                low = helpers.cube("lid", col=st.name_low)
                high = helpers.cube("lid_hp", col=st.name_high)
                helpers.update()
                bpy.ops.om3d.bake_name_apply()
                self.assertEqual((low.name, high.name), ("SM_Crate_Lid_low", "SM_Crate_Lid_high"))
                for obj in (low, high):
                    bpy.data.objects.remove(obj)


class OwnConvention(RenameTest):
    """Other suffixes or another separator in the add-on preferences."""

    def test_rename_to_convention_knows_your_own_suffixes(self):
        self.convention(low_suffix="lowres", high_suffix="highres")
        self.assertEqual(self.rename(["lid_lowres", "lid_highres", "crate_lid_HighRes_bolts"]),
                         {"lid_lowres": "SM_Crate_Lid_lowres", "lid_highres": "SM_Crate_Lid_highres",
                          "crate_lid_HighRes_bolts": "SM_Crate_Lid_highres_Bolts"})

    def test_name_pairs_knows_your_own_suffixes(self):
        self.convention(low_suffix="lowres", high_suffix="highres")
        st = self.scene.om3d_bake_prep
        st.name_low, st.name_high = helpers.add_collection("Crate lowres"), helpers.add_collection("Crate highres")
        low = helpers.cube("lid_lowres", col=st.name_low)
        high = helpers.cube("lid_highres", col=st.name_high)
        bolts = helpers.cube("lid_highres_bolts", size=1.05, col=st.name_high)
        helpers.update()
        bpy.ops.om3d.bake_name_apply()
        self.assertEqual([o.name for o in (low, high, bolts)],
                         ["SM_Crate_Lid_lowres", "SM_Crate_Lid_highres", "SM_Crate_Lid_highres_Bolts"])

    def test_the_names_of_lods_pass_the_check_whatever_the_separator(self):
        self.convention(separator="-")
        names = {"lid": "SM_Crate-Lid-low", "lid_LOD1": "SM_Crate-Lid-low-LOD1"}
        self.assertEqual(self.rename(list(names)), names)
        self.assertNotIn("name_convention", report.run(bpy.context, "ALL")["issues"])


class RenameFromAnIssue(helpers.SceneTest):
    """The Rename to convention button of an issue in the list."""

    def rename(self):
        """(new name of an object in the collection Barrel, what the dialog asked)"""
        obj = helpers.cube("pCube1", col=helpers.add_collection("Barrel"))
        helpers.update()
        bpy.ops.om3d.scene_prep_check()
        question = operators.issue_target_text(self.prep, "name_junk")
        bpy.ops.om3d.scene_prep_fix_issue(key="name_junk")
        return obj.name, question

    def test_an_asset_name_that_is_not_on_screen_does_not_count(self):
        self.prep.fix_asset_name = "Crate"   # typed before, but Rename to Convention is off again
        self.assertEqual(self.rename(), ("SM_Barrel_Part01_low", "Rename to convention on 1 object?"))

    def test_the_dialog_names_the_asset_that_was_typed(self):
        self.prep.fix_rename, self.prep.fix_asset_name = True, "Crate"
        self.assertEqual(self.rename(), ("SM_Crate_Part01_low",
                                         "Rename to convention on 1 object, with Crate as the asset?"))


class RenameAfterBakeGroups(helpers.SceneTest):
    """Make Bake Groups puts an object in a second collection, named after its pair."""

    def rename_a_new_piece(self, move):
        """The new name of an object the artist adds next to the grip after grouping."""
        col = helpers.add_collection("Vehicles")
        helpers.cube("SM_Gun_Grip_low", col=col)
        helpers.cube("SM_Gun_Grip_high", col=col)
        st = self.scene.om3d_bake_prep
        st.scope, st.groups_move = "ALL", move
        helpers.update()
        bpy.ops.om3d.bake_groups()
        obj = helpers.cube("Trigger")
        for c in obj.users_collection:
            c.objects.unlink(obj)
        for c in self.scene.objects["SM_Gun_Grip_low"].users_collection:
            c.objects.link(obj)
        helpers.update()
        self.fix_only(fix_rename=True)
        return obj.name

    def test_the_asset_is_the_artists_own_collection(self):
        self.assertEqual(self.rename_a_new_piece(move=False), "SM_Vehicles_Trigger_low")

    def test_in_a_bake_group_only_the_asset_is_that_of_the_pair(self):
        self.assertEqual(self.rename_a_new_piece(move=True), "SM_Gun_Trigger_low")


class NestedCollections(helpers.SceneTest):
    """Name Pairs when the two picked collections share objects."""

    def rename(self, low_col, high_col):
        """Two lows and their highs, one object each per role. Returns the new names."""
        objs = {}
        for name, x in (("Body", 0), ("Arm", 3)):
            objs[name] = helpers.cube(name, (x, 0, 0), col=low_col)
            objs[name + "_hp"] = helpers.cube(name + "_hp", (x, 0, 0), size=1.05, col=high_col)
        st = self.scene.om3d_bake_prep
        st.name_low, st.name_high, st.name_asset = low_col, high_col, "Robot"
        helpers.update()
        bpy.ops.om3d.bake_name_apply()
        self.assertEqual([(p.lows, p.highs) for p in st.pairs],
                         [(f"SM_Robot_{n}_low", f"SM_Robot_{n}_high") for n in ("Arm", "Body")])
        return {old: o.name for old, o in objs.items()}

    NAMES = {"Body": "SM_Robot_Body_low", "Body_hp": "SM_Robot_Body_high",
             "Arm": "SM_Robot_Arm_low", "Arm_hp": "SM_Robot_Arm_high"}

    def test_lows_inside_the_highs_collection(self):
        outer = helpers.add_collection("Robot")
        shelf = helpers.add_collection("Shelf", parent=outer)
        self.assertEqual(self.rename(helpers.add_collection("Robot low", parent=shelf), outer), self.NAMES)

    def test_highs_inside_the_lows_collection(self):
        outer = helpers.add_collection("Robot")
        self.assertEqual(self.rename(outer, helpers.add_collection("Robot high", parent=outer)), self.NAMES)

    def test_a_low_that_is_also_linked_in_the_highs_collection_stays_a_low(self):
        lows, highs = helpers.add_collection("Lows"), helpers.add_collection("Highs")
        both = helpers.cube("Leg", (6, 0, 0), col=lows)
        highs.objects.link(both)
        st = self.scene.om3d_bake_prep
        st.name_low, st.name_high, st.name_asset = lows, highs, "Robot"
        helpers.update()
        bpy.ops.om3d.bake_name_apply()
        self.assertEqual(both.name, "SM_Robot_Leg_low")
        self.assertEqual(st.lone_lows, "SM_Robot_Leg_low")


class NamePairsOnGoodNames(helpers.SceneTest):
    """Name Pairs leaves what already fits the convention alone."""

    def rename(self, lows, highs, asset="Crate"):
        """lows and highs: {name: x}. Returns the new names by old name."""
        objs = {}
        st = self.scene.om3d_bake_prep
        st.name_low, st.name_high = helpers.add_collection("Lows"), helpers.add_collection("Highs")
        st.name_asset = asset
        for col, names, size in ((st.name_low, lows, 1), (st.name_high, highs, 1.05)):
            for name, x in names.items():
                objs[name] = helpers.cube(name, (x, 0, 0), size=size, col=col)
        helpers.update()
        bpy.ops.om3d.bake_name_apply()
        first = {old: o.name for old, o in objs.items()}
        bpy.ops.om3d.bake_name_apply()
        self.assertEqual({old: o.name for old, o in objs.items()}, first, "second run")
        return first

    def test_a_one_piece_prop(self):
        self.assertEqual(self.rename({"SM_Crate_low": 0}, {"SM_Crate_high": 0}),
                         {"SM_Crate_low": "SM_Crate_low", "SM_Crate_high": "SM_Crate_high"})

    def test_a_one_piece_prop_with_an_extra_high_and_a_part(self):
        names = ({"SM_Crate_low": 0, "SM_Crate_Lid_low": 5},
                 {"SM_Crate_high": 0, "SM_Crate_high_Bolts": 0.1, "SM_Crate_Lid_high": 5})
        self.assertEqual(self.rename(*names), {name: name for part in names for name in part})

    def test_only_the_case_of_the_asset_differs(self):
        self.assertEqual(self.rename({"SM_crate_low": 0}, {"SM_crate_high": 0}),
                         {"SM_crate_low": "SM_Crate_low", "SM_crate_high": "SM_Crate_high"})

    def test_a_second_one_piece_prop_gets_a_part(self):
        new = self.rename({"SM_Crate_low": 0, "SM_Crate_low.001": 5}, {"Cube": 0, "Cube.001": 5})
        self.assertEqual(new, {"SM_Crate_low": "SM_Crate_low", "Cube": "SM_Crate_high",
                               "SM_Crate_low.001": "SM_Crate_Crate_low",
                               "Cube.001": "SM_Crate_Crate_high"})

    def test_collision_meshes_and_lods_keep_their_names(self):
        """They are not part of the bake, and an LOD sits where the real low is."""
        kept = {"SM_Crate_low_LOD1": 0, "UCX_SM_Crate_01": 0, "lid_LOD2.001": 5}
        new = self.rename({"body": 0, "lid": 5, **kept}, {"body_hp": 0, "lid_hp": 5, "UBX_box": 5})
        self.assertEqual(new, {"body": "SM_Crate_Body_low", "body_hp": "SM_Crate_Body_high",
                               "lid": "SM_Crate_Lid_low", "lid_hp": "SM_Crate_Lid_high",
                               "UBX_box": "UBX_box", **{name: name for name in kept}})
        rows = name_rows.decode(self.scene.om3d_bake_prep.name_lines)
        self.assertEqual([row for row in rows if isinstance(row, name_rows.Kept)], [
            name_rows.Kept("SM_Crate_low_LOD1", "LOD1"), name_rows.Kept("UCX_SM_Crate_01", "collision mesh"),
            name_rows.Kept("lid_LOD2.001", "LOD2"), name_rows.Kept("UBX_box", "collision mesh")])

    def test_lod0_is_the_low_itself(self):
        self.assertEqual(self.rename({"lid_LOD0": 0, "lid_LOD1": 0}, {"lid_hp": 0}),
                         {"lid_LOD0": "SM_Crate_Lid_low", "lid_LOD1": "lid_LOD1",
                          "lid_hp": "SM_Crate_Lid_high"})

    def test_a_prop_of_another_asset_becomes_a_part(self):
        self.assertEqual(self.rename({"SM_Crate_low": 0}, {"SM_Crate_high": 0}, asset="Dock"),
                         {"SM_Crate_low": "SM_Dock_Crate_low", "SM_Crate_high": "SM_Dock_Crate_high"})


class LinkedNamePairs(helpers.SceneTest):
    """Name Pairs with an object linked from another .blend among the lows or highs."""

    def build(self, linked_name, into):
        obj = helpers.cube(linked_name, (6, 0, 0))
        lib = self.path("lib.blend")
        bpy.data.libraries.write(lib, {obj})
        helpers.empty_scene(self)
        cols = {n: helpers.add_collection(n) for n in ("Lows", "Highs")}
        for name, x in (("Body", 0), ("Arm", 3)):
            helpers.cube(name, (x, 0, 0), col=cols["Lows"])
            helpers.cube(name + "_hp", (x, 0, 0), col=cols["Highs"])
        with bpy.data.libraries.load(lib, link=True) as (_there, here):
            here.objects = [linked_name]
        self.linked = here.objects[0]
        cols[into].objects.link(self.linked)
        st = self.scene.om3d_bake_prep
        st.name_low, st.name_high, st.name_asset = cols["Lows"], cols["Highs"], "Robot"
        helpers.update()
        self.cols = cols
        return st

    RENAMED = ["SM_Robot_Arm_high", "SM_Robot_Arm_low", "SM_Robot_Body_high", "SM_Robot_Body_low"]

    def local_names(self):
        return sorted(o.name for o in bpy.data.objects if o.library is None)

    def test_a_linked_low_keeps_its_name_and_the_rest_are_renamed(self):
        st = self.build("Bolt", "Lows")
        bpy.ops.om3d.bake_name_apply()
        self.assertEqual(self.local_names(), self.RENAMED)
        self.assertEqual(self.linked.name, "Bolt")
        rows = name_rows.decode(st.name_lines)
        self.assertIn(name_rows.Low("Bolt", "", 0), rows)   # no new name: listed as linked

    def test_a_linked_high_keeps_its_name(self):
        st = self.build("Bolt_hp", "Highs")
        helpers.cube("Bolt", (6, 0, 0), col=self.cols["Lows"])
        helpers.update()
        bpy.ops.om3d.bake_name_apply()
        self.assertEqual(self.local_names(), sorted(self.RENAMED + ["SM_Robot_Bolt_low"]))
        self.assertIn(name_rows.High("Bolt_hp", "", ""), name_rows.decode(st.name_lines))

    def test_highs_on_a_linked_low_are_named_to_pair_with_it(self):
        st = self.build("SM_Kit_Bolt_low", "Lows")
        helpers.cube("thing_hp", (6, 0, 0), col=self.cols["Highs"])
        helpers.update()
        bpy.ops.om3d.bake_name_apply()
        self.assertIn("SM_Kit_Bolt", [p.base for p in st.pairs])

    def test_a_local_object_with_linked_mesh_data(self):
        st = self.build("Bolt", "Lows")
        self.cols["Lows"].objects.unlink(self.linked)
        obj = helpers.add_object("Knob", self.linked.data, self.cols["Lows"])
        obj.location.x = 6
        bpy.data.objects.remove(self.linked)
        helpers.update()
        bpy.ops.om3d.bake_name_apply()
        self.assertEqual(obj.name, "SM_Robot_Knob_low")
        self.assertEqual(obj.data.name, "Bolt")

    def test_the_panel_says_which_objects_are_linked(self):
        st = self.build("Bolt", "Lows")
        st.show_naming = True
        for run in (bpy.ops.om3d.bake_name_preview, bpy.ops.om3d.bake_name_apply):
            run()
            layout = mock.MagicMock()
            for draw in ("box", "column", "row"):
                getattr(layout, draw).return_value = layout
            bake_ops.draw_naming(bpy.context, layout, st)
            labels = [c.kwargs["text"] for c in layout.label.call_args_list]
            self.assertIn("Bolt (linked, not renamed)", labels)
            self.assertNotIn("      was Bolt", labels)


class MeshDataNames(RenameTest):
    """Match Mesh Data Names when a mesh already has the name."""

    def mesh_name(self, spare):
        """Fix an object called SM_Crate_low whose mesh isn't, next to a spare mesh that is."""
        spare.name = "SM_Crate_low"
        obj = helpers.cube("Box")
        obj.name = "SM_Crate_low"
        lines = self.fix_only(fix_data_names=True)
        return obj.data.name, lines

    def test_a_mesh_nobody_uses_gives_up_its_name(self):
        # what is left in the file after deleting an object, until it is saved and reopened
        name, lines = self.mesh_name(bpy.data.meshes.new("left over"))
        self.assertEqual(name, "SM_Crate_low")
        self.assertNotIn("already exists", lines)

    def test_a_linked_mesh_does_not_take_the_name(self):
        """Names only have to be unique within one .blend. A linked mesh can't be renamed."""
        path = self.path("library.blend")
        bpy.data.libraries.write(path, {helpers.cube("SM_Crate_low")}, fake_user=True)
        for used in (True, False):
            with self.subTest(used=used):
                helpers.empty_scene(self)
                with bpy.data.libraries.load(path, link=True) as (_src, dst):
                    dst.objects = ["SM_Crate_low"]
                self.scene.collection.objects.link(dst.objects[0])
                helpers.update()
                if not used:
                    bpy.data.objects.remove(dst.objects[0])
                obj = helpers.cube("Cube")
                obj.name = "SM_Crate_low"
                self.fix_only(scope="ALL", fix_data_names=True)
                self.assertEqual(obj.data.name, "SM_Crate_low")

    def test_a_kept_mesh_keeps_its_name(self):
        spare = bpy.data.meshes.new("kept")
        spare.use_fake_user = True
        name, lines = self.mesh_name(spare)
        self.assertEqual((name, spare.name), ("Box", "SM_Crate_low"))
        self.assertIn("already exists", lines)

    def test_the_mesh_of_an_object_out_of_scope_keeps_its_name(self):
        other = helpers.cube("Lid", (3, 0, 0))
        other.hide_set(True)
        self.prep.scope = "VISIBLE"
        name, lines = self.mesh_name(other.data)
        self.assertEqual((name, other.data.name), ("Box", "SM_Crate_low"))
        self.assertIn("already exists", lines)


class NamePairsPreview(helpers.SceneTest):
    def test_a_name_that_stays_the_same_has_no_was_line(self):
        cols = {n: helpers.add_collection(n) for n in ("Lows", "Highs")}
        helpers.cube("SM_Crate_low", col=cols["Lows"])
        helpers.cube("thing", col=cols["Highs"])
        st = self.scene.om3d_bake_prep
        st.name_low, st.name_high, st.name_asset, st.show_naming = cols["Lows"], cols["Highs"], "Crate", True
        helpers.update()
        bpy.ops.om3d.bake_name_preview()
        layout = mock.MagicMock()
        for draw in ("box", "column", "row"):
            getattr(layout, draw).return_value = layout
        bake_ops.draw_naming(bpy.context, layout, st)
        labels = [c.kwargs["text"] for c in layout.label.call_args_list]
        self.assertIn("SM_Crate_low", labels)
        self.assertNotIn("      was SM_Crate_low", labels)
        self.assertIn("         was thing", labels)
