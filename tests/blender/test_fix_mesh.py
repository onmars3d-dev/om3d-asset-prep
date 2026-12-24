# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene Prep: mesh cleanup, and that it does what the check lists."""
import bpy

import helpers


class MergeByDistance(helpers.SceneTest):
    """Verts on top of each other merge. A very short edge is real detail, like a thin bevel."""

    THIN = 0.00006   # shorter than the default tolerance of 0.0001

    def mesh(self, verts, faces):
        me = bpy.data.meshes.new("SM_A_low")
        me.from_pydata(verts, [], faces)
        me.uv_layers.new()
        helpers.add_object("SM_A_low", me)
        return me

    def strips(self, xs, split):
        """A row of quads between the given x values. Split: every quad has its own verts."""
        if split:
            verts = [(x, y, 0) for a, b in zip(xs, xs[1:]) for x, y in ((a, 0), (b, 0), (b, 1), (a, 1))]
            return self.mesh(verts, [range(i, i + 4) for i in range(0, len(verts), 4)])
        return self.mesh([(x, y, 0) for x in xs for y in (0, 1)],
                         [(i, i + 2, i + 3, i + 1) for i in range(0, 2 * len(xs) - 2, 2)])

    def listed(self):
        """How many verts Check Scene lists."""
        bpy.ops.om3d.scene_prep_check()
        return {i.key: i.count for i in self.prep.issues}.get("overlapping_verts", 0)

    def assert_after_fix(self, me, verts, faces):
        bpy.ops.om3d.scene_prep_fix_issue(key="overlapping_verts")
        self.fix_only(fix_merge=True)
        self.assertEqual((len(me.vertices), len(me.polygons)), (verts, faces))
        self.assertEqual(self.listed(), 0)

    def test_a_thin_strip_stays(self):
        me = self.strips([0, 1, 1 + self.THIN, 2], split=False)
        self.assertEqual(self.listed(), 0)
        self.assert_after_fix(me, 8, 3)

    def test_a_thin_strip_between_split_faces_stays(self):
        me = self.strips([0, 1, 1 + self.THIN, 2], split=True)
        self.assertEqual(self.listed(), 8)
        self.assert_after_fix(me, 8, 3)

    def test_the_rows_of_a_thin_bevel_stay(self):
        xs = [0] + [1 + i * self.THIN / 3 for i in range(4)] + [2]
        me = self.strips(xs, split=False)
        self.assertEqual(self.listed(), 0)
        self.assert_after_fix(me, 12, 5)

    def test_verts_that_are_close_but_not_exactly_on_top_merge(self):
        me = self.mesh([(0, 0, 0), (1, 0, 0), (0, 1, 0), (1 + self.THIN, 0, 0), (1, 1, 0), (0, 1, 0)],
                       [(0, 1, 2), (3, 4, 5)])
        self.assertEqual(self.listed(), 4)
        self.assert_after_fix(me, 4, 2)

    def test_two_verts_in_one_place_merge_when_an_edge_joins_them(self):
        """A vert that was slid onto its neighbour."""
        me = self.mesh([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0.5, 1, 0), (0.5, 1, 0), (0, 1, 0)],
                       [range(6)])
        self.assertEqual(self.listed(), 2)
        self.assert_after_fix(me, 5, 1)

    def test_a_mesh_in_centimetres(self):
        """The tolerance is a distance in the scene, so the object's scale counts."""
        near = 100 + 100 * self.THIN
        me = self.mesh([(0, 0, 0), (100, 0, 0), (0, 100, 0), (near, 0, 0), (100, 100, 0), (0, 100, 0)],
                       [(0, 1, 2), (3, 4, 5)])
        bpy.data.objects["SM_A_low"].scale = (0.01, 0.01, 0.01)
        self.assertEqual(self.listed(), 4)
        self.assert_after_fix(me, 4, 2)


class VertsKnownByNumber(helpers.SceneTest):
    """A child parented to a vertex and a Hook modifier know their verts by number. When a cleanup
    removes a vert, the ones after it get another number."""

    def crate(self):
        """A loose vert, a collapsed face and two quads whose shared edge is split."""
        d = 0.000005
        me = bpy.data.meshes.new("SM_Crate_low")
        me.from_pydata([(5, 5, 5), (3, 0, 0), (3, 0, d), (3, d, 0),
                        (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
                        (1, 0, 0), (2, 0, 1), (2, 1, 1), (1, 1, 0)],
                       [], [(1, 2, 3), (4, 5, 6, 7), (8, 9, 10, 11)])
        return helpers.add_object("SM_Crate_low", me)

    def on_a_vertex(self, parent, number, kind="VERTEX"):
        child = helpers.add_object("Handle", None)
        child.parent, child.parent_type, child.parent_vertices = parent, kind, (number, 1, 0)
        helpers.update()
        return child

    def assert_left_alone(self, obj, why, look, **settings):
        """look() stays the same, and Fix and Preview list obj as skipped."""
        self.prep.scope = "ALL"
        verts, before = len(obj.data.vertices), look()
        lines = self.fix_only(**settings)
        self.assertLess(helpers.max_move(before, look()), 1e-6)
        self.assertEqual(lines, f"Skipped, mesh cleanup: SM_Crate_low ({why})")
        self.assertEqual(len(obj.data.vertices), verts)
        bpy.ops.om3d.scene_prep_fix(dry_run=True)
        self.assertEqual(self.prep.fix_lines, lines)

    def test_a_child_on_a_vertex(self):
        for cleanup in ("fix_loose", "fix_merge", "fix_degenerate"):
            for kind in ("VERTEX", "VERTEX_3"):
                with self.subTest(cleanup=cleanup, kind=kind):
                    helpers.empty_scene(self)
                    obj = self.crate()
                    child = self.on_a_vertex(obj, 10, kind)
                    self.assert_left_alone(obj, "its child Handle is parented to a vertex",
                                           lambda: [child.matrix_world.translation.copy()], **{cleanup: True})

    def test_a_hook(self):
        obj = self.crate()
        hook = obj.modifiers.new("Hook", "HOOK")
        hook.object = helpers.add_object("Pull", None)
        hook.object.location.z = 1
        hook.vertex_indices_set([10])
        self.assert_left_alone(obj, "its Hook modifier is assigned to verts",
                               lambda: self.look(obj)[0][-3:], fix_loose=True)

    def test_a_fix_that_keeps_the_numbers_runs(self):
        me = bpy.data.meshes.new("SM_Crate_low")
        me.from_pydata([(0, 0, 0), (2, 0, 0), (2, 1, 0), (1, 2, 0), (0, 1, 0), (5, 5, 5)], [], [range(5)])
        child = self.on_a_vertex(helpers.add_object("SM_Crate_low", me), 3)
        before = child.matrix_world.translation.copy()
        self.prep.scope = "ALL"
        self.assertEqual(self.fix_only(fix_loose=True, fix_triangulate=True),
                         "Mesh cleanup: SM_Crate_low: deleted 1 loose verts/edges, triangulated 1 n-gons")
        self.assertLess((child.matrix_world.translation - before).length, 1e-6)
