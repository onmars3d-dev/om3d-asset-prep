# SPDX-License-Identifier: GPL-3.0-or-later
"""Large scenes: Live and the highlight must not get slower with the square of the object
count. The limits are ratios with a wide margin, so a busy PC doesn't fail them."""
import math
import random
import time
import timeit
import types
import unittest
from unittest import mock

import bmesh
import bpy
from mathutils import Matrix, Vector

import helpers
from om3d_asset_prep import bake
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


class LiveDuringFix(helpers.SceneTest):
    def setUp(self):
        super().setUp()
        self.addCleanup(helpers.forget_live)

    def fix_time(self, live_on):
        helpers.empty_scene(self)
        helpers.forget_live()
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
        helpers.forget_live()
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
        self.addCleanup(helpers.forget_live)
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

    def test_after_an_export(self):
        """It works on copies, and gives the objects their names and the selection back."""
        self.obj.scale = (1, 1, 1)
        helpers.cube("SM_A_high")
        helpers.update()
        bpy.ops.om3d.scene_prep_check()
        for preset in ("UNREAL", "SUBSTANCE"):
            self.export(preset)
            self.assertEqual(self.checked_by_live(), [], preset)
        bpy.ops.om3d.bake_pair()
        self.scene.om3d_export.root = self.folder
        bpy.ops.om3d.bake_export(target="MARMOSET")
        helpers.update()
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

    def test_where_they_are_costs_little_more_than_going_through_them(self):
        self.redraw_time(1500, broken=True)
        view = types.SimpleNamespace(scene=self.scene, space_data=None)
        names = overlay._visible_names(view)
        cost = min(timeit.repeat(lambda: overlay.placement(self.scene, names), number=1, repeat=5))
        scan = min(timeit.repeat(lambda: [o.name for o in self.scene.objects], number=1, repeat=5))
        self.assertLess(cost, scan * 8)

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


class HighlightRebuild(helpers.SceneTest):
    """The highlight is built again for every step while you move an object that has one."""

    def rebuild_time(self, style):
        view = types.SimpleNamespace(scene=self.scene, space_data=None, preferences=None)
        visible = overlay._visible_names(view)
        with (mock.patch.object(overlay, "batch_for_shader", lambda *_: None),
              mock.patch.object(overlay, "_get_shader", lambda: (None, True)),
              mock.patch.object(overlay, "_style", lambda _context: style)):
            return min(timeit.repeat(lambda: overlay._build(view, self.prep, visible), number=1, repeat=5))

    def test_a_dense_mesh_is_not_gone_through_place_by_place(self):
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=100, y_subdivisions=100)
        for loop in bpy.context.object.data.uv_layers.active.data:
            loop.uv.x = -loop.uv.x
        report.run(bpy.context)
        places = overlay.CACHE["geometry"][bpy.context.object.name]["uv_flipped"]["tris"].tolist()
        self.assertGreater(len(places), 50000)
        one_by_one = min(timeit.repeat(lambda: [tuple(place) for place in places], number=1, repeat=5))
        self.assertLess(self.rebuild_time("FACES"), one_by_one * 1.2)

    def test_many_objects_with_little_to_highlight(self):
        """What it takes to put the corners of three triangles per object into the scene one by one."""
        many_cubes(1500)
        for obj in self.scene.objects:
            obj.data.clear_geometry()
            obj.data.from_pydata([(0, 0, 0), (1, 0, 0), (2, 1, 0), (1, 2, 0), (0, 1, 0)], [], [(0, 1, 2, 3, 4)])
        helpers.update()
        report.run(bpy.context)
        corners = [Vector((1, 2, 3))] * 9
        one_by_one = min(timeit.repeat(
            lambda: [[obj.matrix_world @ co for co in corners] for obj in self.scene.objects], number=1, repeat=5))
        for style in ("FACES", "VERTS"):
            with self.subTest(style=style):
                self.assertLess(self.rebuild_time(style), one_by_one * 3)


class OverlappingVerts(helpers.SceneTest):
    def check_time(self, scale, faces=True):
        bm = bmesh.new()
        self.addCleanup(bm.free)
        bmesh.ops.create_grid(bm, x_segments=60, y_segments=60, size=1)
        if not faces:
            bmesh.ops.delete(bm, geom=bm.edges[:], context="EDGES_FACES")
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

    def test_so_are_thousands_of_loose_verts_in_one_place(self):
        full, none = self.check_time(1)
        collapsed, listed = self.check_time(0, faces=False)
        self.assertEqual((none, listed), (0, 61 * 61))
        self.assertLess(collapsed, full * 20)


