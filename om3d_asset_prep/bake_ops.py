# SPDX-License-Identifier: GPL-3.0-or-later
"""Bake Prep: state, operators and panel. Core logic lives in bake.py."""
import time

import bpy
from bpy.app.handlers import persistent

from . import bake

from . import export_ops
from . import name_rows
from . import scene_checks
from . import turned_off
from .notes import note, side_by_side

SEP = "\n"


def _conv(context):
    return scene_checks.options_from_prefs(context).convention


def _split(s):
    return [n for n in s.split(SEP) if n] if s else []


def _objs(names):
    return [bpy.data.objects[n] for n in names if n in bpy.data.objects]


def _first_five(texts):
    texts = list(texts)
    return ", ".join(texts[:5]) + (f" and {len(texts) - 5} more" if len(texts) > 5 else "")


# --------------------------------------------------------------------------
# State
# --------------------------------------------------------------------------

class OM3D_AP_BakePair(bpy.types.PropertyGroup):
    base: bpy.props.StringProperty()
    asset: bpy.props.StringProperty()
    lows: bpy.props.StringProperty()
    highs: bpy.props.StringProperty()
    problems: bpy.props.StringProperty()
    expanded: bpy.props.BoolProperty(name="Show", default=False)


class OM3D_AP_BakeState(bpy.types.PropertyGroup):
    scope: bpy.props.EnumProperty(
        name="Scope",
        items=[("SELECTED", "Selected", "Pair the selected objects"),
               ("VISIBLE", "Visible", "Pair objects visible in the view layer"),
               ("ALL", "All", "Pair every object in the scene")],
        default="VISIBLE")
    pairs: bpy.props.CollectionProperty(type=OM3D_AP_BakePair)
    lone_lows: bpy.props.StringProperty()
    lone_highs: bpy.props.StringProperty()
    off_convention: bpy.props.StringProperty()
    has_run: bpy.props.BoolProperty(default=False)
    last_run: bpy.props.StringProperty()
    show_unmatched: bpy.props.BoolProperty(name="Unmatched", default=True)
    show_off: bpy.props.BoolProperty(name="Off convention", default=False)
    explode_axis: bpy.props.EnumProperty(
        name="Axis", items=[("X", "X", ""), ("Y", "Y", ""), ("Z", "Z", "")], default="X",
        description="Direction to spread the pairs out in")
    explode_gap: bpy.props.FloatProperty(
        name="Gap", default=0.0, min=0.0, unit="LENGTH",
        description="Space between pairs. 0 picks a quarter of the biggest pair")
    groups_move: bpy.props.BoolProperty(
        name="Move Into Groups", default=False,
        description="Move objects into the bake group collections instead of linking them "
                    "(linking keeps your own collections as they are)")
    triangulate: bpy.props.BoolProperty(
        name="Triangulate Low", default=True,
        description="Triangulate the low in the bake file, so the baker and the game engine "
                    "see the same triangles")
    merge_highs: bpy.props.BoolProperty(
        name="Merge Extra Highs", default=True,
        description="Join a low's highs (_high, _high_bolts...) into one <name>_high mesh in "
                    "the bake file, so name matching always finds them")
    export_lines: bpy.props.StringProperty()
    export_time: bpy.props.StringProperty()
    # Name Pairs
    show_naming: bpy.props.BoolProperty(name="Name Pairs", default=False)
    name_low: bpy.props.PointerProperty(
        type=bpy.types.Collection, name="Lows",
        description="Collection holding the low-poly objects")
    name_high: bpy.props.PointerProperty(
        type=bpy.types.Collection, name="Highs",
        description="Collection holding the high-poly objects")
    name_asset: bpy.props.StringProperty(
        name="Asset", default="",
        description="Asset name for SM_<Asset>_<Part>. Blank uses the low collection's name "
                    "without 'low'")
    name_keep: bpy.props.BoolProperty(
        name="Keep Meaningful Names", default=True,
        description="Use the old name as the part when it means something "
                    "(Scale_Viewfinder -> ScaleViewfinder). Generic names (Cube.001) become "
                    "Part01, Part02...")
    name_lines: bpy.props.StringProperty()
    name_time: bpy.props.StringProperty()


