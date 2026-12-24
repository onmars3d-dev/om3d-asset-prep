# SPDX-License-Identifier: GPL-3.0-or-later
"""Preview lists what Fix will do, line by line, also when one fix decides what the next one
finds. And it changes nothing."""
import bpy
from mathutils import Euler, Matrix, Vector

import helpers


class PreviewTest(helpers.SceneTest):
    def parent(self, child, parent):
        child.parent = parent
        return child

    def empty(self, name, scale=(1, 1, 1), rotation=(0, 0, 0)):
        obj = helpers.add_object(name, None)
        obj.scale, obj.rotation_euler = scale, rotation
        return obj

    def scene_values(self):
        """All that Fix could change, by object name."""
        helpers.update()
        return {o.name: (o.parent, tuple(map(tuple, o.matrix_parent_inverse)), tuple(o.location),
                         tuple(o.rotation_euler), tuple(o.scale), tuple(map(tuple, o.matrix_world)),
                         o.data and (o.data.name, [tuple(v.co) for v in o.data.vertices]))
                for o in bpy.data.objects}

    def check(self, expected, **settings):
        """Preview and Fix both report these lines."""
        self.prep.scope = "ALL"
        for key in self.prep.bl_rna.properties.keys():
            if key.startswith("fix_") and self.prep.bl_rna.properties[key].type == "BOOLEAN":
                setattr(self.prep, key, settings.get(key, False))
        self.prep.fix_origin = settings.get("fix_origin", "KEEP")
        before = self.scene_values()
        bpy.ops.om3d.scene_prep_fix(dry_run=True)
        self.assertEqual(self.prep.fix_lines.split("\n"), expected)
        self.assertEqual(self.scene_values(), before)
        bpy.ops.om3d.scene_prep_fix()
        self.assertEqual(self.prep.fix_lines.split("\n"), expected)


class AppliedToTheParentFirst(PreviewTest):
    """Applying a parent's scale hands it to its children, who then have a scale to apply."""

    def test_children_and_grandchildren(self):
        a, b, c = (helpers.cube(f"SM_{n}_low", (0, 0, 1)) for n in "ABC")
        self.parent(b, a), self.parent(c, b)
        a.scale = (2, 2, 2)
        self.check([f"Transforms: SM_{n}_low: applied scale" for n in "ABC"], fix_transforms=True)

    def test_a_child_that_makes_up_for_its_parent(self):
        a, b = helpers.cube("SM_A_low"), helpers.cube("SM_B_low")
        self.parent(b, a)
        a.scale, b.scale = (2, 2, 2), (0.5, 0.5, 0.5)
        self.check(["Transforms: SM_A_low: applied scale"], fix_transforms=True)

    def test_a_skewed_child_keeps_its_own_values(self):
        a, b = helpers.cube("SM_A_low"), helpers.cube("SM_B_low")
        self.parent(b, a)
        a.scale, b.rotation_euler = (1, 1, 3), (0.5, 0, 0)
        self.check(["Transforms: SM_A_low: applied scale", "Transforms: SM_B_low: applied rotation"],
                   fix_transforms=True)

    def test_a_child_that_becomes_mirrored(self):
        a, b = helpers.cube("SM_A_low"), helpers.cube("SM_B_low")
        self.parent(b, a)
        a.scale = (-1, 1, 1)
        self.check([f"Transforms: SM_{n}_low: applied scale, flipped normals back (was mirrored)" for n in "AB"],
                   fix_transforms=True, fix_negative=True)


