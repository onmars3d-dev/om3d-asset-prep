# SPDX-License-Identifier: GPL-3.0-or-later
"""Explode and Reset. Every object comes back exactly where it was with the same values, also
after the exploded file was saved and opened again. A pair that can't promise that stays put."""
import math

import bpy
from mathutils import Matrix, Vector

import helpers
from om3d_asset_prep import bake
from om3d_asset_prep import naming

VALUES = ("location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale")


class ExplodeTest(helpers.SceneTest):
    """Three pairs. Part is the one a test changes; Aaa and Zzz are plain cubes."""

    def setUp(self):
        super().setUp()
        self.build()

    def build(self):
        helpers.empty_scene(self)
        for part, loc, size in (("Aaa", (0.5, 0, 0), 2), ("Part", (1.5, 2, 3), 1),
                                ("Zzz", (4, 0, 0), 1)):
            for role in ("low", "high"):
                helpers.cube(f"SM_X_{part}_{role}", loc, size)
        self.scene.om3d_bake_prep.scope = "ALL"

    def low(self, part="Part"):
        return bpy.data.objects[f"SM_X_{part}_low"]

    def high(self, part="Part"):
        return bpy.data.objects[f"SM_X_{part}_high"]

    def places(self):
        """{object name: (world matrix, the object's own values)}"""
        helpers.update()
        return {o.name: (o.matrix_world.copy(), [tuple(getattr(o, v)) for v in VALUES])
                for o in bpy.context.scene.objects}

    def moves(self, before):
        """{object name: how far it moved in the world}. Nothing may have turned or scaled."""
        out = {}
        for name, (world, _values) in self.places().items():
            was = before[name][0]
            self.assertLess(max(abs(world[i][j] - was[i][j]) for i in range(3) for j in range(3)),
                            1e-5, f"{name} turned or changed size")
            out[name] = world.translation - was.translation
        return out

    def assertBack(self, before):
        for name, (world, values) in self.places().items():
            was, old_values = before[name]
            self.assertEqual(values, old_values, name)
            self.assertLess(max(abs(world[i][j] - was[i][j]) for i in range(4) for j in range(4)),
                            1e-4, name)
            self.assertNotIn(bake.EXPLODE_PROP, bpy.data.objects[name])

    def reopen(self):
        path = self.path("scene.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.scene = bpy.context.scene

    # parents of several kinds

    def empty(self, name="Parent", loc=(0, 0, 0), rot=(0, 0, 0), scale=(1, 1, 1)):
        obj = helpers.add_object(name, None)
        obj.location, obj.rotation_euler, obj.scale = loc, rot, scale
        return obj

    def bone(self):
        """An armature with one posed bone."""
        rig = helpers.add_object("Rig", bpy.data.armatures.new("Rig"))
        rig.location, rig.rotation_euler = (1, 1, 1), (0.2, 0.3, 0.4)
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
        rig.data.edit_bones.new("Bone").tail = (0, 1, 1)
        bpy.ops.object.mode_set(mode="OBJECT")
        rig.pose.bones["Bone"].rotation_quaternion = (0.9, 0.3, 0.2, 0.1)
        return rig

    def path_curve(self):
        """A curve whose children follow it."""
        data = bpy.data.curves.new("Path", "CURVE")
        data.dimensions, data.use_path, data.use_path_follow = "3D", True, True
        spline = data.splines.new("NURBS")
        spline.points.add(4)
        for i, point in enumerate(spline.points):
            point.co = (i, i * i, i, 1)
        data.eval_time = 40
        return helpers.add_object("Path", data)

    def parent(self, part, to, kind="OBJECT", vertices=(0, 0, 0), bone=""):
        for obj in (self.low(part), self.high(part)):
            obj.parent, obj.parent_type = to, kind
            obj.parent_vertices, obj.parent_bone = vertices, bone


class ComesBack(ExplodeTest):
    def build_cases(self):
        """{what is special about the pair: how to make it}"""
        def turned(**values):
            def make():
                for key, value in values.items():
                    setattr(self.low(), key, value)
            return make

        def crooked_mesh():
            mesh = helpers.cube("Mesh", (2, 2, 2), 3)
            mesh.rotation_euler = (0.3, 0.4, 0.5)
            return mesh

        def on_a_moving_low(**kw):
            def make():
                self.low("Zzz").rotation_euler = (0.3, 0.4, 0.5)
                self.parent("Part", self.low("Zzz"), **kw)
            return make

        def three_levels():
            self.parent("Zzz", self.low("Part"))
            self.parent("Part", self.low("Aaa"))
            self.low("Aaa").rotation_euler.z, self.low("Aaa").scale = 0.5, (1, 2, 3)

        def far_away():
            self.parent("Part", self.empty(loc=(1000, 2000, 3), rot=(0.3, 0.4, 0.5)))
            self.low().matrix_parent_inverse = Matrix.Translation((-900, -1900, 0))
            self.high().matrix_parent_inverse = self.low().matrix_parent_inverse

        return {
            "plain": lambda: None,
            "turned 270 degrees": turned(rotation_euler=(0, 0, math.radians(270))),
            "turned 720 degrees": turned(rotation_euler=(0, 0, math.radians(720))),
            "mirrored": turned(scale=(-1, 1, 1)),
            "quaternion": turned(rotation_mode="QUATERNION",
                                 rotation_quaternion=(-0.5, 0.5, 0.5, 0.5)),
            "delta transforms": turned(delta_location=(3, 2, 1), delta_scale=(2, 1, 1),
                                       delta_rotation_euler=(0.1, 0.2, 0.3)),
            "uneven parent": lambda: self.parent(
                "Part", self.empty(loc=(1, 2, 3), rot=(0.3, 0.4, 0.5), scale=(1, 2, 3))),
            "far away parent": far_away,
            "three levels of parents": three_levels,
            "on a low that moves": on_a_moving_low(),
            "on a vertex": lambda: self.parent("Part", crooked_mesh(), "VERTEX", (3, 0, 0)),
            "on three vertices": lambda: self.parent("Part", crooked_mesh(), "VERTEX_3", (3, 1, 0)),
            "on a vertex of a low that moves": on_a_moving_low(kind="VERTEX_3", vertices=(3, 1, 0)),
            "on a bone": lambda: self.parent("Part", self.bone(), "BONE", bone="Bone"),
            "on a path": lambda: self.parent("Part", self.path_curve()),
        }

    def test_every_kind_of_pair(self):
        for name, make in self.build_cases().items():
            for reopen in (False, True):
                with self.subTest(name, reopen=reopen):
                    self.build()
                    make()
                    before = self.places()
                    bpy.ops.om3d.bake_explode()
                    moves = self.moves(before)
                    self.assertGreater(max(m.length for m in moves.values()), 0.5)
                    for part in ("Aaa", "Part", "Zzz"):   # each low stays with its high
                        apart = moves[f"SM_X_{part}_low"] - moves[f"SM_X_{part}_high"]
                        self.assertLess(apart.length, 1e-3, part)
                    if reopen:
                        self.reopen()
                    bpy.ops.om3d.bake_reset()
                    self.assertBack(before)

    def test_a_parent_that_turned_in_between(self):
        turntable = self.empty()
        for frame, angle in ((1, 0), (20, 1.5)):
            turntable.rotation_euler.z = angle
            turntable.keyframe_insert("rotation_euler", frame=frame)
        self.scene.frame_set(1)
        self.parent("Part", turntable)
        before = self.places()
        bpy.ops.om3d.bake_explode()
        self.scene.frame_set(20)
        bpy.ops.om3d.bake_reset()
        self.scene.frame_set(1)
        self.assertBack(before)

    def test_a_low_the_artist_moved_in_between_keeps_that_move(self):
        self.parent("Part", self.empty(rot=(0, 0, 0.5), scale=(2, 2, 2)))
        before = self.places()
        bpy.ops.om3d.bake_explode()
        self.low().location.z += 1
        bpy.ops.om3d.bake_reset()
        moves = self.moves(before)
        self.assertLess((moves.pop(self.low().name) - Vector((0, 0, 2))).length, 1e-4)
        self.assertLess(max(m.length for m in moves.values()), 1e-4)

    def test_fix_in_between(self):
        """Applying a parent's scale changes the space its children's locations are in."""
        for settings in ({"fix_transforms": True}, {"fix_flatten": True}):
            with self.subTest(**settings):
                self.build()
                self.low("Aaa").rotation_euler.z, self.low("Aaa").scale = 0.5, (2, 2, 2)
                self.parent("Part", self.low("Aaa"))
                before = {o.name: helpers.world_verts(o) for o in self.scene.objects}
                bpy.ops.om3d.bake_explode()
                self.fix_only(scope="ALL", **settings)
                bpy.ops.om3d.bake_reset()
                for name, verts in before.items():
                    moved = helpers.max_move(verts, helpers.world_verts(bpy.data.objects[name]))
                    self.assertLess(moved, 1e-4, name)

    def test_a_parent_made_in_between(self):
        """Ctrl+P keeps the location of the child, but counts it from the parent from then on."""
        self.low("Aaa").rotation_euler.z = 0.5
        before = self.places()
        bpy.ops.om3d.bake_explode()
        for name in ("SM_X_Zzz_high", "SM_X_Part_high", "SM_X_Part_low"):
            bpy.data.objects[name].select_set(True)
        bpy.context.view_layer.objects.active = self.low()
        bpy.ops.object.parent_set(type="OBJECT")
        self.assertEqual(self.high("Zzz").parent, self.low())
        bpy.ops.om3d.bake_reset()
        self.assertLess(max(m.length for m in self.moves(before).values()), 1e-4)


class StaysPut(ExplodeTest):
    """Something else than the object's own location decides where it is, or its old place
    can't be saved with the file."""

    def build_cases(self):
        def constrained():
            con = self.low().constraints.new("COPY_LOCATION")
            con.target, con.influence = self.empty("Target", (5, 5, 5)), 0.5

        def keyed():
            for frame, x in ((1, 1.5), (20, 9)):
                self.low().location.x = x
                self.low().keyframe_insert("location", frame=frame)
            self.scene.frame_set(1)

        def driven():
            self.low().driver_add("location", 0).driver.expression = "1.5"

        def squashed():
            self.parent("Part", self.empty(scale=(0, 1, 1)))

        def override():
            name, path = self.low().name, self.path("library.blend")
            bpy.data.libraries.write(path, {self.low()}, fake_user=True)
            bpy.data.objects.remove(self.low())
            with bpy.data.libraries.load(path, link=True) as (_src, dst):
                dst.objects = [name]
            self.scene.collection.objects.link(dst.objects[0])   # 5.3 wants it in use first
            helpers.update()
            dst.objects[0].override_create(remap_local_usages=True)
            self.assertIsNotNone(self.low().override_library)

        return {"constraints": constrained, "keyframes": keyed, "a driver": driven,
                "a flat parent": squashed, "a library override": override}

    def test_the_whole_pair_stays_and_the_others_line_up_beside_it(self):
        for name, make in self.build_cases().items():
            for reopen in (False, True):
                with self.subTest(name, reopen=reopen):
                    self.build()
                    make()
                    before = self.places()
                    bpy.ops.om3d.bake_explode()
                    moves = self.moves(before)
                    self.assertLess(moves[self.low().name].length, 1e-6)
                    self.assertLess(moves[self.high().name].length, 1e-6)
                    bounds = [bake.world_bounds([self.low(p), self.high(p)])
                              for p in ("Part", "Aaa", "Zzz")]
                    for (_lo, hi), (lo, _hi) in zip(bounds, bounds[1:]):
                        self.assertGreater(lo.x, hi.x)
                    if reopen:
                        self.reopen()
                    bpy.ops.om3d.bake_reset()
                    self.assertBack(before)

    def test_the_reason_is_given(self):
        for name, make in self.build_cases().items():
            with self.subTest(name):
                self.build()
                make()
                helpers.update()
                pairs = bake.find_pairs(list(self.scene.objects), naming.Convention()).pairs
                moved, held = bake.explode(pairs)
                self.assertEqual(moved, 2)
                self.assertIn(self.low(), held)
                self.assertTrue(all(held.values()))

    def test_a_pair_it_hangs_under_stays_too(self):
        """Moving the parent would pull the held low away from its high."""
        self.low().constraints.new("LIMIT_ROTATION")
        group = self.empty("Group")
        group.parent = self.low("Zzz")
        self.low().parent = group
        before = self.places()
        bpy.ops.om3d.bake_explode()
        moves = self.moves(before)
        for part in ("Part", "Zzz"):
            self.assertLess(moves[self.low(part).name].length, 1e-6)
            self.assertLess(moves[self.high(part).name].length, 1e-6)
        self.assertGreater(moves[self.low("Aaa").name].length, 0.5)
        pairs = bake.find_pairs(list(self.scene.objects), naming.Convention()).pairs
        _moved, held = bake.explode(pairs)
        self.assertEqual(set(held), {self.low("Part"), self.low("Zzz")})

    def test_a_muted_constraint_does_not_count(self):
        con = self.low().constraints.new("COPY_LOCATION")
        con.target, con.mute = self.empty("Target", (5, 5, 5)), True
        before = self.places()
        bpy.ops.om3d.bake_explode()
        self.assertGreater(self.moves(before)[self.low().name].length, 0.5)
        bpy.ops.om3d.bake_reset()
        self.assertBack(before)

    def test_a_driver_on_something_else_does_not_count(self):
        self.low().modifiers.new("Bevel", "BEVEL").driver_add("width").driver.expression = "0.1"
        before = self.places()
        bpy.ops.om3d.bake_explode()
        self.assertGreater(self.moves(before)[self.low().name].length, 0.5)


class ShapedByAnotherObject(ExplodeTest):
    """Boolean cutters, mirror objects and so on shape a part from where they are. Exploded, the
    part must look the same, or the bake file is wrong."""

    def cutter(self, *users, name="Cutter", at=(1.5, 2, 3.5)):
        obj = helpers.cube(name, at, 0.4)
        for user in users:
            user.modifiers.new(name, "BOOLEAN").object = obj
        return obj

    def mirror(self, *users):
        plane = self.empty("Mirror", (1.8, 2, 3))
        for user in users:
            user.modifiers.new("Mirror", "MIRROR").mirror_object = plane

    def moving_cases(self):
        def two_for_a_collection():
            cutters = helpers.add_collection("Cutters")
            for i, x in enumerate((1.3, 1.7)):
                helpers.cube(f"Cutter {i}", (x, 2, 3.5), 0.2, cutters)
            mod = self.high().modifiers.new("Cut", "BOOLEAN")
            mod.operand_type, mod.collection = "COLLECTION", cutters

        def under_the_high():
            cutter = self.cutter(self.high(), at=(0, 0, 0.5))
            cutter.parent = self.high()

        def under_a_turned_empty():
            cutter = self.cutter(self.high(), at=(1, 0, 0))
            cutter.parent = self.empty(loc=(1.5, 1, 3.5), rot=(0, 0, math.pi / 2), scale=(1, 2, 1))

        def with_its_own_cutter():
            self.cutter(self.cutter(self.high()), name="Small", at=(1.7, 2.2, 3.45))

        def picked_in_nodes(where, collection):
            extra = helpers.cube("Extra", (1.5, 2, 3.8), 0.4)
            if collection:
                extras = helpers.add_collection("Extras")
                extras.objects.link(extra)
            helpers.join_in_nodes(self.high(), extras if collection else extra, where, "RELATIVE")

        def hidden():
            self.cutter(self.high()).hide_viewport = True

        nodes = {f"picked in Geometry Nodes, {where}, collection {collection}":
                 lambda where=where, collection=collection: picked_in_nodes(where, collection)
                 for where in helpers.PICKED_IN for collection in (False, True)}
        return {**nodes, "a cutter": lambda: self.cutter(self.high()),
                "a cutter for the low and the high": lambda: self.cutter(self.low(), self.high()),
                "a hidden cutter": hidden,
                "a collection of cutters": two_for_a_collection,
                "a cutter parented to the high": under_the_high,
                "a cutter parented to something that stays": under_a_turned_empty,
                "a cutter with its own cutter": with_its_own_cutter,
                "a mirror object": lambda: self.mirror(self.low(), self.high())}

    def test_what_only_shapes_this_pair_moves_with_it(self):
        for name, make in self.moving_cases().items():
            for reopen in (False, True):
                with self.subTest(name, reopen=reopen):
                    self.build()
                    make()
                    before, look = self.places(), self.look(self.high())
                    self.assertGreater(len(look[0]), 8)
                    for axis in "YX":   # a second Explode starts from the original layout
                        self.scene.om3d_bake_prep.explode_axis = axis
                        bpy.ops.om3d.bake_explode()
                        self.assertGreater(self.moves(before)[self.high().name].length, 0.3)
                        self.assertSameLook(look, self.look(self.high()))
                    if reopen:
                        self.reopen()
                    bpy.ops.om3d.bake_reset()
                    self.assertBack(before)
                    self.assertSameLook(look, self.look(self.high()))

    def test_the_bake_file_has_the_cut(self):
        self.cutter(self.high())
        look = self.look(self.high())
        self.scene.om3d_export.root = self.folder
        self.scene.om3d_bake_prep.triangulate = False
        bpy.ops.om3d.bake_explode()
        bpy.ops.om3d.bake_export(target="MARMOSET")
        found = helpers.import_fbx(self.path("X/SM_X_high.fbx"))
        self.assertEqual(len(found["SM_X_Part_high"].data.vertices), len(look[0]))

    def test_a_pair_whose_cutter_cannot_come_along_stays(self):
        def another_part():
            self.high().modifiers.new("Cut", "BOOLEAN").object = self.high("Zzz")
            self.high("Zzz").location = self.low("Zzz").location = (1.5, 2, 3.8)

        def constrained():
            self.cutter(self.high()).constraints.new("LIMIT_LOCATION")

        def keyed():
            self.cutter(self.high()).keyframe_insert("location", frame=1)

        def with_a_child():
            helpers.cube("Child").parent = self.cutter(self.high())

        def linked():
            path = self.path("library.blend")
            bpy.data.libraries.write(path, {self.cutter(self.high())}, fake_user=True)
            bpy.data.objects.remove(bpy.data.objects["Cutter"])
            with bpy.data.libraries.load(path, link=True) as (_src, dst):
                dst.objects = ["Cutter"]
            self.scene.collection.objects.link(dst.objects[0])
            self.high().modifiers[0].object = dst.objects[0]

        def under_a_part_that_moves():
            cutter = self.cutter(self.high(), helpers.cube("Backup"))
            cutter.parent = self.low("Aaa")
            cutter.matrix_parent_inverse = Matrix.Translation(-self.low("Aaa").location)

        def cut_by_a_shared_one():
            self.cutter(self.cutter(self.high()), helpers.cube("Other"), name="Small",
                        at=(1.7, 2.2, 3.45))

        for name, make, stay in (
                ("used by two pairs",
                 lambda: self.cutter(self.high(), self.high("Zzz")), ("Part", "Zzz")),
                ("part of another pair", another_part, ("Part", "Zzz")),
                ("used by an object without a pair",
                 lambda: self.cutter(self.high(), helpers.cube("Backup")), ("Part",)),
                ("constraints", constrained, ("Part",)), ("keyframes", keyed, ("Part",)),
                ("a child", with_a_child, ("Part",)), ("linked", linked, ("Part",)),
                ("not in this scene", lambda: self.scene.collection.objects.unlink(
                    self.cutter(self.high())), ("Part",)),
                ("under a part that moves", under_a_part_that_moves, ("Part",)),
                ("its own cutter stays", cut_by_a_shared_one, ("Part",))):
            with self.subTest(name):
                self.build()
                make()
                before = self.places()
                looks = {o: self.look(o) for o in self.scene.objects if o.type == "MESH"}
                pairs = bake.find_pairs(list(self.scene.objects), naming.Convention()).pairs
                moved, held = bake.explode(pairs)
                self.assertEqual(moved, 3 - len(stay))
                self.assertEqual({naming.Convention().parse(o.name)["part"] for o in held}, set(stay))
                self.assertIn("cut", held[self.high()])
                moves = self.moves(before)
                self.assertGreater(moves[self.high("Aaa").name].length, 0.5)
                for part in stay:
                    self.assertLess(moves[self.high(part).name].length, 1e-6)
                for obj, look in looks.items():
                    self.assertSameLook(look, self.look(obj))
                bpy.ops.om3d.bake_reset()
                self.assertBack(before)

    def test_the_cutter_of_the_first_pair_hangs_under_a_part_that_moves(self):
        """The first pair in line often has nowhere to go."""
        self.low("Aaa").location = self.high("Aaa").location = (0, 0, 0)
        cutter = self.cutter(self.high("Aaa"), at=(0, 0, 1))
        cutter.parent = self.low("Zzz")
        cutter.matrix_parent_inverse = Matrix.Translation(-self.low("Zzz").location)
        before, look = self.places(), self.look(self.high("Aaa"))
        bpy.ops.om3d.bake_explode()
        moves = self.moves(before)
        self.assertLess(moves[self.high("Aaa").name].length, 1e-6)
        self.assertGreater(moves[self.low("Zzz").name].length, 0.1)
        self.assertSameLook(look, self.look(self.high("Aaa")))
        bpy.ops.om3d.bake_reset()
        self.assertBack(before)

    def test_an_animated_cutter_under_a_part_that_moves(self):
        """It can't be held in place, so its values must be left alone."""
        for reopen in (False, True):
            with self.subTest(reopen=reopen):
                self.build()
                cutter = self.cutter(self.high())
                cutter.parent = self.low("Zzz")
                cutter.matrix_parent_inverse = Matrix.Translation(-self.low("Zzz").location)
                cutter.keyframe_insert("location", frame=1)
                before = self.places()
                bpy.ops.om3d.bake_explode()
                self.assertGreater(self.moves(before)[self.low("Zzz").name].length, 0.1)
                if reopen:
                    self.reopen()
                self.scene.frame_set(1)
                bpy.ops.om3d.bake_reset()
                self.assertBack(before)

    def test_a_modifier_that_is_off_does_not_count(self):
        self.cutter(self.high(), self.high("Zzz"))
        mod = self.high().modifiers[0]
        mod.show_viewport = mod.show_render = False
        before = self.places()
        bpy.ops.om3d.bake_explode()
        moves = self.moves(before)
        self.assertGreater(moves[self.high().name].length, 0.5)
        self.assertGreater(moves["Cutter"].length, 0.5)   # it now belongs to Zzz alone

    def test_a_mirror_object_that_pairs_share_stays_and_so_does_nothing_else(self):
        self.mirror(self.low(), self.high(), self.low("Zzz"), self.high("Zzz"))
        before = self.places()
        bpy.ops.om3d.bake_explode()
        moves = self.moves(before)
        self.assertLess(moves["Mirror"].length, 1e-6)
        for part in ("Part", "Zzz"):
            self.assertGreater(moves[self.high(part).name].length, 0.5)
        bpy.ops.om3d.bake_reset()
        self.assertBack(before)


class OutOfScope(ExplodeTest):
    """An extra high that is hidden for a moment isn't in Scope Visible, so its pair moves away
    without it."""

    def setUp(self):
        super().setUp()
        self.bolts = helpers.cube("SM_X_Part_high_Bolts", (1.5, 2, 3.5), 0.2)
        self.scene.om3d_bake_prep.scope = "VISIBLE"
        helpers.update()

    def explode(self):
        """Press Explode. Returns the names of the objects it says it left behind."""
        bpy.ops.om3d.bake_explode()
        conv = naming.Convention()
        shown = [o for o in self.scene.objects if o.visible_get()]
        pairs = bake.find_pairs(shown, conv, check=False).pairs
        return [o.name for o in bake.left_behind(self.scene.objects, pairs, conv)]

    def problems(self):
        """{pair: problems} after Find Pairs, for the pairs that have any"""
        bpy.ops.om3d.bake_pair()
        return {p.base: p.problems for p in self.scene.om3d_bake_prep.pairs if p.problems}

    def test_explode_names_it(self):
        self.assertEqual(self.explode(), [])
        self.bolts.hide_set(True)
        bpy.ops.om3d.bake_reset()
        self.assertEqual(self.explode(), [self.bolts.name])

    def test_find_pairs_names_it_until_reset(self):
        before = self.places()
        self.bolts.hide_set(True)
        bpy.ops.om3d.bake_explode()
        self.bolts.hide_set(False)
        problems = self.problems()
        self.assertEqual(list(problems), ["SM_X_Part"])
        self.assertIn(self.bolts.name, problems["SM_X_Part"])
        bpy.ops.om3d.bake_reset()
        self.assertEqual(self.problems(), {})
        self.assertBack(before)

    def test_a_child_of_the_pair_moves_along(self):
        self.bolts.parent = self.high()
        self.bolts.matrix_parent_inverse = Matrix.Translation(-self.high().location)
        self.bolts.hide_set(True)
        self.assertEqual(self.explode(), [])

    def test_one_that_was_hidden_after_explode_is_in_place(self):
        self.explode()
        self.bolts.hide_set(True)
        self.assertEqual(self.explode(), [])
        self.scene.om3d_bake_prep.explode_axis = "Y"
        self.assertEqual(self.explode(), [self.bolts.name])
