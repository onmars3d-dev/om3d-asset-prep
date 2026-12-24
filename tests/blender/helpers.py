# SPDX-License-Identifier: GPL-3.0-or-later
"""Scenes and measurements shared by the Blender tests. Every test starts from an empty file."""
import os
import shutil
import tempfile
import unittest

import bmesh
import bpy
from mathutils import Vector

from om3d_asset_prep import export
from om3d_asset_prep import export_ops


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
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    bpy.ops.import_scene.fbx(filepath=path)
    update()
    return {o.name: o for o in bpy.data.objects if o.type == "MESH"}


class SceneTest(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_homefile(use_factory_startup=True, use_empty=True)
        self.scene = bpy.context.scene
        self.prep = self.scene.om3d_scene_prep
        self.folder = tempfile.mkdtemp(prefix="om3d_asset_prep_")
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)

    def fix(self, **settings):
        """Run Fix like the panel does. Settings are the panel's own (fix_transforms...)."""
        for key, value in settings.items():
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
