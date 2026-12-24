# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the Name Pairs result rows: how a rename plan is stored as text on the
scene and read back by the panel. Plain Python, no Blender needed:

    python -m unittest discover -s tests -v
"""
import importlib.util
import os
import unittest

_PATH = os.path.join(os.path.dirname(__file__), "..", "om3d_asset_prep", "name_rows.py")
_spec = importlib.util.spec_from_file_location("om3d_name_rows_under_test", _PATH)
name_rows = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(name_rows)

Low, High, Unmatched, Kept = name_rows.Low, name_rows.High, name_rows.Unmatched, name_rows.Kept


class RoundTrip(unittest.TestCase):
    def test_rows_come_back_as_they_went_in(self):
        rows = [Low("lid", "SM_Crate_Lid_low", 2),
                High("lid_hp", "SM_Crate_Lid_high", ""),
                High("lid_bolts", "SM_Crate_Lid_high_Bolts", "hinge_hp"),
                Low("base", "SM_Crate_Base_low", 0),
                Low("linked", "", 1),
                Unmatched("stray_hp", "no low nearby"),
                Kept("UCX_SM_Crate_01", "collision mesh")]
        self.assertEqual(name_rows.decode(name_rows.encode(rows)), rows)

    def test_no_rows_is_empty_text(self):
        self.assertEqual(name_rows.encode([]), "")
        self.assertEqual(name_rows.decode(""), [])

    def test_names_may_hold_pipes_spaces_and_dots(self):
        rows = [Low("grp|pCube1|part", "SM_A_Part01_low", 1),
                High("my high.001", "SM_A_Part01_high", "other | one"),
                Unmatched("grp|pCube9", "no low nearby")]
        self.assertEqual(name_rows.decode(name_rows.encode(rows)), rows)

    def test_the_high_count_comes_back_as_a_number(self):
        (row,) = name_rows.decode(name_rows.encode([Low("a", "SM_A_low", 12)]))
        self.assertEqual(row.highs, 12)


class DamagedText(unittest.TestCase):
    def test_lines_that_are_not_rows_are_skipped(self):
        good = name_rows.encode([Low("a", "SM_A_low", 1)])
        text = "\n".join(["garbage", good, "", "X\x1fone\x1ftwo", "L\x1ftoo\x1ffew"])
        self.assertEqual(name_rows.decode(text), [Low("a", "SM_A_low", 1)])

    def test_a_low_row_with_a_bad_count_is_skipped(self):
        self.assertEqual(name_rows.decode("L\x1fa\x1fSM_A_low\x1fmany"), [])


class Summary(unittest.TestCase):
    def test_counts(self):
        rows = [Low("a", "SM_A_low", 2), High("h1", "SM_A_high", ""), High("h2", "SM_A_high_02", "h9"),
                Unmatched("u", "no low nearby"), Kept("lid_LOD1", "LOD1")]
        self.assertEqual(name_rows.counts(rows), {"lows": 1, "highs": 2, "unmatched": 1, "close": 1})


if __name__ == "__main__":
    unittest.main()