class NonManifold(unittest.TestCase):
    def mesh(self):
        bm = bmesh.new()
        self.addCleanup(bm.free)
        return bm

    def test_caps_with_many_sides(self):
        bm = self.mesh()
        bmesh.ops.create_cone(bm, segments=4000, radius1=1, radius2=1, depth=1, cap_ends=True)
        start = time.perf_counter()
        self.assertEqual(mesh_checks.non_manifold(bm), {"edges": [], "verts": []})
        self.assertLess(time.perf_counter() - start, 0.5)

    def test_where_parts_only_touch_in_a_vert(self):
        """Random blocks of a raster, merged. Each vert is compared with walking around it."""
        rng, total = random.Random(4), 0
        for _ in range(15):
            bm = self.mesh()
            for _ in range(12):
                bmesh.ops.create_cube(bm, size=1, matrix=Matrix.Translation([rng.randrange(3) for _ in range(3)]))
            bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=0.01)
            bmesh.ops.delete(bm, geom=[f for f in bm.faces if rng.random() < 0.2], context="FACES")
            bmesh.ops.reverse_faces(bm, faces=[f for f in bm.faces if rng.random() < 0.2])
            touching = {v for v in bm.verts if len(v.link_faces) > 1 and mesh_checks._fan_count(v) > 1}
            self.assertEqual(set(mesh_checks.non_manifold(bm)["verts"]), touching)
            total += len(touching)
        self.assertGreater(total, 5)


class OverlappingUVs(unittest.TestCase):
    """Only triangles that are close to each other are compared, many at once. The result is the
    same as from comparing each one with all the others."""
    EPS = 1e-7

    def all_against_all(self, tris):
        def apart(a, b):
            """True when a line along one of a's edges has the triangles on two sides of it."""
            for i in range(3):
                (px, py), (qx, qy) = a[i], a[(i + 1) % 3]
                nx, ny = qy - py, px - qx
                size = math.hypot(nx, ny)
                if size == 0:
                    return True
                pa, pb = ([(nx * x + ny * y) / size for x, y in tri] for tri in (a, b))
                if max(pa) <= min(pb) + self.EPS or max(pb) <= min(pa) + self.EPS:
                    return True
            return False
        return {i for i, a in enumerate(tris) for j, b in enumerate(tris)
                if i != j and not apart(a, b) and not apart(b, a)}

    def check(self, tris):
        found = mesh_checks._overlapping(tris, self.EPS)
        self.assertEqual(sorted(found), sorted(self.all_against_all(tris)))
        return len(found)

    @staticmethod
    def sheet(n, size=1.0, at=(0.0, 0.0)):
        """A clean layout: n x n squares cut in two, that only touch."""
        step, out = size / n, []
        for i in range(n):
            for j in range(n):
                x, y = at[0] + i * step, at[1] + j * step
                a, b, c, d = (x, y), (x + step, y), (x + step, y + step), (x, y + step)
                out += [(a, b, c), (a, c, d)]
        return out

    def test_a_clean_layout_has_none(self):
        self.assertEqual(self.check(self.sheet(9)), 0)

    def test_stacked_mirrored_and_shifted_parts(self):
        part = self.sheet(6)
        mirrored = [tuple((1 - x, y) for x, y in tri) for tri in part]
        shifted = [tuple((x + 0.9, y) for x, y in tri) for tri in part]
        for tris in (part + part, part + mirrored, part + shifted, part * 4):
            self.assertGreater(self.check(tris), 0)

    def test_everything_under_one_very_large_triangle(self):
        small = self.sheet(12, size=0.2, at=(0.1, 0.1))
        large = [((0, 0), (40, 0), (0, 40))]
        self.assertEqual(self.check(small + large), len(small) + 1)
        self.assertEqual(self.check(large + small + self.sheet(4, at=(50, 0))), len(small) + 1)

    def test_random_triangles_of_very_different_sizes(self):
        rng = random.Random(3)
        for spread in (0.3, 1.5, 3.0):
            tris = []
            for _ in range(250):
                x, y, size = rng.random(), rng.random(), 0.2 * 10 ** -(rng.random() * spread)
                tris.append(tuple((x + rng.uniform(-size, size), y + rng.uniform(-size, size)) for _ in range(3)))
            self.assertGreater(self.check(tris), 0)

    def test_triangles_without_a_size_or_a_place_are_left_out(self):
        line = ((0.2, 0.2), (0.4, 0.4), (0.4, 0.4))
        nowhere = ((float("nan"), 0), (1, 0), (0, 1))
        self.assertEqual(mesh_checks._overlapping([line, nowhere] + self.sheet(3), self.EPS), set())
        self.assertEqual(mesh_checks._overlapping([], self.EPS), set())

    def test_a_dense_layout_is_quick(self):
        """160,000 triangles, once clean and once stacked twice."""
        half = self.sheet(200)
        for tris, share in ((self.sheet(283), 0), (half + half, 1)):
            start = time.perf_counter()
            found = mesh_checks._overlapping(tris, self.EPS)
            self.assertLess(time.perf_counter() - start, 1.5)
            self.assertEqual(len(found), len(tris) * share)


