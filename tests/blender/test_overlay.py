# SPDX-License-Identifier: GPL-3.0-or-later
"""The green highlight. What needs a window is not tested here, only what goes into it."""
import types
import unittest
from unittest import mock

import bpy

import helpers
from om3d_asset_prep import overlay
from om3d_asset_prep import report


class HighlightColour(unittest.TestCase):
    def test_the_viewport_shows_the_colour_of_the_swatch(self):
        """Blender encodes what the highlight's own shader draws as sRGB. Undoing that has to
        give the colour the artist picked."""
        def encoded(c):
            return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
        for colour in ((0.55, 1.0, 0.55), (1.0, 0.5, 0.0), (0.02, 0.3, 0.8)):
            for want, sent in zip(colour, overlay.shader_colour(colour)):
                self.assertAlmostEqual(encoded(sent), want, places=5)


class WhatTheViewportGets(helpers.SceneTest):
    """The places of what Check Scene found, where the objects are now."""

    def setUp(self):
        super().setUp()
        crate = helpers.cube("SM_Crate_low")
        crate.data.clear_geometry()
        # an n-gon, an edge that no face has, and a vert on its own
        crate.data.from_pydata([(0, 0, 0), (1, 0, 0), (2, 1, 0), (1, 2, 0), (0, 1, 0),
                                (5, 0, 0), (6, 0, 0), (7, 0, 0)], [(5, 6)], [(0, 1, 2, 3, 4)])
        crate.location, crate.scale = (10, 0, 1), (2, 2, 2)
        self.crate = crate
        helpers.update()
        report.run(bpy.context)

    def sent(self, style, *issues):
        """{TRIS, LINES or POINTS: the places in the scene} for these issues."""
        for item in self.prep.issues:
            item.show_in_viewport = item.key in issues
        out = {}

        def batch(_shader, kind, content):
            out[kind] = sorted(tuple(round(float(c), 4) for c in place) for place in content["pos"])
        view = types.SimpleNamespace(scene=self.scene, space_data=None, preferences=None)
        with (mock.patch.object(overlay, "batch_for_shader", batch),
              mock.patch.object(overlay, "_get_shader", lambda: (None, True)),
              mock.patch.object(overlay, "_style", lambda _context: style)):
            overlay._build(view, self.prep, overlay._visible_names(view))
        return out

    NGON = [(10, 0, 1), (10, 2, 1), (12, 0, 1), (12, 4, 1), (14, 2, 1)]

    def test_the_verts_of_a_face(self):
        self.assertEqual(self.sent("VERTS", "ngons"), {"POINTS": self.NGON})

    def test_a_face_is_filled(self):
        sent = self.sent("FACES", "ngons")
        self.assertEqual(list(sent), ["TRIS"])
        self.assertEqual((len(sent["TRIS"]), sorted(set(sent["TRIS"]))), (9, self.NGON))

    def test_edges_and_verts(self):
        edge, vert = [(20, 0, 1), (22, 0, 1)], (24, 0, 1)
        self.assertEqual(self.sent("FACES", "loose_geometry"), {"LINES": edge, "POINTS": [*edge, vert]})
        self.assertEqual(self.sent("VERTS", "loose_geometry"), {"POINTS": [*edge, vert]})

    def test_two_objects_and_two_issues(self):
        twin = self.crate.copy()
        self.scene.collection.objects.link(twin)
        twin.location.z = 5
        helpers.update()
        report.run(bpy.context)
        sent = self.sent("FACES", "ngons", "loose_geometry")
        self.assertEqual({kind: len(places) for kind, places in sent.items()},
                         {"TRIS": 18, "LINES": 4, "POINTS": 6})
        self.assertEqual(sent["LINES"], [(20, 0, 1), (20, 0, 5), (22, 0, 1), (22, 0, 5)])

    def test_a_dense_mesh_next_to_a_small_one(self):
        """Turned, scaled and moved. Large and small pieces are worked out in two ways."""
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=8, y_subdivisions=8, location=(3, 4, 5), rotation=(0.4, 0.5, 0.6))
        grid = bpy.context.object
        grid.scale = (1, 2, 3)
        for loop in grid.data.uv_layers.active.data:
            loop.uv.x = -loop.uv.x
        helpers.update()
        report.run(bpy.context)
        there = {tuple(round(c, 4) for c in grid.matrix_world @ v.co) for v in grid.data.vertices}
        sent = self.sent("FACES", "uv_flipped", "ngons")["TRIS"]
        self.assertEqual(len(sent), 8 * 8 * 2 * 3 + 9)
        self.assertEqual(set(sent), there | set(self.NGON))

    def test_nothing_to_draw(self):
        self.assertEqual(self.sent("FACES"), {})
        self.assertEqual(self.sent("VERTS"), {})
