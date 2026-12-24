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