def store_pairs(state, res):
    open_ = {p.base for p in state.pairs if p.expanded}
    state.pairs.clear()
    for p in res.pairs:
        item = state.pairs.add()
        item.base = p.base
        item.asset = p.asset
        item.lows = SEP.join(o.name for o in p.lows)
        item.highs = SEP.join(o.name for o in p.highs)
        item.problems = SEP.join(p.problems)
        item.expanded = p.base in open_
    state.lone_lows = SEP.join(o.name for p in res.lone_lows for o in p.lows)
    state.lone_highs = SEP.join(o.name for p in res.lone_highs for o in p.highs)
    state.off_convention = SEP.join(o.name for o in res.off_convention)
    state.has_run = True
    state.last_run = time.strftime("%H:%M:%S")


def run_pairing(context, check=True, recount=False):
    """Pair the objects in scope and list the result in the panel. check=False skips the
    per-pair checks (the slow part); only for a caller that pairs again before it returns.
    recount=True counts overlapping UVs again, even on lows that didn't change."""
    if recount:
        bake.overlap_counts.clear()
    state = context.scene.om3d_bake_prep
    objs = scene_checks.gather_objects(context, state.scope)
    turned_off.refresh(context)
    res = bake.find_pairs(objs, _conv(context), check=check)
    store_pairs(state, res)
    return res


def _paired_objects(state):
    out = []
    for p in state.pairs:
        out += _objs(_split(p.lows)) + _objs(_split(p.highs))
    return out


def clear_results(state, settings=False):
    """Empty the Bake Prep lists. settings=True also clears the Name Pairs pickers."""
    state.pairs.clear()
    state.lone_lows = state.lone_highs = state.off_convention = ""
    state.has_run = False
    state.last_run = ""
    state.name_lines = state.name_time = ""
    state.export_lines = state.export_time = ""
    if settings:
        state.name_low = None
        state.name_high = None
        state.name_asset = ""
        state.show_naming = False


def has_results(state):
    return bool(state.has_run or state.name_lines or state.export_lines)


@persistent
def clear_on_load(_dummy=None):
    """Opening a file starts Scene Prep, Bake Prep and Batch Export with empty result lists
    (settings like scope, fix options, collections, presets and the export folder are kept)."""
    from . import report as check_report
    check_report.reset()  # the report is memory-only; never carry it into another file
    for scene in bpy.data.scenes:
        sp = getattr(scene, "om3d_scene_prep", None)
        if sp is not None and (sp.has_run or sp.fix_has_run):
            check_report.clear_state(sp, full=True)
        st = getattr(scene, "om3d_bake_prep", None)
        if st is not None and has_results(st):
            clear_results(st)
        ex = getattr(scene, "om3d_export", None)
        if ex is not None and ex.lines:
            ex.lines = ""
            ex.time = ""


# --------------------------------------------------------------------------
# Name Pairs helpers
# --------------------------------------------------------------------------

def _asset_name(state, conv):
    if state.name_asset.strip():
        return conv.asset_token(state.name_asset) or "Asset"
    if state.name_low is not None:
        return conv.asset_token(state.name_low.name) or "Asset"
    return "Asset"


def _name_objects(state):
    """The lows and highs in the picked collections. One collection can sit inside the other:
    an object in both belongs to the inner one (or is a low, when neither is inside)."""
    lows, highs = list(state.name_low.all_objects), list(state.name_high.all_objects)
    if state.name_high in state.name_low.children_recursive:
        inner = set(highs)
        lows = [o for o in lows if o not in inner]
    else:
        inner = set(lows)
        highs = [o for o in highs if o not in inner]
    return lows, highs


