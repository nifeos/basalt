"""Tests of which channel `helpers/packages.py base --test` lays each package in: a package owning
a program of the pin's image definition, or the pin's `kernel` program, is a release package and
goes to `rolling` (and the test channel), and any other package a test build packs, a test
recipe's among them, goes to the test channel only.

    python3 -m unittest discover -s helpers/tests

Name: provisional, as is the file's name.
"""

import contextlib
import io
import pathlib
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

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

    def test_the_kernel_package_is_a_release_package_when_the_pin_names_its_program(self):
        image = {"programs": ["swish"]}
        owners = {"swish": "shell", "kernel": "kernel"}
        self.assertEqual(packages.release_packages(image, owners), {"shell", "kernel"})
        self.assertEqual(packages.release_packages(image, {"swish": "shell"}), {"shell"})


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


class BasePackageNames(unittest.TestCase):
    """A package definition without a usable `name` is refused by file and key, by each reader."""

    def refusal(self, text):
        for read in (
            lambda nife: packages.read_base_image(
                nife, {"base": {"image": "packages/base-image.toml"}}
            ),
            lambda nife: packages.recipe_stems(nife, "aarch64"),
        ):
            with tempfile.TemporaryDirectory() as d:
                nife = pathlib.Path(d)
                (nife / "packages").mkdir()
                (nife / "packages" / "base-image.toml").write_text('programs = ["swish"]\n')
                (nife / "packages" / "shell.package.toml").write_text(text)
                err = io.StringIO()
                with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
                    read(nife)
                yield err.getvalue()

    def test_a_missing_name_is_refused(self):
        for message in self.refusal('programs = ["swish"]\n'):
            self.assertIn("shell.package.toml: the `name` key is missing", message)

    def test_a_name_that_is_not_a_string_is_refused(self):
        for message in self.refusal('name = ["shell"]\nprograms = ["swish"]\n'):
            self.assertIn("shell.package.toml: the `name` key is not a string", message)

    def test_a_malformed_definition_is_refused_by_file(self):
        for message in self.refusal('name = "shell\n'):
            self.assertIn("packages: shell.package.toml: ", message)


class RecipeStems(unittest.TestCase):
    """`recipe_stems` names the packages a pin's test recipes make, so `build_base` lays them in the
    test channel; read as base packages, a recipe at the base version would look for a
    `packages/<name>.package.toml` that does not exist, and one at another version would fail."""

    def test_only_the_architectures_recipes_are_named(self):
        with tempfile.TemporaryDirectory() as d:
            nife = pathlib.Path(d)
            (nife / "packages").mkdir()
            for file, arch in (
                ("dialer.recipe.toml", "aarch64"),
                ("dialer-x86_64.recipe.toml", "x86_64"),
            ):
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

    def test_a_base_package_is_known_by_its_name_key_not_its_file(self):
        with tempfile.TemporaryDirectory() as d:
            nife = pathlib.Path(d)
            (nife / "packages").mkdir()
            (nife / "packages" / "other-file.package.toml").write_text('name = "shell"\n')
            (nife / "packages" / "shell.recipe.toml").write_text(
                'name = "shell"\nversion = "0.1.0"\narchitecture = "aarch64"\n'
            )
            # The message, since any refusal would raise SystemExit.
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
                packages.recipe_stems(nife, "aarch64")
            self.assertIn("is also a base package's name", err.getvalue())

    def test_a_pin_with_no_recipes_names_none(self):
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / "packages").mkdir()
            self.assertEqual(packages.recipe_stems(pathlib.Path(d), "aarch64"), {})

    def test_a_recipe_without_a_name_or_version_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            nife = pathlib.Path(d)
            (nife / "packages").mkdir()
            (nife / "packages" / "dialer.recipe.toml").write_text(
                'name = "dialer"\narchitecture = "aarch64"\n'
            )
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                packages.recipe_stems(nife, "aarch64")

    def test_two_recipes_making_one_stem_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            nife = pathlib.Path(d)
            (nife / "packages").mkdir()
            for file in ("dialer.recipe.toml", "dialer-again.recipe.toml"):
                (nife / "packages" / file).write_text(
                    'name = "dialer"\nversion = "0.1.0"\narchitecture = "aarch64"\n'
                )
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                packages.recipe_stems(nife, "aarch64")

    def test_a_malformed_recipe_is_refused_by_name(self):
        with tempfile.TemporaryDirectory() as d:
            nife = pathlib.Path(d)
            (nife / "packages").mkdir()
            (nife / "packages" / "dialer.recipe.toml").write_text('name = "dialer\n')
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
                packages.recipe_stems(nife, "aarch64")
            self.assertIn("dialer.recipe.toml", err.getvalue())


DIALER_STEMS = {"dialer-0.1.0-aarch64": pathlib.Path("dialer.recipe.toml")}


