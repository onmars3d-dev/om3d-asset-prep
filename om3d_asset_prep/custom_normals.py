# SPDX-License-Identifier: GPL-3.0-or-later
"""Carry normals through a mesh change.

Blender works normals out from the faces, and stores custom ones (imported, hand-set or from
Weighted Normal) relative to the mesh around each corner. So mirroring, stretching or
triangulating a mesh quietly changes where they point. hold() writes the directions down per
face corner before the change; put_back() sets them again after it.
"""
import bpy
import numpy as np

_HELD = "om3d_held_normal"
_CUSTOM = "custom_normal"   # where Blender keeps them

# Since 4.5 custom normals can be plain vectors. Those are exact and quick to set. The other
# kind takes seconds and a lot of memory on a dense mesh.
PLAIN = bpy.app.version >= (4, 5, 0)


def hold(me, matrix, for_file=False):
    """Remember the custom normals of `me` as they should be once `matrix` is applied to it.
    Does nothing on a mesh without custom normals. for_file, for a copy that is only written to
    a file, remembers the ones Blender worked out too (not before Blender 4.5)."""
    if not (me.has_custom_normals or for_file and PLAIN):
        return
    n = np.empty(len(me.loops) * 3, np.float32)
    me.corner_normals.foreach_get("vector", n)
    # normals transform by the inverse transpose; these are row vectors, so just the inverse
    n = n.reshape(-1, 3) @ np.array(matrix.to_3x3().inverted_safe(), np.float32)
    held = me.attributes.new(_HELD, "FLOAT_VECTOR", "CORNER")
    held.data.foreach_set("vector", n.ravel())


def put_back(me, for_file=False):
    """Set the normals hold() remembered. Does nothing when there are none."""
    held = me.attributes.get(_HELD)
    if held is None:
        return
    n = np.empty(len(me.loops) * 3, np.float32)
    held.data.foreach_get("vector", n)
    me.attributes.remove(held)
    n = n.reshape(-1, 3)
    size = np.linalg.norm(n, axis=1, keepdims=True)
    size[size == 0.0] = 1.0  # a zero normal means "use the automatic one"
    n /= size
    if for_file and PLAIN:
        old = me.attributes.get(_CUSTOM)
        if old is not None:
            me.attributes.remove(old)
        me.attributes.new(_CUSTOM, "FLOAT_VECTOR", "CORNER").data.foreach_set("vector", n.ravel())
        me.update()
    else:   # the kind Blender's own tools work with
        me.normals_split_custom_set(n.tolist())
