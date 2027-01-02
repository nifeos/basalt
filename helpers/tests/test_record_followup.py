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
elif args[:1] == ["api"] and len(args) > 1 \\
        and args[1].startswith("repos/nifeos/record/issues/"):
    if case.get("refuse_body_read"):
        sys.exit(1)
    print(case["existing_body"])
elif args[:2] == ["api", "graphql"]:
    given = {}
    for i, arg in enumerate(args):
        if arg in ("-f", "-F") and i + 1 < len(args):
            key, _, value = args[i + 1].partition("=")
            given[key] = value
    query = given.get("query", "")
    if "viewerCanSetFields" in query and "issueFields" in query:
        owner = given.get("owner")
        name = given.get("name")
        number = given.get("number")
        if owner != "nifeos" or name != "record" or not number:
            sys.exit("unexpected native read target: " + " ".join(args))
        options = [{"id": f"OPTION_{level}", "name": level}
                   for level in ("Low", "Medium", "High", "Urgent")]
        fields = []
        if case.get("has_priority_field", True):
            fields.append({"id": "FIELD_PRIORITY", "name": "Priority", "options": options})
        values = []
        if case.get("has_priority_field", True) and case["priority"] is not None:
            values.append({"name": case["priority"], "field": {"name": "Priority"}})
        answer = {"data": {"repository": {
            "owner": {
                "issueTypes": {"nodes": [{"id": "TYPE_TASK", "name": "Task", "isEnabled": True}]},
                "issueFields": {"nodes": fields},
            },
            "issue": {
                "id": f"ISSUE_{number}",
                "viewerCanSetFields": case["can_set_fields"],
                "issueType": {"name": "Task"},
                "issueFieldValues": {"nodes": values},
            },
        }}}
        print(json.dumps(answer))
    elif "setIssueFieldValue" in query:
        if case["refuse_field_write"]:
            print("refused", file=sys.stderr)
            sys.exit(1)
        print(json.dumps({"data": {"setIssueFieldValue": {"issue": {"id": given.get("issue")}}}}))
    else:
        sys.exit("unexpected graphql query")
elif args == ["api", "--silent", "repos/nifeos/record/labels/main-red"]:
    sys.exit(0 if case["label_exists"] else 1)
elif args[:2] == ["issue", "list"]:
    fields = args[args.index("--json") + 1].split(",")
    print(json.dumps([{field: issue[field] for field in fields} for issue in case["issues"]]))
elif args[:2] == ["issue", "create"]:
    print(case["url"])
elif args[:2] == ["issue", "edit"]:
    if "--body-file" in args:
        path = args[args.index("--body-file") + 1]
        with open(path, newline="") as src, \\
                open(os.environ["GH_EDITED_BODY"], "w", newline="") as out:
            out.write(src.read())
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


def step_run_text(step_name):
    """The `run:` text of the step, without the workflow's indent."""
    block = followup_job()
    start = block.index(f"      - name: {step_name}")
    run = block.index("        run: |", start)
    script = []
    for line in block[run + 1 :]:
        if not re.match(r"^ {10}", line):
            break
        script.append(line[10:])
    return "\n".join(script) + "\n"


def step_script():
    """The `run:` text of the step, without the workflow's indent."""
    return step_run_text("Open or update the record issue")


def body_script():
    """The Python block that builds the issue body, without the workflow's indent."""
    text = step_run_text("Run the record lint and build the issue")
    start = text.index("<<'PY'\n") + len("<<'PY'\n")
    end = text.index("\nPY\n", start)
    return text[start:end] + "\n"


def issue(number, author):
    return {"number": number, "title": TITLE, "author": author}


