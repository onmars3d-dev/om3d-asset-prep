# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene Prep, Check Scene: what is listed and what isn't."""
import bpy

import helpers


class CheckTest(helpers.SceneTest):
    def check(self):
        """{issue: names of the objects listed under it}"""
        helpers.update()
        self.prep.scope = "ALL"
        bpy.ops.om3d.scene_prep_check()
        return {issue.key: issue.names.split("\n") for issue in self.prep.issues}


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
