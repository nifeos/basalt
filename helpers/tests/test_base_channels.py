"""Tests of which channel `helpers/packages.py base --test` lays each base package in: a package
owning a program of the pin's image definition is a release package and goes to `rolling` (and the
test channel), and any other package a test build packs goes to the test channel only.

    python3 -m unittest discover -s helpers/tests

Name: provisional, as is the file's name.
"""

import contextlib
import io
import pathlib
import sys
import tempfile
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


class BaseChannels(unittest.TestCase):
    RELEASE = frozenset({"swish", "jig"})

    def test_a_release_package_goes_to_rolling_and_to_test_in_a_test_build(self):
        self.assertEqual(packages.base_channels("swish", self.RELEASE, test=True),
                         [packages.CHANNEL, packages.TEST_CHANNEL])

    def test_a_release_package_goes_to_rolling_alone_in_a_release_build(self):
        self.assertEqual(
            packages.base_channels("swish", self.RELEASE, test=False), [packages.CHANNEL]
        )

    def test_a_test_package_goes_to_the_test_channel_only(self):
        self.assertEqual(packages.base_channels("demos", self.RELEASE, test=True),
                         [packages.TEST_CHANNEL])

    def test_a_test_package_fails_a_release_build(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            packages.base_channels("fixtures", self.RELEASE, test=False)


class ReadBaseImage(unittest.TestCase):
    """`release_packages` fed from a pin-shaped tree, so the owner parsing is covered too."""

    def test_owners_come_from_the_package_definitions(self):
        with tempfile.TemporaryDirectory() as d:
            nife = pathlib.Path(d)
            (nife / "packages").mkdir()
            (nife / "packages" / "base-image.toml").write_text(
                'version = "0.1.0"\nprograms = ["swish", "ls", "cat"]\n')
            (nife / "packages" / "shell.package.toml").write_text(
                'name = "shell"\nprograms = ["swish"]\n')
            (nife / "packages" / "core-tools.package.toml").write_text(
                'name = "core-tools"\nprograms = ["ls", "cat"]\n')
            (nife / "packages" / "demos.package.toml").write_text(
                'name = "demos"\nprograms = ["least_authority_demo"]\n')
            (nife / "packages" / "fixtures.package.toml").write_text('name = "fixtures"\n')
            recipe = {"base": {"image": "packages/base-image.toml"}}
            image, _, owners = packages.read_base_image(nife, recipe)
            self.assertEqual(packages.release_packages(image, owners), {"shell", "core-tools"})


class RecipeStems(unittest.TestCase):
    """`recipe_stems` names the packages a pin's test recipes make, so `build_base` lays them in the
    test channel; read as base packages, a recipe at the base version would look for a
    `packages/<name>.package.toml` that does not exist, and one at another version would fail."""

    def test_only_the_architectures_recipes_are_named(self):
        with tempfile.TemporaryDirectory() as d:
            nife = pathlib.Path(d)
            (nife / "packages").mkdir()
            for file, arch in (("dialer.recipe.toml", "aarch64"), ("dialer-x86_64.recipe.toml", "x86_64")):
                (nife / "packages" / file).write_text(
                    f'name = "dialer"\nversion = "0.1.0"\narchitecture = "{arch}"\n'
                )
            # A base package's membership is not a recipe and is never named.
            (nife / "packages" / "shell.package.toml").write_text('name = "shell"\n')
            stems = packages.recipe_stems(nife, "aarch64")
            self.assertEqual(list(stems), ["dialer-0.1.0-aarch64"])
            self.assertEqual(stems["dialer-0.1.0-aarch64"].name, "dialer.recipe.toml")

    def test_a_recipe_named_after_a_base_package_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            nife = pathlib.Path(d)
            (nife / "packages").mkdir()
            (nife / "packages" / "shell.package.toml").write_text('name = "shell"\n')
            (nife / "packages" / "shell.recipe.toml").write_text(
                'name = "shell"\nversion = "0.1.0"\narchitecture = "aarch64"\n'
            )
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                packages.recipe_stems(nife, "aarch64")

    def test_a_pin_with_no_recipes_names_none(self):
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / "packages").mkdir()
            self.assertEqual(packages.recipe_stems(pathlib.Path(d), "aarch64"), {})


DIALER_STEMS = {"dialer-0.1.0-aarch64": pathlib.Path("dialer.recipe.toml")}


class RecipeChannels(unittest.TestCase):
    def test_a_test_recipes_package_goes_to_the_test_channel_only(self):
        self.assertEqual(
            packages.test_recipe_channels("dialer-0.1.0-aarch64", DIALER_STEMS, test=True),
            [packages.TEST_CHANNEL],
        )

    def test_a_base_package_is_left_to_base_channels(self):
        self.assertIsNone(packages.test_recipe_channels("shell-0.1.0-aarch64", DIALER_STEMS, test=True))

    def test_a_test_recipes_package_fails_a_release_build(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            packages.test_recipe_channels("dialer-0.1.0-aarch64", DIALER_STEMS, test=False)


if __name__ == "__main__":
    unittest.main()