class IsTestRecipePackage(unittest.TestCase):
    def test_a_test_recipes_package_is_one(self):
        self.assertTrue(
            packages.is_test_recipe_package("dialer-0.1.0-aarch64", DIALER_STEMS, test=True)
        )

    def test_a_base_package_is_left_to_base_channels(self):
        self.assertFalse(
            packages.is_test_recipe_package("shell-0.1.0-aarch64", DIALER_STEMS, test=True)
        )

    def test_a_test_recipes_package_fails_a_release_build(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            packages.is_test_recipe_package("dialer-0.1.0-aarch64", DIALER_STEMS, test=False)


class BuildBase(unittest.TestCase):
    """`build_base` driven end to end on a pin-shaped tree, with the cargo build replaced by one
    that writes the packages a pin packing test recipes would write. The base recipe is this
    repository's own, so the base packages are built at its version."""

    VERSION = packages.base_recipe()[1]["version"]

    def tree(self, d):
        nife = pathlib.Path(d) / "nife"
        (nife / "packages").mkdir(parents=True)
        (nife / "packages" / "base-image.toml").write_text(
            f'version = "{self.VERSION}"\nprograms = ["swish"]\n'
        )
        (nife / "packages" / "shell.package.toml").write_text(
            'name = "shell"\nprograms = ["swish"]\n'
        )
        (nife / "packages" / "fixtures.package.toml").write_text('name = "fixtures"\n')
        (nife / "packages" / "kernel.package.toml").write_text(
            'name = "kernel"\nprograms = ["kernel"]\n'
        )
        # One recipe at the base version, which the suffix check alone would misread, and one at
        # another version.
        for name, version in (("dialer", self.VERSION), ("greeting", "0.2.0")):
            (nife / "packages" / f"{name}.recipe.toml").write_text(
                f'name = "{name}"\nversion = "{version}"\narchitecture = "aarch64"\n'
            )
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        git += ["-c", "commit.gpgsign=false"]
        subprocess.run(git + ["init", "-q"], cwd=nife, check=True)
        subprocess.run(git + ["add", "."], cwd=nife, check=True)
        subprocess.run(git + ["commit", "-qm", "pin"], cwd=nife, check=True)
        return nife

    def fake_run(self, cmd, cwd, env=None):
        self.commands = []
        self.commands.append(cmd)
        arch = cmd[3]
        out = pathlib.Path(cwd) / "target" / "packages"
        out.mkdir(parents=True, exist_ok=True)
        stems = [
            f"kernel-{self.VERSION}-{arch}",
            f"shell-{self.VERSION}-{arch}",
        ]
        if "--test" in cmd:
            stems += [
                f"fixtures-{self.VERSION}-{arch}",
                f"dialer-{self.VERSION}-{arch}",
                f"greeting-0.2.0-{arch}",
            ]
        for stem in stems:
            (out / f"{stem}.nifepkg").write_bytes(stem.encode())

    def build(self, d, test):
        nife = self.tree(d)
        repository = pathlib.Path(d) / "repository"
        with (
            mock.patch.object(packages, "check"),
            mock.patch.object(packages, "stage_nife", lambda checkout: checkout),
            mock.patch.object(packages, "run", self.fake_run),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            packages.build_base(nife, repository, ["aarch64-unknown-nife"], test=test)
        return repository

    @staticmethod
    def index(repository, channel):
        text = (repository / channel / "metadata" / "stand-in-index").read_text()
        return [line.split()[0] for line in text.splitlines()]

    def test_test_recipe_packages_go_to_the_test_channel_only(self):
        with tempfile.TemporaryDirectory() as d:
            repository = self.build(d, test=True)
            v = self.VERSION
            self.assertEqual(
                self.index(repository, packages.CHANNEL),
                [f"kernel-{v}-aarch64", f"shell-{v}-aarch64"],
            )
            self.assertEqual(
                sorted(self.index(repository, packages.TEST_CHANNEL)),
                sorted([
                    f"kernel-{v}-aarch64",
                    f"shell-{v}-aarch64",
                    f"fixtures-{v}-aarch64",
                    f"dialer-{v}-aarch64",
                    "greeting-0.2.0-aarch64",
                ]),
            )
            rolling = repository / packages.CHANNEL
            self.assertFalse(list((rolling / "targets").glob("dialer-*")))
            self.assertFalse(list((rolling / "sources").glob("dialer-*")))
            test = repository / packages.TEST_CHANNEL
            for stem in (f"dialer-{v}-aarch64", "greeting-0.2.0-aarch64"):
                self.assertTrue((test / "targets" / f"{stem}.nifepkg").exists())
                with tarfile.open(test / "sources" / f"{stem}-source.tar.gz") as archive:
                    names = archive.getnames()
                self.assertIn(f"{stem}-source/BUILT-FROM", names)
                self.assertIn(f"{stem}-source/packages/{stem.split('-')[0]}.recipe.toml", names)

    def test_a_release_build_meeting_a_test_recipes_package_fails(self):
        with tempfile.TemporaryDirectory() as d:
            nife = self.tree(d)

            def run(cmd, cwd, env=None):
                # A release build of a pin that packs a recipe package anyway.
                self.fake_run(cmd + ["--test"], cwd, env)

            err = io.StringIO()
            with (
                mock.patch.object(packages, "check"),
                mock.patch.object(packages, "stage_nife", lambda checkout: checkout),
                mock.patch.object(packages, "run", run),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(err),
                self.assertRaises(SystemExit),
            ):
                packages.build_base(
                    nife, pathlib.Path(d) / "repository", ["aarch64-unknown-nife"], test=False
                )
            self.assertIn("a test recipe's package in a release build", err.getvalue())

    def test_the_kernel_package_goes_to_rolling_in_a_release_build(self):
        with tempfile.TemporaryDirectory() as d:
            repository = self.build(d, test=False)
            v = self.VERSION
            self.assertEqual(
                self.index(repository, packages.CHANNEL),
                [f"kernel-{v}-aarch64", f"shell-{v}-aarch64"],
            )
            self.assertFalse((repository / packages.TEST_CHANNEL).exists())
            self.assertEqual(
                self.commands,
                [["cargo", "xtask", "base-packages", "aarch64", "--release"]],
            )

    def test_a_test_build_passes_test_and_not_release(self):
        with tempfile.TemporaryDirectory() as d:
            self.build(d, test=True)
            self.assertEqual(
                self.commands,
                [["cargo", "xtask", "base-packages", "aarch64", "--test"]],
            )


if __name__ == "__main__":
    unittest.main()
