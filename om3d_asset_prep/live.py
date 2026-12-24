# SPDX-License-Identifier: GPL-3.0-or-later
"""Live refresh (xView style): re-check objects you edit, after a short pause.

Only objects from the last check are watched. Paused while Retopo Draw runs,
since reading an edit mesh from Python would disturb its held BMesh.
"""
import time
from contextlib import contextmanager

import bpy
from bpy.app.handlers import persistent

from . import report as check_report
from . import scene_checks

DELAY = 0.35

# Both hold the names from the report, which stay the same while you rename objects.
_dirty = set()   # objects whose mesh changed: every check runs again
_moved = set()   # objects that only moved, got another name or are gone: no mesh checks
_last_change = [0.0]
_paused = [False]
_undo = {}       # for the updates that follow a Ctrl+Z or redo, see _on_undo_redo


@contextmanager
def paused():
    """Nothing in here counts as an edit. For the exports: their copies carry the names of the
    objects they stand for, so every exported object would look changed."""
    _paused[0] = True
    try:
        yield
    finally:
        _paused[0] = False


@persistent
def _on_depsgraph(scene, depsgraph):
    state = getattr(scene, "om3d_scene_prep", None)
    if (_paused[0] or state is None or not state.has_run or not state.live_update
            or check_report.current(scene) is None):
        return
    undo = False
    layer = (scene.name, depsgraph.view_layer.name)
    if _undo and layer not in _undo["seen"]:    # its first update after the undo
        _undo["seen"].add(layer)
        if _undo["list_came_back"]:
            return
        # In Object Mode Blender says of every mesh now that its geometry changed. The ones that
        # did change have the transform flag too.
        undo = True
    names = check_report.report_names(scene)
    edited, moved, meshes = set(), set(), set()
    for u in depsgraph.updates:
        idb = u.id.original if u.id else None
        if isinstance(idb, bpy.types.Object):
            name = names.get(idb)
            if name is not None and u.is_updated_geometry and not undo:
                edited.add(name)
            elif name is not None and (u.is_updated_transform or idb.name != name):
                moved.add(name)
        elif isinstance(idb, bpy.types.Mesh) and u.is_updated_geometry:
            if u.is_updated_transform or not undo:
                meshes.add(idb)
        elif isinstance(idb, bpy.types.Scene) and u.is_updated_geometry:
            here = set(scene.objects)   # objects came or went
            moved.update(name for obj, name in names.items() if obj not in here)
    if meshes:  # one pass over the scene, however many meshes changed
        for obj in scene.objects:
            if obj.type == "MESH" and obj.data in meshes and obj in names:
                edited.add(names[obj])
    if edited or moved:
        check_report.note_changes(scene, edited, moved)
        _check_soon(edited, moved)


@persistent
def _on_undo_redo(scene, _depsgraph=None):
    """Go on from the report that belongs to the list the scene has now. When that list came back
    with the undo step, its report knows what to check again, so a big scene isn't checked all
    over after Ctrl+Z on Fix. Blender leaves the list alone when it is the same in both steps,
    and in Edit Mode. Then the update that follows tells what the undo changed."""
    another, edited, moved = check_report.rewind(scene)
    _dirty.clear()
    _moved.clear()
    if scene.om3d_scene_prep.live_update and (edited or moved):
        _check_soon(edited, moved)
    _undo.update(list_came_back=another, seen=set(), turns=2)
    if not bpy.app.timers.is_registered(_undo_is_over):
        bpy.app.timers.register(_undo_is_over, persistent=True)


def _undo_is_over():
    """Later updates are edits again. The first turn of Blender's main loop runs its timers
    before it sends the update of the undo."""
    _undo["turns"] -= 1
    if _undo["turns"]:
        return 0.0
    _undo.clear()
    return None


def _check_soon(edited, moved):
    _dirty.update(edited)
    _moved.update(moved)
    _last_change[0] = time.perf_counter()
    # ask Blender, not a flag: a file load drops pending timers without telling us
    if not bpy.app.timers.is_registered(_refresh):
        bpy.app.timers.register(_refresh, first_interval=DELAY)


def _refresh():
    wait = DELAY - (time.perf_counter() - _last_change[0])
    if wait > 0.02:
        return wait  # still editing, wait for a pause
    if scene_checks.topo_draw_running() or _last_change[0] <= check_report.ran_at():
        _dirty.clear()   # the second case: Fix or Check Scene has just checked everything
        _moved.clear()
        return None
    context = bpy.context
    scene = context.scene
    state = getattr(scene, "om3d_scene_prep", None)
    if state is None or check_report.current(scene) is None:
        _dirty.clear()
        _moved.clear()
        return None
    if not _dirty and not _moved:
        return None
    names = check_report.report_names(scene)
    objs, moved = [], []
    for obj in scene.objects:
        name = names.get(obj)
        if name in _dirty:
            objs.append(obj)
        elif name in _moved:
            moved.append(obj)
    _dirty.clear()
    _moved.clear()
    try:
        check_report.refresh_objects(context, objs, moved)
    except Exception as exc:
        print("OM3D Asset Prep: live refresh failed:", exc)
    return None


def _handlers():
    on = bpy.app.handlers
    return ((on.depsgraph_update_post, _on_depsgraph), (on.undo_post, _on_undo_redo),
            (on.redo_post, _on_undo_redo))


def register():
    for handlers, function in _handlers():
        if function not in handlers:
            handlers.append(function)


def unregister():
    for handlers, function in _handlers():
        if function in handlers:
            handlers.remove(function)
    for timer in (_refresh, _undo_is_over):
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)
    _undo.clear()
    _dirty.clear()
    _moved.clear()
