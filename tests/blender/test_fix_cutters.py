# SPDX-License-Identifier: GPL-3.0-or-later
"""Fix on an object that another object's Boolean or Shrinkwrap modifier uses. Its rotation and
scale are applied when the other object keeps its shape; if not, it is skipped and listed."""
import math

import bmesh
import bpy
from mathutils import Euler, Vector, kdtree

import helpers
from om3d_asset_prep import fixes

TURN = (0.3, 0.5, 1.1)
UNEVEN = (0.5, 0.8, 1.3)
MIRRORED = (-0.6, 0.9, 1.1)
SOLVERS = [i.identifier for i in bpy.types.BooleanModifier.bl_rna.properties["solver"].enum_items]


class ReadByAnotherObject(helpers.SceneTest):
    def look(self, obj):
        """What the object looks like: verts in the object's space, and its number of faces."""
        helpers.update()
        ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = ev.to_mesh()
        out = [v.co.copy() for v in me.vertices], len(me.polygons)
        ev.to_mesh_clear()
        return out

    def assertSameLook(self, before, after):
        """Same verts, in any order: a Boolean can number them another way."""
        (a, faces_a), (b, faces_b) = before, after
        self.assertEqual((len(a), faces_a), (len(b), faces_b))
        for here, there in ((a, b), (b, a)):
            kd = kdtree.KDTree(len(there))
            for i, co in enumerate(there):
                kd.insert(co, i)
            kd.balance()
            self.assertLess(max(kd.find(co)[2] for co in here), 1e-4)

    def fix_and_compare(self, user, target, applied, **settings):
        """Fix, then check that nothing looks different and whether the target was done."""
        before, own = self.look(user), helpers.world_verts(target)
        log = self.fix_only(**(settings or {"fix_transforms": True, "fix_negative": True}))
        self.assertSameLook(before, self.look(user))
        self.assertLess(helpers.max_move(own, helpers.world_verts(target)), 1e-4)
        listed = f"Skipped, {'origins' if settings else 'transforms'}: {target.name} (used by {user.name}"
        self.assertEqual(listed in log, not applied, log)
        if not settings:
            self.assertEqual(self.is_applied(target), applied, log)

    def is_applied(self, obj):
        return max(abs(v) for v in (*obj.rotation_euler, *(s - 1 for s in obj.scale))) < 1e-5


