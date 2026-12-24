# SPDX-License-Identifier: GPL-3.0-or-later
"""Large scenes: Live and the highlight must not get slower with the square of the object
count. The limits are ratios with a wide margin, so a busy PC doesn't fail them."""
import time
import timeit
import types

import bmesh
import bpy

import helpers
from om3d_asset_prep import live
from om3d_asset_prep import mesh_checks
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


class LiveAfterAFullCheck(helpers.SceneTest):
    """Fix changes objects and then checks them all, so Live has nothing left to do."""

    def setUp(self):
        super().setUp()
        self.addCleanup(forget_live)
        self.addCleanup(setattr, live, "DELAY", live.DELAY)
        self.addCleanup(setattr, report, "refresh_objects", report.refresh_objects)
        live.DELAY = 0
        report.refresh_objects = lambda _context, objects, moved=(): self.names.extend(
            o.name for o in [*objects, *moved])
        self.obj = helpers.cube("SM_A_low")
        self.obj.scale = (2, 2, 2)
        helpers.update()
        report.run(bpy.context)

    def checked_by_live(self):
        self.names = []
        live._refresh()
        return self.names

    def test_after_fix(self):
        self.fix_only(fix_transforms=True)
        self.assertEqual(self.checked_by_live(), [])

    def test_after_check_scene_was_pressed_right_after_an_edit(self):
        self.obj.data.update_tag()
        helpers.update()
        bpy.ops.om3d.scene_prep_check()
        self.assertEqual(self.checked_by_live(), [])

    def test_an_edit_after_that_is_checked(self):
        self.fix_only(fix_transforms=True)
        self.obj.data.update_tag()
        helpers.update()
        self.assertEqual(self.checked_by_live(), ["SM_A_low"])
        self.obj.location.x = 1
        helpers.update()
        self.assertEqual(self.checked_by_live(), ["SM_A_low"])


class HighlightRedraw(helpers.SceneTest):
    """The highlight's work on every viewport redraw. There is no 3D View in background
    mode, so the two functions are called with a stand-in for the context."""

    def redraw(self):
        view = types.SimpleNamespace(scene=self.scene, space_data=None)
        return overlay.placement(self.scene, overlay._visible_names(view))

    def redraw_time(self, n, broken):
        helpers.empty_scene(self)
        many_cubes(n)
        if broken:
            for obj in self.scene.objects:   # an n-gon on every object
                obj.data.clear_geometry()
                obj.data.from_pydata([(0, 0, 0), (1, 0, 0), (2, 1, 0), (1, 2, 0), (0, 1, 0)], [],
                                     [(0, 1, 2, 3, 4)])
        helpers.update()
        if broken:
            report.run(bpy.context)
        else:   # what the report holds for meshes without problems
            overlay.show(self.scene, {o.name: {} for o in self.scene.objects})
        best = float("inf")
        for _ in range(3):
            start = time.perf_counter()
            where = self.redraw()
            best = min(best, time.perf_counter() - start)
        self.assertEqual(len(where), n if broken else 0)
        return best

    def test_clean_objects_cost_next_to_nothing(self):
        cost = self.redraw_time(1500, broken=False)
        scan = min(timeit.repeat(lambda: [o.name for o in self.scene.objects], number=1, repeat=3))
        self.assertLess(cost, scan * 10)

    def test_cost_grows_with_the_object_count_not_its_square(self):
        small, large = self.redraw_time(300, broken=True), self.redraw_time(2400, broken=True)
        self.assertLess(large, small * 8 * 2.5)   # 8 times the objects; squared would be 64

    def test_the_highlight_follows_moved_and_hidden_objects(self):
        self.redraw_time(3, broken=True)
        before = self.redraw()
        obj = self.scene.objects["SM_A_P0001_low"]
        obj.location.x += 1
        helpers.update()
        after = self.redraw()
        self.assertEqual([n for n, _m in after], [n for n, _m in before])
        self.assertNotEqual(after, before)
        obj.hide_set(True)
        helpers.update()
        self.assertEqual(len(self.redraw()), 2)


class OverlappingVerts(helpers.SceneTest):
    def check_time(self, scale):
        bm = bmesh.new()
        self.addCleanup(bm.free)
        bmesh.ops.create_grid(bm, x_segments=60, y_segments=60, size=1)
        for v in bm.verts:
            v.co *= scale
        bm.verts.new((5, 0, 0))
        start = time.perf_counter()
        found = mesh_checks.overlapping_verts(bm)
        return time.perf_counter() - start, len(found["verts"])

    def test_a_part_scaled_to_nothing_is_as_fast_as_the_same_part_at_full_size(self):
        full, none = self.check_time(1)
        collapsed, listed = self.check_time(0)
        self.assertEqual((none, listed), (0, 61 * 61))
        self.assertLess(collapsed, full * 20)


class LiveOnDenseMeshes(helpers.SceneTest):
    """Reading a dense high after every sculpt stroke would freeze Blender for seconds."""

    def setUp(self):
        super().setUp()
        self.addCleanup(forget_live)
        self.addCleanup(setattr, live, "DELAY", live.DELAY)
        live.DELAY = 0
        for key in helpers.prefs().bl_rna.properties.keys():
            if key.startswith("use_"):   # one quick check is enough
                setattr(helpers.prefs(), key, key == "use_loose_geometry")
                self.addCleanup(setattr, helpers.prefs(), key, True)

    def rows(self):
        return {i.key: i.count for i in self.prep.issues}

    def edit(self, side):
        """A grid of side x side faces with a loose vert. Take the vert away, then let Live run.
        Returns the object and how long Live took, as a share of a full check."""
        def build(bm):
            bmesh.ops.create_grid(bm, x_segments=side, y_segments=side, size=1)
            bm.verts.new((2, 0, 0))

        obj = helpers.bm_object("SM_A_high", build)
        helpers.update()
        start = time.perf_counter()
        report.run(bpy.context)
        full = time.perf_counter() - start
        self.assertEqual(self.rows(), {"loose_geometry": 1})
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
        bm.to_mesh(obj.data)
        bm.free()
        obj.scale.x = 2   # the checks that don't read the mesh go on
        helpers.update()
        self.assertEqual(live._dirty, {"SM_A_high"})
        start = time.perf_counter()
        live._refresh()
        return obj, (time.perf_counter() - start) / full

    def test_above_the_limit_the_mesh_is_not_read(self):
        helpers.prefs().use_scale_nonuniform = True
        _obj, share = self.edit(245)   # 60,025 faces
        self.assertEqual(self.rows(), {"scale_nonuniform": 1, "loose_geometry": 1})
        self.assertLess(share, 0.2)
        self.assertEqual(report.outdated(self.scene), {"SM_A_high"})
        report.run(bpy.context)
        self.assertEqual(self.rows(), {"scale_nonuniform": 1})
        self.assertEqual(report.outdated(self.scene), set())

    def test_below_the_limit_it_is(self):
        self.edit(200)   # 40,000 faces
        self.assertEqual(self.rows(), {})
        self.assertEqual(report.outdated(self.scene), set())
