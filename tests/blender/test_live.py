# SPDX-License-Identifier: GPL-3.0-or-later
"""Live: the issue list follows what you do to the objects of the last check. There are no timers
in background mode, so the tests call the function the timer runs after a pause."""
import tracemalloc

import bpy

import helpers
from om3d_asset_prep import live
from om3d_asset_prep import overlay
from om3d_asset_prep import report

CLICK = ("EXEC_DEFAULT", True)      # how a panel button calls an operator, with its undo step
NGON = ([(0, 0, 0), (1, 0, 0), (2, 1, 0), (1, 2, 0), (0, 1, 0)], [], [(0, 1, 2, 3, 4)])


class LiveTest(helpers.SceneTest):
    def setUp(self):
        super().setUp()
        self.addCleanup(helpers.forget_live)
        self.addCleanup(setattr, live, "DELAY", live.DELAY)
        live.DELAY = 0

    def ngon(self, name, loc=(0, 0, 0)):
        obj = helpers.cube(name, loc)
        obj.data.clear_geometry()
        obj.data.from_pydata(*NGON)
        return obj

    def check(self):
        helpers.update()
        bpy.ops.om3d.scene_prep_check(*CLICK)
        helpers.forget_live()

    def issues(self):
        """{issue: [object names]} as the panel lists them right now."""
        return {i.key: i.names.split("\n") for i in bpy.context.scene.om3d_scene_prep.issues}

    def listed(self, key):
        """The objects under one issue, after Live had its turn."""
        helpers.update()
        live._refresh()
        return self.issues().get(key, [])


class ThreeNgons(LiveTest):
    """Three objects with an n-gon and a scale of 2, two of them in a collection."""

    def setUp(self):
        super().setUp()
        for i, name in enumerate(("SM_A_low", "SM_B_low", "SM_C_low")):
            obj = self.ngon(name, (i * 3, 0, 0))
            obj.scale = (2, 2, 2)
            if i:       # A stays in the scene's own collection
                self.scene.collection.objects.unlink(obj)
                (bpy.data.collections.get("Parts") or helpers.add_collection("Parts")).objects.link(obj)
        self.push("Objects")

    def push(self, name):
        """A change by hand is a step of its own, made before Live had its turn."""
        helpers.update()
        bpy.ops.ed.undo_push(message=name)

    def obj(self, name):
        return bpy.context.scene.objects[name]     # after an undo it can be another one

    def undo(self):
        bpy.ops.ed.undo()

    def redo(self):
        bpy.ops.ed.redo()

    def highlighted(self, key):
        return sorted(name for name, found in overlay.CACHE["geometry"].items() if key in found)

    def waiting(self):
        """The objects Live is about to check."""
        return sorted(live._dirty | live._moved)


