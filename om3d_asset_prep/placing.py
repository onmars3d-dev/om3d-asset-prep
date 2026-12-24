# SPDX-License-Identifier: GPL-3.0-or-later
"""What decides where an object is. Fix and Explode both change locations, and both have to
know when that would not do what it seems to."""

FLAT = "scale is 0 on one axis, here or on a parent"


def depth(obj):
    """How many parents obj has above it."""
    d, p = 0, obj.parent
    while p is not None:
        d += 1
        p = p.parent
    return d


def constrained(obj):
    return any(not c.mute and c.influence > 0 for c in obj.constraints)


def flat(matrix):
    """True when a matrix squashes everything onto a plane, line or point (a scale of 0),
    so it can't be undone or applied without destroying the mesh."""
    m = matrix.to_3x3()
    x, y, z = (c.length for c in m.col)
    return min(x, y, z) < 1e-8 or abs(m.determinant()) < x * y * z * 1e-6
