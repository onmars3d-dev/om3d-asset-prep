# SPDX-License-Identifier: GPL-3.0-or-later
"""Run every tests/blender/test_*.py inside Blender.

    blender -b --factory-startup --python-exit-code 1 --python tests/blender/run_blender_tests.py

Set BLENDER_USER_RESOURCES to an empty folder first, so your own preferences and
extensions stay out of it. Enables the add-on, runs the tests with unittest and exits
0 on success or 1 on any failure or when no tests were found.
OM3D_TEST_K=text runs only the tests whose name holds that text.
"""
import os
import sys
import traceback
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))


def main():
    for path in (ROOT, HERE):
        if path not in sys.path:
            sys.path.insert(0, path)

    import addon_utils
    # enabled like an installed add-on, so its preferences exist
    if addon_utils.enable("om3d_asset_prep", default_set=True) is None:
        return 1
    try:
        loader = unittest.TestLoader()
        if os.environ.get("OM3D_TEST_K"):
            loader.testNamePatterns = ["*%s*" % os.environ["OM3D_TEST_K"]]
        suite = loader.discover(HERE, pattern="test_*.py", top_level_dir=HERE)
        if suite.countTestCases() == 0:
            print("No Blender tests were discovered", file=sys.stderr)
            return 1
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if result.wasSuccessful() else 1
    finally:
        addon_utils.disable("om3d_asset_prep", default_set=True)


if __name__ == "__main__":
    try:
        code = main()
    except BaseException:
        traceback.print_exc()
        code = 1
    sys.stdout.flush()
    sys.exit(code)
