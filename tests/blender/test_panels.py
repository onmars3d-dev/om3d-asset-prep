# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender doesn't draw panels in background mode, so a mistake in one would only show up on
screen. Here a stand-in for the layout runs the drawing code. It refuses properties, buttons and
icons that don't exist, and keeps the texts."""
import types

import bmesh
import bpy

import helpers
import om3d_asset_prep as addon
from om3d_asset_prep import report

ICONS = set(bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items.keys())


class Button:
    """What layout.operator() returns: only the operator's own settings can be set."""

    def __init__(self, rna):
        self.__dict__["rna"] = rna

    def __setattr__(self, name, value):
        assert name in self.rna.properties, f"{self.rna.identifier} has no setting {name}"


class Layout:
    def __init__(self, texts):
        self.texts = texts

    def row(self, **_kw):
        return Layout(self.texts)

    column = box = grid_flow = row

    def separator(self):
        pass

    def add(self, text, icon):
        assert icon in ICONS, f"no icon {icon}"
        self.texts.append(text)

    def label(self, text="", icon="NONE"):
        self.add(text, icon)

    def prop(self, data, name, text=None, icon="NONE", **_kw):
        prop = data.bl_rna.properties[name]
        self.add(prop.name if text is None else text, icon)

    def operator(self, idname, text=None, icon="NONE", **_kw):
        module, name = idname.split(".")
        rna = getattr(getattr(bpy.ops, module), name).get_rna_type()
        self.add(rna.name if text is None else text, icon)
        return Button(rna)


