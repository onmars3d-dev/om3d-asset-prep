# SPDX-License-Identifier: GPL-3.0-or-later
"""Batch Export: what is inside the files."""
import math
import os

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


class LinkedObjects(helpers.SceneTest):
    """Assets linked from another .blend, next to local ones."""

    def setUp(self):
        super().setUp()
        col = helpers.add_collection("LibAssets")
        helpers.cube("SM_Lib_low", col=col)
        helpers.cube("SM_Lib_high", col=col)
        lib = self.path("lib.blend")
        bpy.data.libraries.write(lib, {col})
        helpers.empty_scene(self)
        with bpy.data.libraries.load(lib, link=True) as (_there, here):
            here.collections = ["LibAssets"]
        self.scene.collection.children.link(here.collections[0])

    def test_bake_files_are_written_for_linked_and_local_assets(self):
        helpers.cube("SM_Zed_low", (4, 0, 0))
        helpers.cube("SM_Zed_high", (4, 0, 0))
        self.export("SUBSTANCE")
        self.assertEqual(self.files(), ["Lib/SM_Lib_high.fbx", "Lib/SM_Lib_low.fbx",
                                        "Zed/SM_Zed_high.fbx", "Zed/SM_Zed_low.fbx"])
        self.assertTrue(os.path.exists(self.path("om3d_export_log.txt")))
        self.assertEqual(sorted(o.name for o in bpy.data.objects),
                         ["SM_Lib_high", "SM_Lib_low", "SM_Zed_high", "SM_Zed_low"])
        for rel in self.files():
            with self.subTest(file=rel):
                self.assertEqual(list(helpers.import_fbx(self.path(rel))),
                                 [os.path.basename(rel)[:-4]])

    def test_a_local_object_with_the_same_name_as_a_linked_one(self):
        helpers.cube("SM_Lib_low", (4, 0, 0))
        self.scene.collection.children.unlink(self.scene.collection.children[0])
        self.export("SUBSTANCE")
        self.assertEqual(self.files(), ["Lib/SM_Lib_low.fbx"])
        self.assertIsNotNone(self.scene.objects.get("SM_Lib_low"))
        self.assertEqual(list(helpers.import_fbx(self.path("Lib/SM_Lib_low.fbx"))), ["SM_Lib_low"])


class MergedHighs(helpers.SceneTest):
    """Merge Extra Highs joins a low's highs into one mesh. Each keeps its own materials."""

    def merged(self, materials):
        """The exported high. materials: one list of names per high, None for an empty slot."""
        helpers.empty_scene(self)
        helpers.cube("SM_Box_low")
        for i, names in enumerate(materials):
            high = helpers.cube("SM_Box_high" + (f"_Bolts{i}" if i else ""), (0, 0, 3 * i))
            for name in names:
                high.data.materials.append(name and (bpy.data.materials.get(name)
                                                     or bpy.data.materials.new(name)))
        self.export("MARMOSET", preset_settings={"triangulate": False})
        (obj,) = helpers.import_fbx(self.path("Box/SM_Box_high.fbx")).values()
        return obj

    def faces_by_material(self, materials):
        """{material: number of faces} in the exported high."""
        obj = self.merged(materials)
        count = {}
        for poly in obj.data.polygons:
            mat = obj.data.materials[poly.material_index] if obj.data.materials else None
            name = mat.name.split(".")[0] if mat else None
            count[name] = count.get(name, 0) + 1
        return count

    def test_a_high_without_a_material_does_not_take_that_of_another(self):
        for materials in ([[], ["Steel"]], [["Steel"], []], [[], ["Steel", "Gold"], []]):
            with self.subTest(materials=materials):
                count = self.faces_by_material(materials)
                self.assertEqual((count["Steel"], count["NoMaterial"]),
                                 (6, 6 * materials.count([])))

    def test_the_stand_in_material_does_not_stay_in_the_file(self):
        helpers.cube("SM_Box_low")
        helpers.cube("SM_Box_high")
        helpers.cube("SM_Box_high_Bolts").data.materials.append(bpy.data.materials.new("Steel"))
        self.export("MARMOSET")
        self.assertEqual([m.name for m in bpy.data.materials], ["Steel"])

    def test_an_empty_slot_that_no_face_uses_adds_no_material(self):
        slots = self.merged([["Steel", None], ["Gold"]]).data.materials
        self.assertEqual(sorted(m.name.split(".")[0] for m in slots), ["Gold", "Steel"])

    def test_highs_without_any_material_stay_without(self):
        self.assertEqual(self.faces_by_material([[], []]), {None: 12})

    def test_a_shared_material_stays_one_material(self):
        self.assertEqual(self.faces_by_material([["Steel"], ["Steel"], ["Gold"]]),
                         {"Steel": 12, "Gold": 6})


class ObjectMaterials(helpers.SceneTest):
    """Material slots set to Object instead of Data."""

    def slots(self, rel):
        return {name: [s.material and s.material.name for s in obj.material_slots]
                for name, obj in helpers.import_fbx(self.path(rel)).items()}

    def test_instances_keep_their_own_material(self):
        base, red, blue = (bpy.data.materials.new(n) for n in ("Base", "Red", "Blue"))
        left = helpers.cube("SM_Car_DoorL_low")
        left.data.materials.append(base)
        right = helpers.add_object("SM_Car_DoorR_low", left.data)
        for obj, mat in ((left, red), (right, blue)):
            obj.material_slots[0].link = "OBJECT"
            obj.material_slots[0].material = mat
        self.export("UNREAL")
        for mat in (base, red, blue):   # so the imported ones get the plain names
            mat.name = "Old" + mat.name
        self.assertEqual(self.slots("Car/SM_Car.fbx"),
                         {"SM_Car_DoorL": ["Red"], "SM_Car_DoorR": ["Blue"]})

    def test_only_the_slot_set_to_object_changes(self):
        mats = [bpy.data.materials.new(n) for n in ("One", "Two", "Three")]
        obj = helpers.cube("SM_Car_low")
        obj.data.materials.append(mats[0])
        obj.data.materials.append(mats[1])
        for p in obj.data.polygons:
            p.material_index = p.index % 2
        obj.material_slots[1].link = "OBJECT"
        obj.material_slots[1].material = mats[2]
        self.export("UNREAL")
        for mat in mats:
            mat.name = "Old" + mat.name
        self.assertEqual(self.slots("Car/SM_Car.fbx"), {"SM_Car": ["One", "Three"]})