class NamePairs(helpers.SceneTest):
    """Finding the low that each high sits on. An asset can have hundreds of parts."""

    def parts(self, n, apart=3.0, beside=0.0, seed=1):
        """n lows and highs in a square, the highs a little uneven and moved by beside."""
        rng, lows, highs = random.Random(seed), [], []
        for i in range(n):
            loc = [(i % 12) * apart, (i // 12) * apart, rng.random()]
            size = rng.uniform(0.6, 1.4)
            for objs, cuts, x in ((lows, 1, 0.0), (highs, 3, beside)):
                me = bpy.data.meshes.new("Part")
                bm = bmesh.new()
                bmesh.ops.create_icosphere(bm, subdivisions=cuts, radius=size)
                bm.to_mesh(me)
                bm.free()
                objs.append(helpers.add_object("Part", me))
                objs[-1].location = loc[0] + x, loc[1], loc[2]
        helpers.update()
        return lows, highs

    def timed(self, lows, highs):
        start = time.perf_counter()
        matches = bake.match_highs(lows, highs)
        self.assertLess(time.perf_counter() - start, 1.5)
        return [m.low for m in matches]

    def test_an_asset_with_many_parts(self):
        lows, highs = self.parts(200)
        self.assertEqual(self.timed(lows, highs), lows)

    def test_highs_that_stand_beside_their_lows(self):
        lows, highs = self.parts(200, beside=500.0)
        self.assertEqual(self.timed(lows, highs), [None] * 200)

    def test_the_same_as_measuring_to_every_low(self):
        """The nearest low, and every other one that is at most three times as far."""
        for seed, apart in ((1, 0.5), (2, 1.0), (3, 2.0)):
            lows, highs = self.parts(30, apart, seed=seed)
            for m in bake.match_highs(lows, highs):
                far = self.far(lows, m.high)
                nearest = min(far.values())
                self.assertAlmostEqual(m.scores[m.low], nearest, 5)
                self.assertAlmostEqual(far[m.low], nearest, 5)
                for low, dist in far.items():
                    if dist < nearest * 2.99:
                        self.assertAlmostEqual(m.scores[low], dist, 5)

    @staticmethod
    def far(lows, high):
        """{low: median distance from the high's sample points to its surface}, among the lows
        that have half of the points in their box, a bit of room around it included."""
        dg = bpy.context.evaluated_depsgraph_get()
        pts = bake._samples(high, dg)
        out, held = {}, set()
        for low in lows:
            tree = bake._world_bvh(low, dg)
            out[low] = sorted(tree.find_nearest(p)[3] for p in pts)[len(pts) // 2]
            lo, hi = bake.world_bounds([low])
            pad = (hi - lo).length * 0.1
            if sum(all(lo[i] - pad <= p[i] <= hi[i] + pad for i in range(3)) for p in pts) * 2 >= len(pts):
                held.add(low)
        return {low: dist for low, dist in out.items() if low in held or not held}


class OverlapCounts(helpers.SceneTest):
    """Counting overlapping UVs is the slow part of the pair check, about a second for a low
    with 25,000 faces. Bake Prep buttons that don't change UVs use the numbers they have."""

    def setUp(self):
        super().setUp()
        self.counted = []
        real = mesh_checks.uv_overlap
        self.addCleanup(setattr, mesh_checks, "uv_overlap", real)

        def counting(bm):
            self.counted.append(bm)
            return real(bm)

        mesh_checks.uv_overlap = counting
        self.lows = {}
        for part, x in (("Body", 0), ("Lid", 3)):
            low = self.lows[part] = helpers.cube(f"SM_Gun_{part}_low", (x, 0, 0))
            self.place_uvs(low.data, together=2 if part == "Body" else 1)
            helpers.cube(f"SM_Gun_{part}_high", (x, 0, 0), 1.05)
        self.scene.om3d_export.root = self.folder
        helpers.update()

    def place_uvs(self, me, together):
        """Each face gets its own square of the UV space, except the first few, which share one."""
        for face in me.polygons:
            x = 0 if face.index < together else face.index
            for i, (u, v) in zip(face.loop_indices, ((0, 0), (1, 0), (1, 1), (0, 1))):
                me.uv_layers.active.uv[i].vector = ((x + u * 0.9) / 8, v / 8)

    def press(self, button, **settings):
        """Press a Bake Prep button. Returns for how many lows it counted."""
        self.counted.clear()
        getattr(bpy.ops.om3d, button)(**settings)
        return len(self.counted)

    def overlaps(self):
        """(Body, Lid) as the panel lists them."""
        found = {p.base: p.problems for p in self.scene.om3d_bake_prep.pairs}
        out = []
        for part in ("Body", "Lid"):
            text = found[f"SM_Gun_{part}"]
            out.append(int(text.split(": ")[1].split()[0]) if text else 0)
        return tuple(out)

    def test_buttons_that_leave_the_uvs_alone_use_the_counts_from_find_pairs(self):
        self.assertEqual((self.press("bake_pair"), self.overlaps()), (2, (2, 0)))
        for button in ("bake_explode", "bake_reset", "bake_groups"):
            self.assertEqual((button, self.press(button), self.overlaps()), (button, 0, (2, 0)))
        for expected in ((0, 0), (2, 0)):   # ticked, then unticked
            count = self.press("bake_mark_stacked", name="SM_Gun_Body_low")
            self.assertEqual((count, self.overlaps()), (0, expected))

    def test_a_low_that_changed_is_counted_again(self):
        me = self.lows["Lid"].data
        corners = me.polygons[5].loop_indices

        def move_uvs():
            self.place_uvs(me, together=3)

        def give_one_face_its_own_material():
            me.polygons[0].material_index = 1

        def use_another_uv_map():
            me.uv_layers.active = me.uv_layers.new(name="Second")
            self.place_uvs(me, together=4)

        def pull_a_uv_corner_in():
            me.uv_layers.active.uv[corners[2]].vector = (5.2 / 8, 0.2 / 8)

        def push_the_next_corner_in():   # in 3D: the face now splits along its other diagonal
            a, b, c, d = (me.vertices[me.loops[i].vertex_index] for i in corners)
            middle = (a.co + c.co) / 2
            b.co = middle + (d.co - middle) * 0.2

        self.press("bake_pair")
        for change, expected in ((move_uvs, 3), (give_one_face_its_own_material, 2),
                                 (use_another_uv_map, 3), (pull_a_uv_corner_in, 3),
                                 (push_the_next_corner_in, 4)):
            change()
            with self.subTest(change.__name__):
                self.assertEqual((self.press("bake_reset"), self.overlaps()), (1, (2, expected)))
                self.assertEqual((self.press("bake_reset"), self.overlaps()), (0, (2, expected)))

    def test_a_low_in_edit_mode_is_counted_as_it_is_there(self):
        self.press("bake_pair")
        lid = self.lows["Lid"]
        bpy.context.view_layer.objects.active = lid
        bpy.ops.object.mode_set(mode="EDIT")
        bm = bmesh.from_edit_mesh(lid.data)
        uv = bm.loops.layers.uv.active
        bm.faces.ensure_lookup_table()
        for a, b in zip(bm.faces[0].loops, bm.faces[1].loops):
            b[uv].uv = a[uv].uv
        bmesh.update_edit_mesh(lid.data)
        self.assertEqual((self.press("bake_reset"), self.overlaps()), (1, (2, 2)))
        bpy.ops.object.mode_set(mode="OBJECT")
        self.assertEqual(self.overlaps(), (2, 2))

    def test_find_pairs_and_exports_always_count(self):
        for _ in range(2):
            self.assertEqual(self.press("bake_pair"), 2)
        self.assertEqual(self.press("bake_export", target="MARMOSET", dry_run=True), 2)
        self.assertEqual(self.press("bake_export", target="MARMOSET"), 2)
        self.assertEqual(self.files(), ["Gun/SM_Gun_high.fbx", "Gun/SM_Gun_low.fbx"])

    def test_a_low_with_uv_maps_but_none_active(self):
        me = self.lows["Body"].data
        me.uv_layers.active = me.uv_layers.new(name="Second")
        me.attributes.remove(me.attributes["Second"])   # leaves none active, except in 4.5
        for button in ("bake_pair", "bake_reset"):
            self.press(button)
            self.assertEqual(len(self.scene.om3d_bake_prep.pairs), 2)


class LiveOnDenseMeshes(helpers.SceneTest):
    """Reading a dense high after every sculpt stroke would freeze Blender for seconds."""

    def setUp(self):
        super().setUp()
        self.addCleanup(helpers.forget_live)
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