class Cutters(ReadByAnotherObject):
    def base(self, **transform):
        obj = helpers.bm_object("Base", self.block)
        for key, value in transform.items():
            setattr(obj, key, value)
        return obj

    @staticmethod
    def block(bm):
        bmesh.ops.create_cube(bm, size=2)
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=2, use_grid_fill=True)

    def cutter(self, base, name="Cut", solver="EXACT", collection=False, **transform):
        obj = helpers.bm_object(name, lambda bm: bmesh.ops.create_cone(
            bm, segments=16, radius1=0.5, radius2=0.4, depth=3, cap_ends=True), (0.23, 0.31, 0.17))
        for key, value in transform.items():
            setattr(obj, key, value)
        mod = base.modifiers.new(name, "BOOLEAN")
        mod.solver = solver
        if collection:
            col = helpers.add_collection("Cutters")
            col.objects.link(obj)
            mod.operand_type, mod.collection = "COLLECTION", col
        else:
            mod.object = obj
        return obj

    def test_rotation_and_scale(self):
        for solver in SOLVERS:
            for collection in (False, True):
                for scale in (UNEVEN, MIRRORED):
                    # Blender's Manifold solver takes a mirrored cutter for one that is inside out
                    applied = not (solver == "MANIFOLD" and scale == MIRRORED)
                    with self.subTest(solver=solver, collection=collection, scale=scale):
                        helpers.empty_scene(self)
                        base = self.base(rotation_euler=(0.1, 0.2, 0.3), scale=(1.1, 1, 0.9))
                        cut = self.cutter(base, "Cut", solver, collection, rotation_euler=TURN, scale=scale)
                        self.fix_and_compare(base, cut, applied)

    def test_origin(self):
        base = self.base()
        cut = self.cutter(base, rotation_euler=TURN, scale=UNEVEN)
        self.fix_and_compare(base, cut, True, fix_origin="BOTTOM")
        self.assertNotAlmostEqual(cut.location.z, 0.17, places=3)

    def test_a_cutter_that_is_flush_with_the_surface(self):
        """Rounding moves a face by less than anyone can see, but a face that was cut away can
        then come back as a skin over the hole."""
        for turn in (0.0, 0.4, 0.9, math.pi / 2, 2.0):
            for scale in ((1, 1, 1), (-1, 1, 1), (0.7, 0.7, 0.7)):
                with self.subTest(turn=turn, scale=scale):
                    helpers.empty_scene(self)
                    rotation = Euler((0.2, turn, turn * 0.7))
                    base = self.base(rotation_euler=rotation)
                    size = abs(scale[0])
                    # a corner block: three of its sides lie on sides of the base
                    cut = helpers.cube("Cut", rotation.to_matrix() @ Vector([1 - size / 2] * 3))
                    cut.rotation_euler, cut.scale = rotation, scale
                    base.modifiers.new("Cut", "BOOLEAN").object = cut
                    before = self.look(base)
                    self.fix_only(fix_transforms=True, fix_negative=True)
                    self.assertSameLook(before, self.look(base))

    def test_a_cutter_under_a_scaled_parent(self):
        """The parent's scale moves on to the cutter first."""
        base, parent = self.base(), helpers.cube("SM_P_low", (4, 0, 0))
        cut = self.cutter(base, rotation_euler=TURN)
        cut.parent = parent
        parent.scale, cut.location = (0.8, 0.8, 0.8), (-4.9, 0.2, 0.1)
        self.fix_and_compare(base, cut, True)
        self.assertEqual(tuple(parent.scale), (1, 1, 1))

    def test_a_cutter_with_children(self):
        base = self.base()
        cut = self.cutter(base, rotation_euler=TURN, scale=UNEVEN)
        child = helpers.cube("SM_C_low", (3, 0, 0))
        child.parent = cut
        before = helpers.world_verts(child)
        self.fix_and_compare(base, cut, True)
        self.assertLess(helpers.max_move(before, helpers.world_verts(child)), 1e-4)

    def test_a_cutter_something_else_uses_too(self):
        """A mirror object gives its rotation to the mirror plane."""
        base, other = self.base(), helpers.cube("Other", (5, 0, 0))
        cut = self.cutter(base, rotation_euler=TURN)
        other.modifiers.new("Mirror", "MIRROR").mirror_object = cut
        before = self.look(other)
        log = self.fix_only(fix_transforms=True)
        self.assertIn("Cut (used by a modifier or constraint)", log)
        self.assertSameLook(before, self.look(other))

    def test_when_the_result_cannot_be_worked_out(self):
        """Blender doesn't work out an object that is turned off."""
        def disabled(base):
            base.hide_viewport = True

        def excluded(base):
            col = helpers.add_collection("Off")
            col.objects.link(base)
            self.scene.collection.objects.unlink(base)
            bpy.context.view_layer.layer_collection.children["Off"].exclude = True

        def only_in_renders(base):
            base.modifiers["Cut"].show_viewport = False

        for turn_off in (disabled, excluded, only_in_renders):
            with self.subTest(turn_off.__name__):
                helpers.empty_scene(self)
                base = self.base()
                cut = self.cutter(base, rotation_euler=TURN)
                turn_off(base)
                helpers.update()
                log = self.fix_only(fix_transforms=True)
                self.assertIn("Cut (used by Base", log)
                self.assertAlmostEqual(cut.rotation_euler.x, TURN[0], places=5)

    def test_a_modifier_that_is_switched_off_does_not_count(self):
        base = self.base()
        cut = self.cutter(base, rotation_euler=TURN)
        base.modifiers["Cut"].show_viewport = base.modifiers["Cut"].show_render = False
        self.fix_and_compare(base, cut, True)

    def test_only_the_cutters_of_the_object_that_would_change_are_skipped(self):
        good, bad = self.base(), self.base(location=(5, 0, 0))
        bad.name = "Bad"
        cut = self.cutter(good, "Fine", rotation_euler=TURN)
        mirrored = self.cutter(bad, "Mirrored", "MANIFOLD", rotation_euler=TURN, scale=MIRRORED)
        mirrored.location.x = 5.2
        self.fix_and_compare(bad, mirrored, False)
        self.assertTrue(self.is_applied(cut))

    def test_preview_and_fix_leave_nothing_behind(self):
        base = self.base()
        for i, collection in enumerate((False, True)):
            self.cutter(base, f"Cut{i}", collection=collection, rotation_euler=TURN).location.x = i - 0.5
        helpers.update()
        kinds = ("objects", "meshes", "collections", "materials")
        names = [sorted(getattr(bpy.data, kind).keys()) for kind in kinds]
        pointers = [(m.object, m.collection) for m in base.modifiers]
        bpy.ops.om3d.scene_prep_fix(dry_run=True)
        self.assertIn("Cut0: applied rotation", self.prep.fix_lines)
        self.assertAlmostEqual(bpy.data.objects["Cut0"].rotation_euler.x, TURN[0], places=5)
        for _ in range(2):
            self.assertEqual([sorted(getattr(bpy.data, kind).keys()) for kind in kinds], names)
            self.assertEqual([(m.object, m.collection) for m in base.modifiers], pointers)
            self.fix_only(fix_transforms=True)

    def test_all_cutters_of_an_object_are_tried_at_once(self):
        """One by one, 100 cutters would mean 100 times 100 Booleans."""
        base = self.base()
        for i in range(10):
            self.cutter(base, f"Cut{i}", rotation_euler=TURN).location.x = i * 0.1 - 0.5
        helpers.update()
        calls, shape = [], fixes._shape
        self.addCleanup(setattr, fixes, "_shape", shape)
        fixes._shape = lambda *args: (calls.append(args[0].name), shape(*args))[1]
        self.fix_only(fix_transforms=True)
        self.assertEqual(calls, ["Base", "Base"])


