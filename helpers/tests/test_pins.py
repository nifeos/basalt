"""Tests of what lets the app merge with no person: `helpers/pins.py only-bump` and `on-main`,
`helpers/disarm.sh`, and the conditions in arm.yml and the bump workflows that rest on them.

Each `pins.py` case commits a diff in a scratch repository and runs the command as the workflows
do. A stand-in `gh` on PATH answers for GitHub.

Name provisional.
"""

import os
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


class Scratch(unittest.TestCase):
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
            file.write_bytes(text.encode())
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")

    def run_with_gh(self, script, *command):
        """Run a command in the scratch repository with `gh` standing for this shell script."""
        gh = self.root / "bin" / "gh"
        gh.parent.mkdir(exist_ok=True)
        gh.write_text("#!/bin/sh\n" + script)
        gh.chmod(0o755)
        env = {**os.environ, "PATH": f"{gh.parent}:{os.environ['PATH']}"}
        return subprocess.run(
            command, cwd=self.root, env=env, check=False, capture_output=True, text=True
        )


class OnlyBump(Scratch):
    def only_bump(self, files):
        """(exit code, refusals) of only-bump on a commit that writes these files."""
        self.commit(files)
        ran = subprocess.run(
            [sys.executable, str(HELPERS / "pins.py"), "only-bump", "HEAD^", "HEAD"],
            cwd=self.root,
            check=False,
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
            "other line endings in pins.toml": (
                {"pins.toml": pins.replace("\n", "\r\n")},
                "not a commit",
            ),
            "other line endings in a recipe": (
                {"recipes/tool.toml": recipe.replace("\n", "\r\n")},
                "outside [package_digest]",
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


class OnMain(Scratch):
    def on_main(self, script):
        command = [sys.executable, str(HELPERS / "pins.py"), "on-main", "HEAD"]
        ran = self.run_with_gh(script, *command)
        self.assertEqual(ran.stderr, "")
        return ran.returncode, ran.stdout

    def test_pins_that_main_holds_pass(self):
        asked = self.root / "asked"
        for status in ("ahead", "identical"):
            with self.subTest(status):
                self.assertEqual(self.on_main(f'echo "$2" >> {asked}; echo {status}\n'), (0, ""))
        slugs = [f"repos/nifeos/{name}/compare/{OLD}...main" for name in ("nife", "record")]
        self.assertEqual(asked.read_text().split(), slugs * 2)

    def test_every_other_answer_is_refused(self):
        record_only = 'case "$2" in */record/*) echo behind;; *) echo ahead;; esac\n'
        for name, script in {
            "behind": "echo behind\n",
            "diverged": "echo diverged\n",
            "nothing": "true\n",
            "a failure": "echo ahead; exit 1\n",
            "only the record's": record_only,
        }.items():
            with self.subTest(name):
                code, refusals = self.on_main(script)
                self.assertEqual(code, 1)
                self.assertIn(f"[record] {OLD} is not on nifeos/record's main", refusals)


class Disarm(Scratch):
    def test_it_succeeds_only_when_auto_merge_reads_off(self):
        # `merge` fails when auto-merge was already off, so its exit does not matter.
        for merge in (0, 1):
            for view, code in (("echo false", 0), ("echo true", 1), ("true", 1), ("exit 1", 1)):
                with self.subTest(merge=merge, view=view):
                    script = f'case "$2" in merge) exit {merge};; view) {view};; esac\n'
                    ran = self.run_with_gh(script, str(HELPERS / "disarm.sh"), "7")
                    self.assertEqual(ran.returncode, code, ran.stdout + ran.stderr)


def condition(job):
    """The folded `if: >-` expression of a job in arm.yml, on one line."""
    text = (WORKFLOWS / "arm.yml").read_text().split(f"\n  {job}:\n", 1)[1]
    lines = text.split("    if: >-\n", 1)[1].split("\n")
    end = next(i for i, line in enumerate(lines) if not line.startswith("      "))
    return " ".join(line.strip() for line in lines[:end])


class Workflows(unittest.TestCase):
    def test_which_pull_requests_arm_judges_and_how(self):
        event = "github.event.pull_request"
        self.assertEqual(
            condition("paths"),
            f"{event}.head.ref == 'pin/nife'"
            f" && {event}.head.repo.full_name == github.repository"
            f" && {event}.user.login == 'nife-smelter[bot]'"
            f" && {event}.base.ref == 'main'",
        )
        self.assertEqual(
            condition("arm"),
            f"!cancelled() && !(startsWith({event}.head.ref, 'recipe/')"
            f" && {event}.head.repo.full_name == github.repository"
            f" && {event}.user.login == 'nife-smelter[bot]'"
            " && github.event.sender.login == 'nife-smelter[bot]')",
        )
        text = (WORKFLOWS / "arm.yml").read_text()
        self.assertIn(
            'if refusals="$(helpers/pins.py only-bump "$base" "$HEAD"'
            ' && helpers/pins.py on-main "$HEAD")"; then\n',
            text,
        )

    def test_a_branch_run_of_the_pin_bump_stops_first(self):
        text = (WORKFLOWS / "pin-bump.yml").read_text()
        first = text.split("    steps:\n", 1)[1].split("\n      - name:", 1)[0]
        self.assertIn('[ "$GITHUB_REF" != refs/heads/main ]', first)
        self.assertIn("exit 1", first)

    def test_a_recipe_is_disarmed_before_its_new_head_is_pushed(self):
        text = (WORKFLOWS / "recipe-build.yml").read_text()
        before, _ = text.split('push --force origin "HEAD:refs/heads/$branch"')
        self.assertIn('helpers/disarm.sh "$existing"', before)
        for name in ("pin-bump", "recipe-build"):
            self.assertNotIn("--disable-auto 2>", (WORKFLOWS / f"{name}.yml").read_text())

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
