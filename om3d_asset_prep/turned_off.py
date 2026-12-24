# SPDX-License-Identifier: GPL-3.0-or-later
"""Objects that are disabled in viewports or in an excluded collection.

Blender skips them when it works out the scene, so their matrix_world goes stale: after
opening a file it is just the world origin, and it stays behind when a parent moves.
The same goes for an object that is only in another scene.
"""
import bpy

REASON = "disabled in viewports or in an excluded collection"


def refresh(context):
    """Bring matrix_world up to date for every turned-off object in the file. Call it before
    reading or writing world positions. Returns the objects whose place can't be worked out,
    because a constraint, a bone or a vertex decides it."""
    depsgraph = context.evaluated_depsgraph_get()
    done, lost = set(), set()

    def place(obj):
        if obj in done:
            return
        done.add(obj)
        if obj.evaluated_get(depsgraph).is_evaluated:
            return
        world = obj.matrix_basis.copy()
        parent = obj.parent
        if parent is not None:
            place(parent)
            world = parent.matrix_world @ obj.matrix_parent_inverse @ world
        if (parent in lost or any(not c.mute for c in obj.constraints)
                or (parent is not None and obj.parent_type not in {"OBJECT", "ARMATURE"})):
            lost.add(obj)
        elif world != obj.matrix_world:
            _set_matrix_world_only(obj, world)

    for obj in bpy.data.objects:
        place(obj)
    return lost


def _set_matrix_world_only(obj, world):
    """Setting matrix_world also rewrites location, rotation and scale: put those back."""
    names = ("location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale")
    values = [tuple(getattr(obj, n)) for n in names]
    obj.matrix_world = world
    for n, v in zip(names, values):
        setattr(obj, n, v)
