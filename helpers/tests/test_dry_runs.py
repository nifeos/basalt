"""Tests of the dry-run check: which dry runs a change needs (`helpers/dry_runs.py`), and whether
the ones that were needed reported success.

The four dry runs used to start on a pull request through a `paths:` filter, which GitHub leaves
pending when it does not match, so none of them could be a required check. These tests hold the
plan's table and the verdict's rules, which the always-running check relies on.

Name provisional.
"""

import contextlib
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

HELPERS = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HELPERS))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import dry_runs  # found through the line above

PROOF = {
    "recipe_build": {
        "RECIPE_BUILD_RECIPES": '["ripgrep"]',
        "RECIPE_BUILD_NOTE_TOOL": "abc",
        "RECIPE_BUILD_BUILD_PLANNED": "false",
        "RECIPE_BUILD_PROPOSE_PLANNED": "false",
    },
    "note_tool": {"NOTE_TOOL_SHA256": "abc"},
    "recipe_bump": {"RECIPE_BUMP_RECIPES": '["ripgrep"]', "RECIPE_BUMP_PLANNED": "false"},
    "pin_bump": {"PIN_BUMP_PLANNED": "false"},
    "record_pin_bump": {"RECORD_PIN_BUMP_PLANNED": "false"},
}


def environment():
    """An environment in which the plan passed and no dry run was needed."""
    env = {"PLAN_RESULT": "success"}
    for key in dry_runs.DRY_RUNS:
        env[f"{key.upper()}_NEEDED"] = "false"
        env[f"{key.upper()}_RESULT"] = "skipped"
    return env


