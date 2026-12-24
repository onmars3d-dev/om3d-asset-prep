# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene Prep, Check Scene: what is listed and what isn't."""
import bmesh
import bpy

import helpers
from om3d_asset_prep import scene_checks


class CheckTest(helpers.SceneTest):
    def check(self):
        """{issue: names of the objects listed under it}"""
        helpers.update()
        self.prep.scope = "ALL"
        bpy.ops.om3d.scene_prep_check()
        return {issue.key: issue.names.split("\n") for issue in self.prep.issues}


class Progress(CheckTest):
    """Check Scene shows a percentage at the mouse pointer. A dense mesh takes long on its own,
    so the number has to move while one mesh is checked."""

    def percentages(self):
        seen = []
        scene_checks.check_objects(list(self.scene.objects), progress=seen.append)
        self.assertEqual(seen, sorted(set(seen)))   # only goes up, so at most 100 calls
        self.assertEqual(seen[-1], 100)
        return seen

    def test_one_mesh(self):
        helpers.cube("SM_A_low")
        self.assertGreater(len(self.percentages()), 5)

    def test_meshes_count_by_their_faces(self):
        for i in range(20):
            helpers.cube(f"SM_A_P{i:02d}_low", (i * 2, 0, 0))
        helpers.bm_object("SM_B_high", lambda bm: bmesh.ops.create_grid(
            bm, x_segments=30, y_segments=30, size=1))
        # the 20 cubes have 120 of the 1020 faces
        self.assertGreater(sum(p > 12 for p in self.percentages()), 5)

    def test_instances_count_once(self):
        first = helpers.cube("SM_A_P01_low")
        for i in range(2, 6):
            helpers.add_object(f"SM_A_P{i:02d}_low", first.data)
        self.percentages()

    def test_nothing_to_check(self):
        helpers.add_object("Empty", None)
        scene_checks.check_objects(list(self.scene.objects), progress=self.fail)


class ListAfterFix(CheckTest):
    def test_it_covers_the_objects_that_were_fixed(self):
        """Fix has its own scope when a script or the redo panel sets it."""
        cubes = [helpers.cube(f"SM_{name}_low", (i * 3, 0, 0)) for i, name in enumerate("AB")]
        for obj in cubes:
            obj.scale = (2, 2, 2)
        cubes[1].select_set(False)
        cubes[0].select_set(True)
        self.assertEqual(sorted(self.check()["scale_unapplied"]), ["SM_A_low", "SM_B_low"])
        bpy.ops.om3d.scene_prep_fix(scope="SELECTED")
        self.assertEqual(self.prep.objects_checked, 1)
        bpy.ops.om3d.scene_prep_fix()   # the panel's scope, everything
        self.assertEqual(self.prep.objects_checked, 2)


class CollisionMeshes(CheckTest):
    """Unreal collision meshes are never textured or baked, so their UVs don't matter."""

    UV_ISSUES = ("uv_missing", "uv_multiple", "uv_overlap", "uv_flipped", "hard_no_seam")

    def test_no_uv_map(self):
        for name in ("SM_Crate_low", "UCX_SM_Crate_01", "UBX_SM_Crate_01"):
            obj = helpers.cube(name)
            obj.data.uv_layers.remove(obj.data.uv_layers[0])
        self.assertEqual(self.check()["uv_missing"], ["SM_Crate_low"])

    def test_bad_uvs(self):
        """The same mesh as a low and as its collision, with a bit of everything wrong."""
        low = helpers.cube("SM_Crate_low")
        low.data.uv_layers.new(name="Second")
        for i, corner in enumerate(low.data.uv_layers[0].uv):
            corner.vector = ((0, 0), (0, 1), (1, 1), (1, 0))[i % 4]
        helpers.add_object("UCX_SM_Crate_01", low.data)
        issues = self.check()
        for key in ("uv_multiple", "uv_overlap", "uv_flipped"):
            self.assertEqual(issues.get(key), ["SM_Crate_low"], key)

    def test_a_box_from_the_add_menu(self):
        bpy.ops.mesh.primitive_cube_add()
        bpy.context.object.name = "UCX_SM_Crate_01"
        self.assertEqual([key for key in self.check() if key in self.UV_ISSUES], [])

    def test_the_dry_run_does_not_warn_about_it(self):
        helpers.cube("SM_Crate_low")
        box = helpers.cube("UCX_SM_Crate_01")
        box.data.uv_layers.remove(box.data.uv_layers[0])
        self.check()
        self.assertEqual([line for line in self.export(dry_run=True) if "UV" in line], [])
