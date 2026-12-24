# SPDX-License-Identifier: GPL-3.0-or-later
"""Live refresh (xView style): re-check objects you edit, after a short pause.

Only objects from the last check are watched. Paused while Retopo Draw runs,
since reading an edit mesh from Python would disturb its held BMesh.
"""
import time

import bpy
from bpy.app.handlers import persistent

from . import report as check_report
from . import scene_checks

DELAY = 0.35

_dirty = set()   # objects whose mesh changed: every check runs again
_moved = set()   # objects that only moved: the object-level checks run again
_last_change = [0.0]


@persistent
def _on_depsgraph(scene, depsgraph):
    state = getattr(scene, "om3d_scene_prep", None)
    if (state is None or not state.has_run or not state.live_update
            or check_report.current(scene) is None):
        return
    watched = check_report.watched(scene)
    hit = False
    meshes = set()
    for u in depsgraph.updates:
        idb = u.id.original if u.id else None
        if isinstance(idb, bpy.types.Object):
            if idb.name in watched and u.is_updated_geometry:
                _dirty.add(idb.name)
                hit = True
            elif idb.name in watched and u.is_updated_transform:
                _moved.add(idb.name)
                hit = True
        elif isinstance(idb, bpy.types.Mesh) and u.is_updated_geometry:
            meshes.add(idb)
    if meshes:  # one pass over the scene, however many meshes changed
        for obj in scene.objects:
            if obj.type == "MESH" and obj.data in meshes and obj.name in watched:
                _dirty.add(obj.name)
                hit = True
    if hit:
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
    objs = [scene.objects[n] for n in _dirty if n in scene.objects]
    moved = [scene.objects[n] for n in _moved - _dirty if n in scene.objects]
    _dirty.clear()
    _moved.clear()
    if not objs and not moved:
        return None
    try:
        check_report.refresh_objects(context, objs, moved)
    except Exception as exc:
        print("OM3D Asset Prep: live refresh failed:", exc)
    return None


def register():
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)


def unregister():
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    if bpy.app.timers.is_registered(_refresh):
        bpy.app.timers.unregister(_refresh)
    _dirty.clear()
    _moved.clear()
