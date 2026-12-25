# SPDX-License-Identifier: GPL-3.0-or-later
"""The check report: the result of the last Check Scene, and everything that keeps it current.

Check, Live, the per-issue Refresh and Fix buttons and Batch Export all go through here.
The module holds the report and the highlight geometry for one scene, and after every
change it does the two follow-ups itself: copy the report into the panel's list
(scene properties) and hand the geometry to the viewport highlight.

The report is memory only and is dropped when another file is opened. Ctrl+Z and redo rewind
the scene and the panel list but can't rewind this module, so it keeps the last reports and
takes back the one that belongs to the list (rewind).
"""
import copy
import time
import uuid
from dataclasses import replace

import bpy

from . import mesh_checks
from . import overlay
from . import scene_checks
from . import turned_off

SEP = "\n"
SPARE_REPORTS = 100     # see _publish


def _nothing():
    return {"id": "", "scene": None, "report": None, "geometry": {}, "outdated": set(),
            "scales": {},   # {object name: scale of its mesh when it was checked}
            "names": {}}    # {object: the name it has in all of these}, for the checked meshes


_held = {**_nothing(), "ran_at": 0.0}
_past = {}   # {report_id of a panel list: its report, and what changed since}, for Ctrl+Z and redo


# --------------------------------------------------------------------------
# Asking
# --------------------------------------------------------------------------

def current(scene):
    """The report for this scene, or None when there isn't one (never checked, cleared,
    dropped by undo, or made in another scene)."""
    if _held["report"] is None or _held["scene"] != scene.name:
        return None
    return _held["report"]


def report_names(scene):
    """{object: its name in the report} for the meshes the last check looked at. After a rename
    that is the old name, until the next refresh."""
    return _held["names"] if current(scene) else {}


def watched(scene):
    """Names of the meshes the last check looked at (the ones Live keeps an eye on)."""
    return set(report_names(scene).values())


def outdated(scene):
    """Names of dense meshes that changed since they were checked, so their results are old."""
    return set(_held["outdated"]) if current(scene) else set()


def ran_at():
    """When the last full check finished (time.perf_counter)."""
    return _held["ran_at"]


def issue_rows(item):
    """[(object name, count)] for one issue in the panel list."""
    if not item.names:
        return []
    names = item.names.split(SEP)
    counts = [int(c) for c in item.counts.split(SEP)] if item.counts else [0] * len(names)
    return list(zip(names, counts))


# --------------------------------------------------------------------------
# Changing
# --------------------------------------------------------------------------

def run(context, scope=None, fixed=False):
    """Check the objects in scope (the panel's scope when None) and keep the result.
    fixed: Fix has just changed them."""
    state = context.scene.om3d_scene_prep
    if fixed:
        _forget_changes(context.scene)
    geometry = {}
    objects = _scope_objects(context, scope or state.scope)
    wm = context.window_manager
    wm.progress_begin(0, 100)   # a percentage at the mouse pointer
    try:
        rep = scene_checks.check_objects(objects, scene_checks.options_from_prefs(context),
                                         geometry_out=geometry, progress=wm.progress_update)
    finally:
        wm.progress_end()
    _held.update(scene=context.scene.name, report=rep, geometry=geometry, outdated=set(),
                 ran_at=time.perf_counter(), scales={},
                 names={o: o.name for o in objects if o.type == "MESH"})
    _remember_scales(objects)
    _publish(context, keep_time=False)
    return rep


def refresh_objects(context, objects, moved=()):
    """Re-check a few objects after an edit. Dense meshes skip the two slow checks and keep
    their last result, very dense ones skip every mesh check (see outdated()). `moved` are
    objects whose mesh is still the same. Only the object-level checks run again for them,
    unless they have a new scale: that decides which gaps and faces are too small.
    Returns False, and does nothing, when there is no report to update."""
    rep = current(context.scene)
    if rep is None:
        return False
    _follow_names(context.scene)
    opt = _quick_options(context)
    edited = {o.name for o in objects}
    objects = [*objects, *(o for o in moved if o.name not in edited and _rescaled(o))]
    edited = {o.name for o in objects}
    dense = [o for o in objects if o.type == "MESH"
             and len(o.data.polygons) > scene_checks.LIVE_MESH_LIMIT]
    _held["outdated"].update(o.name for o in dense)
    objects = [o for o in objects if o not in dense]
    moved = [o for o in moved if o.name not in edited] + dense
    if objects:
        scene_checks.refresh_objects(rep, objects, opt, _held["geometry"])
        _remember_scales(objects)
    if moved:
        scene_checks.refresh_objects(rep, moved, replace(opt, skip_mesh=True), _held["geometry"])
    if not edited and _says_the_same(context.scene.om3d_scene_prep, rep):
        return True     # they only moved, and the report is still right: for the undo steps before that too
    _publish(context, only_news=True)
    return True