def _name_plan(context):
    state = context.scene.om3d_bake_prep
    lows, highs = _name_objects(state)
    turned_off.refresh(context)
    conv = _conv(context)
    return bake.plan_names(lows, highs, conv, _asset_name(state, conv), state.name_keep)


def _plan_rows(plan):
    """The rename plan as rows for the panel. Read the names before apply_names() runs."""
    rows = []
    for e in plan.entries:
        rows.append(name_rows.Low(e.low.name, "" if e.low.library else e.new_low, len(e.highs)))
        for m, n in e.highs:
            close_to = m.runner_up.name if (m.close_call and m.runner_up) else ""
            rows.append(name_rows.High(m.high.name, "" if m.high.library else n, close_to))
    for m in plan.unmatched:
        rows.append(name_rows.Unmatched(m.high.name, m.reason))
    rows += [name_rows.Kept(o.name, why) for o, why in plan.kept]
    return rows


def _check_name_cols(state, op):
    if state.name_low is None or state.name_high is None:
        op.report({"WARNING"}, "Pick the low and high collections first")
        return False
    if state.name_low == state.name_high:
        op.report({"WARNING"}, "Lows and highs need different collections")
        return False
    return True


# --------------------------------------------------------------------------
# Operators
# --------------------------------------------------------------------------

class OM3D_OT_bake_clear(bpy.types.Operator):
    """Clear Bake Prep: pairs, unmatched lists, the Name Pairs preview and export results,
    plus the low/high collection pickers. Nothing in the scene changes"""
    bl_idname = "om3d.bake_clear"
    bl_label = "Reset Bake Prep"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        clear_results(context.scene.om3d_bake_prep, settings=True)
        return {"FINISHED"}


class OM3D_OT_bake_name_preview(bpy.types.Operator):
    """Match each high to the low it sits on and list the new names. Nothing is renamed"""
    bl_idname = "om3d.bake_name_preview"
    bl_label = "Preview Names"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        state = context.scene.om3d_bake_prep
        if not _check_name_cols(state, self):
            return {"CANCELLED"}
        t0 = time.perf_counter()
        plan = _name_plan(context)
        state.name_lines = name_rows.encode(_plan_rows(plan))
        state.name_time = "Preview " + time.strftime("%H:%M:%S")
        close = sum(1 for e in plan.entries for m, _n in e.highs if m.close_call)
        self.report({"INFO"}, f"{len(plan.entries)} lows, "
                              f"{sum(len(e.highs) for e in plan.entries)} highs matched, "
                              f"{len(plan.unmatched)} unmatched, {close} close calls "
                              f"({time.perf_counter() - t0:.1f} s)")
        return {"FINISHED"}


class OM3D_OT_bake_name_apply(bpy.types.Operator):
    """Rename lows and highs to SM_<Asset>_<Part>_low / _high, matching each high to the
    low it sits on. One undo step"""
    bl_idname = "om3d.bake_name_apply"
    bl_label = "Rename Pairs"
    bl_options = {"REGISTER", "UNDO"}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title="Rename Pairs", confirm_text="Rename",
            message="Rename the lows and highs to the convention? Ctrl+Z undoes it")

    def execute(self, context):
        if scene_checks.wait_for_retopo_draw(self):
            return {"CANCELLED"}
        state = context.scene.om3d_bake_prep
        if not _check_name_cols(state, self):
            return {"CANCELLED"}
        if context.mode != "OBJECT" and context.active_object is not None:
            bpy.ops.object.mode_set(mode="OBJECT")
        plan = _name_plan(context)
        rows = _plan_rows(plan)
        n = bake.apply_names(plan)
        # show the result with the new names
        state.name_lines = name_rows.encode(rows)
        state.name_time = "Renamed " + time.strftime("%H:%M:%S")
        # pair what was just named, even if the highs' collection is hidden
        lows, highs = _name_objects(state)
        store_pairs(state, bake.find_pairs(lows + highs, _conv(context)))
        linked = sum(1 for r in rows if isinstance(r, (name_rows.Low, name_rows.High)) and not r.new)
        self.report({"INFO"}, f"Renamed {n} objects. {len(plan.unmatched)} highs unmatched"
                              + (f", {linked} linked and not renamed" if linked else ""))
        return {"FINISHED"}