class GroupEmpties(PreviewTest):
    """What an FBX import often looks like: scaled and turned empties around plain meshes."""

    def test_the_children_get_the_transform_of_the_empty(self):
        outer, inner = self.empty("Outer", (0.01, 0.01, 0.01)), self.empty("Inner", rotation=(1.5, 0, 0))
        self.parent(inner, outer)
        for name, group in (("SM_A_low", inner), ("SM_B_low", inner), ("SM_C_low", outer)):
            self.parent(helpers.cube(name), group)
        shared = self.parent(helpers.cube("SM_D_low"), inner)
        shared.data = bpy.data.objects["SM_C_low"].data
        self.check(["Hierarchy: removed empty Inner, kept its 3 child(ren) in place",
                    "Hierarchy: removed empty Outer, kept its 4 child(ren) in place",
                    "Transforms: SM_A_low: applied rotation and scale",
                    "Transforms: SM_B_low: applied rotation and scale",
                    "Skipped, transforms: SM_C_low (mesh shared with 1 other object(s))",
                    "Skipped, transforms: SM_D_low (mesh shared with 1 other object(s))"],
                   fix_empty_parents=True, fix_transforms=True)

    def test_the_name_of_an_empty_comes_free(self):
        self.parent(helpers.cube("SM_Crate_low.001"), self.empty("SM_Crate_low"))
        self.check(["Hierarchy: removed empty SM_Crate_low, kept its 1 child(ren) in place",
                    "Names: SM_Crate_low.001 -> SM_Crate_low"],
                   fix_empty_parents=True, fix_strip_dup=True)

    def test_flatten_goes_on_from_there(self):
        body = helpers.cube("SM_Body_low")
        self.parent(helpers.cube("SM_Lid_low"), self.empty("Loose"))
        self.parent(helpers.cube("SM_Knob_low"), self.parent(self.empty("On body"), body))
        self.check(["Hierarchy: removed empty On body, kept its 1 child(ren) in place",
                    "Hierarchy: removed empty Loose, kept its 1 child(ren) in place",
                    "Hierarchy: unparented SM_Knob_low from SM_Body_low"],
                   fix_empty_parents=True, fix_flatten=True)

    def test_an_empty_on_a_vertex_no_longer_holds_the_mesh(self):
        body = helpers.cube("SM_Body_low")
        body.scale = (2, 2, 2)
        empty = self.parent(self.empty("On a vertex"), body)
        empty.parent_type = "VERTEX"   # passes on its place, not the scale
        knob = self.parent(helpers.cube("SM_Knob_low"), empty)
        self.check(["Hierarchy: removed empty On a vertex, kept its 1 child(ren) in place",
                    "Transforms: SM_Body_low: applied scale"],
                   fix_empty_parents=True, fix_transforms=True)
        helpers.update()
        self.assertAlmostEqual(knob.matrix_world.to_scale().x, 1, places=5)


class Names(PreviewTest):
    def test_a_mesh_name_that_the_object_before_gives_up(self):
        a, b = helpers.cube("SM_A_low"), helpers.cube("SM_B_low")
        b.data.name = "other"
        a.data.name = "SM_B_low"
        self.check(["Names: mesh data SM_B_low -> SM_A_low", "Names: mesh data other -> SM_B_low"],
                   fix_data_names=True)


class ApplyLocation(PreviewTest):
    def test_the_origin_moves_away_before_it_is_set(self):
        helpers.prefs().apply_location = True
        self.addCleanup(helpers.prefs().property_unset, "apply_location")
        helpers.cube("SM_A_low", (3, 0, 0))
        self.check(["Transforms: SM_A_low: applied location", "Origins: SM_A_low: origin to bounds center"],
                   fix_transforms=True, fix_origin="BOUNDS")