def refresh_issue(context, key):
    """Re-run one check over the panel's scope. With no report yet, runs a full check."""
    rep = current(context.scene)
    if rep is None:
        run(context)
        return
    _follow_names(context.scene)
    scene_checks.refresh_issue(rep, key, _scope_objects(context),
                               scene_checks.options_from_prefs(context), _held["geometry"])
    _publish(context)


def after_fix(context, objects, old_names):
    """Bring the report up to date after a fix ran on `objects` (`old_names` are their names
    from before the fix, in the same order). Old names and deleted objects leave the report,
    the rest are re-checked, and so are the issues that depend on the whole scene."""
    rep = current(context.scene)
    if rep is None:
        run(context)
        return
    _forget_changes(context.scene)
    _follow_names(context.scene)
    geometry = _held["geometry"]
    opt = _quick_options(context)
    alive = [o for o in objects if _alive(o)]
    gone = [old for old, o in zip(old_names, objects) if not _alive(o) or o.name != old]
    scene_checks.forget(rep, geometry, gone)
    _held["outdated"].difference_update(old_names, [o.name for o in alive])
    meshes = [o for o in alive if o.type == "MESH"]
    if meshes:
        scene_checks.refresh_objects(rep, meshes, opt, geometry)
        _remember_scales(meshes)
    for key in scene_checks.SCENE_WIDE:
        scene_checks.refresh_issue(rep, key, _scope_objects(context), opt, geometry)
    _publish(context)


def drop():
    """Forget the report and take the highlight away. The panel list is left alone:
    it belongs to the scene, and after an undo it is already the right one."""
    _held.update(_nothing())
    overlay.clear()


def reset():
    """Forget the earlier reports too. For another file, or when the add-on is switched off."""
    _past.clear()
    drop()


def note_changes(scene, edited, moved):
    """Live noticed that these objects changed after the report was made (names in the report).
    An undo step from right after such a change has the list from before it."""
    past = _past.get(scene.om3d_scene_prep.report_id)
    if past is not None:
        past["edited"].update(edited)
        past["moved"].update(moved)


def rewind(scene):
    """After Ctrl+Z or redo: go on from the report that belongs to the panel list the scene has
    now, and highlight what it found. Returns (True when that is another report than before,
    names of the edited objects it doesn't know yet, names of the moved ones)."""
    past = _past.get(scene.om3d_scene_prep.report_id)
    if past is None or past["scene"] != scene.name:
        drop()
        return True, set(), set()
    another = past["id"] != _held["id"]
    now = {o.session_uid: o for o in scene.objects}
    # an object that is gone stays a number here, so the next refresh forgets it
    names = {now.get(uid, uid): name for uid, name in past["names"].items()}
    _held.update(_copy(past), names=names)
    overlay.show(scene, _held["geometry"])
    edited, moved = _noted(past)
    in_edit_mode = {names[o] for o in now.values() if o in names and o.mode != "OBJECT"}
    return another, edited | in_edit_mode, moved


def clear(state, full=False):
    """Empty the panel list (and with full, the fix log too) and drop the report."""
    clear_state(state, full)
    drop()


def clear_state(state, full=False):
    """Empty one scene's panel list without touching the report held in memory."""
    state.issues.clear()
    state.report_id = ""
    state.has_run = False
    state.summary = ""
    state.last_run = ""
    if full:
        state.fix_has_run = False
        state.fix_lines = state.fix_summary = state.fix_time = ""
        state.fix_was_preview = False


# --------------------------------------------------------------------------
# Inside
# --------------------------------------------------------------------------

def _alive(obj):
    try:
        return obj.name is not None
    except ReferenceError:
        return False


def _copy(held):
    """A copy that stays as it is when the report changes."""
    return {"id": held["id"], "scene": held["scene"], "report": copy.deepcopy(held["report"]),
            "geometry": {name: dict(found) for name, found in held["geometry"].items()},
            "outdated": set(held["outdated"]), "scales": dict(held["scales"])}


def _noted(past):
    """Names of what changed since the list of this report was written: the edited objects, and
    the ones that only moved."""
    return past["kept"][0] | past["edited"], past["kept"][1] | past["moved"]


def _forget_changes(scene):
    """What Live noticed was a fix at work. The undo step from before the fix has none of it."""
    note = _past.get(scene.om3d_scene_prep.report_id)
    if note is not None:
        note["edited"].clear()
        note["moved"].clear()


