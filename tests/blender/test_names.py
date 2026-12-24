# SPDX-License-Identifier: GPL-3.0-or-later
"""Rename to Convention and Name Pairs: the names objects end up with."""
import bpy

import helpers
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

    def test_junk_names_still_get_numbered_parts(self):
        self.assertEqual(self.rename(["Cube", "pCube3", "hi_lid"]),
                         {"Cube": "SM_Crate_Part01_low", "pCube3": "SM_Crate_Part02_low",
                          "hi_lid": "SM_Crate_Lid_high"})

    def test_a_second_object_named_like_the_collection_gets_a_part(self):
        self.assertEqual(self.rename(["Crate", "Crate.001"]),
                         {"Crate": "SM_Crate_low", "Crate.001": "SM_Crate_Part01_low"})
