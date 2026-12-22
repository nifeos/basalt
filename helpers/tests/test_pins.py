"""Tests of `helpers/pins.py only-bump` and of what arm.yml and the bump workflows rest on it.

`only-bump` decides what the app may merge with no person, so each case here commits a diff in a
scratch repository and runs the command as the workflows do.

Name provisional.
"""

import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

HELPERS = pathlib.Path(__file__).resolve().parent.parent
WORKFLOWS = HELPERS.parent / ".github" / "workflows"
OLD, NEW = "a" * 40, "b" * 40
PINS = f"""# What is pinned.
[nife]
repository = "https://github.com/nifeos/nife"
commit = "{OLD}"

[record]
repository = "https://github.com/nifeos/record"
commit = "{OLD}"
"""
RECIPE = f"""name = "tool"
version = "1.0.0"
sha256 = "{"1" * 64}"

[package_digest]
aarch64 = "sha256:{"2" * 64}"
"""
MOVED = {
    "pins.toml": PINS.replace(OLD, NEW),
    "recipes/tool.toml": RECIPE.replace("2" * 64, "3" * 64),
}


class OnlyBump(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = pathlib.Path(scratch.name)
        self.git("init", "-q")
        self.commit({"pins.toml": PINS, "recipes/tool.toml": RECIPE, "README.md": "basalt\n"})

    def git(self, *args):
        identity = ["-c", "user.name=test", "-c", "user.email=test@invalid"]
        subprocess.run(["git", *identity, *args], cwd=self.root, check=True, capture_output=True)

    def commit(self, files):
        for path, text in files.items():
            file = self.root / path
            file.parent.mkdir(exist_ok=True)
            file.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")

    def only_bump(self, files):
        """(exit code, refusals) of only-bump on a commit that writes these files."""
        self.commit(files)
        ran = subprocess.run(
            [sys.executable, str(HELPERS / "pins.py"), "only-bump", "HEAD^", "HEAD"],
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        self.assertEqual(ran.stderr, "")
        return ran.returncode, ran.stdout

    def test_a_pin_bump_passes(self):
        self.assertEqual(self.only_bump(MOVED), (0, ""))

    def test_every_other_change_is_refused(self):
        pins, recipe = MOVED["pins.toml"], MOVED["recipes/tool.toml"]
        hidden = PINS + f'\n[note]\ntext = """\ncommit = "{OLD}"\n"""\n'
        cases = {
            "another repository": (
                {"pins.toml": pins.replace("nifeos/nife", "someone/nife")},
                "not a commit",
            ),
            "a branch as the commit": ({"pins.toml": PINS.replace(OLD, "main", 1)}, "not a commit"),
            "a short commit": ({"pins.toml": PINS.replace(OLD, OLD[:9], 1)}, "not a commit"),
            "a new component": (
                {"pins.toml": pins + f'\n[x]\nrepository = "r"\ncommit = "{NEW}"\n'},
                "not a commit",
            ),
            "a changed comment": (
                {"pins.toml": pins.replace("What is pinned", "x")},
                "not a commit",
            ),
            "a recipe's source": (
                {"recipes/tool.toml": recipe.replace("1" * 64, "4" * 64)},
                "outside [package_digest]",
            ),
            "a recipe's version": (
                {"recipes/tool.toml": recipe.replace("1.0.0", "1.0.1")},
                "outside [package_digest]",
            ),
            "a new recipe": ({"recipes/new.toml": RECIPE}, "only pins.toml and existing recipes"),
            "another file": ({"README.md": "x\n"}, "only pins.toml and existing recipes"),
        }
        for name, (files, reason) in cases.items():
            with self.subTest(name):
                code, refusals = self.only_bump({**MOVED, **files})
                self.assertEqual(code, 1)
                self.assertIn(reason, refusals)
                self.git("reset", "-q", "--hard", "HEAD^")
        with self.subTest("a commit line inside a string"):
            self.commit({"pins.toml": hidden})
            code, refusals = self.only_bump({"pins.toml": hidden.replace(OLD, NEW)})
            self.assertEqual(code, 1)
            self.assertIn("parsed tables differ", refusals)


class Workflows(unittest.TestCase):
    def test_what_the_app_pushes_is_committed_as_the_app(self):
        email = "333118759+nife-smelter[bot]@users.noreply.github.com"
        for name in ("pin-bump", "recipe-build", "recipe-bump"):
            with self.subTest(name):
                text = (WORKFLOWS / f"{name}.yml").read_text()
                names = re.findall(r"git config user\.name +(\S+)", text)
                emails = re.findall(r"git config user\.email +(\S+)", text)
                self.assertEqual((names, emails), (['"nife-smelter[bot]"'], [f'"{email}"']))

    def test_arm_lists_the_pin_files_only_through_only_bump(self):
        text = (WORKFLOWS / "arm.yml").read_text()
        listed = text.split("bot-paths: |\n", 1)[1].split("    secrets:", 1)[0].split("\n")
        self.assertEqual(
            [line.strip() for line in listed if line.strip()],
            [".github/workflows/*.yml", "${{ needs.paths.outputs.pin }}"],
        )


if __name__ == "__main__":
    unittest.main()