class Panels(helpers.SceneTest):
    def draw(self, name):
        """Draw a panel. Returns the texts in it."""
        texts = []
        getattr(bpy.types, name).draw(types.SimpleNamespace(layout=Layout(texts)), bpy.context)
        return texts

    def build(self):
        """Two pairs with something wrong, an unmatched low and a name off the convention."""
        def ngon(bm):
            bmesh.ops.create_circle(bm, cap_ends=True, segments=6, radius=1)
            bm.verts.new((3, 0, 0))

        for i, part in enumerate(("Body", "Lid")):
            helpers.bm_object(f"SM_Box_{part}_low", ngon, (i * 3, 0, 0)).scale = (2, 1, 1)
            helpers.cube(f"SM_Box_{part}_high", (i * 3, 0, 5))
        helpers.cube("SM_Box_Foot_low", (9, 0, 0))
        helpers.cube("pCube3", (12, 0, 0))
        bpy.data.materials.new("Unused")
        for state in (self.prep, self.scene.om3d_bake_prep, self.scene.om3d_export):
            state.scope = "ALL"
        self.scene.om3d_export.root = self.folder
        helpers.update()

    def assertWrapped(self, text, texts):
        """Blender cuts the middle out of a label that is wider than the sidebar. This text needs
        more than one line at its normal width, and all of it is there."""
        self.assertIn(text, " ".join(texts))
        self.assertFalse([t for t in texts if text in t])

    def test_the_header_and_the_preferences(self):
        self.assertTrue(self.draw("OM3D_PT_asset_prep"))
        prefs, texts = helpers.prefs(), []
        names = [n for n in dir(prefs) if not n.startswith("__")]
        stand_in = types.SimpleNamespace(**{n: getattr(prefs, n) for n in names})
        stand_in.layout = Layout(texts)
        addon.OM3D_AP_Preferences.draw(stand_in, bpy.context)
        self.assertIn("Overlapping UVs", texts)

    def test_scene_prep(self):
        self.build()
        self.assertIn("Check only. Nothing is changed.", self.draw("OM3D_PT_scene_prep"))
        bpy.ops.om3d.scene_prep_check()
        self.prep.show_legend = True
        for issue in self.prep.issues:
            issue.expanded = True
        texts = self.draw("OM3D_PT_scene_prep")
        for text in ("N-gons", "Triangulate n-gons", "SM_Box_Body_low", "Unused"):
            self.assertIn(text, texts)
        self.assertWrapped("Fix this issue (open it to see the button)", texts)
        self.prep.mode, self.prep.fix_rename = "FIX", True
        for dry_run in (True, False):
            bpy.ops.om3d.scene_prep_fix(dry_run=dry_run)
            texts = self.draw("OM3D_PT_scene_prep")
            self.assertTrue(any(t.startswith("Preview " if dry_run else "Fixed ") for t in texts))
        self.assertWrapped("Fix changes the scene. Ctrl+Z undoes it.", texts)

    def test_a_long_line_in_the_fix_list(self):
        group = helpers.add_object("group1", None)
        for i in range(2):
            helpers.cube(f"SM_Box_P{i}_low", (i * 3, 0, 0)).parent = group
        self.prep.mode = "FIX"
        self.fix_only(fix_empty_parents=True)
        self.assertWrapped("removed empty group1, kept its 2 child(ren) in place", self.draw("OM3D_PT_scene_prep"))

    def test_scene_prep_says_when_a_dense_mesh_changed(self):
        self.build()
        bpy.ops.om3d.scene_prep_check()
        line = "Dense mesh changed: check again"
        self.assertNotIn(line, self.draw("OM3D_PT_scene_prep"))
        report._held["outdated"].add("SM_Box_Body_low")
        self.assertIn(line, self.draw("OM3D_PT_scene_prep"))

    def test_bake_prep(self):
        self.build()
        state = self.scene.om3d_bake_prep
        lows, highs = helpers.add_collection("Lows"), helpers.add_collection("Highs")
        for obj in self.scene.objects:
            (lows if obj.name.endswith("low") else highs).objects.link(obj)
        state.name_low, state.name_high, state.show_naming = lows, highs, True
        self.assertIn("Pairs _low with _high by name", self.draw("OM3D_PT_bake_prep"))
        bpy.ops.om3d.bake_name_preview()
        bpy.ops.om3d.bake_pair()
        state.show_off = True
        for pair in state.pairs:
            pair.expanded = True
        bpy.ops.om3d.bake_export(target="MARMOSET", dry_run=True)
        texts = self.draw("OM3D_PT_bake_prep")
        for text in ("Unmatched: 1 low, 0 high", "Not named for baking: 1", "pCube3"):
            self.assertIn(text, texts)
        self.assertWrapped("High doesn't overlap the low (moved or exploded apart?)", texts)
        bpy.ops.om3d.bake_name_apply()
        self.assertTrue(self.draw("OM3D_PT_bake_prep"))

    def test_name_pairs_says_what_keeps_its_name(self):
        state = self.scene.om3d_bake_prep
        state.name_low, state.name_high = helpers.add_collection("Lows"), helpers.add_collection("Highs")
        state.name_asset, state.show_naming = "Crate", True
        for name in ("lid", "lid_LOD1", "UCX_SM_Crate_01"):
            helpers.cube(name, col=state.name_low)
        helpers.cube("lid_hp", col=state.name_high)
        helpers.update()
        for run in (bpy.ops.om3d.bake_name_preview, bpy.ops.om3d.bake_name_apply):
            run()
            texts = self.draw("OM3D_PT_bake_prep")
            for text in ("SM_Crate_Lid_low", "   lid_LOD1: LOD1", "   UCX_SM_Crate_01: collision mesh"):
                self.assertIn(text, texts)
            self.assertWrapped("Collision meshes and LODs (left as they are)", texts)

    @helpers.since_4_5
    def test_the_export_folder_may_be_next_to_the_blend(self):
        """Blender 4.5 and newer draw a path that starts with // in red when the setting doesn't
        say it can take one."""
        prop = self.scene.om3d_export.bl_rna.properties["root"]
        self.assertTrue(prop.default.startswith("//"))
        self.assertTrue(prop.is_path_supports_blend_relative)

    def test_batch_export(self):
        self.build()
        bpy.ops.om3d.scene_prep_check()
        self.scene.om3d_export.show_preset = True
        for preset in ("UNREAL", "SUBSTANCE", "MARMOSET"):
            with self.subTest(preset):
                self.export(preset)
                texts = self.draw("OM3D_PT_batch_export")
                self.assertIn("Box", texts)
                self.assertIn("Skipped 1", texts)
                self.assertWrapped("Scene Prep Warning: Non-uniform scale on 2 objects", texts)