class WhichDryRuns(unittest.TestCase):
    def test_the_trigger_table(self):
        cases = [
            ([], set()),
            (["README.md", "CONTRIBUTING.md"], set()),
            (["helpers/dry_runs.py", ".github/workflows/dry-runs.yml"], set()),
            (["pins.toml"], {"note_tool"}),
            (["pins.toml", "helpers/recipe_bump.py"], {"recipe_build", "recipe_bump"}),
            ([".github/workflows/recipe-build.yml"], {"recipe_build"}),
            ([".github/workflows/recipe-bump.yml"], {"recipe_build", "recipe_bump"}),
            (["helpers/tests/test_dry_runs.py"], {"recipe_build", "recipe_bump"}),
            (["helpers/tests/fixtures/a/b"], {"recipe_build", "recipe_bump"}),
            (["tools/manifest_note_compare/src/main.rs"], {"recipe_build", "recipe_bump"}),
            ([".github/workflows/pin-bump.yml"], {"pin_bump"}),
            (["helpers/pins.py"], {"pin_bump", "record_pin_bump"}),
            ([".github/workflows/record-pin-bump.yml"], {"record_pin_bump"}),
        ]
        for paths, wanted in cases:
            with self.subTest(paths):
                got = dry_runs.needed(paths)
                self.assertEqual(list(got), list(dry_runs.DRY_RUNS))
                self.assertEqual({key for key, value in got.items() if value}, wanted)

    def test_by_hand_runs_every_dry_run_but_the_note_tool(self):
        got = dry_runs.needed([], all_runs=True)
        self.assertEqual(list(got), list(dry_runs.DRY_RUNS))
        self.assertEqual({key for key, value in got.items() if value}, set(dry_runs.DRY_RUNS)
                         - {"note_tool"})

    def test_changed_lists_the_paths_between_two_commits(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = pathlib.Path(directory)
            git = ["git", "-c", "user.name=tests", "-c", "user.email=tests@example.invalid"]
            subprocess.run(git + ["init", "-q"], cwd=repo, check=True)
            (repo / "kept.txt").write_text("one\n")
            subprocess.run(git + ["add", "-A"], cwd=repo, check=True)
            subprocess.run(git + ["commit", "-q", "-m", "base"], cwd=repo, check=True)
            base = subprocess.run(git + ["rev-parse", "HEAD"], cwd=repo, check=True,
                                  capture_output=True, text=True).stdout.strip()
            (repo / "kept.txt").write_text("two\n")
            (repo / "added.txt").write_text("added\n")
            subprocess.run(git + ["add", "-A"], cwd=repo, check=True)
            subprocess.run(git + ["commit", "-q", "-m", "change"], cwd=repo, check=True)
            head = subprocess.run(git + ["rev-parse", "HEAD"], cwd=repo, check=True,
                                  capture_output=True, text=True).stdout.strip()
            with contextlib.chdir(repo):
                self.assertEqual(sorted(dry_runs.changed(base, head)),
                                 ["added.txt", "kept.txt"])


class Verdict(unittest.TestCase):
    def test_a_change_that_needs_no_dry_run_passes(self):
        self.assertEqual(dry_runs.verdict(environment()), [])

    def test_each_needed_dry_run_passes_when_it_reported(self):
        for key in dry_runs.DRY_RUNS:
            with self.subTest(key):
                env = environment()
                env[f"{key.upper()}_NEEDED"] = "true"
                env[f"{key.upper()}_RESULT"] = "success"
                env.update(PROOF[key])
                self.assertEqual(dry_runs.verdict(env), [])

    def test_a_needed_dry_run_that_did_not_succeed_fails(self):
        for result in ["failure", "cancelled", "skipped", ""]:
            with self.subTest(result or "missing"):
                env = environment()
                env["PIN_BUMP_NEEDED"] = "true"
                env["PIN_BUMP_RESULT"] = result
                problems = dry_runs.verdict(env)
                self.assertEqual(len(problems), 1)
                self.assertIn(dry_runs.LABELS["pin_bump"], problems[0])
                self.assertIn(result or "missing", problems[0])

    def test_a_recipe_build_that_planned_nothing_reports_the_recipe_list(self):
        env = environment()
        env.update({"RECIPE_BUILD_NEEDED": "true", "RECIPE_BUILD_RESULT": "success",
                    "RECIPE_BUILD_RECIPES": "[]"})
        self.assertEqual(dry_runs.verdict(env), [])

    def test_a_recipe_build_with_no_recipe_list_fails(self):
        env = environment()
        env.update({"RECIPE_BUILD_NEEDED": "true", "RECIPE_BUILD_RESULT": "success"})
        problems = dry_runs.verdict(env)
        self.assertEqual(len(problems), 1)
        self.assertIn("RECIPE_BUILD_RECIPES", problems[0])

    def test_a_recipe_build_that_reported_no_plan_outputs_fails(self):
        env = environment()
        env.update({"RECIPE_BUILD_NEEDED": "true", "RECIPE_BUILD_RESULT": "success",
                    "RECIPE_BUILD_RECIPES": '["ripgrep"]'})
        problems = dry_runs.verdict(env)
        self.assertEqual(len(problems), 1)
        for name in ["RECIPE_BUILD_NOTE_TOOL", "RECIPE_BUILD_BUILD_PLANNED",
                     "RECIPE_BUILD_PROPOSE_PLANNED"]:
            self.assertIn(name, problems[0])

    def test_a_recipe_bump_that_planned_nothing_reports_the_recipe_list(self):
        env = environment()
        env.update({"RECIPE_BUMP_NEEDED": "true", "RECIPE_BUMP_RESULT": "success",
                    "RECIPE_BUMP_RECIPES": "[]"})
        self.assertEqual(dry_runs.verdict(env), [])

    def test_a_recipe_bump_with_no_recipe_list_fails(self):
        env = environment()
        env.update({"RECIPE_BUMP_NEEDED": "true", "RECIPE_BUMP_RESULT": "success"})
        problems = dry_runs.verdict(env)
        self.assertEqual(len(problems), 1)
        self.assertIn("RECIPE_BUMP_RECIPES", problems[0])

    def test_a_recipe_bump_with_recipes_but_no_plan_fails(self):
        env = environment()
        env.update({"RECIPE_BUMP_NEEDED": "true", "RECIPE_BUMP_RESULT": "success",
                    "RECIPE_BUMP_RECIPES": '["ripgrep"]'})
        problems = dry_runs.verdict(env)
        self.assertEqual(len(problems), 1)
        self.assertIn("RECIPE_BUMP_PLANNED", problems[0])

    def test_a_dry_run_not_needed_that_ran_anyway_fails(self):
        for result in ["success", ""]:
            with self.subTest(result or "missing"):
                env = environment()
                env["NOTE_TOOL_RESULT"] = result
                problems = dry_runs.verdict(env)
                self.assertEqual(len(problems), 1)
                self.assertIn(dry_runs.LABELS["note_tool"], problems[0])
                self.assertIn(result or "missing", problems[0])

    def test_a_plan_that_did_not_say_whether_a_dry_run_was_needed_fails(self):
        env = environment()
        del env["PIN_BUMP_NEEDED"]
        problems = dry_runs.verdict(env)
        self.assertEqual(len(problems), 1)
        self.assertIn(dry_runs.LABELS["pin_bump"], problems[0])
        self.assertIn("did not say whether it was needed", problems[0])

    def test_a_failed_or_missing_plan_fails(self):
        for result in ["failure", "cancelled", ""]:
            with self.subTest(result or "missing"):
                env = environment()
                env["PLAN_RESULT"] = result
                problems = dry_runs.verdict(env)
                self.assertEqual(len(problems), 1)
                self.assertIn("the plan job did not succeed", problems[0])
                self.assertIn(result or "missing", problems[0])

    def test_the_command_prints_each_problem_and_exits_one(self):
        env = dict(environment(), PATH=os.environ.get("PATH", ""))
        env.update({"RECIPE_BUILD_NEEDED": "true", "RECIPE_BUILD_RESULT": "failure"})
        done = subprocess.run([sys.executable, str(HELPERS / "dry_runs.py"), "verdict"],
                              env=env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        self.assertIn("::error::", done.stdout)
        self.assertIn(dry_runs.LABELS["recipe_build"], done.stdout)

    def test_the_command_passes_and_says_what_was_not_needed(self):
        env = dict(environment(), PATH=os.environ.get("PATH", ""))
        done = subprocess.run([sys.executable, str(HELPERS / "dry_runs.py"), "verdict"],
                              env=env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(done.stdout.splitlines(),
                         [f"{dry_runs.LABELS[key]}: not needed" for key in dry_runs.DRY_RUNS])


if __name__ == "__main__":
    unittest.main()
