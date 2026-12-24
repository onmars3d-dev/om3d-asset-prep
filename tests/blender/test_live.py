# SPDX-License-Identifier: GPL-3.0-or-later
"""Live: the issue list follows what you do to the objects of the last check. There are no timers
in background mode, so the tests call the function the timer runs after a pause."""
import bpy

import helpers
from om3d_asset_prep import live
from om3d_asset_prep import overlay

NGON = ([(0, 0, 0), (1, 0, 0), (2, 1, 0), (1, 2, 0), (0, 1, 0)], [], [(0, 1, 2, 3, 4)])


class RenamedObjects(helpers.SceneTest):
    """Live knows an object by more than its name."""

    def setUp(self):
        super().setUp()
        self.addCleanup(helpers.forget_live)
        self.addCleanup(setattr, live, "DELAY", live.DELAY)
        live.DELAY = 0

    def ngon(self, name, loc=(0, 0, 0)):
        obj = helpers.cube(name, loc)
        obj.data.clear_geometry()
        obj.data.from_pydata(*NGON)
        return obj

    def check(self):
        helpers.update()
        bpy.ops.om3d.scene_prep_check()
        helpers.forget_live()

    def listed(self, key):
        """The objects under one issue, after Live had its turn."""
        helpers.update()
        live._refresh()
        return {i.key: i.names.split("\n") for i in self.prep.issues}.get(key, [])

    def test_a_new_name_is_checked_and_the_old_one_leaves_the_list(self):
        obj = helpers.cube("pCube1")
        self.check()
        self.assertEqual(self.listed("name_junk"), ["pCube1"])
        obj.name = "my lid"
        self.assertEqual(self.listed("name_junk"), [])
        self.assertEqual(self.listed("name_convention"), ["my lid"])

    def test_the_object_is_still_followed_under_its_new_name(self):
        obj = self.ngon("pCube1")
        self.check()
        for name in ("SM_Crate_Base_low", "SM_Crate_Lid_low"):
            obj.name = name
            self.listed("ngons")
            obj.scale.x += 1
            self.assertEqual(self.listed("scale_nonuniform"), [name])
        obj.data.clear_geometry()
        self.assertEqual(self.listed("ngons"), [])

    def test_an_edit_right_before_the_new_name_counts(self):
        obj = self.ngon("pCube1")
        self.check()
        obj.data.clear_geometry()
        helpers.update()
        obj.name = "SM_Crate_low"
        self.assertEqual(self.listed("ngons"), [])

    def test_what_was_found_in_the_mesh_moves_along(self):
        obj = self.ngon("pCube1")
        self.check()
        obj.name = "SM_Crate_low"
        self.assertEqual(self.listed("ngons"), ["SM_Crate_low"])
        self.assertIn("ngons", overlay.CACHE["geometry"]["SM_Crate_low"])
        self.assertNotIn("pCube1", overlay.CACHE["geometry"])

    def test_two_objects_that_swap_names(self):
        a, b = self.ngon("SM_A_low"), helpers.cube("SM_B_low", (3, 0, 0))
        b.scale = (2, 2, 2)
        self.check()
        a.name = "x"
        b.name = "SM_A_low"
        a.name = "SM_B_low"
        self.assertEqual((a.name, b.name), ("SM_B_low", "SM_A_low"))
        self.assertEqual(self.listed("ngons"), ["SM_B_low"])
        self.assertEqual(self.listed("scale_unapplied"), ["SM_A_low"])

    def test_an_object_that_the_fix_button_renamed(self):
        obj = helpers.cube("lid", col=helpers.add_collection("Crate"))
        self.check()
        bpy.ops.om3d.scene_prep_fix_issue(key="name_convention")
        self.assertEqual(obj.name, "SM_Crate_Lid_low")
        helpers.forget_live()
        obj.scale.x = 2
        self.assertEqual(self.listed("scale_nonuniform"), ["SM_Crate_Lid_low"])

    def test_the_refresh_icon_of_one_issue_works_with_the_new_name_too(self):
        obj = self.ngon("pCube1")
        self.check()
        self.prep.live_update = False
        obj.name = "SM_Crate_low"
        self.assertEqual(self.listed("ngons"), ["pCube1"])   # without Live it stays as it was
        bpy.ops.om3d.scene_prep_refresh_issue(key="name_junk")
        self.assertEqual(self.listed("name_junk"), [])
        self.assertEqual(self.listed("ngons"), ["SM_Crate_low"])

    def test_a_deleted_object_leaves_the_list(self):
        self.ngon("SM_A_low")
        b = self.ngon("SM_B_low", (3, 0, 0))
        self.check()
        bpy.data.objects.remove(b)
        self.assertEqual(self.listed("ngons"), ["SM_A_low"])
        self.assertNotIn("SM_B_low", overlay.CACHE["geometry"])

    def test_an_object_that_takes_over_the_name_of_a_deleted_one(self):
        old = self.ngon("SM_A_low")
        new = helpers.cube("SM_A_low.001", (3, 0, 0))
        new.scale = (2, 2, 2)
        self.check()
        bpy.data.objects.remove(old)
        new.name = "SM_A_low"
        self.assertEqual(self.listed("ngons"), [])
        self.assertEqual(self.listed("scale_unapplied"), ["SM_A_low"])
        self.assertEqual(self.listed("name_duplicate"), [])