class ShrinkwrapTargets(ReadByAnotherObject):
    def build(self, method, mode="ON_SURFACE", offset=0.0, aux=False, **transform):
        user = helpers.bm_object("User", lambda bm: bmesh.ops.create_uvsphere(
            bm, u_segments=16, v_segments=8, radius=1.5))
        user.rotation_euler, user.scale = (0.1, 0.4, 0.2), (1.1, 0.9, 1.2)
        target = helpers.cube("Target", (0.1, 0.2, 0.05), 1.6)
        for v in target.data.vertices:
            v.co.x += v.co.z * 0.2
        for key, value in transform.items():
            setattr(target, key, value)
        mod = user.modifiers.new("Wrap", "SHRINKWRAP")
        mod.wrap_method, mod.offset, mod.target = method, offset, target
        if method != "NEAREST_VERTEX":
            mod.wrap_mode = mode
        if method == "PROJECT":
            mod.use_negative_direction = mod.use_positive_direction = True
            if aux:
                mod.target, mod.auxiliary_target = helpers.cube("Far", (9, 9, 9)), target
        return user, target

    def run_cases(self, applied, *cases):
        for method, mode, offset, transform in cases:
            with self.subTest(method=method, mode=mode, offset=offset, transform=transform):
                helpers.empty_scene(self)
                self.fix_and_compare(*self.build(method, mode, offset, **transform), applied)

    def test_transforms_that_change_nothing(self):
        turned, even = {"rotation_euler": TURN}, {"rotation_euler": TURN, "scale": (0.6, 0.6, 0.6)}
        uneven = {"rotation_euler": TURN, "scale": UNEVEN}
        mirrored = {"rotation_euler": TURN, "scale": MIRRORED}
        self.run_cases(True,
                       ("PROJECT", "ON_SURFACE", 0.1, uneven), ("PROJECT", "ON_SURFACE", 0.1, mirrored),
                       ("PROJECT", "OUTSIDE_SURFACE", 0.1, uneven), ("PROJECT", "ABOVE_SURFACE", 0.1, even),
                       ("NEAREST_SURFACEPOINT", "ON_SURFACE", 0.1, turned),
                       ("NEAREST_SURFACEPOINT", "ABOVE_SURFACE", 0.1, turned),
                       ("NEAREST_SURFACEPOINT", "ON_SURFACE", 0.0, even),
                       ("NEAREST_VERTEX", "ON_SURFACE", 0.1, turned),
                       ("TARGET_PROJECT", "ABOVE_SURFACE", 0.1, turned))

    def test_auxiliary_target(self):
        self.fix_and_compare(*self.build("PROJECT", offset=0.1, aux=True, rotation_euler=TURN, scale=UNEVEN),
                             True)

    def test_scales_that_would_change_the_result(self):
        """Offsets and distances are measured in the target's own units."""
        even = {"rotation_euler": TURN, "scale": (0.6, 0.6, 0.6)}
        uneven = {"rotation_euler": TURN, "scale": UNEVEN}
        mirrored = {"rotation_euler": TURN, "scale": MIRRORED}
        self.run_cases(False,
                       ("PROJECT", "ABOVE_SURFACE", 0.1, uneven), ("PROJECT", "ABOVE_SURFACE", 0.1, mirrored),
                       ("NEAREST_SURFACEPOINT", "ON_SURFACE", 0.1, even),
                       ("NEAREST_SURFACEPOINT", "ON_SURFACE", 0.0, uneven),
                       ("NEAREST_SURFACEPOINT", "INSIDE", 0.0, mirrored),
                       ("NEAREST_VERTEX", "ON_SURFACE", 0.0, uneven),
                       ("TARGET_PROJECT", "ON_SURFACE", 0.0, uneven))

    def test_origin(self):
        self.fix_and_compare(*self.build("NEAREST_SURFACEPOINT", offset=0.1, scale=UNEVEN), True,
                             fix_origin="BOUNDS")
