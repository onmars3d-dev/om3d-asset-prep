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
