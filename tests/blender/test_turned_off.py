# SPDX-License-Identifier: GPL-3.0-or-later
"""Objects that are disabled in viewports or in an excluded collection. Blender doesn't keep
their world matrix up to date: in a reopened file they all seem to sit at the world origin."""
import functools

import bpy
from mathutils import Vector

import helpers


def each_way(test):
    """Run a test twice: with the Off collection excluded, and with its objects disabled."""
    @functools.wraps(test)
    def run(self):
        for self.how in ("excluded", "monitor"):
            with self.subTest(how=self.how):
                helpers.empty_scene(self)
                self.off = helpers.add_collection("Off")
                test(self)
    return run


class TurnedOff(helpers.SceneTest):
    def reopen_turned_off(self):
        """Turn the objects in the Off collection off, save, and open the file again."""
        self.set_off(True)
        path = self.path("scene.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.scene = bpy.context.scene
        self.prep = self.scene.om3d_scene_prep

    def set_off(self, off):
        if self.how == "excluded":
            bpy.context.view_layer.layer_collection.children["Off"].exclude = off
        else:
            for obj in bpy.data.collections["Off"].objects:
                obj.hide_viewport = off

    def assertStill(self, before):
        """before: {object name: world verts}"""
        self.set_off(False)
        for name, verts in before.items():
            self.assertLess(helpers.max_move(verts, helpers.world_verts(bpy.data.objects[name])),
                            1e-4, name)

    def family(self):
        """A scaled parent that is on, with a child that is off and a grandchild that is on."""
        parent = helpers.cube("SM_P_low", (1, 2, 3))
        parent.scale = (2, 2, 2)
        child = helpers.cube("SM_C_low", (3, 0, 0), col=self.off)
        child.parent, child.rotation_euler, child.scale = parent, (0.1, 0.2, 7), (1, 2, 1)
        kid = helpers.cube("SM_K_low", (0, 1, 0))
        kid.parent = child
        return {o.name: helpers.world_verts(o) for o in (parent, child, kid)}

    @each_way
    def test_fix_on_the_parent_leaves_the_child_in_place(self):
        before = self.family()
        self.reopen_turned_off()
        self.fix(scope="VISIBLE")
        self.assertEqual(tuple(bpy.data.objects["SM_P_low"].scale), (1, 1, 1))
        self.assertStill(before)

    def test_a_child_that_is_only_in_another_scene(self):
        parent = helpers.cube("SM_P_low", (1, 2, 3))
        parent.scale = (2, 2, 2)
        other = bpy.data.scenes.new("Other")
        child = helpers.cube("SM_C_low", (3, 0, 0), col=other.collection)
        child.parent = parent
        path = self.path("scene.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.prep = bpy.context.scene.om3d_scene_prep
        self.fix(scope="VISIBLE")
        bpy.context.window.scene = bpy.data.scenes["Other"]
        helpers.update()
        child = bpy.data.objects["SM_C_low"]
        self.assertLess((child.matrix_world.translation - Vector((7, 2, 3))).length, 1e-4)
        self.assertAlmostEqual(child.matrix_world.to_scale().x, 2, places=4)

    @each_way
    def test_fix_on_the_object_itself(self):
        for settings in ({"fix_transforms": True}, {"fix_origin": "BOTTOM"}, {"fix_flatten": True}):
            helpers.empty_scene(self)
            self.off = helpers.add_collection("Off")
            before = self.family()
            self.reopen_turned_off()
            self.fix_only(scope="ALL", **settings)
            self.assertStill(before)

    @each_way
    def test_a_cutter_of_a_part_that_is_off_but_has_a_child_that_is_on(self):
        """The child makes Blender work out where the part is, but not where its cutter is."""
        part = helpers.cube("SM_P_low", (3, 4, 5), col=self.off)
        cutter = helpers.cube("Cutter", (3, 4, 5.5), 0.5, self.off)
        cutter.scale = (2, 2, 2)
        part.modifiers.new("Cut", "BOOLEAN").object = cutter
        helpers.cube("Child", (1, 0, 0)).parent = part
        before = {o.name: helpers.world_verts(o) for o in self.scene.objects}
        self.reopen_turned_off()
        self.fix_only(scope="ALL", fix_transforms=True)
        self.assertStill(before)

    @each_way
    def test_an_object_on_a_path(self):
        data = bpy.data.curves.new("Path", "CURVE")
        data.dimensions, data.use_path = "3D", True
        data.splines.new("POLY").points.add(1)
        data.splines[0].points[1].co = (4, 5, 6, 1)
        data.eval_time = 50
        obj = helpers.cube("SM_C_low", (1, 0, 0), col=self.off)
        obj.parent, obj.scale = helpers.add_object("Path", data), (2, 2, 2)
        before = {"SM_C_low": helpers.world_verts(obj)}
        self.reopen_turned_off()
        self.fix_only(scope="ALL", fix_transforms=True, fix_flatten=True, fix_origin="BOTTOM")
        self.assertStill(before)

    @each_way
    def test_removing_the_group_empty_above_it(self):
        empty = helpers.add_object("Grp", None)
        empty.location = (4, 5, 6)
        child = helpers.cube("SM_C_low", (3, 0, 0), col=self.off)
        child.parent = empty
        before = {"SM_C_low": helpers.world_verts(child)}
        self.reopen_turned_off()
        self.fix_only(scope="ALL", fix_empty_parents=True)
        self.assertIsNone(bpy.data.objects["SM_C_low"].parent)
        self.assertStill(before)

    @each_way
    def test_preview_does_not_change_its_values(self):
        self.family()
        self.reopen_turned_off()
        child = bpy.data.objects["SM_C_low"]
        values = tuple(child.location), tuple(child.rotation_euler), tuple(child.scale)
        bpy.ops.om3d.scene_prep_fix(dry_run=True)
        self.assertEqual((tuple(child.location), tuple(child.rotation_euler),
                          tuple(child.scale)), values)

    @each_way
    def test_an_object_held_by_a_bone_or_constraint_is_left_alone(self):
        rig = helpers.add_object("Rig", bpy.data.armatures.new("Rig"))
        rig.location = (1, 2, 3)
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
        rig.data.edit_bones.new("Bone").tail = (0, 0, 1)
        bpy.ops.object.mode_set(mode="OBJECT")
        obj = helpers.cube("SM_C_low", (1, 0, 0), col=self.off)
        obj.parent, obj.parent_type, obj.parent_bone = rig, "BONE", "Bone"
        obj.scale = (2, 2, 2)
        before = {"SM_C_low": helpers.world_verts(obj)}
        self.reopen_turned_off()
        log = self.fix_only(scope="ALL", fix_transforms=True, fix_flatten=True,
                            fix_origin="BOTTOM")
        self.assertIn("Skipped, transforms: SM_C_low (", log)
        self.assertStill(before)

    @each_way
    def test_export_writes_it_where_it_is(self):
        helpers.cube("SM_A_low")
        high = helpers.cube("SM_A_high", (0, 0, 5), col=self.off)
        high.scale = (3, 3, 3)
        self.reopen_turned_off()
        self.export("MARMOSET", pivot="KEEP")
        (copy,) = helpers.import_fbx(self.path("A/SM_A_high.fbx")).values()
        heights = [v.z for v in helpers.world_verts(copy)]
        self.assertAlmostEqual(min(heights), 3.5, places=4)
        self.assertAlmostEqual(max(heights), 6.5, places=4)

    @each_way
    def test_export_skips_one_held_by_a_constraint(self):
        helpers.cube("SM_A_low")
        target = helpers.add_object("Target", None)
        target.location.z = 5
        high = helpers.cube("SM_A_high", col=self.off)
        high.constraints.new("COPY_LOCATION").target = target
        self.reopen_turned_off()
        lines = self.export("MARMOSET")
        self.assertTrue(any(l.startswith("SKIP SM_A_high: ") for l in lines), lines)

    def pairs(self):
        """Two pairs whose highs are off. Returns the highs' verts."""
        before = {}
        for name, x in (("X", 1), ("Y", 1.5)):
            helpers.cube(f"SM_A_{name}_low", (x, 4, 0))
            high = helpers.cube(f"SM_A_{name}_high", (x, 4, 0), size=1.1, col=self.off)
            before[high.name] = helpers.world_verts(high)
        return before

    @each_way
    def test_find_pairs_measures_it_where_it_is(self):
        self.pairs()
        self.reopen_turned_off()
        self.scene.om3d_bake_prep.scope = "ALL"
        bpy.ops.om3d.bake_pair()
        text = "\n".join(p.problems for p in self.scene.om3d_bake_prep.pairs)
        self.assertNotIn("overlap the low", text)
        self.assertNotIn("covers", text)

    @each_way
    def test_explode_and_reset_bring_it_back(self):
        before = self.pairs()
        self.reopen_turned_off()
        self.scene.om3d_bake_prep.scope = "ALL"
        bpy.ops.om3d.bake_explode()
        low, high = bpy.data.objects["SM_A_Y_low"], bpy.data.objects["SM_A_Y_high"]
        self.assertGreater(low.location.x, 2)
        self.assertLess((low.location - high.location).length, 1e-4)
        self.reopen_turned_off()   # the exploded state is saved with the file
        bpy.ops.om3d.bake_reset()
        self.assertStill(before)

    @each_way
    def test_name_pairs_matches_highs_that_are_off(self):
        lows = helpers.add_collection("Lows")
        for name, x in (("Body", 0), ("Arm", 5), ("Leg", 10)):
            helpers.cube(name, (x, 0, 0), col=lows)
            helpers.cube(f"thing{x}", (x, 0, 0), size=1.05, col=self.off)
        self.reopen_turned_off()
        st = self.scene.om3d_bake_prep
        st.name_low, st.name_high = bpy.data.collections["Lows"], bpy.data.collections["Off"]
        st.name_asset = "Robot"
        high = bpy.data.objects["thing5"]
        bpy.ops.om3d.bake_name_apply()
        self.assertTrue(high.name.startswith("SM_Robot_Arm_high"), high.name)
