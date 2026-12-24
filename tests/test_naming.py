# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the naming rules. Plain Python, no Blender needed:

    python -m unittest discover -s tests -v

naming.py is loaded by file path because importing the om3d_asset_prep
package would pull in bpy.
"""
import importlib.util
import os
import unittest

_PATH = os.path.join(os.path.dirname(__file__), "..", "om3d_asset_prep", "naming.py")
_spec = importlib.util.spec_from_file_location("om3d_naming_under_test", _PATH)
naming = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(naming)

CONV = naming.Convention()


class Token(unittest.TestCase):
    def test_words_are_joined_in_camel_case(self):
        self.assertEqual(naming.token("crate_lid-01"), "CrateLid01")

    def test_low_and_high_words_are_dropped(self):
        self.assertEqual(naming.token("lid handle hi"), "LidHandle")

    def test_nothing_usable_gives_empty(self):
        self.assertEqual(naming.token(" _ "), "")


class WithoutPrefix(unittest.TestCase):
    """A collection or a typed asset name can already start with the prefix."""

    def test_the_prefix_comes_off(self):
        self.assertEqual(naming.without_prefix("SM_Crate", "SM_"), "Crate")
        self.assertEqual(naming.without_prefix("sm_Crate Lid", "SM_"), "Crate Lid")

    def test_other_names_stay_as_they_are(self):
        for name, prefix in (("Crate", "SM_"), ("SMALL_box", "SM_"), ("SM_Crate", "")):
            with self.subTest(name=name, prefix=prefix):
                self.assertEqual(naming.without_prefix(name, prefix), name)

    def test_a_prefix_without_a_separator_does_not_cut_a_word(self):
        self.assertEqual(naming.without_prefix("SMCrate", "SM"), "Crate")
        self.assertEqual(naming.without_prefix("Smoke Alarm", "SM"), "Smoke Alarm")
        self.assertEqual(naming.part_from_name("smoke_alarm", "SM"), "SmokeAlarm")

    def test_an_asset_name_from_a_collection(self):
        for text, asset in (("SM_Crate", "Crate"), ("sm_crate_low", "Crate"), ("props/old", "PropsOld"),
                            ("SM_", "")):
            with self.subTest(text=text):
                self.assertEqual(CONV.asset_token(text), asset)


class Accents(unittest.TestCase):
    """Names stay plain ASCII for the engine, and readable."""

    def test_letters_lose_their_accent(self):
        for name, plain in (("Kühlschrank", "Kuhlschrank"), ("Tür", "Tur"), ("Étagère", "Etagere"),
                            ("Größe", "Grosse"), ("smørrebrød", "Smorrebrod"), ("Łódź", "Lodz"),
                            ("Æbleskive", "Aebleskive"), ("kapı kolu", "KapiKolu"), ("Đèn", "Den")):
            with self.subTest(name=name):
                self.assertEqual(naming.token(name), plain)
                self.assertEqual(naming.part_from_name(name + "_low.003"), plain)

    def test_an_accent_stored_as_its_own_character(self):
        self.assertEqual(naming.token("Ku\u0308hlschrank"), "Kuhlschrank")

    def test_an_accent_is_part_of_the_word_next_to_a_role_word(self):
        self.assertEqual(naming.role_from_name("Tühi"), "low")
        self.assertEqual(naming.role_from_name("Tür_hi"), "high")

    def test_tags_lose_their_accents_too(self):
        self.assertEqual(naming.split_high("Tür_high_Zubehör"), ("Tur_high", "Zubehor"))
        self.assertEqual(naming.tag_from_name("Tür_high_Zubehör", "Tür"), "Zubehor")

    def test_other_scripts_give_nothing(self):
        for name in ("Дверь", "ドア", "门"):
            with self.subTest(name=name):
                self.assertEqual(naming.part_from_name(name), "")


class RoleFromName(unittest.TestCase):
    def test_a_high_word_anywhere_means_high(self):
        for name in ("lid handle hi", "Lid_HP", "hi_lid", "crate.highpoly"):
            with self.subTest(name=name):
                self.assertEqual(naming.role_from_name(name), "high")

    def test_no_high_word_means_low(self):
        for name in ("SM_Crate_Lid", "Lid_lp", "Cube"):
            with self.subTest(name=name):
                self.assertEqual(naming.role_from_name(name), "low")

    def test_the_last_low_or_high_word_decides(self):
        for name, role in (("high_chair_low", "low"), ("hi-fi_LP.001", "low"), ("low_table_high", "high"),
                           ("high_chair_high_cushion", "high")):
            with self.subTest(name=name):
                self.assertEqual(naming.role_from_name(name), role)

    def test_high_inside_a_longer_word_does_not_count(self):
        self.assertEqual(naming.role_from_name("HighwayBarrier"), "low")
        self.assertEqual(naming.role_from_name("Chip"), "low")


class PartFromName(unittest.TestCase):
    """The <Part> an old object name turns into. Name Pairs uses the defaults;
    the Fix renamer passes keep_numbers=True, repeat_asset=False."""

    def test_prefix_and_asset_are_not_repeated(self):
        self.assertEqual(naming.part_from_name("SM_Crate_Lid", "SM_", "Crate"), "Lid")

    def test_several_words_become_camel_case(self):
        self.assertEqual(naming.part_from_name("Scale_Viewfinder.014"), "ScaleViewfinder")

    def test_junk_names_give_no_part(self):
        for name in ("Cylinder.015", "pCube3", "Box001", "Cube"):
            with self.subTest(name=name):
                self.assertEqual(naming.part_from_name(name), "")

    def test_role_words_are_dropped(self):
        self.assertEqual(naming.part_from_name("lid handle hi"), "LidHandle")
        self.assertEqual(naming.part_from_name("lid_low"), "Lid")

    def test_numbers_are_dropped_by_default(self):
        self.assertEqual(naming.part_from_name("crate_lid_01", "SM_", "Crate"), "Lid")

    def test_numbers_are_kept_on_request(self):
        self.assertEqual(
            naming.part_from_name("crate_lid_01", "SM_", "Crate", keep_numbers=True), "Lid01")

    def test_a_lone_asset_word_is_kept_by_default(self):
        self.assertEqual(naming.part_from_name("Crate", "SM_", "Crate"), "Crate")

    def test_a_lone_asset_word_is_dropped_on_request(self):
        self.assertEqual(
            naming.part_from_name("Crate", "SM_", "Crate", repeat_asset=False), "")
        self.assertEqual(
            naming.part_from_name("crate.002", "SM_", "Crate", repeat_asset=False), "")

    def test_fix_renamer_settings_still_strip_prefix_and_asset(self):
        self.assertEqual(
            naming.part_from_name("SM_Crate_Lid_Hinge_low", "SM_", "Crate",
                                  keep_numbers=True, repeat_asset=False), "LidHinge")


class TagFromName(unittest.TestCase):
    def test_words_after_a_generic_first_word(self):
        self.assertEqual(naming.tag_from_name("Cube.001_screw_01"), "Screw01")

    def test_words_beyond_the_low_name(self):
        self.assertEqual(
            naming.tag_from_name("SM_Crate_Lid_high_bolts", "SM_Crate_Lid_low"), "Bolts")

    def test_same_name_as_the_low_gives_no_tag(self):
        self.assertEqual(naming.tag_from_name("lid.002", "lid"), "")


class SplitHigh(unittest.TestCase):
    """Where the tag starts in the name of an extra high."""

    def test_words_after_the_high_word_are_the_tag(self):
        self.assertEqual(naming.split_high("SM_Crate_Lid_Left_high_bolts"),
                         ("SM_Crate_Lid_Left_high", "Bolts"))
        self.assertEqual(naming.split_high("lid hp big screws"), ("lid hp", "BigScrews"))

    def test_the_last_high_word_counts(self):
        self.assertEqual(naming.split_high("hi_lid_high_trim"), ("hi_lid_high", "Trim"))

    def test_no_words_after_it_means_no_tag(self):
        for name in ("lid handle hi", "lid_high_01", "crate.highpoly", "lid_low", "Highway"):
            with self.subTest(name=name):
                self.assertEqual(naming.split_high(name), (name, ""))


class Numbered(unittest.TestCase):
    def test_a_free_name_is_used_as_is(self):
        self.assertEqual(naming.numbered("Lid", lambda n: True), "Lid")

    def test_counts_up_from_02_until_free(self):
        taken = {"Lid", "Lid02"}
        self.assertEqual(naming.numbered("Lid", lambda n: n not in taken), "Lid03")

    def test_an_empty_base_gets_a_bare_number(self):
        self.assertEqual(naming.numbered("", lambda n: n != ""), "02")


class SafeName(unittest.TestCase):
    def test_path_characters_become_underscores(self):
        self.assertEqual(naming.safe_name("Props/Old:1"), "Props_Old_1")
        self.assertEqual(naming.safe_name("a\\b|c"), "a_b_c")

    def test_a_name_with_nothing_left_falls_back(self):
        self.assertEqual(naming.safe_name(".."), "Asset")


class SplitLod(unittest.TestCase):
    def test_lod_suffix_is_split_off(self):
        self.assertEqual(naming.split_lod("SM_Crate_low_LOD1"), ("SM_Crate_low", 1))
        self.assertEqual(naming.split_lod("SM_Crate.lod2"), ("SM_Crate", 2))

    def test_any_separator_can_stand_before_it(self):
        self.assertEqual(naming.split_lod("GEO-Crate-lo-LOD1"), ("GEO-Crate-lo", 1))
        self.assertEqual(naming.split_lod("Crate lo LOD12"), ("Crate lo", 12))
        self.assertEqual(naming.split_lod("SM__Crate__low__LOD1"), ("SM__Crate__low", 1))

    def test_no_suffix_is_lod_zero(self):
        for name in ("SM_Crate_low", "SM_CrateLOD1", "LOD1", "KüLOD1"):
            self.assertEqual(naming.split_lod(name), (name, 0))

    def test_with_any_separator(self):
        self.assertEqual(naming.split_lod("SM_Crate-low-LOD1"), ("SM_Crate-low", 1))
        self.assertEqual(naming.split_lod("crate LOD2"), ("crate", 2))


class OwnSuffixes(unittest.TestCase):
    """Low Suffix and High Suffix from the preferences count as low and high words."""

    def plain(self, name, low="lowres", high="highres"):
        return naming.Convention(low=low, high=high).plain_words(name)

    def test_they_become_the_plain_words(self):
        for name, plain in (("crate_lid_highres", "crate_lid_high"), ("Crate Lid LowRes.001", "Crate Lid low.001"),
                            ("lid_highres_bolts", "lid_high_bolts"), ("lid_highres01", "lid_high01")):
            with self.subTest(name=name):
                self.assertEqual(self.plain(name), plain)

    def test_other_names_stay_as_they_are(self):
        for name in ("lid_high", "superhighres", "HighResolution_low", "lid"):
            with self.subTest(name=name):
                self.assertEqual(self.plain(name), name)

    def test_the_last_one_counts(self):
        self.assertEqual(self.plain("H_Beam_L", "L", "H"), "H_Beam_low")

    def test_suffixes_that_differ_only_in_case(self):
        self.assertEqual(self.plain("lid_LO", "lo", "LO"), "lid_high")
        self.assertEqual(self.plain("lid_lo", "lo", "LO"), "lid_low")
        self.assertEqual(self.plain("lid_Lo", "lo", "LO"), "lid_low")

    def test_an_asset_name_without_them(self):
        self.assertEqual(naming.Convention(high="highres").asset_token("SM_Crate highres"), "Crate")


class ConventionExtras(unittest.TestCase):
    def test_strip_low_removes_only_a_trailing_low(self):
        self.assertEqual(CONV.strip_low("SM_Crate_low"), "SM_Crate")
        self.assertEqual(CONV.strip_low("SM_Crate_high"), "SM_Crate_high")
        self.assertEqual(CONV.strip_low("SM_low_Crate"), "SM_low_Crate")

    def test_collision_asset_reads_the_asset_from_a_ucx_name(self):
        self.assertEqual(CONV.collision_asset("UCX_SM_Crate_01"), "Crate")
        self.assertEqual(CONV.collision_asset("UBX_SM_Barrel_Lid_02"), "Barrel")

    def test_collision_asset_without_the_prefix_is_unknown(self):
        self.assertIsNone(CONV.collision_asset("UCX_Crate_01"))

    def test_collision_asset_with_another_separator(self):
        conv = naming.Convention(sep="-")
        self.assertEqual(conv.collision_asset("UCX_SM_Crate-Lid_01"), "Crate")
        self.assertEqual(conv.collision_asset("UCX_SM_Crate_01"), "Crate")   # Unreal's own _01

    def test_convention_round_trip(self):
        self.assertEqual(CONV.make("Crate", "Lid", "high", "Bolts"), "SM_Crate_Lid_high_Bolts")
        self.assertEqual(CONV.parse("SM_Crate_Lid_high_Bolts"),
                         {"asset": "Crate", "part": "Lid", "role": "high", "tag": "Bolts"})
        self.assertEqual(CONV.parse("SM_Crate_low"),
                         {"asset": "Crate", "part": None, "role": "low", "tag": None})
        self.assertIsNone(CONV.parse("Crate_low"))


if __name__ == "__main__":
    unittest.main()
