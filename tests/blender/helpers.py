# SPDX-License-Identifier: GPL-3.0-or-later
"""Scenes and measurements shared by the Blender tests. Every test starts from an empty file."""
import math
import os
import shutil
import tempfile
import unittest

import bmesh
import bpy
from mathutils import Vector, kdtree

from om3d_asset_prep import export
from om3d_asset_prep import export_ops
from om3d_asset_prep import live


def prefs():
    return bpy.context.preferences.addons["om3d_asset_prep"].preferences


def add_object(name, data, col=None):
    obj = bpy.data.objects.new(name, data)
    (col or bpy.context.scene.collection).objects.link(obj)
    return obj


def add_collection(name, parent=None):
    col = bpy.data.collections.new(name)
    (parent or bpy.context.scene.collection).children.link(col)
    return col


def bm_object(name, build, loc=(0, 0, 0), col=None):
    """Object whose mesh is made by build(bm), with a UV map."""
    bm = bmesh.new()
    build(bm)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    uv = me.uv_layers.new(name="UVMap")
    for i, corner in enumerate(uv.uv):
        corner.vector = ((i % 97) / 97, (i // 97) / 97)
    obj = add_object(name, me, col)
    obj.location = loc
    return obj


def cube(name, loc=(0, 0, 0), size=1.0, col=None):
    return bm_object(name, lambda bm: bmesh.ops.create_cube(bm, size=size), loc, col)


def update():
    bpy.context.view_layer.update()


def ctrl_p(child, parent):
    """Parent it like Ctrl+P > Object: a parent inverse keeps the child as it is."""
    for obj in bpy.context.scene.objects:
        obj.select_set(obj in (child, parent))
    bpy.context.view_layer.objects.active = parent
    bpy.ops.object.parent_set(type="OBJECT")
    return child


def world_verts(obj):
    """World-space verts with modifiers applied."""
    update()
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    out = [obj.matrix_world @ v.co for v in me.vertices]
    ev.to_mesh_clear()
    return out


def max_move(before, after):
    """Farthest any vert moved. The two lists must match in length and order."""
    if len(before) != len(after):
        return float("inf")
    return max((a - b).length for a, b in zip(before, after))


def import_fbx(path):
    """{name: object} of the meshes in an FBX file, with a scene emptied first so the names fit."""
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    bpy.ops.import_scene.fbx(filepath=path)
    update()
    return {o.name: o for o in bpy.data.objects if o.type == "MESH"}


def empty_scene(test):
    """Start over with an empty file."""
    bpy.ops.wm.read_homefile(use_factory_startup=True, use_empty=True)
    test.scene = bpy.context.scene
    test.prep = test.scene.om3d_scene_prep


def forget_live():
    """What Live has noted so far doesn't count."""
    live._dirty.clear()
    live._moved.clear()
    live._undo.clear()
    if bpy.app.timers.is_registered(live._refresh):
        bpy.app.timers.unregister(live._refresh)


since_4_5 = unittest.skipIf(bpy.app.version < (4, 5, 0), "not in older Blender versions")


class SceneTest(unittest.TestCase):
    def setUp(self):
        empty_scene(self)
        self.folder = tempfile.mkdtemp(prefix="om3d_asset_prep_")
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)

    def convention(self, **settings):
        """Change the naming convention in the add-on preferences, for this test only."""
        p = prefs()
        for key, value in settings.items():
            self.assertIn(key, p.bl_rna.properties)
            setattr(p, key, value)
            self.addCleanup(p.property_unset, key)

    def fix(self, **settings):
        """Run Fix like the panel does. Settings are the panel's own (fix_transforms...)."""
        for key, value in settings.items():
            self.assertIn(key, self.prep.bl_rna.properties)   # setattr takes any name
            setattr(self.prep, key, value)
        bpy.ops.om3d.scene_prep_fix()
        update()
        return self.prep.fix_lines

    def fix_only(self, **settings):
        """Fix with nothing ticked except these settings."""
        for key in self.prep.bl_rna.properties.keys():
            if key.startswith("fix_") and self.prep.bl_rna.properties[key].type == "BOOLEAN":
                setattr(self.prep, key, False)
        return self.fix(**settings)

    def export(self, preset="UNREAL", dry_run=False, preset_settings=None, **settings):
        """Run Batch Export over the whole scene. Returns the panel's result lines."""
        for key in export.PRESET_KEYS:
            export_ops._load_defaults(getattr(prefs(), "preset_" + key.lower()), key)
        for key, value in (preset_settings or {}).items():
            setattr(getattr(prefs(), "preset_" + preset.lower()), key, value)
        st = self.scene.om3d_export
        st.root, st.preset, st.scope = self.folder, preset, "ALL"
        for key, value in settings.items():
            self.assertIn(key, st.bl_rna.properties)
            setattr(st, key, value)
        update()
        try:
            bpy.ops.om3d.export_batch(dry_run=dry_run)
        except RuntimeError:   # scripts get a reported error as an exception
            pass
        return st.lines.split("\n")

    def files(self):
        """Paths of the FBX files written, relative to the export folder, with / between."""
        out = []
        for root, _dirs, names in os.walk(self.folder):
            out += [os.path.relpath(os.path.join(root, n), self.folder).replace("\\", "/")
                    for n in names if n.endswith(".fbx")]
        return sorted(out)

    def path(self, rel):
        return os.path.join(self.folder, rel)

    def look(self, obj):
        """What the object looks like: verts in the object's space, and its number of faces."""
        update()
        ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = ev.to_mesh()
        out = [v.co.copy() for v in me.vertices], len(me.polygons)
        ev.to_mesh_clear()
        return out

    def assertSameLook(self, before, after):
        """Same verts, in any order: a Boolean can number them another way."""
        (a, faces_a), (b, faces_b) = before, after
        self.assertEqual((len(a), faces_a), (len(b), faces_b))
        for here, there in ((a, b), (b, a)):
            tree = kdtree.KDTree(len(there))
            for i, co in enumerate(there):
                tree.insert(co, i)
            tree.balance()
            self.assertLess(max(tree.find(co)[2] for co in here), 1e-4)


# --------------------------------------------------------------------------
# Corner normals
# --------------------------------------------------------------------------

def rounded_box(name, **kw):
    """Beveled box, smooth shaded: its shading depends on custom or weighted normals."""
    def build(bm):
        bmesh.ops.create_cube(bm, size=1)
        bmesh.ops.scale(bm, vec=(2, 1, 0.6), verts=bm.verts)
        bmesh.ops.bevel(bm, geom=bm.edges[:] + bm.verts[:], offset=0.08, segments=2,
                        profile=0.5, affect="EDGES")
    obj = bm_object(name, build, **kw)
    obj.data.shade_smooth()
    return obj


def add_weighted_normals(obj):
    obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL").keep_sharp = True


def store_weighted_normals(obj):
    """Weighted normals as custom normals on the mesh itself, like an imported FBX has."""
    add_weighted_normals(obj)
    update()
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    normals = [tuple(n.vector) for n in ev.to_mesh().corner_normals]
    ev.to_mesh_clear()
    obj.modifiers.clear()
    obj.data.normals_split_custom_set(normals)


PICKED_IN = ("INPUT", "NODE", "VALUE_NODE", "NESTED")
if not hasattr(bpy.types, "GeometryNodeInputObject"):   # Blender 4.2
    PICKED_IN = ("INPUT", "NODE", "NESTED")


def join_in_nodes(obj, source, where="INPUT", space="ORIGINAL", reset_children=False):
    """Give obj a Geometry Nodes modifier that adds the geometry of source, an object or a
    collection. where says in which place source is picked: a field of the modifier (INPUT), the
    Info node (NODE), an Object or Collection node that is connected to it (VALUE_NODE), or an
    Info node in a group inside the node group (NESTED)."""
    kind = "Object" if isinstance(source, bpy.types.Object) else "Collection"

    def new_group(name, *inputs):
        group = bpy.data.node_groups.new(name, "GeometryNodeTree")
        ids = [group.interface.new_socket(i, in_out="INPUT", socket_type=f"NodeSocket{i}").identifier
               for i in inputs]
        group.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
        return group, ids

    def link(group, *nodes):
        """Connect the first output of each node to the first input of the next one."""
        nodes = [group.nodes.new(n) if isinstance(n, str) else n for n in nodes]
        for a, b in zip(nodes, nodes[1:]):
            group.links.new(a.outputs[0], b.inputs[0])
        return nodes

    def info_node(group):
        node = group.nodes.new(f"GeometryNode{kind}Info")
        node.transform_space = space
        if reset_children:   # what scattering with random picks uses
            node.inputs["Separate Children"].default_value = True
            node.inputs["Reset Children"].default_value = True
        if where == "VALUE_NODE":
            value = group.nodes.new(f"GeometryNodeInput{kind}")
            setattr(value, kind.lower(), source)
            group.links.new(value.outputs[0], node.inputs[kind])
        elif where != "INPUT":
            node.inputs[kind].default_value = source
        return node

    main, ids = new_group("Join", "Geometry", *[kind] * (where == "INPUT"))
    start, join, _end = link(main, "NodeGroupInput", "GeometryNodeJoinGeometry", "NodeGroupOutput")
    if where == "NESTED":
        inner, _ids = new_group("Pick")
        info = info_node(inner)
        inner.links.new(info.outputs["Geometry" if kind == "Object" else "Instances"],
                        inner.nodes.new("NodeGroupOutput").inputs[0])
        extra = main.nodes.new("GeometryNodeGroup")
        extra.node_tree = inner
        extra = extra.outputs[0]
    else:
        info = info_node(main)
        extra = info.outputs["Geometry" if kind == "Object" else "Instances"]
        if where == "INPUT":
            main.links.new(start.outputs[1], info.inputs[kind])
    real = main.nodes.new("GeometryNodeRealizeInstances")
    main.links.new(extra, real.inputs[0])
    main.links.new(real.outputs[0], join.inputs[0])
    mod = obj.modifiers.new("Join", "NODES")
    mod.node_group = main
    if where == "INPUT":
        if hasattr(mod, "properties"):   # as in Blender 5.2
            getattr(mod.properties.inputs, ids[1]).value = source
        else:
            mod[ids[1]] = source
    obj.update_tag()
    return mod


def corners(obj):
    """[(position, uv, normal)] in world space, one per face corner, modifiers applied."""
    update()
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    mw = obj.matrix_world
    turn = mw.to_3x3().inverted().transposed()
    uv = me.uv_layers[0].uv
    out = [(mw @ me.vertices[loop.vertex_index].co, uv[i].vector.copy(),
            (turn @ me.corner_normals[i].vector).normalized())
           for i, loop in enumerate(me.loops)]
    ev.to_mesh_clear()
    return out


def normal_error(before, after):
    """Largest angle in degrees between matching corners (same position and UV)."""
    tree = kdtree.KDTree(len(after))
    for i, (co, uv, _n) in enumerate(after):
        tree.insert(co + Vector((uv.x, uv.y, 0)) * 0.01, i)
    tree.balance()
    worst = 0.0
    for co, uv, n in before:
        _co, i, dist = tree.find(co + Vector((uv.x, uv.y, 0)) * 0.01)
        assert dist < 1e-3, "a corner is missing after the export"
        worst = max(worst, math.degrees(n.angle(after[i][2], math.pi)))
    return worst