class TheRecordBodyIsComplete(unittest.TestCase):
    def sections(self, text):
        """Each `###` heading's text, until the next `###` heading."""
        found = {}
        current = None
        for line in text.splitlines():
            heading = re.fullmatch(r"### (.+)", line)
            if heading:
                current = heading.group(1).strip()
                found[current] = []
            elif current is not None:
                found[current].append(line)
        return {name: "\n".join(lines) for name, lines in found.items()}

    def test_the_generated_body_carries_the_five_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            script = temp / "body.py"
            script.write_text(body_script())
            log = temp / "lint.log"
            log.write_text(
                "==> Alpha section\nfirst failure\n"
                "==> Beta section\nsecond failure\n"
            )
            listing = temp / "lint-list.tsv"
            listing.write_text("a\tAlpha section\nb\tBeta section\n")
            title = temp / "title.txt"
            body = temp / "body.md"
            pin = "a" * 40
            basalt = "b" * 40
            record = "c" * 40
            done = subprocess.run(
                [sys.executable, str(script), str(log), str(listing), "a b",
                 pin, basalt, record, str(title), str(body)],
                capture_output=True, text=True, check=False)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            text = body.read_text()
            parts = self.sections(text)
            for name in ("Customer", "Driver", "Scope", "Acceptance", "Dependencies"):
                self.assertIn(name, parts)
                self.assertTrue(parts[name].strip(), name)
            self.assertRegex(text, r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
            for commit in (pin, basalt, record):
                self.assertIn(commit, text)
            self.assertIn("<!-- record-followup:start -->", text)
            self.assertIn("<!-- record-followup:end -->", text)


class TheRecordIssueIsLabelled(unittest.TestCase):
    def follow_up(self, issues=(), label_exists=False, can_create=True, can_set=True,
                  existing_body="", priority=None, can_set_fields=True,
                  has_priority_field=True, refuse_body_read=False,
                  refuse_field_write=False, body="body\n"):
        """Run the step; return the process, `gh` calls, summary and edited body."""
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            (temp / "gh").write_text(GH)
            (temp / "gh").chmod(0o755)
            (temp / "issue-title.txt").write_text(TITLE + "\n")
            (temp / "issue-body.md").write_text(body, newline="")
            (temp / "step.sh").write_text(step_script())
            (temp / "calls").touch()
            (temp / "summary").touch()
            (temp / "edited-body").touch()
            case = {
                "issues": list(issues),
                "label_exists": label_exists,
                "can_create": can_create,
                "can_set": can_set,
                "url": URL,
                "existing_body": existing_body,
                "priority": priority,
                "can_set_fields": can_set_fields,
                "has_priority_field": has_priority_field,
                "refuse_body_read": refuse_body_read,
                "refuse_field_write": refuse_field_write,
            }
            env = dict(
                os.environ,
                PATH=f"{temp}{os.pathsep}{os.environ['PATH']}",
                GH_TOKEN="stand-in",
                GH_CASE=json.dumps(case),
                GH_CALLS=str(temp / "calls"),
                GH_EDITED_BODY=str(temp / "edited-body"),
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
            return (done, calls, (temp / "summary").read_text(),
                    (temp / "edited-body").read_text(newline=""))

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
        done, calls, _, _ = self.follow_up()
        self.assert_a_new_issue_is_labelled(done, calls)
        create = next(call for call in calls if call[:2] == ["label", "create"])
        self.assertEqual(create[create.index("--color") + 1], "cc0000")

    def test_the_apps_open_issue_is_updated_and_labelled(self):
        for login in ["app/nife-smelter", "nife-smelter[bot]"]:
            with self.subTest(login=login):
                author = {"is_bot": True, "login": login}
                done, calls, _, _ = self.follow_up([issue(12, author)], label_exists=True)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual(
                    self.changes(calls),
                    [["issue", "edit", "12"], ["issue", "edit", "12", "--add-label", "main-red"]],
                )

    def test_a_failed_body_read_stops_before_an_edit(self):
        done, calls, _, _ = self.follow_up(
            [issue(12, APP)], label_exists=True, refuse_body_read=True)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("could not read issue #12", done.stdout)
        self.assertEqual(self.changes(calls), [])

    def test_a_label_that_cannot_be_set_fails_after_the_issue_is_filed(self):
        done, calls, summary, _ = self.follow_up(can_create=False, can_set=False)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(["issue", "create"], self.changes(calls))
        self.assertIn(
            "::error::record follow-up: filed issue #77 in nifeos/record, but could not set the "
            "label main-red on it; the automation App needs issues: write on nifeos/record.",
            done.stdout,
        )
        self.assertIn(URL, summary)

    def test_a_label_that_can_only_be_set_passes(self):
        done, calls, _, _ = self.follow_up(can_create=False)
        self.assert_a_new_issue_is_labelled(done, calls)

    def test_an_issue_by_another_author_is_not_taken(self):
        for author in [
            {"is_bot": False, "login": "someone"},
            {"is_bot": True, "login": "app/dependabot"},
        ]:
            with self.subTest(author=author):
                done, calls, _, _ = self.follow_up([issue(12, author)])
                self.assert_a_new_issue_is_labelled(done, calls)

    def test_an_issue_by_a_person_named_as_the_app_is_not_taken(self):
        done, calls, _, _ = self.follow_up([issue(12, dict(APP, is_bot=False))])
        self.assert_a_new_issue_is_labelled(done, calls)

    def test_an_update_keeps_what_others_added(self):
        new_body = (
            "<!-- record-followup:start -->\n"
            "### Customer\n\nThe lanes.\n"
            "<!-- record-followup:end -->\n"
        )
        existing = (
            "Owner note before.\n\n"
            "<!-- record-followup:start -->\n"
            "old body\n"
            "<!-- record-followup:end -->\n\n"
            "Addition after.\n"
        )
        done, _, _, edited = self.follow_up(
            [issue(12, APP)], label_exists=True, existing_body=existing, body=new_body)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Owner note before.", edited)
        self.assertIn("Addition after.", edited)
        self.assertIn("### Customer", edited)
        self.assertNotIn("old body", edited)
        self.assertEqual(
            edited,
            "Owner note before.\n\n" + new_body.rstrip("\n") + "\n\nAddition after.\n")

    def test_an_update_keeps_crlf_text_outside_the_block(self):
        new_body = (
            "<!-- record-followup:start -->\n"
            "### Customer\n\nThe lanes.\n"
            "<!-- record-followup:end -->\n"
        )
        existing = (
            "Owner note before.\r\n\r\n"
            "<!-- record-followup:start -->\r\n"
            "old body\r\n"
            "<!-- record-followup:end -->\r\n\r\n"
            "Addition after.\r\n"
        )
        done, _, _, edited = self.follow_up(
            [issue(12, APP)], label_exists=True, existing_body=existing, body=new_body)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(
            edited,
            "Owner note before.\r\n\r\n" + new_body.rstrip("\n")
            + "\r\n\r\nAddition after.\r\n")

    def unmarked_bodies(self):
        return {
            "no markers": "Owner text.\n",
            "no trailing newline": "Owner text.",
            "start only": "Owner text.\n<!-- record-followup:start -->\n",
            "end only": "Owner text.\n<!-- record-followup:end -->\n",
            "end before start": (
                "Owner text.\n<!-- record-followup:end -->\nmid\n"
                "<!-- record-followup:start -->\n"
            ),
        }

    def test_a_body_without_a_marked_block_gets_the_new_block_appended(self):
        new_body = (
            "<!-- record-followup:start -->\n"
            "### Customer\n\nThe lanes.\n"
            "<!-- record-followup:end -->\n"
        )
        for name, existing in self.unmarked_bodies().items():
            with self.subTest(name=name):
                done, _, _, edited = self.follow_up(
                    [issue(12, APP)], label_exists=True, existing_body=existing, body=new_body)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                separator = "\n" if existing.endswith("\n") else "\n\n"
                self.assertEqual(edited, existing + separator + new_body)

    def test_a_second_run_on_an_appended_body_keeps_the_note_and_one_block(self):
        new_body = (
            "<!-- record-followup:start -->\n"
            "### Customer\n\nThe lanes.\n"
            "<!-- record-followup:end -->\n"
        )
        for name, existing in self.unmarked_bodies().items():
            with self.subTest(name=name):
                done, _, _, first = self.follow_up(
                    [issue(12, APP)], label_exists=True, existing_body=existing, body=new_body)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                done, _, _, second = self.follow_up(
                    [issue(12, APP)], label_exists=True, existing_body=first, body=new_body)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn("Owner text.", second)
                self.assertEqual(second.count(new_body.rstrip("\n")), 1)
                self.assertEqual(second, first)

    def field_writes(self, calls):
        """The arguments of each `setIssueFieldValue` mutation call."""
        found = []
        for call in calls:
            if call[:2] != ["api", "graphql"]:
                continue
            given = dict(arg.split("=", 1) for arg in call if "=" in arg and not arg.startswith("-"))
            if "setIssueFieldValue" in given.get("query", ""):
                found.append(given)
        return found

    def test_priority_below_urgent_is_raised(self):
        for value in ("Low", "Medium", "High"):
            with self.subTest(priority=value):
                done, calls, _, _ = self.follow_up(
                    [issue(12, APP)], label_exists=True, existing_body="body\n",
                    priority=value)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                writes = self.field_writes(calls)
                self.assertEqual(len(writes), 1)
                self.assertEqual(writes[0]["option"], "OPTION_Urgent")
                self.assertEqual(writes[0]["field"], "FIELD_PRIORITY")

    def test_a_new_issue_with_unset_priority_is_raised(self):
        done, calls, _, _ = self.follow_up()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        writes = self.field_writes(calls)
        self.assertEqual(len(writes), 1)
        self.assertEqual(writes[0]["option"], "OPTION_Urgent")
        self.assertEqual(writes[0]["field"], "FIELD_PRIORITY")

    def test_priority_already_urgent_is_left_alone(self):
        done, calls, _, _ = self.follow_up(
            [issue(12, APP)], label_exists=True, existing_body="body\n", priority="Urgent")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.field_writes(calls), [])
        self.assertNotIn("::warning::", done.stdout)

    def test_a_false_viewer_can_set_fields_warns_and_writes_nothing(self):
        done, calls, _, _ = self.follow_up(
            [issue(12, APP)], label_exists=True, existing_body="body\n",
            priority="Low", can_set_fields=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(
            "::warning::record follow-up: could not set Priority urgent on issue #12: ",
            done.stdout,
        )
        self.assertIn("viewerCanSetFields is false", done.stdout)
        self.assertEqual(self.field_writes(calls), [])

    def test_a_missing_priority_field_warns_and_writes_nothing(self):
        done, calls, _, _ = self.follow_up(
            [issue(12, APP)], label_exists=True, existing_body="body\n",
            priority="Low", has_priority_field=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(
            "::warning::record follow-up: could not set Priority urgent on issue #12: ",
            done.stdout,
        )
        self.assertEqual(self.field_writes(calls), [])

    def test_a_priority_outside_the_levels_is_left_alone(self):
        done, calls, _, _ = self.follow_up(
            [issue(12, APP)], label_exists=True, existing_body="body\n",
            priority="Critical")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.field_writes(calls), [])
        self.assertNotIn("::warning::", done.stdout)

    def test_a_refused_priority_write_warns_and_passes(self):
        done, calls, _, _ = self.follow_up(
            [issue(12, APP)], label_exists=True, existing_body="body\n", priority="Low",
            refuse_field_write=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(
            "::warning::record follow-up: could not set Priority urgent on issue #12: ",
            done.stdout,
        )
        self.assertIn("; the next triage sets it from the main-red label", done.stdout)
        labels = [i for i, c in enumerate(calls)
                  if c[:2] == ["issue", "edit"] and "--add-label" in c]
        writes = [i for i, c in enumerate(calls) if c[:2] == ["api", "graphql"]
                  and any("setIssueFieldValue" in arg for arg in c)]
        self.assertTrue(labels and writes)
        self.assertLess(labels[0], writes[0])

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
