# SPDX-License-Identifier: GPL-3.0-or-later
"""Fix never changes what an object looks like in the scene. What it can't do safely,
it skips and lists."""
import glob
import math
import os

import bpy
from mathutils import Matrix, Vector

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


class ParentedWithCtrlP(FixTest):
    """Ctrl+P keeps a child as it is with a parent inverse, which makes up for the rotation and
    scale the parent has at that moment. Once Fix has applied those there is nothing left to
    make up for, so the child must not end up with them the other way round."""

    def crate(self):
        """A body from a file in centimetres, lying on its side, and a clean lid on it."""
        body = helpers.cube("SM_Crate_Body_low", (-4.5, 5.8, -1.5), size=100)
        body.scale, body.rotation_euler = (0.01, 0.01, 0.01), (math.pi / 2, 0, 0)
        return body, helpers.ctrl_p(helpers.cube("SM_Crate_Lid_low", (3, 1, 7)), body)

    def assertClean(self, obj, before):
        """In the same place, and without rotation and scale: its own and what it really has."""
        self.assertLess(helpers.max_move(before, helpers.world_verts(obj)), 1e-5)
        for matrix in (obj.matrix_basis, obj.matrix_world):
            off = matrix.to_3x3() - Matrix.Identity(3)
            self.assertLess(max(abs(x) for row in off for x in row), 1e-5, matrix)

    def test_a_clean_child_stays_as_it_is(self):
        _body, lid = self.crate()
        before, mesh = helpers.world_verts(lid), [v.co.copy() for v in lid.data.vertices]
        self.assertEqual(self.fix_only(fix_transforms=True),
                         "Transforms: SM_Crate_Body_low: applied rotation and scale")
        self.assertClean(lid, before)
        self.assertEqual([v.co for v in lid.data.vertices], mesh)
        self.assertLess((lid.location - Vector((3, 1, 7))).length, 1e-5)

    def test_a_parent_that_was_scaled_and_turned_after_that(self):
        body, lid = self.crate()
        body.scale, body.rotation_euler.z = (0.012, 0.012, 0.012), 0.8
        before = helpers.world_verts(lid)
        self.assertIn("SM_Crate_Lid_low: applied rotation and scale",
                      self.fix_only(fix_transforms=True))
        self.assertClean(lid, before)

    def test_parts_that_hang_on_each_other(self):
        _body, lid = self.crate()
        parts = [lid]
        for i in range(2):
            part = helpers.cube(f"SM_Crate_P{i}_low", (2 + i, 7, 3 - i), size=100)
            part.scale, part.rotation_euler = (0.01, 0.01, 0.01), (0.3, i, 1.1)
            parts.append(helpers.ctrl_p(part, parts[-1]))
        before = [helpers.world_verts(part) for part in parts]
        self.fix_only(fix_transforms=True)
        for part, verts in zip(parts, before):
            self.assertClean(part, verts)

    def test_a_clean_child_with_a_mirror_or_a_shared_mesh_is_not_skipped(self):
        body, lid = self.crate()
        lid.modifiers.new("Mirror", "MIRROR")
        bolts = [helpers.ctrl_p(helpers.cube(f"SM_Crate_Bolt{i}_low", (i, 1, 2)), body) for i in (1, 2)]
        bolts[1].data = bolts[0].data
        before = {obj: helpers.world_verts(obj) for obj in (lid, *bolts)}
        self.assertNotIn("Skipped", self.fix_only(fix_transforms=True))
        for obj, verts in before.items():
            self.assertClean(obj, verts)

    def test_a_mirrored_child_that_is_skipped_keeps_its_numbers(self):
        _body, lid = self.crate()
        lid.scale, lid.rotation_euler = (1, -1, 1), (0, 0, math.radians(270))
        before = helpers.world_verts(lid)
        self.assertIn("negative scale", self.skipped(self.fix_only(fix_transforms=True), "SM_Crate_Lid_low"))
        self.assertScale(lid, (1, -1, 1))
        self.assertEqual([round(math.degrees(a)) for a in lid.rotation_euler], [0, 0, 270])
        self.assertLess(helpers.max_move(before, helpers.world_verts(lid)), 1e-5)

    def test_apply_location_too(self):
        p = helpers.prefs()
        p.apply_location = True
        self.addCleanup(p.property_unset, "apply_location")
        body, lid = self.crate()
        body.location.x += 2
        before = helpers.world_verts(lid)
        self.fix_only(fix_transforms=True)
        self.assertClean(lid, before)
        self.assertLess(lid.matrix_world.translation.length, 1e-5)