class OM3D_OT_bake_pair(bpy.types.Operator):
    """Match _low and _high objects by name and check each pair"""
    bl_idname = "om3d.bake_pair"
    bl_label = "Find Pairs"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        if scene_checks.wait_for_retopo_draw(self):
            return {"CANCELLED"}
        res = run_pairing(context, recount=True)
        bad = sum(1 for p in res.pairs if p.problems)
        self.report({"INFO"}, f"{len(res.pairs)} pairs ({bad} with problems), "
                              f"{sum(len(p.lows) for p in res.lone_lows)} lows and "
                              f"{sum(len(p.highs) for p in res.lone_highs)} highs unmatched")
        return {"FINISHED"}


class OM3D_OT_bake_select(bpy.types.Operator):
    """Select these objects"""
    bl_idname = "om3d.bake_select"
    bl_label = "Select"
    bl_options = {"REGISTER", "UNDO"}

    what: bpy.props.EnumProperty(items=[
        ("PAIR", "Pair", ""), ("LOWS", "Lows", ""), ("HIGHS", "Highs", ""),
        ("LONE_LOWS", "Lows without a high", ""), ("LONE_HIGHS", "Highs without a low", ""),
        ("OFF", "Off convention", ""), ("ALL_PAIRS", "All pairs", ""), ("NAME", "One", "")])
    base: bpy.props.StringProperty()
    name: bpy.props.StringProperty()
    extend: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})

    @classmethod
    def description(cls, context, props):
        return {"PAIR": "Select this low and its highs", "LOWS": "Select the lows",
                "HIGHS": "Select the highs", "LONE_LOWS": "Select every low that has no high",
                "LONE_HIGHS": "Select every high that has no low",
                "OFF": "Select meshes whose names don't fit the convention",
                "ALL_PAIRS": "Select every paired object",
                "NAME": "Select this object"}.get(props.what, "Select")

    def invoke(self, context, event):
        self.extend = event.shift
        return self.execute(context)

    def execute(self, context):
        if scene_checks.wait_for_retopo_draw(self):
            return {"CANCELLED"}
        state = context.scene.om3d_bake_prep
        names = []
        if self.what == "NAME":
            names = [self.name]
        elif self.what == "LONE_LOWS":
            names = _split(state.lone_lows)
        elif self.what == "LONE_HIGHS":
            names = _split(state.lone_highs)
        elif self.what == "OFF":
            names = _split(state.off_convention)
        elif self.what == "ALL_PAIRS":
            names = [o.name for o in _paired_objects(state)]
        else:
            for p in state.pairs:
                if p.base == self.base:
                    if self.what in ("PAIR", "LOWS"):
                        names += _split(p.lows)
                    if self.what in ("PAIR", "HIGHS"):
                        names += _split(p.highs)
        objs = [o for o in _objs(names) if o.name in context.view_layer.objects]
        if not objs:
            self.report({"WARNING"}, "Nothing to select (renamed, deleted or hidden?)")
            return {"CANCELLED"}
        if context.mode != "OBJECT" and context.active_object is not None:
            bpy.ops.object.mode_set(mode="OBJECT")
        if not self.extend:
            for o in context.view_layer.objects:
                o.select_set(False)
        for o in objs:
            if o.hide_get():
                o.hide_set(False)
            o.select_set(True)
        context.view_layer.objects.active = objs[0]
        return {"FINISHED"}


