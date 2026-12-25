"""The record follow-up files its issue and labels it `main-red`.

The step "Open or update the record issue" of pin-bump.yml is cut out of the workflow's text, as
test_workflow_caches.py reads it, and run under `bash` with a stand-in `gh` first on `PATH`. The
stand-in records each call and answers from the case, so no network is used. An orchestrator pass
reads the label only on an issue by a trusted author, so the step must not take an issue that
someone else opened under the same title.

Name provisional.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from itertools import pairwise
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_workflow_caches import WORKFLOWS, jobs  # found through the line above

TITLE = "Record lint is red at nife pin 0123abc"
URL = "https://github.com/nifeos/record/issues/77"
APP = {"is_bot": True, "login": "app/nife-smelter"}

GH = """#!/usr/bin/env python3
import json
import os
import sys

args = sys.argv[1:]
case = json.loads(os.environ["GH_CASE"])
with open(os.environ["GH_CALLS"], "a") as calls:
    calls.write(json.dumps(args) + "\\n")
if args[:2] == ["api", "repos/nifeos/record"]:
    print("nifeos/record")
elif args == ["api", "--silent", "repos/nifeos/record/labels/main-red"]:
    sys.exit(0 if case["label_exists"] else 1)
elif args[:2] == ["issue", "list"]:
    fields = args[args.index("--json") + 1].split(",")
    print(json.dumps([{field: issue[field] for field in fields} for issue in case["issues"]]))
elif args[:2] == ["issue", "create"]:
    print(case["url"])
elif args[:2] == ["issue", "edit"]:
    sys.exit(1 if "--add-label" in args and not case["can_set"] else 0)
elif args[:3] == ["label", "create", "main-red"]:
    sys.exit(0 if case["can_create"] else 1)
else:
    sys.exit("unexpected gh call: " + " ".join(args))
"""


def followup_job():
    """The lines of the job `record-followup`."""
    text = (WORKFLOWS / "pin-bump.yml").read_text()
    return next(block for name, block, _ in jobs(text) if name == "record-followup")


def followup_steps():
    """Each step of that job, as its lines."""
    block = followup_job()
    starts = [i for i, line in enumerate(block) if line.startswith("      - ")] + [len(block)]
    return [block[start:end] for start, end in pairwise(starts)]


def mint_step():
    """The lines of the step that mints the App's token."""
    uses = "uses: actions/create-github-app-token@"
    return next(step for step in followup_steps() if any(uses in line for line in step))


def step_script():
    """The `run:` text of the step, without the workflow's indent."""
    block = followup_job()
    start = block.index("      - name: Open or update the record issue")
    run = block.index("        run: |", start)
    script = []
    for line in block[run + 1 :]:
        if not re.match(r"^ {10}", line):
            break
        script.append(line[10:])
    return "\n".join(script) + "\n"


def issue(number, author):
    return {"number": number, "title": TITLE, "author": author}


class TheRecordIssueIsLabelled(unittest.TestCase):
    def follow_up(self, issues=(), label_exists=False, can_create=True, can_set=True):
        """Run the step; return the finished process, the `gh` calls and the summary."""
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            (temp / "gh").write_text(GH)
            (temp / "gh").chmod(0o755)
            (temp / "issue-title.txt").write_text(TITLE + "\n")
            (temp / "issue-body.md").write_text("body\n")
            (temp / "step.sh").write_text(step_script())
            (temp / "calls").touch()
            (temp / "summary").touch()
            case = {
                "issues": list(issues),
                "label_exists": label_exists,
                "can_create": can_create,
                "can_set": can_set,
                "url": URL,
            }
            env = dict(
                os.environ,
                PATH=f"{temp}{os.pathsep}{os.environ['PATH']}",
                GH_TOKEN="stand-in",
                GH_CASE=json.dumps(case),
                GH_CALLS=str(temp / "calls"),
                RUNNER_TEMP=str(temp),
                GITHUB_STEP_SUMMARY=str(temp / "summary"),
            )
            done = subprocess.run(
                ["bash", "-e", str(temp / "step.sh")],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            calls = [json.loads(line) for line in (temp / "calls").read_text().splitlines()]
            return done, calls, (temp / "summary").read_text()

    def changes(self, calls):
        """The calls that write to the repository, each as its first three words and label."""
        found = []
        for call in calls:
            if call[0] == "api" or call[:2] == ["issue", "list"]:
                continue
            added = ["--add-label", call[call.index("--add-label") + 1]] if "--add-label" in call else []
            if call[:2] == ["issue", "create"]:
                self.assertNotIn("--label", call)
                found.append(["issue", "create"])
            else:
                found.append(call[:3] + added)
        return found

    def assert_a_new_issue_is_labelled(self, done, calls):
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(
            self.changes(calls),
            [
                ["issue", "create"],
                ["label", "create", "main-red"],
                ["issue", "edit", "77", "--add-label", "main-red"],
            ],
        )

    def test_a_new_issue_is_filed_then_labelled(self):
        done, calls, _ = self.follow_up()
        self.assert_a_new_issue_is_labelled(done, calls)
        create = next(call for call in calls if call[:2] == ["label", "create"])
        self.assertEqual(create[create.index("--color") + 1], "cc0000")

    def test_the_apps_open_issue_is_updated_and_labelled(self):
        for login in ["app/nife-smelter", "nife-smelter[bot]"]:
            with self.subTest(login=login):
                author = {"is_bot": True, "login": login}
                done, calls, _ = self.follow_up([issue(12, author)], label_exists=True)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual(
                    self.changes(calls),
                    [["issue", "edit", "12"], ["issue", "edit", "12", "--add-label", "main-red"]],
                )

    def test_a_label_that_cannot_be_set_fails_after_the_issue_is_filed(self):
        done, calls, summary = self.follow_up(can_create=False, can_set=False)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(["issue", "create"], self.changes(calls))
        self.assertIn(
            "::error::record follow-up: filed issue #77 in nifeos/record, but could not set the "
            "label main-red on it; the automation App needs issues: write on nifeos/record.",
            done.stdout,
        )
        self.assertIn(URL, summary)

    def test_a_label_that_can_only_be_set_passes(self):
        done, calls, _ = self.follow_up(can_create=False)
        self.assert_a_new_issue_is_labelled(done, calls)

    def test_an_issue_by_another_author_is_not_taken(self):
        for author in [
            {"is_bot": False, "login": "someone"},
            {"is_bot": True, "login": "app/dependabot"},
        ]:
            with self.subTest(author=author):
                done, calls, _ = self.follow_up([issue(12, author)])
                self.assert_a_new_issue_is_labelled(done, calls)

    def test_an_issue_by_a_person_named_as_the_app_is_not_taken(self):
        done, calls, _ = self.follow_up([issue(12, dict(APP, is_bot=False))])
        self.assert_a_new_issue_is_labelled(done, calls)

    def test_the_token_covers_the_record(self):
        """A stand-in `gh` cannot see a token's scope, so this reads the workflow's text: what
        the token may do, and that only the step that files the issue takes it."""
        step = mint_step()
        self.assertIn("          owner: nifeos", step)
        self.assertIn("          repositories: record", step)
        self.assertIn("          permission-issues: write", step)
        use = "steps.app-token.outputs.token"
        self.assertEqual("\n".join(followup_job()).count(use), 1)
        users = [s[0] for s in followup_steps() if any(use in line for line in s)]
        self.assertEqual(users, ["      - name: Open or update the record issue"])


if __name__ == "__main__":
    unittest.main()
