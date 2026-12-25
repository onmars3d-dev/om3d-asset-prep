# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender doesn't draw panels in background mode, so a mistake in one would only show up on
screen. Here a stand-in for the layout runs the drawing code. It refuses properties, buttons and
icons that don't exist, and keeps the texts."""
import types

import blf
import bmesh
import bpy

import helpers
import om3d_asset_prep as addon
from om3d_asset_prep import name_rows
from om3d_asset_prep import notes
from om3d_asset_prep import report
from om3d_asset_prep import scene_checks

ICONS = set(bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items.keys())

# The widest texts, in pixels, that Blender still shows in full in a sidebar of its normal width.
# Measured in photos of 4.2, 4.5, 5.2 and 5.3, at each of these (Resolution Scale, pixels of a line).
SCREENS = ((1.0, 1), (1.25, 1), (1.5, 1), (1.5, 2), (2.0, 2), (2.0, 3))
# The name of a check, for {(buttons after it, its count)}:
NAMES = {
    (1.0, 1): {(4, 1): 117, (4, 125): 104, (4, 1208): 100, (2, 1): 142, (2, 1208): 123, (1, 1208): 136},
    (1.25, 1): {(4, 1): 149, (4, 125): 132, (4, 1208): 124, (2, 1): 180, (2, 1208): 155, (1, 1208): 171},
    (1.5, 1): {(4, 1): 178, (4, 125): 164, (4, 1208): 154, (2, 1): 216, (2, 1208): 192, (1, 1208): 210},
    (1.5, 2): {(4, 1): 168, (4, 125): 154, (4, 1208): 145, (2, 1): 206, (2, 1208): 182, (1, 1208): 198},
    (2.0, 2): {(4, 1): 235, (4, 125): 209, (4, 1208): 199, (2, 1): 285, (2, 1208): 247, (1, 1208): 270},
    (2.0, 3): {(4, 1): 223, (4, 125): 204, (4, 1208): 192, (2, 1): 275, (2, 1208): 235, (1, 1208): 265},
}
# A checkbox in the preset settings:
CHECKBOXES = (104, 129, 158, 151, 204, 199)
# A label with a button after it: in a box, in a box and with an icon, and without a box:
LABELS = (197, 245, 295, 292, 395, 382)
ICON_LABELS = (170, 214, 258, 256, 345, 332)
WIDE_LABELS = (204, 259, 310, 305, 415, 403)
# A label with nothing next to it: in a box, and in a box in a box:
BOXED = (217, 272, 328, 324, 433, 423)
TWICE_BOXED = (207, 259, 314, 310, 410, 410)
# The name of a pair next to "12 highs":
PAIRS = (94, 120, 149, 133, 194, 178)


def screen(scale=1.0, line=1, sidebar=280, zoom=1.0):
    """The context of a Blender with this Resolution Scale and line width. sidebar: how wide it is at
    scale 1. zoom: of what is in it (Ctrl+MMB)."""
    now, wide = bpy.context, int(sidebar * scale)
    view = types.SimpleNamespace(region_to_view=lambda x, y: (x / (wide - 1) * wide / zoom, y))
    return types.SimpleNamespace(
        scene=now.scene, window_manager=now.window_manager, mode=now.mode, region_popup=None,
        region=types.SimpleNamespace(type="UI", width=wide, view2d=view),
        preferences=types.SimpleNamespace(
            addons=now.preferences.addons, ui_styles=now.preferences.ui_styles,
            system=types.SimpleNamespace(ui_scale=scale, pixel_size=line)))


def width(text, scale):
    blf.size(0, bpy.context.preferences.ui_styles[0].widget.points * scale)
    return blf.dimensions(0, text)[0]


class Button:
    """What layout.operator() returns: only the operator's own settings can be set."""

    def __init__(self, rna):
        self.__dict__["rna"] = rna

    def __setattr__(self, name, value):
        assert name in self.rna.properties, f"{self.rna.identifier} has no setting {name}"


class Layout:
    def __init__(self, texts, drawn=None):
        self.texts = texts
        self.drawn = [] if drawn is None else drawn     # (what it is, text, icon, translate) of each

    def row(self, **_kw):
        return Layout(self.texts, self.drawn)

    column = box = grid_flow = split = row

    def separator(self):
        pass

    def add(self, what, text, icon, translate):
        assert icon in ICONS, f"no icon {icon}"
        self.texts.append(text)
        self.drawn.append((what, text, icon, translate))

    def label(self, text="", icon="NONE", translate=True):
        self.add("label", text, icon, translate)

    def prop(self, data, name, text=None, icon="NONE", translate=True, **_kw):
        prop = data.bl_rna.properties[name]
        self.add(name, prop.name if text is None else text, icon, translate)

    def operator(self, idname, text=None, icon="NONE", translate=True, **_kw):
        module, name = idname.split(".")
        rna = getattr(getattr(bpy.ops, module), name).get_rna_type()
        self.add(idname, rna.name if text is None else text, icon, translate)
        return Button(rna)