class CtrlZ(ThreeNgons):
    """Ctrl+Z and redo bring back the list and the highlight that belong to the scene as it is
    then, and Live carries on from there."""

    def test_the_list_and_the_highlight_of_before_a_fix(self):
        self.check()
        before = self.issues()
        self.assertEqual(self.highlighted("ngons"), ["SM_A_low", "SM_B_low", "SM_C_low"])
        self.prep.fix_triangulate = True
        bpy.ops.om3d.scene_prep_fix(*CLICK)
        after = self.issues()
        self.assertEqual((after.get("ngons"), self.highlighted("ngons")), (None, []))
        self.undo()
        self.assertEqual((self.issues(), len(self.highlighted("ngons"))), (before, 3))
        self.assertEqual(self.waiting(), [])       # the report is the one of this very scene
        self.redo()
        self.assertEqual((self.issues(), self.highlighted("ngons")), (after, []))
        self.assertEqual(self.waiting(), [])

    def test_live_goes_on(self):
        self.check()
        self.obj("SM_A_low").location.x += 1
        self.push("Move")
        self.undo()
        self.obj("SM_B_low").data.clear_geometry()
        self.assertEqual(self.listed("ngons"), ["SM_A_low", "SM_C_low"])

    def test_only_what_changed_since_is_checked_again(self):
        """After a step in Object Mode Blender calls every mesh changed."""
        self.check()
        self.obj("SM_A_low").scale = (1, 1, 1)
        self.push("Scale")
        self.undo()
        self.assertEqual(self.waiting(), ["SM_A_low"])
        self.assertEqual(self.listed("scale_unapplied"), ["SM_A_low", "SM_B_low", "SM_C_low"])

    def test_a_change_that_was_not_in_the_list_yet(self):
        """The step is made at once, the list follows a moment later: the list that comes back
        with the step is from before the change."""
        self.check()
        self.obj("SM_A_low").scale = (1, 1, 1)
        self.push("Scale")
        self.assertEqual(self.listed("scale_unapplied"), ["SM_B_low", "SM_C_low"])
        self.obj("SM_B_low").scale = (1, 1, 1)
        self.push("Scale")
        self.assertEqual(self.listed("scale_unapplied"), ["SM_C_low"])
        self.undo()
        self.assertEqual(self.listed("scale_unapplied"), ["SM_B_low", "SM_C_low"])
        self.undo()
        self.assertEqual(self.listed("scale_unapplied"), ["SM_A_low", "SM_B_low", "SM_C_low"])
        self.redo()
        self.assertEqual(self.listed("scale_unapplied"), ["SM_B_low", "SM_C_low"])

    def test_in_edit_mode(self):
        self.check()
        bpy.context.view_layer.objects.active = self.obj("SM_A_low")
        bpy.ops.object.mode_set(*CLICK, mode="EDIT")
        bpy.ops.mesh.select_all(*CLICK, action="SELECT")
        bpy.ops.mesh.quads_convert_to_tris(*CLICK)
        self.assertEqual(self.listed("ngons"), ["SM_B_low", "SM_C_low"])
        self.undo()
        self.assertEqual(self.listed("ngons"), ["SM_A_low", "SM_B_low", "SM_C_low"])
        self.assertEqual(self.highlighted("ngons"), ["SM_A_low", "SM_B_low", "SM_C_low"])
        self.redo()
        self.assertEqual(self.listed("ngons"), ["SM_B_low", "SM_C_low"])

    def test_a_deleted_object_comes_back_and_goes_again(self):
        self.check()
        for name, rest in (("SM_A_low", ["SM_B_low", "SM_C_low"]), ("SM_B_low", ["SM_A_low", "SM_C_low"])):
            bpy.data.objects.remove(self.obj(name))
            self.push("Delete")
            self.assertEqual(self.listed("ngons"), rest)
            self.obj("SM_C_low").location.x += 1
            self.push("Move")
            self.undo()                                 # back to right after the delete
            self.assertEqual(self.listed("ngons"), rest)
            self.undo()
            self.assertEqual(self.listed("ngons"), ["SM_A_low", "SM_B_low", "SM_C_low"])
            self.redo()
            self.assertEqual(self.listed("ngons"), rest)
            self.undo()
            self.assertEqual(self.listed("ngons"), ["SM_A_low", "SM_B_low", "SM_C_low"])

    def test_every_kind_of_change(self):
        """Taken back, done again and taken back once more. After the first Ctrl+Z the list is
        newer than the undo steps, so Blender leaves it alone from then on."""
        a = "SM_A_low"
        every = [a, "SM_B_low", "SM_C_low"]

        def new_slot():
            self.obj(a).data.materials.append(None)

        def triangulate():
            bpy.context.view_layer.objects.active = self.obj(a)
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.mesh.quads_convert_to_tris()
            bpy.ops.object.mode_set(mode="OBJECT")

        def other_mesh():
            self.obj(a).data = bpy.data.meshes.new("empty")

        for key, change, before, after in (
                ("scale_unapplied", lambda: setattr(self.obj(a), "scale", (1, 1, 1)), every, every[1:]),
                ("name_convention", lambda: setattr(self.obj(a), "name", "lid"), [], ["lid"]),
                ("material_empty_slot", new_slot, [], [a]),
                ("ngons", triangulate, every, every[1:]),
                ("ngons", other_mesh, every, every[1:])):
            with self.subTest(key=key, change=change.__name__):
                self.check()
                self.assertEqual(self.issues().get(key, []), before)
                change()
                self.push("Change")
                self.assertEqual(self.listed(key), after)
                for step, listed in ((self.undo, before), (self.redo, after)) * 2 + ((self.undo, before),):
                    step()
                    self.assertEqual(self.listed(key), listed)

    def test_a_fix_button_in_the_list(self):
        self.check()
        bpy.ops.om3d.scene_prep_fix_issue(*CLICK, key="ngons")
        self.assertEqual(self.listed("ngons"), [])
        self.undo()
        self.assertEqual((self.waiting(), len(self.highlighted("ngons"))), ([], 3))

    def test_without_live_the_list_stays_as_it_was(self):
        self.prep.live_update = False
        self.check()
        before = self.issues()
        self.obj("SM_A_low").scale = (1, 1, 1)
        self.push("Scale")
        self.undo()
        self.assertEqual((self.waiting(), self.issues(), len(self.highlighted("ngons"))), ([], before, 3))

    def test_an_empty_list_has_no_highlight(self):
        self.check()
        bpy.ops.om3d.scene_prep_clear(*CLICK, full=True)
        self.undo()
        self.assertEqual(len(self.highlighted("ngons")), 3)
        self.redo()
        self.assertEqual((self.issues(), self.highlighted("ngons")), ({}, []))
        self.assertIsNone(report.current(bpy.context.scene))

    def test_before_the_first_check_there_is_no_report(self):
        self.check()
        self.undo()
        self.assertEqual((self.issues(), self.highlighted("ngons")), ({}, []))
        self.redo()
        self.assertEqual(len(self.highlighted("ngons")), 3)

    def test_a_copy_of_the_scene_does_not_get_its_report(self):
        self.check()
        first = self.scene.name
        bpy.ops.scene.new(*CLICK, type="FULL_COPY")
        bpy.context.scene.objects[0].location.x += 1
        self.push("Move")
        self.undo()
        self.assertNotEqual(bpy.context.scene.name, first)
        self.assertIsNone(report.current(bpy.context.scene))
        self.assertEqual(self.highlighted("ngons"), [])

    def test_the_reports_kept_in_memory_have_a_limit(self):
        steps = bpy.context.preferences.edit.undo_steps
        self.addCleanup(setattr, bpy.context.preferences.edit, "undo_steps", steps)
        bpy.context.preferences.edit.undo_steps = 5
        for _ in range(5 + report.SPARE_REPORTS + 7):
            self.check()
        self.assertEqual(len(report._past), 5 + report.SPARE_REPORTS)
        helpers.empty_scene(self)
        self.assertEqual(len(report._past), 0)