def _follow_names(scene):
    """What was found stays with an object that got another name, and goes when it was deleted."""
    here = set(scene.objects)
    old = _held["names"]
    gone = {name for o, name in old.items() if o not in here}
    renamed = {name: o.name for o, name in old.items() if o in here and o.name != name}
    if not gone and not renamed:
        return
    _held["names"] = {o: o.name for o in old if o in here}
    for total in ("objects_checked", "meshes_checked"):
        _held["report"][total] -= len(gone)
    scene_checks.forget(_held["report"], _held["geometry"], gone)
    scene_checks.rename(_held["report"], _held["geometry"], renamed)
    _held["outdated"] = {renamed.get(n, n) for n in _held["outdated"] - gone}
    _held["scales"] = {renamed.get(n, n): s for n, s in _held["scales"].items() if n not in gone}


def _remember_scales(objects):
    _held["scales"].update((o.name, mesh_checks.mesh_scale(o)) for o in objects if o.type == "MESH")


def _rescaled(obj):
    if obj.type != "MESH":
        return False
    now = mesh_checks.mesh_scale(obj)
    return abs(now - _held["scales"].get(obj.name, now)) > now * 1e-3


def _scope_objects(context, scope=None):
    turned_off.refresh(context)   # the size of an object decides which gaps in it count
    return scene_checks.gather_objects(context, scope or context.scene.om3d_scene_prep.scope)


def _quick_options(context):
    opt = scene_checks.options_from_prefs(context)
    opt.skip_heavy_over = scene_checks.LIVE_HEAVY_LIMIT
    return opt


def _publish(context, keep_time=True, only_news=False):
    """Copy the held report into the panel list and give the geometry to the highlight.
    only_news: for Live. In Edit Mode a list that says the same already stays as it is, because
    Blender 5.3 stores the whole scene again with the next step there when something wrote into it."""
    state = context.scene.om3d_scene_prep
    names = {o.session_uid: n for o, n in _held["names"].items()}
    old = _past.get(state.report_id)
    if (only_news and context.mode != "OBJECT" and old is not None
            and _says_the_same(state, _held["report"])):
        kept = _noted(old)      # there are undo steps with this list from before those changes
    else:
        kept = set(), set()
        _store(state, _held["report"], keep_time)
        state.report_id = _held["id"] = uuid.uuid4().hex
    _past[state.report_id] = {**_copy(_held), "names": names, "kept": kept,
                              "edited": set(), "moved": set()}
    # Each undo step has one list at most, but there are also reports no step has: Live can make one
    # after each Ctrl+Z, and when you hold still while you drag. Without room for those they would
    # push out the ones the steps further back still need.
    while len(_past) > context.preferences.edit.undo_steps + SPARE_REPORTS:
        del _past[next(iter(_past))]
    overlay.show(context.scene, _held["geometry"])


def _store(state, rep, keep_time):
    """The report as the panel's list, keeping each row's expand and eye toggles."""
    flags = {i.key: (i.expanded, i.show_in_viewport) for i in state.issues}
    state.issues.clear()
    for row in _rows(rep):
        item = state.issues.add()
        for name, value in row.items():
            setattr(item, name, value)
        if item.key in flags:
            item.expanded, item.show_in_viewport = flags[item.key]
    state.has_run = True
    for name, value in _totals(rep).items():
        setattr(state, name, value)
    if not keep_time:
        state.last_run = time.strftime("%H:%M:%S")


def _rows(rep):
    """What the panel's list has to say, one dict per issue."""
    rows = []
    for key, data in rep["issues"].items():
        if data["level"] == "FILE":
            names, counts = data["items"], [1] * len(data["items"])
        else:
            names = sorted(data["objects"])
            counts = [data["objects"][n] for n in names]
        rows.append({"key": key, "label": data["label"], "severity": data["severity"],
                     "level": data["level"], "count": sum(counts),
                     "object_count": 0 if data["level"] == "FILE" else len(names),
                     "names": SEP.join(names), "counts": SEP.join(map(str, counts))})
    return rows


def _totals(rep):
    return {"objects_checked": rep["objects_checked"], "meshes_checked": rep["meshes_checked"],
            "summary": scene_checks.summary_line(rep)}


def _says_the_same(state, rep):
    rows, totals = _rows(rep), _totals(rep)
    return (state.report_id == _held["id"] and len(rows) == len(state.issues)
            and all(getattr(state, name) == value for name, value in totals.items())
            and all(getattr(item, name) == value
                    for item, row in zip(state.issues, rows) for name, value in row.items()))
