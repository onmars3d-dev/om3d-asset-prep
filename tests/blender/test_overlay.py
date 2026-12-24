# SPDX-License-Identifier: GPL-3.0-or-later
"""The green highlight. What needs a window is not tested here, only what goes into it."""
import unittest

from om3d_asset_prep import overlay


class HighlightColour(unittest.TestCase):
    def test_the_viewport_shows_the_colour_of_the_swatch(self):
        """Blender encodes what the highlight's own shader draws as sRGB. Undoing that has to
        give the colour the artist picked."""
        def encoded(c):
            return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
        for colour in ((0.55, 1.0, 0.55), (1.0, 0.5, 0.0), (0.02, 0.3, 0.8)):
            for want, sent in zip(colour, overlay.shader_colour(colour)):
                self.assertAlmostEqual(encoded(sent), want, places=5)