class LongSessions(ThreeNgons):
    """Every time Live has its turn in Object Mode it writes a list with an id of its own, after a
    Ctrl+Z too. No undo step ever has those last ones, and they must not push out the reports that
    the steps further back still need."""

    def setUp(self):
        super().setUp()
        self.check()

    def move(self, times):
        for _ in range(times):
            self.obj("SM_A_low").location.x += 0.1
            self.push("Move")
            self.listed("ngons")

    def undo_and_wait(self):
        self.undo()
        self.listed("ngons")

    def redo_and_wait(self):
        self.redo()
        self.listed("ngons")

    def assertGoesOn(self):
        """The highlight is there, and Live still follows an edit."""
        self.assertIsNotNone(report.current(bpy.context.scene))
        self.assertEqual(self.highlighted("ngons"), ["SM_A_low", "SM_B_low", "SM_C_low"])
        self.obj("SM_B_low").data.clear_geometry()
        self.assertEqual(self.listed("ngons"), ["SM_A_low", "SM_C_low"])

    def test_ctrl_z_all_the_way_back_with_a_pause_after_each(self):
        self.move(40)
        for _ in range(bpy.context.preferences.edit.undo_steps - 2):
            self.undo_and_wait()
        self.assertGoesOn()

    def test_holding_still_while_you_drag(self):
        """Live has its turn each time you hold still, and the undo step only comes at the end."""
        for _ in range(30):
            for _ in range(6):
                self.obj("SM_A_low").location.x += 0.01
                self.listed("ngons")
            self.move(1)
        for _ in range(28):
            self.undo_and_wait()
        self.assertGoesOn()

    def test_what_only_moves_needs_no_report_of_its_own(self):
        """With thousands of objects in the list each one takes more than a megabyte."""
        kept = len(report._past)
        self.move(10)
        for _ in range(5):
            self.undo_and_wait()
            self.redo_and_wait()
        self.assertEqual(len(report._past), kept)

    def test_a_new_name_of_an_object_without_issues(self):
        """The list doesn't change, but Live has to know who it is after Ctrl+Z."""
        helpers.cube("SM_Clean_low")
        self.check()
        self.assertNotIn("SM_Clean_low", str(self.issues()))
        clean = self.obj("SM_Clean_low")
        clean.name = clean.data.name = "SM_Fresh_low"
        self.push("Rename")
        self.listed("ngons")
        self.move(1)
        self.undo_and_wait()
        self.assertEqual(report.report_names(bpy.context.scene)[self.obj("SM_Fresh_low")], "SM_Fresh_low")

    def test_back_and_forth_many_times(self):
        self.move(3)
        for _ in range(70):
            self.undo_and_wait()
            self.redo_and_wait()
        for _ in range(3):
            self.undo_and_wait()
        self.assertGoesOn()

    def test_back_a_bit_then_on_with_the_work_then_all_the_way_back(self):
        self.move(32)
        for _ in range(20):
            self.undo_and_wait()
        self.move(20)
        for _ in range(bpy.context.preferences.edit.undo_steps - 2):
            self.undo_and_wait()
        self.assertGoesOn()


