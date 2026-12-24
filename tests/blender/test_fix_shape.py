# SPDX-License-Identifier: GPL-3.0-or-later
"""Fix never changes what an object looks like in the scene. What it can't do safely,
it skips and lists."""
import helpers


class FixTest(helpers.SceneTest):
    def skipped(self, log, name):
        """The log line that says this object was skipped, or ''."""
        for line in log.split("\n"):
            if line.startswith("Skipped, ") and f": {name} (" in line:
                return line
        return ""

    def assertScale(self, obj, scale):
        self.assertEqual(tuple(round(s, 5) for s in obj.scale), scale)


class ZeroScale(FixTest):
    def test_one_flattened_object_does_not_stop_the_others(self):
        a, flat, c = (helpers.cube(f"SM_{n}_low", (i * 3, 0, 0)) for i, n in enumerate("ABC"))
        a.scale, flat.scale, c.scale = (2, 2, 2), (1, 1, 0), (2, 2, 2)
        before = helpers.world_verts(flat)
        log = self.fix(fix_origin="BOTTOM")
        self.assertScale(a, (1, 1, 1))
        self.assertScale(c, (1, 1, 1))
        self.assertScale(flat, (1, 1, 0))
        self.assertIn("scale is 0", self.skipped(log, "SM_B_low"))
        self.assertEqual(helpers.max_move(before, helpers.world_verts(flat)), 0.0)
        self.assertEqual(max(abs(v.co.z) for v in flat.data.vertices), 0.5)  # mesh not flattened

    def test_child_of_a_flattened_parent(self):
        parent, child = helpers.cube("SM_A_low"), helpers.cube("SM_B_low", (3, 0, 0))
        child.parent = parent
        parent.scale, child.scale, child.rotation_euler = (1, 1, 0), (2, 2, 2), (0.5, 0, 0)
        before = helpers.world_verts(child)
        log = self.fix(fix_origin="BOTTOM")
        self.assertIn("scale is 0", self.skipped(log, "SM_B_low"))
        self.assertLess(helpers.max_move(before, helpers.world_verts(child)), 1e-6)

    def test_tiny_scales_are_still_applied(self):
        obj = helpers.cube("SM_A_low", size=10000.0)
        obj.scale = (0.0001, 0.0001, 0.0001)
        self.fix()
        self.assertScale(obj, (1, 1, 1))

    def test_removing_a_group_empty_with_zero_scale(self):
        empty = helpers.add_object("Group", None)
        child = helpers.cube("SM_A_low", (1, 0, 0))
        child.parent = empty
        inner = helpers.add_object("Inner", None)
        inner.parent = empty
        kid = helpers.cube("SM_B_low", (2, 0, 0))
        kid.parent = inner
        empty.scale = (1, 1, 0)
        before = helpers.world_verts(child) + helpers.world_verts(kid)
        self.fix(fix_empty_parents=True)
        after = helpers.world_verts(child) + helpers.world_verts(kid)
        self.assertLess(helpers.max_move(before, after), 1e-5)


class SkewedChildren(FixTest):
    """A rotated child under an unevenly scaled parent is skewed. Location, rotation and
    scale can't hold a skew, so the child must not lose the parent that causes it."""

    def build(self, parent_is_empty=False):
        parent = helpers.add_object("Grp", None) if parent_is_empty else helpers.cube("SM_A_Body_low")
        parent.scale = (1, 1, 3)
        child = helpers.cube("SM_A_Arm_low", (2, 0, 0))
        child.rotation_euler.x = 0.7
        child.parent = parent
        return parent, child, helpers.world_verts(child)

    def assertStill(self, obj, before):
        self.assertLess(helpers.max_move(before, helpers.world_verts(obj)), 1e-4)

    def test_applying_the_parents_scale(self):
        parent, child, before = self.build()
        self.fix()
        self.assertScale(parent, (1, 1, 1))
        self.assertStill(child, before)

    def test_grandchildren_stay_too(self):
        parent, child, before = self.build()
        kid = helpers.cube("SM_A_Hand_low", (0, 2, 0))
        kid.rotation_euler, kid.scale, kid.parent = (0.3, 0.6, 0), (1, 2, 1), child
        kid_before = helpers.world_verts(kid)
        self.fix()
        self.assertStill(child, before)
        self.assertStill(kid, kid_before)

    def test_a_child_without_skew_still_gets_its_own_scale_applied(self):
        parent = helpers.cube("SM_A_low")
        parent.scale = (1, 1, 3)
        child = helpers.cube("SM_B_low", (2, 0, 0))
        child.parent = parent
        before = helpers.world_verts(child)
        self.fix()
        self.assertStill(child, before)
        self.assertScale(child, (1, 1, 1))
        self.assertAlmostEqual(child.matrix_world.to_scale().z, 1.0, places=5)

    def test_origin_change(self):
        _parent, child, before = self.build()
        self.fix_only(fix_origin="BOTTOM")
        self.assertStill(child, before)

    def test_a_group_empty_that_skews_a_child_is_kept_and_listed(self):
        parent, child, before = self.build(parent_is_empty=True)
        log = self.fix_only(fix_empty_parents=True)
        self.assertEqual(child.parent, parent)
        self.assertStill(child, before)
        self.assertIn("SM_A_Arm_low", self.skipped(log, "Grp"))

    def test_flatten_leaves_a_skewed_child_parented_and_lists_it(self):
        parent, child, before = self.build()
        log = self.fix_only(fix_flatten=True)
        self.assertEqual(child.parent, parent)
        self.assertStill(child, before)
        self.assertIn("skew", self.skipped(log, "SM_A_Arm_low"))

    def test_plain_children_are_still_unparented(self):
        empty = helpers.add_object("Grp", None)
        empty.scale, empty.rotation_euler = (0.01, 0.01, 0.01), (0.4, 0.2, 0.1)
        child = helpers.cube("SM_A_low", (200, 0, 0), size=100)
        child.rotation_euler, child.parent = (0.7, 0.1, 0.3), empty
        before = helpers.world_verts(child)
        self.fix_only(fix_empty_parents=True)
        self.assertIsNone(child.parent)
        self.assertStill(child, before)
