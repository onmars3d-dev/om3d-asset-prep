# SPDX-License-Identifier: GPL-3.0-or-later
"""A scene with a rig in it. Check Scene and Fix leave alone what holds the rig together."""
import bpy

import helpers


class RigTest(helpers.SceneTest):
    def setUp(self):
        super().setUp()
        self.rig = helpers.add_object("Rig", bpy.data.armatures.new("Rig"))
        bpy.context.view_layer.objects.active = self.rig
        bpy.ops.object.mode_set(mode="EDIT")
        self.rig.data.edit_bones.new("Wheel").tail = (0, 1, 0)
        bpy.ops.object.mode_set(mode="OBJECT")
        self.bone = self.rig.pose.bones["Wheel"]

    def on_the_bone(self, obj):
        obj.parent, obj.parent_type, obj.parent_bone = self.rig, "BONE", "Wheel"
        return obj

    def child(self, name, parent):
        obj = helpers.cube(name, (1, 2, 3))
        obj.parent = parent
        return obj

    def places(self, *objects):
        """Where they are, with the bone at rest and turned."""
        out = []
        for turn in (1, 0, 0, 0), (0.8, 0.6, 0, 0):
            self.bone.rotation_quaternion = turn
            out += [v for obj in objects for v in helpers.world_verts(obj)]
        return out

    def assertStillRides(self, before, *objects):
        self.assertLess(helpers.max_move(before, self.places(*objects)), 1e-4)

    def issues(self):
        """{issue: names of the objects listed under it}"""
        helpers.update()
        bpy.ops.om3d.scene_prep_check(scope="ALL")
        return {issue.key: issue.names.split("\n") for issue in self.prep.issues}


class OnABone(RigTest):
    """OM3D Car Rig, for one, hangs the parts of a car on its bones with an empty per bone."""

    def test_an_empty_on_a_bone_is_no_group_empty(self):
        carrier = self.on_the_bone(helpers.add_object("Wheel parts", None))
        wheel = self.child("SM_Wheel_low", carrier)
        lid = self.child("SM_Lid_low", helpers.add_object("Group", None))
        self.assertEqual(self.issues()["empty_parent"], ["Group"])
        before = self.places(wheel)
        self.fix_only(fix_empty_parents=True)
        self.assertEqual((wheel.parent, lid.parent), (carrier, None))
        self.assertStillRides(before, wheel)

    def test_a_group_empty_below_it_still_goes(self):
        carrier = self.on_the_bone(helpers.add_object("Wheel parts", None))
        group = helpers.add_object("Group", None)
        group.parent, group.location = carrier, (0, 0, 2)
        wheel = self.child("SM_Wheel_low", group)
        before = self.places(wheel)
        self.fix_only(fix_empty_parents=True)
        self.assertEqual(wheel.parent, carrier)
        self.assertStillRides(before, wheel)

    def test_flatten_takes_nothing_off_a_bone(self):
        carrier = self.on_the_bone(helpers.add_object("Wheel parts", None))
        tyre = self.child("SM_Tyre_low", carrier)
        rim = self.on_the_bone(helpers.cube("SM_Rim_low", (1, 0, 0)))
        bolt = self.child("SM_Bolt_low", rim)
        lid = self.child("SM_Lid_low", helpers.cube("SM_Crate_low"))
        before = self.places(tyre, rim, bolt)
        log = self.fix_only(fix_flatten=True)
        self.assertEqual((tyre.parent, rim.parent, bolt.parent, lid.parent), (carrier, self.rig, rim, None))
        self.assertStillRides(before, tyre, rim, bolt)
        self.assertEqual({line for line in log.split("\n") if "bone" in line},
                         {f"Skipped, hierarchy: {obj.name} (follows a bone of Rig)" for obj in (carrier, tyre, rim, bolt)})


class ShapesOfBones(RigTest):
    """The controls of a rig are drawn with the mesh of another object, usually wire in a hidden collection. The scope
    All reaches those too."""

    def shape(self, name="WGT_Wheel", hidden=True):
        col = helpers.add_collection("Widgets")
        obj = helpers.cube(name, (0, 0, 9), col=col)
        obj.scale, obj.rotation_euler = (2, 3, 4), (0.1, 0.2, 0.3)
        for v in obj.data.vertices:
            v.co.x += 5
        obj.data.vertices.add(1)
        bpy.context.view_layer.layer_collection.children["Widgets"].exclude = hidden
        self.bone.custom_shape = obj
        return obj

    def test_fix_leaves_them_as_they_are(self):
        crate = helpers.cube("Crate")
        crate.scale = (2, 2, 2)
        obj = self.shape()
        before = [tuple(v.co) for v in obj.data.vertices]
        self.fix_only(scope="ALL", fix_transforms=True, fix_origin="BOUNDS", fix_loose=True, fix_merge=True, fix_rename=True,
                      fix_data_names=True)
        self.assertEqual([tuple(v.co) for v in obj.data.vertices], before)
        self.assertEqual((obj.name, obj.data.name), ("WGT_Wheel", "WGT_Wheel"))
        self.assertEqual(tuple(crate.scale), (1, 1, 1))

    def test_check_scene_and_the_export_leave_them_out(self):
        helpers.cube("SM_Crate_low")
        self.shape()
        self.assertEqual([names for names in self.issues().values() if "WGT_Wheel" in names], [])
        self.assertEqual([line for line in self.export(dry_run=True) if "WGT_Wheel" in line], [])

    def test_a_part_that_is_its_own_control_counts(self):
        """Handy for doors and wheels: click the part itself to move it. It's in sight, so it is one of the parts."""
        self.shape("SM_Wheel_low", hidden=False)
        self.assertIn("SM_Wheel_low", self.issues()["rotation_unapplied"])
