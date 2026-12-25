# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene Prep, Check Scene: what is listed and what isn't."""
import math
import time
import unittest.mock

import bmesh
import bpy
from mathutils import Matrix

import helpers
from om3d_asset_prep import report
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


class OneToleranceForEveryScale(CheckTest):
    """Overlap Tolerance is a distance in the scene. An import in centimetres has numbers a
    hundred times bigger in the mesh and 0.01 as the object's scale."""

    GAP = 0.00005   # half the default tolerance

    def plate(self, name, unit):
        """Two quads side by side, their middle verts GAP metres apart."""
        me = bpy.data.meshes.new(name)
        me.from_pydata([(x * unit, y * unit, 0) for x, y in (
            (0, 0), (1, 0), (1, 1), (0, 1), (1 + self.GAP, 0), (2, 0), (2, 1), (1 + self.GAP, 1))],
            [], [(0, 1, 2, 3), (4, 5, 6, 7)])
        me.uv_layers.new()
        obj = helpers.add_object(name, me)
        obj.scale = [1 / unit] * 3
        return obj

    def test_overlapping_verts(self):
        for name, unit in (("SM_Metres_low", 1), ("SM_Centimetres_low", 100), ("SM_Km_low", 0.01)):
            self.plate(name, unit)
        self.assertEqual(sorted(self.check()["overlapping_verts"]),
                         ["SM_Centimetres_low", "SM_Km_low", "SM_Metres_low"])

    def test_one_mesh_at_two_scales(self):
        small = self.plate("SM_Small_low", 100)
        helpers.add_object("SM_Big_low", small.data)   # here the gap is 5 mm
        self.assertEqual(self.check().get("overlapping_verts"), ["SM_Small_low"])

    def test_live_notices_a_new_scale(self):
        """The mesh is the same, but its gap is another size now."""
        obj = self.plate("SM_Plate_low", 1)
        obj.scale = (100, 100, 100)
        helpers.update()
        report.run(bpy.context)
        for scale, listed in ((1, True), (100, False)):
            obj.scale = [scale] * 3
            helpers.update()
            report.refresh_objects(bpy.context, [], [obj])
            self.assertEqual("overlapping_verts" in report.current(self.scene)["issues"], listed)

    @unittest.mock.patch.object(scene_checks, "check_mesh", wraps=scene_checks.check_mesh)
    def test_live_does_not_read_a_mesh_that_only_moved(self, check_mesh):
        obj = self.plate("SM_Plate_low", 100)
        helpers.update()
        report.run(bpy.context)
        check_mesh.reset_mock()
        obj.location, obj.rotation_euler = (1, 2, 3), (0.1, 0.2, 0.3)
        helpers.update()
        report.refresh_objects(bpy.context, [], [obj])
        check_mesh.assert_not_called()

    def test_an_object_that_is_off_in_a_reopened_file(self):
        """Blender forgets its scale until it is on again."""
        self.plate("SM_Plate_low", 100).hide_viewport = True
        path = self.path("scene.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        self.scene = bpy.context.scene
        self.prep = self.scene.om3d_scene_prep
        self.assertEqual(self.check().get("overlapping_verts"), ["SM_Plate_low"])

    def test_small_faces_of_a_mesh_scaled_up(self):
        """A face of half a square millimetre is no collapsed face, whatever the mesh's units."""
        me = bpy.data.meshes.new("SM_Small_low")
        me.from_pydata([(0, 0, 0), (0.00001, 0, 0), (0, 0.00001, 0), (0.01, 0.01, 0)], [], [(0, 1, 2), (1, 3, 2)])
        me.uv_layers.new()
        helpers.add_object("SM_Small_low", me).scale = (100, 100, 100)
        self.assertNotIn("zero_area", self.check())
        self.fix_only(fix_degenerate=True)
        self.assertEqual(len(me.polygons), 2)


class OverlappingFaces(CheckTest):
    """Faces in the same plane, one on top of the other."""

    def listed(self, *plates):
        """How many faces are listed for a mesh of these grids. Each is a dict: cuts, size, the
        matrix that puts it in place, and flip for a grid that faces the other way."""
        def build(bm):
            for plate in plates:
                old = set(bm.faces)
                bmesh.ops.create_grid(bm, x_segments=plate.get("cuts", 1), y_segments=plate.get("cuts", 1),
                                      size=plate.get("size", 1), matrix=plate.get("at", Matrix()))
                if plate.get("flip"):
                    bmesh.ops.reverse_faces(bm, faces=[f for f in bm.faces if f not in old])
        obj = helpers.bm_object("SM_Floor_low", build)
        self.check()
        bpy.data.objects.remove(obj)
        return sum(issue.count for issue in self.prep.issues if issue.key == "overlapping_faces")

    def test_a_floor_that_was_duplicated_in_place(self):
        """The usual mistake. All its faces are in one plane."""
        start = time.perf_counter()
        self.assertEqual(self.listed({"cuts": 40}, {"cuts": 40}), 3200)
        self.assertLess(time.perf_counter() - start, 3.0)

    def test_the_overlap_tolerance_counts_at_any_height(self):
        for step in range(12):
            height = 0.5 + step * 0.000013
            for gap, count in ((0.00006, 2), (0.0003, 0)):
                at = [Matrix.Translation((0, 0, z)) for z in (height, height + gap)]
                self.assertEqual(self.listed({"at": at[0]}, {"at": at[1]}), count, (height, gap))

    def test_an_overlap_tolerance_of_0(self):
        prefs = helpers.prefs()
        self.addCleanup(setattr, prefs, "overlap_tolerance", prefs.overlap_tolerance)
        prefs.overlap_tolerance = 0.0
        self.assertEqual(self.listed({"cuts": 3}, {"cuts": 3}), 18)

    def test_on_a_slope_and_cut_in_another_way(self):
        for degrees in (0, 30, 45, 90, 135):
            for axis in "XYZ":
                slope = Matrix.Translation((3, 2, 1)) @ Matrix.Rotation(math.radians(degrees), 4, axis)
                self.assertEqual(self.listed({"cuts": 7, "at": slope}, {"cuts": 3, "at": slope}), 58, (degrees, axis))

    def test_layers_that_are_further_apart(self):
        """Roof tiles: all tilted the same way, each a little above the last."""
        tiles = [{"at": Matrix.Translation((0, x * 0.5, 0)) @ Matrix.Rotation(math.radians(5), 4, "X")} for x in range(30)]
        self.assertEqual(self.listed(*tiles), 0)

    def test_parts_that_touch_back_to_back(self):
        self.assertEqual(self.listed({"cuts": 4}, {"cuts": 4, "flip": True}), 0)

    def test_a_face_folded_back_over_its_neighbour(self):
        def build(bm):
            a, b, c, d, e, f = (bm.verts.new(co) for co in (
                (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0.4, 0, 0), (0.4, 1, 0)))
            bm.faces.new((a, b, c, d))
            bm.faces.new((b, e, f, c))
        helpers.bm_object("SM_Fold_low", build)
        self.assertEqual(self.check().get("overlapping_faces"), ["SM_Fold_low"])

    def test_a_graze_does_not_count(self):
        for shift, count in ((1.999, 0), (1.9, 2)):
            self.assertEqual(self.listed({}, {"at": Matrix.Translation((shift, 0, 0))}), count)


class TVerts(CheckTest):
    """A vert in the middle of a side of a face: of its own face, or of one next to it that
    isn't connected there."""

    def listed(self, coords, faces):
        me = bpy.data.meshes.new("SM_Wall_low")
        me.from_pydata(coords, [], faces)
        helpers.add_object("SM_Wall_low", me)
        self.check()
        return sum(issue.count for issue in self.prep.issues if issue.key == "tverts")

    def wall(self, parts, length=10.0):
        """One big face next to a strip that is cut in parts."""
        big = [(0, 0, 0), (length, 0, 0), (length, 5, 0), (0, 5, 0)]
        strip = [(length * i / parts, y, 0) for y in (-0.1, 0) for i in range(parts + 1)]
        faces = [(0, 1, 2, 3)]
        for i in range(4, 4 + parts):
            faces.append((i, i + 1, i + parts + 2, i + parts + 1))
        return big + strip, faces

    def test_a_long_side_next_to_short_ones(self):
        for parts in (4, 40, 100, 1000):
            self.assertEqual(self.listed(*self.wall(parts)), parts - 1, parts)
            bpy.data.objects.remove(self.scene.objects["SM_Wall_low"])

    def test_a_straight_corner_in_a_face(self):
        square = [(0, 0, 0), (1, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0)]
        self.assertEqual(self.listed(square, [(0, 1, 2, 3, 4)]), 1)

    def test_corners_of_parts_that_only_touch(self):
        """Two squares side by side, not merged: overlapping verts, but no T-verts."""
        coords, faces = [], []
        for x in (0, 1):
            faces.append(tuple(range(len(coords), len(coords) + 4)))
            coords += [(x, 0, 0), (x + 1, 0, 0), (x + 1, 1, 0), (x, 1, 0)]
        self.assertEqual(self.listed(coords, faces), 0)

    def test_a_vert_near_the_end_of_a_side(self):
        """Within the Overlap Tolerance of the corner it overlaps that corner, else it is a T-vert.
        Never neither. The tolerance is 0.1 mm here."""
        square = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
        for x, y, lists in ((0.05e-3, 0, {"overlapping_verts": 2}),
                            (0.07e-3, -0.06e-3, {"overlapping_verts": 2}),
                            (0.07e-3, -0.08e-3, {"tverts": 1}),
                            (0.15e-3, 0, {"tverts": 1})):
            with self.subTest(x=x, y=y):
                self.listed(square + [(x, y, 0), (-1, -1, 0), (0, -2, 0), (1, -1, 0)], [(0, 1, 2, 3), (4, 5, 6, 7)])
                self.assertEqual({issue.key: issue.count for issue in self.prep.issues
                                  if issue.key in ("tverts", "overlapping_verts")}, lists)
                bpy.data.objects.remove(self.scene.objects["SM_Wall_low"])

    def test_a_very_short_edge_at_the_end_of_a_side(self):
        """A vert that such an edge joins to the corner is detail, like the rows of a thin bevel."""
        coords = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0.05e-3, 0, 0), (0, -1, 0)]
        self.assertEqual(self.listed(coords, [(0, 1, 2, 3), (0, 5, 4)]), 0)


