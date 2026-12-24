# SPDX-License-Identifier: GPL-3.0-or-later
"""What decides where an object is, and which objects depend on that. Fix and Explode both
change locations, and both have to know when that would not do what it seems to."""
import bpy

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


def node_inputs(modifier):
    """The values set on a Geometry Nodes modifier's own inputs."""
    if modifier.type != "NODES" or modifier.node_group is None:
        return []
    ids = [i.identifier for i in modifier.node_group.interface.items_tree
           if i.item_type == "SOCKET" and i.in_out == "INPUT"]
    if hasattr(modifier, "properties"):   # as in Blender 5.2; 4.5 has custom properties instead
        inputs = modifier.properties.inputs
        return [getattr(getattr(inputs, i, None), "value", None) for i in ids]
    return [modifier.get(i) for i in ids]


def pointers(owner):
    """What the fields of a modifier or constraint point at (a mirror object, a target...)."""
    values = [getattr(owner, p.identifier, None) for p in owner.bl_rna.properties
              if p.type == "POINTER" and p.identifier != "rna_type"]
    values += [getattr(t, "target", None) for t in getattr(owner, "targets", ())]
    return values + (node_inputs(owner) if isinstance(owner, bpy.types.Modifier) else [])


def _objects(values):
    """The objects in a list of values, also the ones in a collection."""
    out = {v for v in values if isinstance(v, bpy.types.Object)}
    return out.union(*(v.all_objects for v in values if isinstance(v, bpy.types.Collection)))


def _is_on(modifier):
    return modifier.show_viewport or modifier.show_render


def cutters(obj):
    """The objects that Boolean modifiers use on obj."""
    return _objects([m.object if m.operand_type == "OBJECT" else m.collection
                     for m in obj.modifiers if m.type == "BOOLEAN" and _is_on(m)])


def shapers(obj):
    """The objects that shape obj from where they are: cutters, mirror objects, armatures and
    whatever else its modifiers use."""
    return cutters(obj).union(*(_objects(pointers(m)) for m in obj.modifiers
                                if m.type != "BOOLEAN" and _is_on(m))) - {obj}


def dependents():
    """{object: the objects that would notice if it moved}: the ones it shapes, its children,
    and the ones with a constraint on it."""
    out = {}
    for o in bpy.data.objects:
        needs = shapers(o).union(*(_objects(pointers(c)) for c in o.constraints))
        for other in needs | ({o.parent} if o.parent else set()):
            out.setdefault(other, set()).add(o)
    return out