class MemoryOfAReport(LiveTest):
    def test_a_mesh_with_many_highlighted_faces(self):
        """On a mirrored mesh half of the UV faces are flipped, and a new report has them all again
        after each edit that changes the count. Each place is three numbers of 4 bytes. As Python
        tuples they took 146."""
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=30, y_subdivisions=30)
        for loop in bpy.context.object.data.uv_layers.active.data:
            loop.uv.x = -loop.uv.x
        self.check()
        obj = bpy.context.object
        found = report._held["geometry"][obj.name]["uv_flipped"]
        places = sum(len(found[kind]) for kind in found)
        self.assertGreater(places, 900 * 6)
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        before = tracemalloc.get_traced_memory()[0]
        for face in range(5):
            for loop in obj.data.uv_layers.active.data[face * 4:face * 4 + 4]:
                loop.uv.x = -loop.uv.x
            obj.data.update()
            self.listed("uv_flipped")
        each = (tracemalloc.get_traced_memory()[0] - before) / 5
        self.assertLess(each / places, 40)     # with everything else a report has


class SameList(ThreeNgons):
    """Most edits change nothing in the list. Then Live leaves the scene alone in Edit Mode: Blender
    5.3 stores the whole scene again with the next step there when something wrote into it, and next
    to 13 million faces that takes a tenth of a second for every edit."""

    def scene_was_written(self):
        """Did something write into the scene since the last update?"""
        seen = []

        def note(_scene, depsgraph):
            seen.extend(u.id.original for u in depsgraph.updates if isinstance(u.id, bpy.types.Scene))
        bpy.app.handlers.depsgraph_update_post.append(note)
        try:
            helpers.update()
        finally:
            bpy.app.handlers.depsgraph_update_post.remove(note)
        return bool(seen)

    def edit(self, x, name="SM_A_low"):
        """Another place for one corner of the n-gon, by hand. That leaves the list as it is."""
        mesh = self.obj(name).data
        mesh.vertices[0].co = (x, x, 0)
        mesh.update()
        self.push("Move a vert")

    def corner(self):
        """Where the highlight has that corner."""
        return min(v[0] for v in overlay.CACHE["geometry"]["SM_A_low"]["ngons"]["verts"])

    def test_the_scene_is_only_written_when_the_list_changes(self):
        self.check()
        before = self.issues()
        self.edit_a()
        self.assertFalse(self.scene_was_written())
        self.assertEqual(self.issues(), before)
        bpy.ops.mesh.quads_convert_to_tris(*CLICK)
        self.assertEqual(self.listed("ngons"), ["SM_B_low", "SM_C_low"])
        self.assertTrue(self.scene_was_written())

    def test_the_highlight_follows_undo_and_redo(self):
        self.check()
        for x in (-1, -2):
            self.edit(x)
            live._refresh()
        seen = []
        for step in (self.undo, self.undo, self.redo, self.redo, self.undo):
            step()
            helpers.update()
            live._refresh()
            seen.append(self.corner())
        self.assertEqual(seen, [-1, 0, -1, -2, -1])

    def assertFollowed(self, a_corner, mode="OBJECT"):
        """Live has its turn. Then the highlight is where the n-gon is, on every object."""
        drawn, there = {}, {}
        for name in self.listed("ngons"):
            self.obj(name).update_from_editmode()
            there[name] = min(v.co.x for v in self.obj(name).data.vertices)
            drawn[name] = min(v[0] for v in overlay.CACHE["geometry"][name]["ngons"]["verts"])
        self.assertEqual(len(there), 3)
        self.assertEqual((drawn, bpy.context.mode), (there, mode))
        self.assertAlmostEqual(there["SM_A_low"], a_corner, places=5)

    def rescale(self, name):
        """This changes the list."""
        self.obj(name).scale = (1, 1, 1)
        self.push("Scale")
        self.listed("ngons")

    def edit_a(self):
        """Tab and G on A, which leaves the list as it is."""
        bpy.context.view_layer.objects.active = self.obj("SM_A_low")
        bpy.ops.object.mode_set(*CLICK, mode="EDIT")
        bpy.ops.mesh.select_all(*CLICK, action="SELECT")
        bpy.ops.transform.translate(*CLICK, value=(-2, 0, 0))   # A has a scale of 2
        self.assertFollowed(-1, mode="EDIT_MESH")

    def test_undo_past_such_an_edit(self):
        """The steps from before and after it have the same list, and only one of them has the edit."""
        self.check()
        self.rescale("SM_C_low")
        self.push("Select")
        self.edit(-1)
        self.assertFollowed(-1)
        self.rescale("SM_B_low")
        self.undo()
        self.assertFollowed(-1)
        self.undo()
        self.assertFollowed(0)

    def test_undo_past_edit_mode(self):
        self.check()
        self.rescale("SM_C_low")
        self.push("Select")
        self.edit_a()
        bpy.ops.object.mode_set(*CLICK, mode="OBJECT")
        self.assertFollowed(-1)
        self.rescale("SM_B_low")
        for corner, mode in ((-1, "OBJECT"), (-1, "EDIT_MESH"), (0, "EDIT_MESH"), (0, "EDIT_MESH"), (0, "OBJECT")):
            self.undo()
            self.assertFollowed(corner, mode)

    def jump_back_past(self, leave_edit_mode):
        """Edit > Undo History goes back many steps at once, here to right before Edit Mode."""
        self.check()
        self.rescale("SM_C_low")
        self.push("Before")
        self.edit_a()
        leave_edit_mode()
        self.listed("ngons")
        self.rescale("SM_B_low")
        bpy.ops.ed.undo_history(item=3)     # the push above
        self.assertFollowed(0)
        self.assertEqual(self.issues()["scale_unapplied"], ["SM_A_low", "SM_B_low"])

    def test_a_jump_in_the_undo_history(self):
        self.jump_back_past(lambda: bpy.ops.object.mode_set(*CLICK, mode="OBJECT"))

    def test_a_jump_past_a_fix_from_edit_mode(self):
        self.jump_back_past(lambda: bpy.ops.om3d.scene_prep_fix_issue(*CLICK, key="scale_unapplied"))

    def test_a_jump_past_an_object_that_was_deleted_in_edit_mode(self):
        """In the Outliner that works. It had no issues, so the list stays the same."""
        lid = helpers.cube("SM_Lid_low", (9, 0, 0))

        def delete_and_leave():
            bpy.data.objects.remove(lid)
            self.push("Delete")
            self.listed("ngons")
            bpy.ops.object.mode_set(*CLICK, mode="OBJECT")

        self.jump_back_past(delete_and_leave)
        self.obj("SM_Lid_low").scale = (2, 2, 2)
        self.assertEqual(self.listed("scale_unapplied"), ["SM_A_low", "SM_B_low", "SM_Lid_low"])

    def test_undo_checks_only_the_last_edit_again(self):
        """Not all that was edited since the list last changed."""
        self.check()
        for name in ("SM_A_low", "SM_B_low", "SM_C_low"):
            self.edit(-1, name)
            self.listed("ngons")
        self.undo()
        helpers.update()
        self.assertEqual(self.waiting(), ["SM_B_low"])   # the list of that step is from before B

    def test_in_edit_mode_too(self):
        self.check()
        bpy.context.view_layer.objects.active = self.obj("SM_A_low")
        bpy.ops.object.mode_set(*CLICK, mode="EDIT")
        bpy.ops.mesh.select_all(*CLICK, action="SELECT")
        helpers.update()
        live._refresh()
        seen = []
        for step in (lambda: bpy.ops.transform.translate(*CLICK, value=(-2, 0, 0)), ) * 2 + (self.undo, self.undo, self.redo):
            step()
            helpers.update()
            live._refresh()
            seen.append((round(self.corner(), 3), self.scene_was_written()))
        self.assertEqual(seen, [(-1, False), (-2, False), (-1, False), (0, False), (-1, False)])