class VertsWithoutAPlace(CheckTest):
    """A broken file can have verts whose coordinates are no numbers (NaN) or endless."""

    @staticmethod
    def grid(bm):
        bmesh.ops.create_grid(bm, x_segments=4, y_segments=4, size=1)
        bm.loops.layers.uv.new()

    def test_the_other_objects_are_still_checked(self):
        helpers.cube("SM_Crate_low").scale = (2, 1, 1)
        for value in (float("nan"), float("inf")):
            for i in (0, 12):       # on the border and in the middle
                obj = helpers.bm_object("SM_Broken_low", self.grid)
                obj.data.vertices[i].co.x = value
                self.assertEqual(self.check()["scale_nonuniform"], ["SM_Crate_low"])
                bpy.data.objects.remove(obj)

    def test_a_mesh_that_was_scaled_to_nothing(self):
        obj = helpers.bm_object("SM_Broken_low", self.grid)
        for v in obj.data.vertices:
            v.co = (0, 0, 0)
        self.assertEqual(self.check()["zero_area"], ["SM_Broken_low"])


class HardEdgesInEditMode(CheckTest):
    """Tab into Edit Mode doesn't change the shading, so it doesn't change the list either."""

    def count(self, obj, mode):
        self.scene.view_layers[0].objects.active = obj
        bpy.ops.object.mode_set(mode=mode)
        self.check()
        issue = report.current(self.scene)["issues"].get("hard_no_seam")
        return issue["objects"][obj.name] if issue else 0

    def listed(self, obj, mode):
        return self.count(obj, mode) > 0

    def smooth_cube(self):
        """One UV island, so none of its 12 edges has a UV seam."""
        cube = self.one_uv_island("SM_Cube_low", lambda bm: bmesh.ops.create_cube(bm, size=1))
        cube.data.shade_smooth()
        self.assertEqual(self.count(cube, "OBJECT"), 0)
        return cube

    def one_uv_island(self, name, build):
        obj = helpers.bm_object(name, build)
        for uv, loop in zip(obj.data.uv_layers[0].uv, obj.data.loops):
            uv.vector = obj.data.vertices[loop.vertex_index].co.xy
        return obj

    def test_flat_shaded_faces_in_one_plane(self):
        plate = self.one_uv_island("SM_Plate_low", lambda bm: bmesh.ops.create_grid(
            bm, x_segments=3, y_segments=3, size=1))
        self.assertFalse(any(p.use_smooth for p in plate.data.polygons))
        self.assertEqual([self.listed(plate, "OBJECT"), self.listed(plate, "EDIT")], [False, False])

    def test_flat_shaded_faces_at_an_angle(self):
        def roof(bm):
            bmesh.ops.create_grid(bm, x_segments=2, y_segments=1, size=1)
            for v in bm.verts:
                v.co.z = -abs(v.co.x)
        roof = self.one_uv_island("SM_Roof_low", roof)
        self.assertEqual([self.listed(roof, "OBJECT"), self.listed(roof, "EDIT")], [True, True])

    def test_flat_faces_from_a_modifier(self):
        """Like Shade Auto Smooth: the mesh itself is smooth, its modifier makes the hard edges."""
        cube = self.smooth_cube()
        group = bpy.data.node_groups.new("Flat", "GeometryNodeTree")
        for in_out in ("INPUT", "OUTPUT"):
            group.interface.new_socket("Geometry", in_out=in_out, socket_type="NodeSocketGeometry")
        start, flat, end = (group.nodes.new(n) for n in (
            "NodeGroupInput", "GeometryNodeSetShadeSmooth", "NodeGroupOutput"))
        flat.inputs["Shade Smooth"].default_value = False
        group.links.new(start.outputs[0], flat.inputs[0])
        group.links.new(flat.outputs[0], end.inputs[0])
        cube.modifiers.new("Flat", "NODES").node_group = group
        self.assertEqual([self.count(cube, "OBJECT"), self.count(cube, "EDIT")], [12, 12])

    def test_custom_normals(self):
        """An imported FBX: smooth faces, and the hard edges are in its custom normals."""
        cube = self.smooth_cube()
        me = cube.data
        me.normals_split_custom_set([tuple(p.normal) for p in me.polygons for _ in p.loop_indices])
        self.assertEqual([self.count(cube, "OBJECT"), self.count(cube, "EDIT")], [12, 12])

    def test_an_edit_in_edit_mode_counts(self):
        cube = self.smooth_cube()
        me = cube.data
        me.normals_split_custom_set([tuple(p.normal) for p in me.polygons for _ in p.loop_indices])
        self.count(cube, "EDIT")
        bm = bmesh.from_edit_mesh(me)
        bmesh.ops.delete(bm, geom=bm.faces[:1], context="FACES")   # 4 of the edges are open now
        bmesh.update_edit_mesh(me)
        found = [(self.count(cube, mode), sorted(
            report._held["geometry"][cube.name]["hard_no_seam"]["lines"].tolist())) for mode in ("EDIT", "OBJECT")]
        self.assertEqual(found[0][0], 8)
        self.assertEqual(found[0], found[1])
