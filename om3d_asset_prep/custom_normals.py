# SPDX-License-Identifier: GPL-3.0-or-later
"""Carry custom normals (imported, hand-set or from Weighted Normal) through a mesh change.

Blender stores custom normals relative to the mesh around each corner, so mirroring,
stretching or triangulating the mesh quietly changes where they point. hold() writes the
directions down per face corner before the change; put_back() sets them again after it.
"""
import numpy as np

_HELD = "om3d_held_normal"


def hold(me, matrix):
    """Remember the custom normals of `me` as they should be once `matrix` is applied to it.
    Does nothing on a mesh without custom normals."""
    if not me.has_custom_normals:
        return
    n = np.empty(len(me.loops) * 3, np.float32)
    me.corner_normals.foreach_get("vector", n)
    # normals transform by the inverse transpose; these are row vectors, so just the inverse
    n = n.reshape(-1, 3) @ np.array(matrix.to_3x3().inverted_safe(), np.float32)
    held = me.attributes.new(_HELD, "FLOAT_VECTOR", "CORNER")
    held.data.foreach_set("vector", n.ravel())


def put_back(me):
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
    me.normals_split_custom_set((n / size).tolist())