class RenamedObjects(LiveTest):
    """Live knows an object by more than its name."""

    def test_a_new_name_is_checked_and_the_old_one_leaves_the_list(self):
        obj = helpers.cube("pCube1")
        self.check()
        self.assertEqual(self.listed("name_junk"), ["pCube1"])
        obj.name = "my lid"
        self.assertEqual(self.listed("name_junk"), [])
        self.assertEqual(self.listed("name_convention"), ["my lid"])

    def test_the_object_is_still_followed_under_its_new_name(self):
        obj = self.ngon("pCube1")
        self.check()
        for name in ("SM_Crate_Base_low", "SM_Crate_Lid_low"):
            obj.name = name
            self.listed("ngons")
            obj.scale.x += 1
            self.assertEqual(self.listed("scale_nonuniform"), [name])
        obj.data.clear_geometry()
        self.assertEqual(self.listed("ngons"), [])

    def test_an_edit_right_before_the_new_name_counts(self):
        obj = self.ngon("pCube1")
        self.check()
        obj.data.clear_geometry()
        helpers.update()
        obj.name = "SM_Crate_low"
        self.assertEqual(self.listed("ngons"), [])

    def test_what_was_found_in_the_mesh_moves_along(self):
        obj = self.ngon("pCube1")
        self.check()
        obj.name = "SM_Crate_low"
        self.assertEqual(self.listed("ngons"), ["SM_Crate_low"])
        self.assertIn("ngons", overlay.CACHE["geometry"]["SM_Crate_low"])
        self.assertNotIn("pCube1", overlay.CACHE["geometry"])

    def test_two_objects_that_swap_names(self):
        a, b = self.ngon("SM_A_low"), helpers.cube("SM_B_low", (3, 0, 0))
        b.scale = (2, 2, 2)
        self.check()
        a.name = "x"
        b.name = "SM_A_low"
        a.name = "SM_B_low"
        self.assertEqual((a.name, b.name), ("SM_B_low", "SM_A_low"))
        self.assertEqual(self.listed("ngons"), ["SM_B_low"])
        self.assertEqual(self.listed("scale_unapplied"), ["SM_A_low"])

    def test_an_object_that_the_fix_button_renamed(self):
        obj = helpers.cube("lid", col=helpers.add_collection("Crate"))
        self.check()
        bpy.ops.om3d.scene_prep_fix_issue(key="name_convention")
        self.assertEqual(obj.name, "SM_Crate_Lid_low")
        helpers.forget_live()
        obj.scale.x = 2
        self.assertEqual(self.listed("scale_nonuniform"), ["SM_Crate_Lid_low"])

    def test_the_refresh_icon_of_one_issue_works_with_the_new_name_too(self):
        obj = self.ngon("pCube1")
        self.check()
        self.prep.live_update = False
        obj.name = "SM_Crate_low"
        self.assertEqual(self.listed("ngons"), ["pCube1"])   # without Live it stays as it was
        bpy.ops.om3d.scene_prep_refresh_issue(key="name_junk")
        self.assertEqual(self.listed("name_junk"), [])
        self.assertEqual(self.listed("ngons"), ["SM_Crate_low"])

    def test_a_deleted_object_leaves_the_list(self):
        self.ngon("SM_A_low")
        b = self.ngon("SM_B_low", (3, 0, 0))
        self.check()
        bpy.data.objects.remove(b)
        self.assertEqual(self.listed("ngons"), ["SM_A_low"])
        self.assertNotIn("SM_B_low", overlay.CACHE["geometry"])
        self.assertEqual(self.prep.summary.split(",")[0], "1 objects")

    def test_an_object_that_takes_over_the_name_of_a_deleted_one(self):
        old = self.ngon("SM_A_low")
        new = helpers.cube("SM_A_low.001", (3, 0, 0))
        new.scale = (2, 2, 2)
        self.check()
        bpy.data.objects.remove(old)
        new.name = "SM_A_low"
        self.assertEqual(self.listed("ngons"), [])
        self.assertEqual(self.listed("scale_unapplied"), ["SM_A_low"])
        self.assertEqual(self.listed("name_duplicate"), [])