class AnimatedObjects(FixTest):
    """Keyframes and drivers would write the old values back over an applied transform."""

    def replay(self):
        self.scene.frame_set(2)
        self.scene.frame_set(1)

    def check(self, objs, listed, **settings):
        before = [helpers.world_verts(o) for o in objs]
        log = self.fix_only(**settings)
        self.replay()
        for obj, verts in zip(objs, before):
            with self.subTest(obj=obj.name):
                self.assertLess(helpers.max_move(verts, helpers.world_verts(obj)), 1e-4)
        self.assertIn("animated", self.skipped(log, listed), log)

    def keyed(self, name="SM_A_low"):
        obj = helpers.cube(name)
        obj.scale, obj.rotation_euler = (2, 1, 1), (0, 0, 0.5)
        obj.keyframe_insert("scale", frame=1)
        obj.keyframe_insert("rotation_euler", frame=1)
        return obj

    def parent_with_keyed_child(self, parent):
        parent.scale = (2, 2, 2)
        child = helpers.cube("SM_K_low", (2, 0, 0))
        child.parent = parent
        child.keyframe_insert("location", frame=1)
        return child

    def test_keyed_object(self):
        self.check([self.keyed()], "SM_A_low", fix_transforms=True)

    def test_driven_object(self):
        obj = helpers.cube("SM_A_low")
        obj.driver_add("scale", 0).driver.expression = "2.0"
        self.check([obj], "SM_A_low", fix_transforms=True)

    def test_parent_of_a_keyed_child(self):
        parent = helpers.cube("SM_P_low")
        child = self.parent_with_keyed_child(parent)
        self.check([parent, child], "SM_P_low", fix_transforms=True)

    def test_origin_of_a_keyed_object(self):
        obj = helpers.cube("SM_A_low", (1, 2, 3))
        obj.keyframe_insert("location", frame=1)
        self.check([obj], "SM_A_low", fix_origin="BOTTOM")

    def test_group_empty_with_a_keyed_child(self):
        empty = helpers.add_object("Grp", None)
        child = self.parent_with_keyed_child(empty)
        self.check([child], "Grp", fix_empty_parents=True)

    def test_flatten_keeps_an_animated_child_and_a_child_that_follows_an_animated_parent(self):
        parent = self.keyed("SM_P_low")
        parent.scale = (1, 1, 1)
        parent.keyframe_insert("scale", frame=1)
        middle = helpers.add_object("Middle", None)
        middle.parent = parent
        rider = helpers.cube("SM_R_low", (3, 0, 0))
        rider.parent = middle
        still = helpers.cube("SM_S_low")
        child = helpers.cube("SM_K_low", (2, 0, 0))
        child.parent = still
        child.keyframe_insert("location", frame=1)
        still.location.x = 5
        helpers.update()
        self.check([rider, child], "SM_R_low", fix_flatten=True)
        self.assertEqual((rider.parent, child.parent), (middle, still))

    def test_objects_that_are_not_animated_are_still_fixed(self):
        self.keyed()
        other = helpers.cube("SM_B_low", (5, 0, 0))
        other.scale = (2, 2, 2)
        self.fix()
        self.assertScale(other, (1, 1, 1))

    def test_an_animated_object_with_nothing_to_apply_is_not_listed(self):
        obj = helpers.cube("SM_A_low", (1, 0, 0))
        obj.keyframe_insert("location", frame=1)
        self.assertEqual(self.skipped(self.fix(), "SM_A_low"), "")


