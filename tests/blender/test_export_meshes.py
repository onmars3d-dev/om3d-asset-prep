# SPDX-License-Identifier: GPL-3.0-or-later
"""Batch Export: what is inside the files."""
import math

import bmesh
import bpy

import helpers


class Pivot(helpers.SceneTest):
    def ball(self):
        def build(bm):
            bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=16, radius=1)
        ball = helpers.bm_object("SM_Ball_low", build, loc=(3, 4, 5))
        ball.rotation_euler.x = math.radians(45)
        return ball

    def exported(self, **settings):
        self.export("UNREAL", **settings)
        (copy,) = helpers.import_fbx(self.path("Ball/SM_Ball.fbx")).values()
        return helpers.world_verts(copy)

    def test_bottom_center_of_a_rotated_object_sits_on_the_ground(self):
        self.ball()
        self.assertAlmostEqual(min(v.z for v in self.exported(pivot="BOTTOM")), 0.0, delta=1e-4)

    def test_modifiers_count(self):
        ball = self.ball()
        ball.modifiers.new("Displace", "DISPLACE").strength = 0.5
        self.assertAlmostEqual(min(v.z for v in self.exported(pivot="BOTTOM")), 0.0, delta=1e-4)

    def test_it_also_works_from_edit_mode(self):
        bpy.context.view_layer.objects.active = self.ball()
        bpy.ops.object.mode_set(mode="EDIT")
        self.assertAlmostEqual(min(v.z for v in self.exported(pivot="BOTTOM")), 0.0, delta=1e-4)

    def test_bounds_center_of_a_rotated_object(self):
        # a corner of a cube: its box and its real extent have different centers once turned
        def build(bm):
            verts = [bm.verts.new(c) for c in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1))]
            for i, j, k in ((0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)):
                bm.faces.new((verts[i], verts[j], verts[k]))
        obj = helpers.bm_object("SM_Ball_low", build, loc=(3, 4, 5))
        obj.rotation_euler = (0.5, 0.7, 0.2)
        verts = self.exported(pivot="CENTER")
        for axis in range(3):
            values = [v[axis] for v in verts]
            self.assertAlmostEqual(min(values) + max(values), 0.0, delta=1e-4)