class OM3D_OT_bake_explode(bpy.types.Operator):
    """Spread the pairs out along an axis so their bakes can't bleed into each other.
    Each low moves together with its highs and their cutters. Reset puts them back"""
    bl_idname = "om3d.bake_explode"
    bl_label = "Explode"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        state = context.scene.om3d_bake_prep
        res = run_pairing(context, check=False)   # checked below, once the pairs have moved
        if not res.pairs:
            run_pairing(context)                  # nothing moves: leave a checked list behind
            self.report({"WARNING"}, "No pairs to explode")
            return {"CANCELLED"}
        n, held = bake.explode(res.pairs, state.explode_axis, state.explode_gap or None)
        left = bake.left_behind(context.view_layer.objects, res.pairs, _conv(context))
        run_pairing(context)
        text = f"Exploded {n} pairs along {state.explode_axis}"
        if held:
            text += (". These stay in place with their pair: "
                     + _first_five(f"{o.name} ({reason})" for o, reason in held.items()))
        if left:
            text += (". Left behind, because they are hidden or not selected: "
                     + _first_five(o.name for o in left))
        self.report({"WARNING" if held or left else "INFO"}, text)
        return {"FINISHED"}


class OM3D_OT_bake_reset(bpy.types.Operator):
    """Move exploded pairs back to where they were"""
    bl_idname = "om3d.bake_reset"
    bl_label = "Reset"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        objs = [o for o in context.scene.objects if bake.EXPLODE_PROP in o]
        n = bake.reset_explode(objs)
        if context.scene.om3d_bake_prep.has_run:
            run_pairing(context)
        self.report({"INFO"}, f"Moved {n} objects back")
        return {"FINISHED"}


class OM3D_OT_bake_groups(bpy.types.Operator):
    """Put each pair in its own collection, named for its Marmoset bake group,
    under a 'Bake Groups' collection"""
    bl_idname = "om3d.bake_groups"
    bl_label = "Make Bake Groups"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        state = context.scene.om3d_bake_prep
        res = run_pairing(context)
        if not res.pairs:
            self.report({"WARNING"}, "No pairs found")
            return {"CANCELLED"}
        root, n, stayed = bake.write_bake_groups(context.scene, res.pairs, move=state.groups_move)
        text = f"{n} bake group collections in '{root.name}'"
        if stayed:
            text += (f". Not moved out of {', '.join(stayed)}, which another scene, a collection "
                     "instance or another .blend uses too")
        self.report({"WARNING" if stayed else "INFO"}, text)
        return {"FINISHED"}


class OM3D_OT_bake_mark_stacked(bpy.types.Operator):
    """Mark this low's overlapping UVs as on purpose (or not), so the pair check
    stops flagging them"""
    bl_idname = "om3d.bake_mark_stacked"
    bl_label = "Stacked on Purpose"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty()

    def execute(self, context):
        obj = bpy.data.objects.get(self.name)
        if obj is None:
            return {"CANCELLED"}
        if obj.get(bake.STACKED_PROP):
            del obj[bake.STACKED_PROP]
        else:
            obj[bake.STACKED_PROP] = True
        run_pairing(context)
        return {"FINISHED"}


