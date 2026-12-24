# SPDX-License-Identifier: GPL-3.0-or-later
"""Custom and weighted normals keep their directions through Batch Export and Fix."""
import bpy

import helpers


class ExportedNormals(helpers.SceneTest):
    def check(self, obj, rel, **export):
        before = helpers.corners(obj)
        self.export(pivot="KEEP", **export)
        (copy,) = helpers.import_fbx(self.path(rel)).values()
        self.assertLess(helpers.normal_error(before, helpers.corners(copy)), 1.0)
        return copy

    def test_weighted_normals_survive_triangulate(self):
        for preset in ("SUBSTANCE", "MARMOSET"):
            with self.subTest(preset=preset):
                bpy.ops.wm.read_homefile(use_factory_startup=True, use_empty=True)
                self.scene = bpy.context.scene
                obj = helpers.rounded_box("SM_Box_low")
                helpers.add_weighted_normals(obj)
                copy = self.check(obj, "Box/SM_Box_low.fbx", preset=preset)
                self.assertTrue(all(len(p.vertices) == 3 for p in copy.data.polygons))

    def test_stored_normals_survive_triangulate(self):
        obj = helpers.rounded_box("SM_Box_low")
        helpers.store_weighted_normals(obj)
        self.check(obj, "Box/SM_Box_low.fbx", preset="SUBSTANCE")

    def test_weighted_normals_survive_a_mirrored_object(self):
        obj = helpers.rounded_box("SM_Box_low")
        helpers.add_weighted_normals(obj)
        obj.scale = (-1, 1, 1)
        self.check(obj, "Box/SM_Box.fbx", preset="UNREAL")

    def test_weighted_normals_survive_mirror_scale_rotation_and_triangulate(self):
        obj = helpers.rounded_box("SM_Box_low")
        helpers.add_weighted_normals(obj)
        obj.scale, obj.rotation_euler = (-1, 2, 1), (0.4, 0.2, 1.1)
        self.check(obj, "Box/SM_Box_low.fbx", preset="SUBSTANCE")

    def test_a_mesh_without_custom_normals_gets_none(self):
        helpers.cube("SM_Box_low")
        self.export("SUBSTANCE")
        (copy,) = helpers.import_fbx(self.path("Box/SM_Box_low.fbx")).values()
        self.assertEqual(len(copy.data.polygons), 12)
        self.assertEqual({a.name for a in copy.data.attributes if "om3d" in a.name}, set())

    def test_the_scene_mesh_is_not_touched(self):
        obj = helpers.rounded_box("SM_Box_low")
        helpers.store_weighted_normals(obj)
        before = {a.name for a in obj.data.attributes}
        self.export("SUBSTANCE")
        self.assertEqual({a.name for a in obj.data.attributes}, before)


class FixedNormals(helpers.SceneTest):
    def test_applying_a_mirrored_scale_keeps_stored_normals(self):
        obj = helpers.rounded_box("SM_Box_low")
        helpers.store_weighted_normals(obj)
        obj.scale, obj.rotation_euler = (-1, 1, 1), (0.3, 0, 0.5)
        sharp = sum(e.use_edge_sharp for e in obj.data.edges)
        before = helpers.corners(obj)
        self.fix_only(fix_transforms=True, fix_negative=True)
        self.assertEqual(tuple(round(s, 5) for s in obj.scale), (1, 1, 1))
        self.assertLess(helpers.normal_error(before, helpers.corners(obj)), 1.0)
        self.assertEqual(sum(e.use_edge_sharp for e in obj.data.edges), sharp)
        self.assertEqual([a.name for a in obj.data.attributes if "om3d" in a.name], [])

    def test_applying_an_uneven_scale_keeps_stored_normals(self):
        obj = helpers.rounded_box("SM_Box_low")
        helpers.store_weighted_normals(obj)
        obj.scale = (1, 1, 3)
        before = helpers.corners(obj)
        self.fix_only(fix_transforms=True)
        self.assertEqual(tuple(round(s, 5) for s in obj.scale), (1, 1, 1))
        self.assertLess(helpers.normal_error(before, helpers.corners(obj)), 1.0)

    def test_shape_keys_survive(self):
        obj = helpers.rounded_box("SM_Box_low")
        helpers.store_weighted_normals(obj)
        obj.shape_key_add(name="Basis")
        obj.shape_key_add(name="Up").data[0].co.z += 1
        obj.scale = (-1, 1, 1)
        self.fix_only(fix_transforms=True, fix_negative=True)
        keys = obj.data.shape_keys.key_blocks
        self.assertAlmostEqual(keys["Up"].data[0].co.z - keys["Basis"].data[0].co.z, 1, places=5)
