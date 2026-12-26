"""Tests of the dry-run check: which dry runs a change needs (`helpers/dry_runs.py`), whether the
ones that were needed reported success, and the shape of `.github/workflows/dry-runs.yml`.

The four dry runs used to start on a pull request through a `paths:` filter, which GitHub leaves
pending when it does not match, so none of them could be a required check. These tests hold the new
shape: one check on every pull request, a plan inside it, and a verdict that fails when a dry run
that was needed failed, was cancelled or did not report.

The workflow tests read the files as text, as test_workflow_caches.py does.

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
from test_workflow_caches import (  # found through the line above
    WORKFLOWS,
    code_lines,
    jobs,
    triggers,
)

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


def job_block(text, name):
    """A job's lines, comments and blank lines removed, as `jobs()` yields them."""
    return next(block for found, block, _ in jobs(text) if found == name)


def concurrency_group(text):
    """The value of a workflow's `concurrency.group`."""
    lines = code_lines(text.splitlines())
    start = lines.index("concurrency:")
    return next(line for line in lines[start:] if line.strip().startswith("group:"))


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

    def test_changed_lists_a_non_ascii_path_unquoted(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = pathlib.Path(directory)
            git = ["git", "-c", "user.name=tests", "-c", "user.email=tests@example.invalid"]
            subprocess.run(git + ["init", "-q"], cwd=repo, check=True)
            (repo / "kept.txt").write_text("one\n")
            subprocess.run(git + ["add", "-A"], cwd=repo, check=True)
            subprocess.run(git + ["commit", "-q", "-m", "base"], cwd=repo, check=True)
            base = subprocess.run(git + ["rev-parse", "HEAD"], cwd=repo, check=True,
                                  capture_output=True, text=True).stdout.strip()
            (repo / "helpers" / "tests").mkdir(parents=True)
            (repo / "helpers" / "tests" / "é.py").write_text("pass\n")
            subprocess.run(git + ["add", "-A"], cwd=repo, check=True)
            subprocess.run(git + ["commit", "-q", "-m", "change"], cwd=repo, check=True)
            head = subprocess.run(git + ["rev-parse", "HEAD"], cwd=repo, check=True,
                                  capture_output=True, text=True).stdout.strip()
            with contextlib.chdir(repo):
                changed = dry_runs.changed(base, head)
                self.assertEqual(changed, ["helpers/tests/é.py"])
                self.assertEqual(dry_runs.needed(changed), {
                    "recipe_build": True,
                    "note_tool": False,
                    "recipe_bump": True,
                    "pin_bump": False,
                    "record_pin_bump": False,
                })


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

    def test_each_proof_variable_is_required_of_a_successful_dry_run(self):
        for key in dry_runs.DRY_RUNS:
            for name in dry_runs.PROOFS[key]:
                with self.subTest(key=key, name=name):
                    env = environment()
                    env[f"{key.upper()}_NEEDED"] = "true"
                    env[f"{key.upper()}_RESULT"] = "success"
                    env.update(PROOF[key])
                    del env[name]
                    problems = dry_runs.verdict(env)
                    self.assertEqual(len(problems), 1)
                    self.assertIn(name, problems[0])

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
                              env=env, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 1)
        self.assertIn("::error::", done.stdout)
        self.assertIn(dry_runs.LABELS["recipe_build"], done.stdout)

    def test_the_command_passes_and_says_what_was_not_needed(self):
        env = dict(environment(), PATH=os.environ.get("PATH", ""))
        done = subprocess.run([sys.executable, str(HELPERS / "dry_runs.py"), "verdict"],
                              env=env, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(done.stdout.splitlines(),
                         [f"{dry_runs.LABELS[key]}: not needed" for key in dry_runs.DRY_RUNS])


class TheCheck(unittest.TestCase):
    DRY_RUNS = (WORKFLOWS / "dry-runs.yml").read_text()

    def test_the_check_runs_on_every_pull_request(self):
        self.assertEqual(triggers(self.DRY_RUNS), ["pull_request", "workflow_dispatch"])
        before_jobs = "\n".join(code_lines(self.DRY_RUNS.split("jobs:", 1)[0].splitlines()))
        self.assertNotIn("paths:", before_jobs)

    def test_the_plan_compares_the_pull_requests_own_changes(self):
        block = "\n".join(job_block(self.DRY_RUNS, "plan"))
        self.assertIn("helpers/dry_runs.py plan HEAD^1 HEAD", block)
        self.assertNotIn('helpers/dry_runs.py plan "$BASE" HEAD', block)

    def test_the_workflows_are_called_instead_of_path_filtered(self):
        expected = {
            "recipe-build.yml": ["push", "workflow_call"],
            "recipe-bump.yml": ["schedule", "workflow_dispatch", "workflow_call"],
            "pin-bump.yml": ["schedule", "workflow_dispatch", "repository_dispatch", "push",
                             "workflow_call"],
            "record-pin-bump.yml": ["repository_dispatch", "schedule", "workflow_dispatch",
                                    "workflow_call"],
        }
        for name, wanted in expected.items():
            with self.subTest(name):
                self.assertEqual(triggers((WORKFLOWS / name).read_text()), wanted)
        self.assertIn('    branches: ["recipe-build/**"]',
                      (WORKFLOWS / "recipe-build.yml").read_text())
        pin = (WORKFLOWS / "pin-bump.yml").read_text()
        self.assertIn("    branches: [main]", pin)
        self.assertIn("    paths: [pins.toml]", pin)

    def test_a_bump_runs_from_main_only(self):
        step = "- name: Refuse a run that is neither on main nor a dry run"
        guard = 'if [ "$DRY_RUN" != true ] && [ "$GITHUB_REF" != refs/heads/main ]; then'
        bumps = [("pin-bump.yml", "propose"), ("pin-bump.yml", "record-followup"),
                 ("record-pin-bump.yml", "propose"), ("recipe-bump.yml", "watched")]
        for name, job_id in bumps:
            with self.subTest(name=name, job=job_id):
                block = [line.strip() for line in job_block((WORKFLOWS / name).read_text(), job_id)]
                self.assertIn(step, block)
                named = block.index(step)
                self.assertIn(guard, block[named:])
                guarded = block.index(guard, named)
                after = next(at for at in range(named + 1, len(block))
                             if block[at].startswith("- "))
                keys = {line.split(":")[0] for line in block[named + 1:after]}
                self.assertFalse(keys & {"if", "continue-on-error"})
                self.assertEqual(block[guarded + 2:guarded + 4], ["exit 1", "fi"])
                uses = [at for at, line in enumerate(block)
                        if "create-github-app-token" in line or "helpers/" in line]
                if uses:
                    self.assertLess(named, uses[0])

    def test_a_job_that_reads_the_key_names_its_environment(self):
        automation = ("    environment: ${{ (github.event_name != 'pull_request' && !inputs.dry_run)"
                      " && 'automation' || '' }}")
        recipe_build = ("    environment: ${{ needs.request.outputs.mode == 'real'"
                        " && 'recipe-build' || '' }}")
        found = {}
        for path in WORKFLOWS.glob("*.yml"):
            for job_id, block, _ in jobs(path.read_text()):
                if any("secrets.AUTOMATION_APP" in line for line in block):
                    found[(path.name, job_id)] = [line for line in block
                                                  if line.startswith("    environment:")]
        self.assertEqual(found, {
            ("pin-bump.yml", "propose"): [automation],
            ("pin-bump.yml", "notify-record"): [automation],
            ("pin-bump.yml", "record-followup"): [automation],
            ("record-pin-bump.yml", "propose"): [automation],
            ("recipe-bump.yml", "plan"): [automation],
            ("recipe-build.yml", "propose"): [recipe_build],
        })

    def test_the_record_pin_bump_token_holds_two_permissions(self):
        text = (WORKFLOWS / "record-pin-bump.yml").read_text()
        block = [line.strip() for line in job_block(text, "propose")]
        self.assertEqual([line for line in block if line.startswith("permission-")],
                         ["permission-contents: write", "permission-pull-requests: write"])

    def test_a_bump_checks_a_typed_commit(self):
        for name in ["record-pin-bump.yml", "pin-bump.yml"]:
            with self.subTest(name):
                text = (WORKFLOWS / name).read_text()
                block = [line.strip() for line in job_block(text, "propose")]
                typed = block.index('target="$INPUT_COMMIT"')
                self.assertEqual(block[typed + 1], 'case "$target" in')
                self.assertTrue(block[typed + 2].startswith("*[!0-9a-f]*)"), block[typed + 2])
                self.assertTrue(block[typed + 2].endswith("exit 1 ;;"), block[typed + 2])
                self.assertTrue(block[typed + 4].startswith('[ "${#target}" -eq 40 ] || {'),
                                block[typed + 4])
                self.assertTrue(block[typed + 4].endswith("exit 1; }"), block[typed + 4])

    def test_a_typed_nife_commit_is_on_main(self):
        text = (WORKFLOWS / "pin-bump.yml").read_text()
        block = [line.strip() for line in job_block(text, "propose")]
        typed = block.index('target="$INPUT_COMMIT"')
        self.assertEqual(block[typed + 5:typed + 10], [
            'on_main="$(gh api "repos/$nife_slug/compare/$target...main" --jq .status)"',
            'case "$on_main" in',
            "ahead | identical) ;;",
            '*) echo "::error::the commit input is not on nife\'s main"; exit 1 ;;',
            "esac",
        ])

    def test_the_record_dispatch_waits_for_the_proposal(self):
        block = job_block((WORKFLOWS / "pin-bump.yml").read_text(), "notify-record")
        self.assertIn("    needs: propose", block)
        self.assertIn("    if: needs.propose.outputs.head != ''", block)

    def test_a_bump_finds_only_its_own_pull_request(self):
        lookups = [("pin-bump.yml", 2), ("recipe-build.yml", 2), ("record-pin-bump.yml", 3)]
        for name, count in lookups:
            with self.subTest(name):
                lines = (WORKFLOWS / name).read_text().splitlines()
                self.assertEqual([line for line in lines if "gh pr list --head" in line], [])
                asked = "pulls?state=open&head=$GITHUB_REPOSITORY_OWNER:"
                self.assertEqual(len([line for line in lines if asked in line]), count)

    def test_no_job_of_the_check_can_write(self):
        self.assertEqual([name for name, _, privileged in jobs(self.DRY_RUNS) if privileged], [])
        code = "\n".join(code_lines(self.DRY_RUNS.splitlines()))
        for needle in ["secrets:", "AUTOMATION_APP", "git push", "gh pr merge", "contents: write"]:
            self.assertNotIn(needle, code)

    def test_a_dry_run_never_shares_a_concurrency_group(self):
        for name in ["recipe-build.yml", "recipe-bump.yml", "pin-bump.yml", "record-pin-bump.yml"]:
            with self.subTest(name):
                group = concurrency_group((WORKFLOWS / name).read_text())
                self.assertIn("${{ inputs.dry_run && 'dry-run-' || '' }}", group)

    def test_each_dry_run_is_called_only_when_needed(self):
        calls = [
            ("recipe-build", "./.github/workflows/recipe-build.yml", "recipe_build"),
            ("note-tool", "./.github/workflows/recipe-build.yml", "note_tool"),
            ("recipe-bump", "./.github/workflows/recipe-bump.yml", "recipe_bump"),
            ("pin-bump", "./.github/workflows/pin-bump.yml", "pin_bump"),
            ("record-pin-bump", "./.github/workflows/record-pin-bump.yml", "record_pin_bump"),
        ]
        for job_id, workflow, key in calls:
            with self.subTest(job_id):
                block = job_block(self.DRY_RUNS, job_id)
                self.assertIn(f"    uses: {workflow}", block)
                self.assertIn(f"    if: needs.plan.outputs.{key} == 'true'", block)
                self.assertIn("    needs: plan", block)
                self.assertIn("    permissions:", block)
                self.assertIn("      contents: read", block)
        self.assertIn("      note_tool_only: false", job_block(self.DRY_RUNS, "recipe-build"))
        self.assertIn("      note_tool_only: true", job_block(self.DRY_RUNS, "note-tool"))

    def test_the_verdict_needs_every_dry_run_and_always_runs(self):
        block = job_block(self.DRY_RUNS, "verdict")
        self.assertIn("    name: the dry runs this change needs", block)
        self.assertIn("    if: ${{ always() }}", block)
        needs = next(line for line in block if line.strip().startswith("needs:"))
        for job_id in ["plan", "recipe-build", "note-tool", "recipe-bump", "pin-bump",
                       "record-pin-bump"]:
            self.assertIn(job_id, needs)


if __name__ == "__main__":
    unittest.main()
