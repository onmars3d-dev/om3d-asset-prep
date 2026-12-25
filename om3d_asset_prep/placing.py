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


def group_empties(objects):
    """The empties that group objects: those in the list with children, and the parents of what
    is in the list. An empty on a bone isn't there to group: it carries its children along with
    the rig."""
    out = {o for o in objects if o.type == "EMPTY" and o.children}
    out |= {o.parent for o in objects if o.parent is not None and o.parent.type == "EMPTY"}
    return {e for e in out if e.parent is None or e.parent_type != "BONE"}


def constrained(obj):
    return any(not c.mute and c.influence > 0 for c in obj.constraints)


def flat(matrix):
    """True when a matrix squashes everything onto a plane, line or point (a scale of 0),
    so it can't be undone or applied without destroying the mesh."""
    m = matrix.to_3x3()
    x, y, z = (c.length for c in m.col)
    return min(x, y, z) < 1e-8 or abs(m.determinant()) < x * y * z * 1e-6


def _node_inputs(modifier):
    """The values set on a Geometry Nodes modifier's own inputs."""
    ids = [i.identifier for i in modifier.node_group.interface.items_tree
           if i.item_type == "SOCKET" and i.in_out == "INPUT"]
    if hasattr(modifier, "properties"):   # as in Blender 5.2; 4.5 has custom properties instead
        inputs = modifier.properties.inputs
        return [getattr(getattr(inputs, i, None), "value", None) for i in ids]
    return [modifier.get(i) for i in ids]


def _in_nodes(group, seen):
    """The objects and collections picked in the nodes of a group, and in the groups inside it."""
    if group not in seen:
        seen[group] = found = []
        for node in group.nodes:
            found += [getattr(node, "object", None), getattr(node, "collection", None)]
            found += [s.default_value for s in node.inputs
                      if s.type in {"OBJECT", "COLLECTION"} and not s.is_linked]
            if node.type == "GROUP" and node.node_tree is not None:
                found += _in_nodes(node.node_tree, seen)
    return seen[group]


def used_objects(owner, seen):
    """The objects that a modifier or constraint uses: mirror objects, targets, what Geometry
    Nodes picks and so on, also through a collection. seen is a dict to pass to every call in a
    loop, so a node group that many objects share is read once."""
    values = [getattr(owner, p.identifier, None) for p in owner.bl_rna.properties
              if p.type == "POINTER" and p.identifier != "rna_type"]
    values += [getattr(t, "target", None) for t in getattr(owner, "targets", ())]
    if getattr(owner, "node_group", None) is not None:
        values += _node_inputs(owner) + _in_nodes(owner.node_group, seen)
    return _objects(values)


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


def shapers():
    """{object: the objects that shape it from where they are}, for the whole file: cutters,
    mirror objects, armatures and whatever else its modifiers use."""
    seen = {}
    return {o: cutters(o).union(*(used_objects(m, seen) for m in o.modifiers
                                  if m.type != "BOOLEAN" and _is_on(m))) - {o}
            for o in bpy.data.objects}


def dependents(shaped_by):
    """{object: the objects that would notice if it moved}: the ones it shapes, its children,
    and the ones with a constraint on it. shaped_by comes from shapers()."""
    out = {}
    for o, needs in shaped_by.items():
        for other in needs.union(*(used_objects(c, {}) for c in o.constraints),
                                 [o.parent] if o.parent else []):
            out.setdefault(other, set()).add(o)
    return out