class Origins(PreviewTest):
    """Fix sets the origin after the mesh cleanup, so a loose vert that goes doesn't count."""

    CLEANUP = "Mesh cleanup: SM_A_low: deleted 1 loose verts/edges"

    def crate(self, x):
        """A cube around x, with a loose vert at x = 2."""
        obj = helpers.cube("SM_A_low")
        for v in obj.data.vertices:
            v.co.x += x
        obj.data.vertices.add(1)
        obj.data.vertices[-1].co = (2, 0, 0)

    def test_the_origin_was_only_right_with_the_loose_vert(self):
        self.crate(-1.5)
        self.check([self.CLEANUP, "Origins: SM_A_low: origin to bounds center"],
                   fix_loose=True, fix_origin="BOUNDS")

    def test_the_origin_is_right_without_the_loose_vert(self):
        self.crate(0)
        self.check([self.CLEANUP], fix_loose=True, fix_origin="BOUNDS")

    def test_an_origin_that_was_just_set_is_not_listed_again(self):
        """Far from the world origin, or in centimetres, it is off by a rounding."""
        for scale, loc in ((1, (70, 30, 8)), (0.01, (3, 2, 1))):
            with self.subTest(scale=scale):
                helpers.empty_scene(self)
                obj = helpers.cube("SM_A_low", loc, size=1.7 / scale)
                obj.scale, obj.rotation_euler = (scale,) * 3, (0.3, 0.2, 1.1)
                self.check(["Origins: SM_A_low: origin to bottom center"], fix_origin="BOTTOM")
                bpy.ops.om3d.scene_prep_fix(dry_run=True)
                self.assertEqual(self.prep.fix_summary, "Nothing to change")


class WorldOriginOfAChild(PreviewTest):
    """The origin of a child can only be as exact as its own location, and that starts from its
    parent, or from where the parent was with Ctrl+P. What rounding leaves is not an origin to
    fix: Fix would list it on every run, and push the mesh a little each time."""

    LINE = "Origins: SM_Lid_low: origin to world origin"

    def lid(self, loc):
        return helpers.cube("SM_Lid_low", loc, size=0.6)

    def assertSettled(self, lid, expected, **settings):
        self.check(expected, fix_origin="WORLD", **settings)
        before = helpers.world_verts(lid)
        bpy.ops.om3d.scene_prep_fix(dry_run=True)
        self.assertEqual(self.prep.fix_summary, "Nothing to change")
        for _run in range(10):
            bpy.ops.om3d.scene_prep_fix()
        self.assertEqual(helpers.max_move(before, helpers.world_verts(lid)), 0)
        self.assertLess(lid.matrix_world.translation.length, 1e-4)

    def test_of_a_mesh_in_centimetres(self):
        body = helpers.cube("SM_Body_low", (-4.5, 5.8, -1.5), size=100)
        body.scale, body.rotation_euler = (0.01, 0.01, 0.01), (0.7, 0, 0)
        self.assertSettled(helpers.ctrl_p(self.lid((3, 1, 7)), body),
                           ["Transforms: SM_Body_low: applied rotation and scale",
                            "Origins: SM_Body_low: origin to world origin", self.LINE],
                           fix_transforms=True)

    def test_of_a_group_that_is_far_away(self):
        group = self.empty("Level", rotation=(0.1, 0.2, 0.4))
        group.location = (210, -150, 4)
        lid = self.parent(self.lid((0, 0, 0)), group)
        helpers.update()
        lid.matrix_world = Matrix.Translation((0.5, -0.3, 0.2))
        self.assertSettled(lid, [self.LINE])
        lid.location.x += 0.001   # a millimetre is not rounding
        helpers.update()
        self.check([self.LINE], fix_origin="WORLD")

    def test_of_a_group_that_was_far_away(self):
        group = self.empty("Set", rotation=(0.1, 0.2, 0.4))
        group.location = (210, -150, 4)
        lid = helpers.ctrl_p(self.lid((210.5, -150.3, 4.2)), group)
        group.location = (0, 0, 0)
        self.assertSettled(lid, [self.LINE])

    def test_as_0_7_1_left_it(self):
        """That version applied the 0.01 of the body and left the parent inverse that makes up for
        it, so the lid really has a scale of 100, and a mesh 100 times too small."""
        lid = self.parent(helpers.cube("SM_Lid_low", size=0.006), helpers.cube("SM_Body_low"))
        inverse = Matrix.LocRotScale((-4.5, 5.8, -1.5), Euler((0.7, 0, 0)), (0.01, 0.01, 0.01)).inverted()
        lid.matrix_parent_inverse = inverse
        lid.location = inverse.inverted() @ Vector((3, 1, 7))
        self.assertSettled(lid, [self.LINE])