class OM3D_OT_bake_export(bpy.types.Operator):
    """Export each asset's paired lows and highs for baking"""
    bl_idname = "om3d.bake_export"
    bl_label = "Export for Baking"
    bl_options = {"UNDO"}         # its report is kept in the scene

    target: bpy.props.EnumProperty(items=[
        ("MARMOSET", "Marmoset Toolbag", "One low and one high FBX per asset, names kept "
                                         "for Toolbag's suffix pairing"),
        ("SUBSTANCE", "Substance Painter", "Low FBX per asset plus a high FBX with matching "
                                           "names, for Match by Mesh Name")])
    dry_run: bpy.props.BoolProperty(name="Dry Run", default=False, options={"SKIP_SAVE"})

    @classmethod
    def description(cls, context, props):
        what = "List what would be written" if props.dry_run else "Write"
        return (f"{what}: " + {"MARMOSET": "one low and one high FBX per asset for Marmoset "
                               "Toolbag", "SUBSTANCE": "a low FBX and a high FBX per asset "
                               "for Substance Painter (Match by Mesh Name)"}[props.target])

    def execute(self, context):
        if not self.dry_run and scene_checks.wait_for_retopo_draw(self):
            return {"CANCELLED"}
        state = context.scene.om3d_bake_prep
        res = run_pairing(context, recount=True)
        if not res.pairs:
            self.report({"WARNING"}, "No pairs to export")
            return {"CANCELLED"}
        s = export_ops.settings_from(context, self.target)
        s.include_high = True
        s.triangulate = state.triangulate
        s.merge_highs = state.merge_highs
        s.group_by = "ASSET"
        s.collision = False
        s.lods = False
        s.strip_low = False
        objs = [o for p in res.pairs for o in p.lows + p.highs]
        # curves and the like never pair up; the export says so
        objs += [o for o in scene_checks.gather_objects(context, state.scope) if o.type != "MESH"]
        left_out = [(o.name, "no high to bake from") for p in res.lone_lows for o in p.lows]
        left_out += [(o.name, "no low to bake onto") for p in res.lone_highs for o in p.highs]
        left_out += [(o.name, "not named for baking") for o in res.off_convention]
        lines, ok = export_ops.do_export(context, objs, s, self.dry_run, self, left_out)
        state.export_lines = SEP.join(lines)
        state.export_time = (("Dry run " if self.dry_run else "Exported ")
                             + time.strftime("%H:%M:%S"))
        return {"FINISHED"} if ok else {"CANCELLED"}


# --------------------------------------------------------------------------
# Panel
# --------------------------------------------------------------------------

def _name_row(col, name, icon):
    r = col.row(align=True)
    r.label(text=name, icon=icon)
    op = r.operator("om3d.bake_select", text="", icon="RESTRICT_SELECT_OFF", emboss=False)
    op.what = "NAME"
    op.name = name


def draw_naming(context, layout, state):
    box = layout.box()
    box.prop(state, "show_naming", emboss=False,
             icon="TRIA_DOWN" if state.show_naming else "TRIA_RIGHT",
             text="Name Pairs (match by position)")
    if not state.show_naming:
        return
    col = box.column(align=True)
    col.prop(state, "name_low", icon="OUTLINER_COLLECTION")
    col.prop(state, "name_high", icon="OUTLINER_COLLECTION")
    col.prop(state, "name_asset", placeholder=_asset_name(state, _conv(context)))
    box.prop(state, "name_keep")
    r = box.row(align=True)
    r.operator("om3d.bake_name_preview", icon="HIDE_OFF")
    r.operator("om3d.bake_name_apply", icon="SORTALPHA")
    rows = name_rows.decode(state.name_lines)
    if not rows:
        return
    renamed = state.name_time.startswith("Renamed")
    n = name_rows.counts(rows)
    box.label(text=state.name_time, icon="INFO")
    box.label(text=f"{n['lows']} lows, {n['highs']} highs, {n['unmatched']} unmatched")
    if n["close"]:
        note(context, box, f"{n['close']} match{'es' if n['close'] > 1 else ''} worth a look "
                           f"(still renamed)", "QUESTION", boxes=1)
    col = box.column(align=True)
    for row in rows:
        if isinstance(row, name_rows.Low):
            col.separator()
            if row.new:
                col.label(text=row.new, icon="MESH_PLANE")
            else:
                note(context, col, f"{row.old} (linked, not renamed)", "MESH_PLANE", boxes=1)
            if row.new not in ("", row.old) and not renamed:
                col.label(text=f"      was {row.old}")
            if row.highs == 0:
                col.label(text="      no high matched", icon="UNLINKED")
        elif isinstance(row, name_rows.High):
            r = col.row(align=True)
            icon = "QUESTION" if row.close_to else "MESH_ICOSPHERE"
            if row.new:
                r.label(text=f"   {row.new}", icon=icon)
            else:
                note(context, r, f"   {row.old} (linked, not renamed)", icon, boxes=1, buttons=1)
            op = r.operator("om3d.bake_select", text="", icon="RESTRICT_SELECT_OFF", emboss=False)
            op.what = "NAME"
            op.name = row.new if row.new and renamed else row.old
            if row.new not in ("", row.old) and not renamed:
                col.label(text=f"         was {row.old}")
            if row.close_to:
                note(context, col, f"matched, but also close to {row.close_to}: worth a look",
                     "BLANK1", boxes=1)
    for kind, title in ((name_rows.Unmatched, "Highs with no low nearby (left as they are)"),
                        (name_rows.Kept, "Collision meshes and LODs (left as they are)")):
        left = [row for row in rows if isinstance(row, kind)]
        if left:
            col.separator()
            note(context, col, title, "UNLINKED", boxes=1)
        for row in left:
            r = col.row(align=True)
            note(context, r, f"   {row.name}: {row.reason}", boxes=1, buttons=1)
            op = r.operator("om3d.bake_select", text="", icon="RESTRICT_SELECT_OFF", emboss=False)
            op.what = "NAME"
            op.name = row.name


