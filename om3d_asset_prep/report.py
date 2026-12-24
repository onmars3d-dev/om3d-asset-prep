# SPDX-License-Identifier: GPL-3.0-or-later
"""The check report: the result of the last Check Scene, and everything that keeps it current.

Check, Live, the per-issue Refresh and Fix buttons and Batch Export all go through here.
The module holds the report and the highlight geometry for one scene, and after every
change it does the two follow-ups itself: copy the report into the panel's list
(scene properties) and hand the geometry to the viewport highlight.

The report is memory only. It is dropped when another file is opened and on undo / redo,
because Ctrl+Z rewinds the scene and the panel list but can't rewind this module.
"""
import time
from dataclasses import replace

import bpy
from bpy.app.handlers import persistent

from . import mesh_checks
from . import overlay
from . import scene_checks
from . import turned_off

SEP = "\n"

_held = {"scene": None, "report": None, "geometry": {}, "outdated": set(), "ran_at": 0.0,
         "scales": {}}   # {object name: scale of its mesh when it was checked}


# --------------------------------------------------------------------------
# Asking
# --------------------------------------------------------------------------

def current(scene):
    """The report for this scene, or None when there isn't one (never checked, cleared,
    dropped by undo, or made in another scene)."""
    if _held["report"] is None or _held["scene"] != scene.name:
        return None
    return _held["report"]


def watched(scene):
    """Names of the meshes the last check looked at (the ones Live keeps an eye on)."""
    rep = current(scene)
    return set(rep["checked"]) if rep else set()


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

def run(context, scope=None):
    """Check the objects in scope (the panel's scope when None) and keep the result."""
    state = context.scene.om3d_scene_prep
    geometry = {}
    wm = context.window_manager
    wm.progress_begin(0, 100)   # a percentage at the mouse pointer
    try:
        rep = scene_checks.check_objects(
            _scope_objects(context, scope or state.scope),
            scene_checks.options_from_prefs(context), geometry_out=geometry,
            progress=wm.progress_update)
    finally:
        wm.progress_end()
    _held.update(scene=context.scene.name, report=rep, geometry=geometry, outdated=set(),
                 ran_at=time.perf_counter(), scales={})
    _remember_scales(context.scene.objects[n] for n in rep["checked"])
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
    _publish(context)
    return True


def refresh_issue(context, key):
    """Re-run one check over the panel's scope. With no report yet, runs a full check."""
    rep = current(context.scene)
    if rep is None:
        run(context)
        return
    scene_checks.refresh_issue(rep, key, _scope_objects(context),
                               scene_checks.options_from_prefs(context), _held["geometry"])
    _publish(context)


def after_fix(context, objects, old_names):
    """Bring the report up to date after a fix ran on `objects` (`old_names` are their names
    from before the fix, in the same order). Renamed and deleted objects leave the report,
    the rest are re-checked, and so are the issues that depend on the whole scene."""
    rep = current(context.scene)
    if rep is None:
        run(context)
        return
    geometry = _held["geometry"]
    opt = _quick_options(context)
    alive = [o for o in objects if _alive(o)]
    gone = [old for old, o in zip(old_names, objects) if not _alive(o) or o.name != old]
    scene_checks.forget(rep, geometry, gone)
    _held["outdated"].difference_update(old_names)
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
    _held.update(scene=None, report=None, geometry={}, outdated=set())
    overlay.clear()


def clear(state, full=False):
    """Empty the panel list (and with full, the fix log too) and drop the report."""
    clear_state(state, full)
    drop()


def clear_state(state, full=False):
    """Empty one scene's panel list without touching the report held in memory."""
    state.issues.clear()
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


def _publish(context, keep_time=True):
    """Copy the held report into the panel list and give the geometry to the highlight."""
    _store(context.scene.om3d_scene_prep, _held["report"], keep_time)
    overlay.show(context.scene, _held["geometry"])


def _store(state, rep, keep_time):
    """The report as the panel's list, keeping each row's expand and eye toggles."""
    flags = {i.key: (i.expanded, i.show_in_viewport) for i in state.issues}
    state.issues.clear()
    for key, data in rep["issues"].items():
        item = state.issues.add()
        item.key = key
        item.label = data["label"]
        item.severity = data["severity"]
        item.level = data["level"]
        if key in flags:
            item.expanded, item.show_in_viewport = flags[key]
        if data["level"] == "FILE":
            item.object_count = 0
            item.count = len(data["items"])
            item.names = SEP.join(data["items"])
            item.counts = SEP.join("1" for _ in data["items"])
        else:
            names = sorted(data["objects"])
            item.object_count = len(names)
            item.count = sum(data["objects"].values())
            item.names = SEP.join(names)
            item.counts = SEP.join(str(data["objects"][n]) for n in names)
    state.has_run = True
    state.objects_checked = rep["objects_checked"]
    state.meshes_checked = rep["meshes_checked"]
    state.summary = scene_checks.summary_line(rep)
    if not keep_time:
        state.last_run = time.strftime("%H:%M:%S")


@persistent
def _on_undo_redo(_scene, _depsgraph=None):
    drop()


def register():
    for handlers in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_undo_redo not in handlers:
            handlers.append(_on_undo_redo)


def unregister():
    for handlers in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_undo_redo in handlers:
            handlers.remove(_on_undo_redo)
    _held.update(scene=None, report=None, geometry={}, outdated=set())