class HeldObjects(FixTest):
    """Constraints and vertex parents decide where an object is, on top of its own values.
    Their result must not end up in those values, or it counts twice."""

    def target(self):
        obj = helpers.add_object("Target", None)
        obj.location, obj.rotation_euler, obj.scale = (1, 1, 4), (0.2, 0.3, 0.4), (1.5, 1.5, 1.5)
        return obj

    def constrain(self, obj, kind, influence=1.0):
        con = obj.constraints.new(kind)
        con.target, con.influence = bpy.data.objects.get("Target") or self.target(), influence

    def parent_and_child(self, parent):
        parent.location, parent.rotation_euler, parent.scale = (1, 2, 3), (0.3, 0.1, 0.9), (2, 2, 2)
        child = helpers.cube("SM_C_low", (2, 0, 0))
        child.parent, child.rotation_euler = parent, (0.1, 0.2, 0.6)
        return child

    def check(self, obj, listed, reason, **settings):
        before = helpers.world_verts(obj)
        log = self.fix_only(**settings)
        self.assertLess(helpers.max_move(before, helpers.world_verts(obj)), 1e-4, log)
        if listed:
            self.assertIn(reason, self.skipped(log, listed), log)
        return log

    def test_a_constrained_object_is_skipped_and_listed(self):
        for kind, influence in (("COPY_ROTATION", 1), ("COPY_LOCATION", 0.5), ("COPY_TRANSFORMS", 1)):
            for settings in ({"fix_transforms": True}, {"fix_origin": "BOTTOM"}):
                with self.subTest(kind=kind, settings=settings):
                    helpers.empty_scene(self)
                    obj = helpers.cube("SM_A_low", (1, 2, 3))
                    obj.scale, obj.rotation_euler = (2, 2, 2), (0.3, 0.1, 0.9)
                    self.constrain(obj, kind, influence)
                    self.check(obj, "SM_A_low", "has constraints", **settings)

    def test_a_constraint_that_is_off_does_not_count(self):
        obj = helpers.cube("SM_A_low", (1, 2, 3))
        obj.scale = (2, 2, 2)
        self.constrain(obj, "COPY_ROTATION")
        obj.constraints[0].mute = True
        self.check(obj, "", "", fix_transforms=True)
        self.assertScale(obj, (1, 1, 1))

    def test_a_constrained_child_stays_when_its_parent_is_applied(self):
        for kind, influence in (("COPY_ROTATION", 1), ("COPY_LOCATION", 0.5), ("COPY_TRANSFORMS", 1)):
            for settings in ({"fix_transforms": True}, {"fix_origin": "BOTTOM"}):
                with self.subTest(kind=kind, settings=settings):
                    helpers.empty_scene(self)
                    parent = helpers.cube("SM_P_low")
                    child = self.parent_and_child(parent)
                    self.constrain(child, kind, influence)
                    self.check(child, "", "", **settings)
                    if "fix_transforms" in settings:
                        self.assertScale(parent, (1, 1, 1))

    def test_group_empty_and_flatten_with_a_constrained_child(self):
        for settings, listed in (({"fix_empty_parents": True}, "Grp"), ({"fix_flatten": True}, "SM_C_low")):
            with self.subTest(settings=settings):
                helpers.empty_scene(self)
                child = self.parent_and_child(helpers.add_object("Grp", None))
                self.constrain(child, "COPY_ROTATION", 0.5)
                self.check(child, listed, "has constraints", **settings)

    def test_a_child_parented_to_a_vertex(self):
        for kind in ("VERTEX", "VERTEX_3"):
            for settings in ({"fix_transforms": True}, {"fix_origin": "BOTTOM"}):
                with self.subTest(kind=kind, settings=settings):
                    helpers.empty_scene(self)
                    child = self.parent_and_child(helpers.cube("SM_P_low"))
                    child.parent_type, child.parent_vertices = kind, (0, 3, 5)
                    log = self.check(child, "SM_P_low", "vertex", **settings)
                    self.assertIn("vertex", self.skipped(log, "SM_C_low"))


