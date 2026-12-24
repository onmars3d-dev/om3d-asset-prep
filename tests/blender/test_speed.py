# SPDX-License-Identifier: GPL-3.0-or-later
"""Large scenes: Live and the highlight must not get slower with the square of the object
count. The limits are ratios with a wide margin, so a busy PC doesn't fail them."""
import time

import bpy

import helpers
from om3d_asset_prep import live
from om3d_asset_prep import overlay
from om3d_asset_prep import report


def many_cubes(n, col=None):
    me = helpers.cube("Source").data
    bpy.data.objects.remove(bpy.data.objects["Source"])
    for i in range(n):
        obj = helpers.add_object(f"SM_A_P{i:04d}_low", me.copy(), col)
        obj.location = (i % 50 * 2, i // 50 * 2, 0)


def forget_live():
    live._dirty.clear()
    live._moved.clear()
    if bpy.app.timers.is_registered(live._refresh):
        bpy.app.timers.unregister(live._refresh)


class LiveDuringFix(helpers.SceneTest):
    def setUp(self):
        super().setUp()
        self.addCleanup(forget_live)

    def fix_time(self, live_on):
        helpers.empty_scene(self)
        forget_live()
        many_cubes(500)
        for obj in self.scene.objects:
            obj.scale = (2, 2, 2)
        helpers.update()
        self.prep.live_update = live_on
        report.run(bpy.context)
        start = time.perf_counter()
        self.fix_only(fix_transforms=True)
        return time.perf_counter() - start

    def test_fix_with_live_on_is_about_as_fast_as_with_live_off(self):
        off = min(self.fix_time(False) for _ in range(2))
        on = min(self.fix_time(True) for _ in range(2))
        self.assertLess(on, off * 3)

    def test_an_edited_mesh_marks_every_watched_object_that_uses_it(self):
        a = helpers.cube("SM_A_low")
        b = helpers.add_object("SM_B_low", a.data)
        helpers.cube("SM_C_low")
        helpers.update()
        report.run(bpy.context)
        late = helpers.add_object("SM_D_low", a.data)   # not part of the last check
        helpers.update()
        forget_live()
        a.data.vertices[0].co.x += 1
        a.data.update_tag()
        helpers.update()
        self.assertTrue({"SM_A_low", "SM_B_low"} <= live._dirty, live._dirty)
        self.assertFalse({"SM_C_low", late.name} & live._dirty, live._dirty)
        self.assertEqual(b.data, a.data)
