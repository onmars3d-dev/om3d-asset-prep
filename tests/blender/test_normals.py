# SPDX-License-Identifier: GPL-3.0-or-later
"""Normals keep their directions through Batch Export and Fix."""
import math
from unittest import mock

from mathutils import Matrix, Vector

import helpers
from om3d_asset_prep import custom_normals


def strap(name, **kw):
    """A strap with a quarter turn in it. Its faces aren't flat, so cutting them into triangles
    changes the normals Blender works out for it."""
    def build(bm):
        rows = []
        for i in range(9):
            turn = Matrix.Rotation(math.radians(90 * i / 8), 3, "Z")
            rows.append([bm.verts.new(turn @ Vector((x * 0.3, y * 0.05, 0)) + Vector((0, 0, i * 0.25)))
                         for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))])
        for a, b in zip(rows, rows[1:]):
            for k in range(4):
                bm.faces.new((a[k], a[(k + 1) % 4], b[(k + 1) % 4], b[k]))
    obj = helpers.bm_object(name, build, **kw)
    obj.data.shade_smooth()
    return obj


class ExportedNormals(helpers.SceneTest):
    """The files have the normals the viewport shows, so a bake from triangles fits the game
    mesh with quads."""
    def check(self, obj, rel, **export):
        before = helpers.corners(obj)
        self.export(pivot="KEEP", **export)
        (copy,) = helpers.import_fbx(self.path(rel)).values()
        self.assertLess(helpers.normal_error(before, helpers.corners(copy)), 1.0)
        return copy

    def test_weighted_normals_survive_triangulate(self):
        for preset in ("SUBSTANCE", "MARMOSET"):
            with self.subTest(preset=preset):
                helpers.empty_scene(self)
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

    @helpers.since_4_5
    def test_smooth_shading_survives_triangulate(self):
        copy = self.check(strap("SM_Strap_low"), "Strap/SM_Strap_low.fbx", preset="SUBSTANCE")
        self.assertTrue(all(len(p.vertices) == 3 for p in copy.data.polygons))

    @helpers.since_4_5
    def test_flat_shading_survives_triangulate(self):
        obj = strap("SM_Strap_low")
        obj.data.shade_flat()
        self.check(obj, "Strap/SM_Strap_low.fbx", preset="MARMOSET")

    @helpers.since_4_5
    def test_smooth_shading_survives_an_uneven_scale(self):
        for preset, rel in (("UNREAL", "Strap/SM_Strap.fbx"), ("SUBSTANCE", "Strap/SM_Strap_low.fbx")):
            with self.subTest(preset=preset):
                helpers.empty_scene(self)
                obj = strap("SM_Strap_low")
                obj.scale, obj.rotation_euler = (1, 3, 0.5), (0.4, 0.2, 1.1)
                self.check(obj, rel, preset=preset)

    @helpers.since_4_5
    def test_merged_highs_keep_their_normals(self):
        """One high with weighted normals, one without."""
        helpers.cube("SM_Box_low")
        box, belt = helpers.rounded_box("SM_Box_high"), strap("SM_Box_high_Belt", loc=(3, 0, 0))
        helpers.add_weighted_normals(box)
        for corner in belt.data.uv_layers[0].uv:   # so each corner can be told apart
            corner.vector.y += 5
        before = helpers.corners(box) + helpers.corners(belt)
        self.export("SUBSTANCE", pivot="KEEP", preset_settings={"merge_highs": True})
        (copy,) = helpers.import_fbx(self.path("Box/SM_Box_high.fbx")).values()
        self.assertLess(helpers.normal_error(before, helpers.corners(copy)), 1.0)

    def test_weighted_normals_survive_the_way_older_blenders_store_them(self):
        with mock.patch.object(custom_normals, "PLAIN", False):   # Blender 4.2 to 4.4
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