class Panels(helpers.SceneTest):
    def draw(self, name, context=None, drawn=None):
        """Draw a panel. Returns the texts in it. drawn: a list that gets more about each, see Layout."""
        texts = []
        layout = Layout(texts, drawn)
        getattr(bpy.types, name).draw(types.SimpleNamespace(layout=layout), context or bpy.context)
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

    def assertFits(self, text, texts, room, scale):
        """The text is there, over lines that are not wider than the room there is. It's in one
        line when it fits with the width of a letter to spare."""
        texts = [t for t in texts if t.strip()]
        for i in range(len(texts)):
            for n in range(1, len(text.split()) + 1):
                part = texts[i:i + n]
                if " ".join(part).split() == text.split():
                    self.assertLessEqual(max(width(t, scale) for t in part), room, part)
                    indent = part[0][:-len(part[0].lstrip())]
                    self.assertTrue(all(t.startswith(indent) for t in part), part)
                    if width(indent + text, scale) <= room - 8 * scale:
                        self.assertEqual(n, 1, part)
                    return
        self.fail(f"{text!r} is not in {texts}")

    def assertUsesTheRoom(self, rooms, draw):
        """Of texts that get longer, the last one in one line nearly fills the room there is.
        draw: gets a context and a text, and returns the lines it was drawn in."""
        for (scale, line), room in zip(SCREENS, rooms):
            with self.subTest(scale=scale, line=line):
                context, widest = screen(scale, line), 0
                for n in range(1, 400):
                    drawn = draw(context, "i" * n + " i")
                    if len(drawn) > 1:
                        break
                    widest = width(drawn[0], scale)
                self.assertLessEqual(widest, room)
                self.assertGreater(widest, room - 14 * scale)

    def names(self, context):
        """The texts on the buttons with the names of the checks."""
        drawn = []
        self.draw("OM3D_PT_scene_prep", context, drawn)
        return [text for what, text, _icon, _translate in drawn if what == "om3d.scene_prep_toggle"]

    def list_checks(self, buttons, count):
        """Fill the list with every check, as if each had this many buttons and this count."""
        self.prep.issues.clear()
        for key, label, severity, _level in scene_checks.BUILTIN:
            item = self.prep.issues.add()
            item.key, item.label, item.severity = key, label, severity
            item.level = {4: "ELEMENT", 2: "OBJECT", 1: "FILE"}[buttons]
            item.count = item.object_count = count
        self.prep.has_run = True

    def test_the_names_of_the_checks_are_not_cut(self):
        for (scale, line), rooms in NAMES.items():
            for (buttons, count), room in rooms.items():
                self.list_checks(buttons, count)
                names = self.names(screen(scale, line))
                for check in scene_checks.BUILTIN:
                    with self.subTest(check[1], scale=scale, line=line, buttons=buttons, count=count):
                        self.assertFits(check[1], names, room, scale)

    def test_a_wide_sidebar_has_every_name_in_one_line(self):
        self.list_checks(4, 125)
        self.assertEqual(self.names(screen(sidebar=360)), [check[1] for check in scene_checks.BUILTIN])

    def test_a_line_is_as_long_as_there_is_room(self):
        def lines(draw, *args, **kwargs):
            def drawn(context, text):
                texts = []
                draw(context, Layout(texts), text, *args, **kwargs)
                return texts
            return drawn

        def checkbox(context, layout, text):
            prop = types.SimpleNamespace(name=text)
            data = types.SimpleNamespace(bl_rna=types.SimpleNamespace(properties={"on": prop}))
            notes.checkbox(context, layout, data, "on")

        def pair(context, name):
            return [name] if notes.side_by_side(context, name, "12 highs") else [name, "12 highs"]

        self.assertUsesTheRoom(LABELS, lines(notes.note, boxes=1, buttons=1))
        self.assertUsesTheRoom(ICON_LABELS, lines(notes.note, "INFO", boxes=1, buttons=1))
        self.assertUsesTheRoom(WIDE_LABELS, lines(notes.note, buttons=1))
        self.assertUsesTheRoom(BOXED, lines(notes.note, boxes=1))
        self.assertUsesTheRoom(TWICE_BOXED, lines(notes.note, boxes=2))
        self.assertUsesTheRoom(CHECKBOXES, lines(checkbox))
        self.assertUsesTheRoom(PAIRS, pair)

    def test_a_zoomed_sidebar(self):
        """Ctrl+MMB and Numpad + or - over the sidebar zoom what is in it. It then shows more or less
        of the panel, and region.width stays the same."""
        self.list_checks(4, 125)
        for zoom in (0.85, 1.08):
            with self.subTest(zoom=zoom):
                self.assertNotEqual(self.names(screen(zoom=zoom)), self.names(screen()))
                self.assertEqual(self.names(screen(zoom=zoom)), self.names(screen(sidebar=280 / zoom)))

    def test_a_panel_in_a_popup(self):
        """wm.call_panel, which pie menu add-ons use, shows a panel in a popup that is narrower than
        the sidebar. context.region is then what the mouse is over: the sidebar, however wide that
        is, or the viewport, where region_to_view gives nan."""
        self.list_checks(4, 125)
        self.scene.om3d_export.show_preset = True
        nan = types.SimpleNamespace(region_to_view=lambda x, y: (float("nan"), float("nan")))
        viewport = types.SimpleNamespace(type="WINDOW", width=1500, view2d=nan)
        for region in (viewport, screen(sidebar=520).region):
            popup = screen()
            popup.region, popup.region_popup = region, types.SimpleNamespace(type="TEMPORARY", width=0)
            for panel in ("OM3D_PT_asset_prep", "OM3D_PT_scene_prep", "OM3D_PT_batch_export"):
                with self.subTest(panel, region=region.type):
                    self.assertEqual(self.draw(panel, popup), self.draw(panel, screen(sidebar=250)))

    def test_blender_does_not_translate_half_a_text(self):
        """Blender translates a text when it knows it, in the language of the interface. It knows
        "Names" and "UVs", so half of an English text would be in Spanish."""
        self.list_checks(4, 125)
        self.scene.om3d_export.show_preset = True
        whole = {check[1] for check in scene_checks.BUILTIN} | {"Drop _low From Names"}
        for context in (screen(), screen(sidebar=200), screen(sidebar=400)):
            drawn = []
            for panel in ("OM3D_PT_scene_prep", "OM3D_PT_batch_export"):
                self.draw(panel, context, drawn)
            for what, text, _icon, translate in drawn:
                if what in ("om3d.scene_prep_toggle", "strip_low"):
                    self.assertEqual(translate, text in whole, text)
        drawn = []
        notes.note(screen(), Layout([], drawn), "Names of parts that need more room than there is")
        notes.note(screen(), Layout([], drawn), "Names")
        self.assertEqual([translate for _what, _text, _icon, translate in drawn], [False, False, True])

    def test_a_check_with_a_long_name(self):
        """Another script can register its own checks, with names of any length."""
        self.list_checks(4, 1)
        self.prep.issues[0].label = "Faces that are a lot bigger than the ones next to them"
        self.assertFits(self.prep.issues[0].label, self.names(screen()), NAMES[1.0, 1][4, 1], 1.0)

    def test_the_preset_settings_are_not_cut(self):
        state = self.scene.om3d_export
        state.show_preset, helpers.prefs().preset_unreal.include_high = True, True
        self.addCleanup(helpers.prefs().preset_unreal.property_unset, "include_high")
        for (scale, line), room in zip(SCREENS, CHECKBOXES):
            texts = self.draw("OM3D_PT_batch_export", screen(scale, line))
            for name in ("Drop _low From Names", "Merge Extra Highs", "Apply Unit Scale", "UCX_ Collision"):
                with self.subTest(name, scale=scale, line=line):
                    self.assertFits(name, texts, room, scale)
        self.assertIn("Drop _low From Names", self.draw("OM3D_PT_batch_export", screen(sidebar=360)))

    def test_every_line_of_a_checkbox_can_be_clicked(self):
        drawn = []
        notes.checkbox(screen(), Layout([], drawn), helpers.prefs().preset_unreal, "strip_low")
        self.assertEqual([text for what, text, _icon, _translate in drawn if what == "strip_low"],
                         ["Drop _low From", "Names"])

    def test_what_keeps_its_name_and_why_is_not_cut(self):
        state = self.scene.om3d_bake_prep
        state.show_naming, state.name_time = True, "Preview 12:00:00"
        state.name_lines = name_rows.encode([
            name_rows.Low("SM_Crate_Lid_low", "", 1), name_rows.High("SM_Crate_Lid_high_bolts", "", ""),
            name_rows.High("Crate_high", "", ""), name_rows.High("Lid_hp", "", ""),
            name_rows.Unmatched("SM_Crate_Lid_high_screws", "no low close enough"),
            name_rows.Kept("UCX_SM_Crate_Lid_01", "collision mesh"),
            name_rows.Kept("UCX_SM_Crate_01", "collision mesh"), name_rows.Kept("Lid_LOD1", "LOD1")])
        for (scale, line), room, icon_room in zip(SCREENS, LABELS, ICON_LABELS):
            texts = self.draw("OM3D_PT_bake_prep", screen(scale, line))
            for text in ("SM_Crate_Lid_high_screws: no low close enough", "UCX_SM_Crate_Lid_01: collision mesh",
                         "UCX_SM_Crate_01: collision mesh", "Lid_LOD1: LOD1"):
                with self.subTest(text, scale=scale, line=line):
                    self.assertFits(text, texts, room, scale)
            for name in ("SM_Crate_Lid_high_bolts", "Crate_high", "Lid_hp"):
                with self.subTest(name, scale=scale, line=line):
                    self.assertFits(name + " (linked, not renamed)", texts, icon_room, scale)
            with self.subTest("the row of a low has no button", scale=scale, line=line):
                self.assertFits("SM_Crate_Lid_low (linked, not renamed)", texts, icon_room + 18 * scale, scale)

    def list_pairs(self, *pairs):
        """Fill the list of Find Pairs. pairs: (name, number of highs, problem) of each."""
        state = self.scene.om3d_bake_prep
        state.pairs.clear()
        for name, highs, problem in pairs:
            pair = state.pairs.add()
            pair.base, pair.highs, pair.problems = name, "\n".join(["high"] * highs), problem
        state.has_run, state.last_run = True, "12:00:00"

    def test_the_number_of_pairs_is_not_cut(self):
        for pairs, bad in ((12, 2), (12, 12), (125, 12), (125, 125), (1208, 125)):
            self.list_pairs(*((f"P{i}", 1, "Two lows" if i < bad else "") for i in range(pairs)))
            for (scale, line), room in zip(SCREENS, WIDE_LABELS):
                with self.subTest(pairs=pairs, bad=bad, scale=scale, line=line):
                    texts = self.draw("OM3D_PT_bake_prep", screen(scale, line))
                    self.assertFits(f"{pairs} pairs, {bad} with problems  (12:00:00)", texts, room, scale)

    def test_the_number_of_highs_is_not_cut(self):
        """It's in the row of the name when there is room for both, and below the name when not."""
        self.list_pairs(("SM_Crate_Lid", 12, "Two lows"), ("SM_Crate_LidBack", 1, ""), ("SM_Crate_LidBack", 12, ""),
                        ("SM_AmmoCrate_HandleLeft", 2, "Two lows"))
        for scale, line in SCREENS:
            with self.subTest(scale=scale, line=line):
                drawn = []
                self.draw("OM3D_PT_bake_prep", screen(scale, line), drawn)
                self.assertEqual([(text, icon) for _what, text, icon, _translate in drawn if text.endswith((" high", " highs"))],
                                 [("12 highs", "NONE"), ("1 high", "NONE"), ("12 highs", "BLANK1"), ("2 highs", "BLANK1")])

    def test_why_a_file_was_not_written_is_not_cut(self):
        export, bake = self.scene.om3d_export, self.scene.om3d_bake_prep
        export.time = bake.export_time = "Exported 12:00:00"
        bake.has_run = True

        def report(panel):
            def drawn(context, why):
                export.lines = bake.export_lines = "\n".join(("ASSET Crate", rf"FAIL Crate\SM_Crate.fbx|{why}"))
                return [t for t in self.draw(panel, context) if t.strip() and not t.strip("i ")]
            return drawn

        self.assertUsesTheRoom(BOXED, report("OM3D_PT_batch_export"))
        self.assertUsesTheRoom(TWICE_BOXED, report("OM3D_PT_bake_prep"))

    def test_a_long_naming_convention_is_not_cut(self):
        self.convention(prefix="PROP_", low_suffix="lowpoly", high_suffix="highpoly")
        text = helpers.prefs().convention().describe()
        for (scale, line), room in zip(SCREENS, WIDE_LABELS):
            with self.subTest(scale=scale, line=line):
                self.assertFits(text, self.draw("OM3D_PT_asset_prep", screen(scale, line)), room, scale)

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
            texts = self.draw("OM3D_PT_bake_prep", screen())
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