def smooth_by_angle():
    """The node group behind Shade Auto Smooth, from the assets that come with Blender."""
    folder = os.path.join(bpy.utils.system_resource("DATAFILES"), "assets")
    for path in glob.glob(os.path.join(folder, "**", "*.blend"), recursive=True):
        with bpy.data.libraries.load(path) as (there, here):
            if "Smooth by Angle" in there.node_groups:
                here.node_groups = ["Smooth by Angle"]
        if here.node_groups:
            return here.node_groups[0]
    raise AssertionError("Smooth by Angle not found")


class Modifiers(FixTest):
    """Many modifiers work along the object's own axes, from its origin or in its units,
    so changing the transform under them changes the result."""

    def block(self, name="SM_A_low", **kw):
        """A box that is off center and different on every side."""
        obj = helpers.cube(name, **kw)
        for v in obj.data.vertices:
            v.co = (v.co.x + 0.5, v.co.y * 0.6, v.co.z + 0.7)
        return obj

    def run_case(self, modifier, listed, settings, transform, **values):
        with self.subTest(modifier=modifier, settings=settings, transform=transform):
            helpers.empty_scene(self)
            obj = self.block(loc=(1, 2, 3))
            if modifier == "Smooth by Angle":
                obj.modifiers.new(modifier, "NODES").node_group = smooth_by_angle()
            else:
                mod = obj.modifiers.new(modifier.title(), modifier)
                for key, value in values.items():
                    setattr(mod, key, value)
            for key, value in transform.items():
                setattr(obj, key, value)
            before = helpers.world_verts(obj)
            log = self.fix_only(**settings)
            self.assertLess(helpers.max_move(before, helpers.world_verts(obj)), 1e-4)
            line = self.skipped(log, "SM_A_low")
            if listed:
                self.assertIn(modifier.title(), line)
            else:
                self.assertEqual(line, "")
                self.assertNotEqual(log, "")

    TURN = {"rotation_euler": (0.3, 0.4, 1.2)}
    SCALE = {"rotation_euler": (0.3, 0.4, 1.2), "scale": (0.5, 0.5, 0.5)}
    APPLY = {"fix_transforms": True}
    ORIGIN = {"fix_origin": "BOUNDS"}

    def test_modifiers_that_need_the_axes_are_skipped(self):
        self.run_case("MIRROR", True, self.APPLY, self.TURN)
        self.run_case("ARRAY", True, self.APPLY, self.TURN, count=3)
        self.run_case("MIRROR", True, self.ORIGIN, {})
        self.run_case("CAST", True, self.ORIGIN, {}, factor=0.5)

    def test_modifiers_with_a_size_are_skipped_only_when_scale_changes(self):
        for kind, values in (("BEVEL", {"width": 0.1}), ("SOLIDIFY", {"thickness": 0.1}),
                             ("WELD", {"merge_threshold": 0.01})):
            self.run_case(kind, True, self.APPLY, self.SCALE, **values)
            self.run_case(kind, False, self.APPLY, self.TURN, **values)
            self.run_case(kind, False, self.ORIGIN, self.SCALE, **values)

    def test_safe_modifiers_are_not_skipped(self):
        for kind, values in (("SUBSURF", {"levels": 2}), ("TRIANGULATE", {}), ("EDGE_SPLIT", {}),
                             ("WEIGHTED_NORMAL", {}), ("Smooth by Angle", {})):
            self.run_case(kind, False, self.APPLY, self.SCALE, **values)
            self.run_case(kind, False, self.ORIGIN, self.SCALE, **values)

    def test_a_modifier_that_is_switched_off_does_not_count(self):
        self.run_case("MIRROR", False, self.APPLY, self.TURN, show_viewport=False, show_render=False)

    def test_a_posed_armature_is_safe(self):
        for settings in (self.APPLY, self.ORIGIN):
            with self.subTest(settings=settings):
                helpers.empty_scene(self)
                rig = helpers.add_object("Rig", bpy.data.armatures.new("Rig"))
                rig.location, rig.rotation_euler = (0.5, 1, 0), (0, 0.2, 0.4)
                bpy.context.view_layer.objects.active = rig
                bpy.ops.object.mode_set(mode="EDIT")
                bone = rig.data.edit_bones.new("Bone")
                bone.head, bone.tail = (0, 0, 0), (0, 0, 1)
                bpy.ops.object.mode_set(mode="OBJECT")
                rig.pose.bones["Bone"].rotation_mode = "XYZ"
                rig.pose.bones["Bone"].rotation_euler = (0.6, 0.3, 0)
                obj = self.block()
                obj.vertex_groups.new(name="Bone").add([0, 1, 2], 1.0, "REPLACE")
                obj.modifiers.new("Armature", "ARMATURE").object = rig
                obj.parent, obj.scale, obj.rotation_euler = rig, (2, 2, 2), (0.1, 0.5, 0)
                before = helpers.world_verts(obj)
                log = self.fix_only(**settings)
                self.assertEqual(self.skipped(log, "SM_A_low"), "")
                self.assertLess(helpers.max_move(before, helpers.world_verts(obj)), 1e-4)

    def test_origin_of_a_sculpted_multires_mesh(self):
        obj, shape = self.block(), self.block("Shape")
        mod = obj.modifiers.new("Multires", "MULTIRES")
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.multires_subdivide(modifier="Multires")
        sub = shape.modifiers.new("Subdivision", "SUBSURF")
        sub.levels = mod.levels = 1
        shape.modifiers.new("Displace", "DISPLACE").strength = 0.2
        helpers.update()
        shape.select_set(True)
        obj.select_set(True)
        bpy.ops.object.multires_reshape(modifier="Multires")
        before = helpers.world_verts(obj)
        self.assertLess(helpers.max_move(before, helpers.world_verts(shape)), 0.05)
        bpy.data.objects.remove(shape)
        log = self.fix_only(**self.ORIGIN)
        self.assertEqual(self.skipped(log, "SM_A_low"), "")
        self.assertLess(helpers.max_move(before, helpers.world_verts(obj)), 1e-4)

    def test_a_mesh_another_object_mirrors_across_keeps_its_transform_and_origin(self):
        for settings in (self.APPLY, self.ORIGIN):
            with self.subTest(settings=settings):
                helpers.empty_scene(self)
                center = self.block("SM_C_low", loc=(1, 0, 0))
                center.rotation_euler.z = 0.5
                obj = self.block()
                obj.modifiers.new("Mirror", "MIRROR").mirror_object = center
                before = helpers.world_verts(obj)
                log = self.fix_only(**settings)
                self.assertLess(helpers.max_move(before, helpers.world_verts(obj)), 1e-4)
                self.assertIn("used by", self.skipped(log, "SM_C_low"))

    def test_a_mesh_that_geometry_nodes_picks(self):
        for settings in (self.APPLY, self.ORIGIN):
            for where in helpers.PICKED_IN:
                for collection in (False, True):
                    with self.subTest(settings=settings, where=where, collection=collection):
                        helpers.empty_scene(self)
                        source = self.block("SM_S_low", loc=(3, 0, 0))
                        source.rotation_euler.z = 0.5
                        obj = self.block()
                        pick = source
                        if collection:
                            pick = helpers.add_collection("Bolts")
                            pick.objects.link(source)
                        helpers.join_in_nodes(obj, pick, where, reset_children=collection)
                        before = helpers.world_verts(obj)
                        self.assertEqual(len(before), 2 * len(source.data.vertices))
                        log = self.fix_only(**settings)
                        self.assertLess(helpers.max_move(before, helpers.world_verts(obj)), 1e-4)
                        self.assertIn("used by", self.skipped(log, "SM_S_low"))

    def test_preview_lists_the_same_objects(self):
        obj = self.block()
        obj.modifiers.new("Mirror", "MIRROR")
        obj.rotation_euler.z = 1
        helpers.update()
        bpy.ops.om3d.scene_prep_fix(dry_run=True)
        self.assertIn("Mirror", self.skipped(self.prep.fix_lines, "SM_A_low"))
