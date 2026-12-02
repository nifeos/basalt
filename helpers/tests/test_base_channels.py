"""Tests of which channel `helpers/packages.py base --test` lays each base package in: a package
owning a program of the pin's image definition is a release package and goes to `rolling` (and the
test channel), and any other package a test build packs goes to the test channel only.

    python3 -m unittest discover -s helpers/tests

Name: provisional, as is the file's name.
"""

import pathlib
import sys
import unittest

HELPERS = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HELPERS))

import packages  # found through the line above


class ReleasePackages(unittest.TestCase):
    def test_a_package_owning_no_definition_program_is_a_test_package(self):
        image = {"programs": ["swish", "jig", "init"]}
        owners = {
            "swish": "swish",
            "jig": "jig",
            "init": "init",
            "least_authority_demo": "demos",
        }
        release = packages.release_packages(image, owners)
        self.assertEqual(release, {"swish", "jig", "init"})
        # `fixtures` names its crate and no programs, so it owns no definition program either.
        for test_only in ("demos", "fixtures"):
            self.assertNotIn(test_only, release)

    def test_a_package_owning_two_definition_programs_is_listed_once(self):
        image = {"programs": ["ls", "cat"]}
        owners = {"ls": "core-tools", "cat": "core-tools"}
        self.assertEqual(packages.release_packages(image, owners), {"core-tools"})


if __name__ == "__main__":
    unittest.main()