def draw_bake(panel, context):
    layout = panel.layout
    state = context.scene.om3d_bake_prep
    estate = context.scene.om3d_export

    r = layout.row()
    r.alignment = "RIGHT"
    r.operator("om3d.bake_clear", text="Reset", icon="LOOP_BACK", emboss=False)

    draw_naming(context, layout, state)

    layout.row().prop(state, "scope", expand=True)
    row = layout.row()
    row.scale_y = 1.4
    row.operator("om3d.bake_pair", icon="LINKED")
    if not state.has_run:
        layout.label(text="Pairs _low with _high by name", icon="INFO")
        return

    bad = sum(1 for p in state.pairs if p.problems)
    lone_l, lone_h = _split(state.lone_lows), _split(state.lone_highs)
    off = _split(state.off_convention)
    head = layout.row(align=True)
    note(context, head, f"{len(state.pairs)} pairs, {bad} with problems  ({state.last_run})",
         buttons=1 if state.pairs else 0)
    if state.pairs:
        op = head.operator("om3d.bake_select", text="", icon="RESTRICT_SELECT_OFF")
        op.what = "ALL_PAIRS"

    # pairs
    for p in state.pairs:
        probs = _split(p.problems)
        highs = _split(p.highs)
        box = layout.box()
        r = box.row(align=True)
        r.prop(p, "expanded", text="", emboss=False,
               icon="TRIA_DOWN" if p.expanded else "TRIA_RIGHT")
        number = f"{len(highs)} high" + ("s" if len(highs) != 1 else "")
        beside = side_by_side(context, p.base, number)
        both = r if beside else r.column(align=True)
        name, count = both.row(align=True), both.row(align=True)
        if beside:
            name.alignment, count.alignment = "LEFT", "RIGHT"
        name.alert = bool(probs)
        name.label(text=p.base, icon="ERROR" if probs else "CHECKMARK")
        count.label(text=number, icon="NONE" if beside else "BLANK1")
        op = r.operator("om3d.bake_select", text="", icon="RESTRICT_SELECT_OFF")
        op.what = "PAIR"
        op.base = p.base
        if not p.expanded:
            continue
        col = box.column(align=True)
        for n in _split(p.lows):
            rr = col.row(align=True)
            rr.label(text=n, icon="MESH_PLANE")
            obj = bpy.data.objects.get(n)
            stacked = bool(obj and obj.get(bake.STACKED_PROP))
            op = rr.operator("om3d.bake_mark_stacked", text="", emboss=False,
                             icon="UV_SYNC_SELECT" if stacked else "UV")
            op.name = n
            op = rr.operator("om3d.bake_select", text="", icon="RESTRICT_SELECT_OFF",
                             emboss=False)
            op.what = "NAME"
            op.name = n
        for n in highs:
            _name_row(col, n, "MESH_ICOSPHERE")
        if probs:
            pc = box.column(align=True)
            for t in probs:
                note(context, pc, t, "ERROR", boxes=1)

    # unmatched
    if lone_l or lone_h:
        box = layout.box()
        box.prop(state, "show_unmatched", emboss=False,
                 icon="TRIA_DOWN" if state.show_unmatched else "TRIA_RIGHT",
                 text=f"Unmatched: {len(lone_l)} low, {len(lone_h)} high")
        if state.show_unmatched:
            for label, names, what in (("Lows with no high", lone_l, "LONE_LOWS"),
                                       ("Highs with no low", lone_h, "LONE_HIGHS")):
                if not names:
                    continue
                r = box.row(align=True)
                r.label(text=label, icon="UNLINKED")
                op = r.operator("om3d.bake_select", text="", icon="RESTRICT_SELECT_OFF")
                op.what = what
                col = box.column(align=True)
                for n in names:
                    _name_row(col, n, "OBJECT_DATA")
    if off:
        box = layout.box()
        r = box.row(align=True)
        r.prop(state, "show_off", emboss=False,
               icon="TRIA_DOWN" if state.show_off else "TRIA_RIGHT",
               text=f"Not named for baking: {len(off)}")
        op = r.operator("om3d.bake_select", text="", icon="RESTRICT_SELECT_OFF")
        op.what = "OFF"
        if state.show_off:
            col = box.column(align=True)
            for n in off:
                _name_row(col, n, "OBJECT_DATA")

    # explode
    box = layout.box()
    box.label(text="Explode", icon="FULLSCREEN_ENTER")
    r = box.row(align=True)
    r.prop(state, "explode_axis", expand=True)
    box.prop(state, "explode_gap")
    r = box.row(align=True)
    r.operator("om3d.bake_explode", icon="FULLSCREEN_ENTER")
    r.operator("om3d.bake_reset", icon="LOOP_BACK")

    # bake groups
    box = layout.box()
    box.label(text="Bake Groups", icon="OUTLINER_COLLECTION")
    box.prop(state, "groups_move")
    box.operator("om3d.bake_groups", icon="COLLECTION_NEW")

    # export
    box = layout.box()
    box.label(text="Export for Baking", icon="EXPORT")
    box.prop(estate, "root", text="")
    box.prop(state, "triangulate")
    box.prop(state, "merge_highs")
    r = box.row(align=True)
    for target, text in (("MARMOSET", "Marmoset"), ("SUBSTANCE", "Substance")):
        op = r.operator("om3d.bake_export", text=text, icon="EXPORT")
        op.target = target
        op.dry_run = False
    r = box.row(align=True)
    r.label(text="Dry Run", icon="HIDE_OFF")
    for target, text in (("MARMOSET", "Marmoset"), ("SUBSTANCE", "Substance")):
        op = r.operator("om3d.bake_export", text=text)
        op.target = target
        op.dry_run = True
    if state.export_lines:
        export_ops.draw_lines(context, box, state.export_time, _split(state.export_lines), boxes=2)


class OM3D_PT_bake_prep(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OM3D"
    bl_parent_id = "OM3D_PT_asset_prep"
    bl_label = "Bake Prep"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        draw_bake(self, context)


state_classes = (OM3D_AP_BakePair, OM3D_AP_BakeState)
op_classes = (OM3D_OT_bake_pair, OM3D_OT_bake_select, OM3D_OT_bake_explode,
              OM3D_OT_bake_reset, OM3D_OT_bake_groups, OM3D_OT_bake_mark_stacked,
              OM3D_OT_bake_export, OM3D_OT_bake_name_preview, OM3D_OT_bake_name_apply,
              OM3D_OT_bake_clear)
