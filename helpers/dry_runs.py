#!/usr/bin/env python3
"""Choose the dry runs a pull request needs, and judge the ones the workflows ran.

The four dry runs `recipe-build.yml`, `recipe-bump.yml`, `pin-bump.yml` and `record-pin-bump.yml`
run on a pull request only when they are started from here. GitHub leaves a required check that a
`paths:` filter skipped pending and never reports it, so none of them could be required: a red dry
run stopped no merge, a `pins.toml` pin bump started no build, and auto-merge did not wait for
any of them. `.github/workflows/dry-runs.yml` runs on every pull request, asks `plan` which dry runs
this one needs, calls just those as reusable dry runs, and asks `verdict` whether each one that was
needed reported success. This file is the one home of the trigger paths.

Usage:
    helpers/dry_runs.py plan <base> <head>     KEY=VALUE lines: which dry runs the change needs
    helpers/dry_runs.py plan --all             the same, but every dry run except the note tool
    helpers/dry_runs.py verdict                judge the results; exit 1 when one is missing

`plan` prints the paths that made each dry run needed to stderr, so its stdout can go straight into
`$GITHUB_OUTPUT`.

**Why these paths.** Each tuple is the `paths:` filter its workflow carried before `dry-runs.yml`
called it, plus `pins.toml` for the note tool build. A change to the check itself needs no dry run,
because `helpers/tests` covers it, so neither `dry-runs.yml` nor this file is in a tuple.

**Why a `pins.toml` change builds only the note tool.** A full recipe-build dry run builds a watched
recipe's newest release, whose code a pin does not change, so a broken release would hold back a pin
it has nothing to do with. The note tool is built from nife at the pin, so a broken note tool does
hold back a pin update, and that is intended.

Names provisional: this file, its verbs and the keys it prints.
"""

import fnmatch
import os
import subprocess
import sys

RECIPE_BUILD = (
    ".github/workflows/recipe-build.yml",
    ".github/workflows/recipe-bump.yml",
    "helpers/recipe_bump.py",
    "helpers/tests/**",
    "tools/manifest_note_compare/**",
)
RECIPE_BUMP = (
    ".github/workflows/recipe-bump.yml",
    "helpers/recipe_bump.py",
    "helpers/tests/**",
    "tools/manifest_note_compare/**",
)
PIN_BUMP = (
    ".github/workflows/pin-bump.yml",
    "helpers/pins.py",
)
RECORD_PIN_BUMP = (
    ".github/workflows/record-pin-bump.yml",
    "helpers/pins.py",
)
NOTE_TOOL = ("pins.toml",)
DRY_RUNS = ("recipe_build", "note_tool", "recipe_bump", "pin_bump", "record_pin_bump")
PATTERNS = {
    "recipe_build": RECIPE_BUILD,
    "note_tool": NOTE_TOOL,
    "recipe_bump": RECIPE_BUMP,
    "pin_bump": PIN_BUMP,
    "record_pin_bump": RECORD_PIN_BUMP,
}
LABELS = {
    "recipe_build": "recipe build",
    "note_tool": "note tool",
    "recipe_bump": "recipe bump",
    "pin_bump": "pin bump",
    "record_pin_bump": "record pin bump",
}
PROOFS = {
    "recipe_build": (
        "RECIPE_BUILD_RECIPES",
        "RECIPE_BUILD_NOTE_TOOL",
        "RECIPE_BUILD_BUILD_PLANNED",
        "RECIPE_BUILD_PROPOSE_PLANNED",
    ),
    "note_tool": ("NOTE_TOOL_SHA256",),
    "recipe_bump": ("RECIPE_BUMP_RECIPES", "RECIPE_BUMP_PLANNED"),
    "pin_bump": ("PIN_BUMP_PLANNED",),
    "record_pin_bump": ("RECORD_PIN_BUMP_PLANNED",),
}


def matches(path, patterns):
    """Whether a changed path matches any of a workflow's trigger patterns."""
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def needed(paths, all_runs=False):
    """Which dry runs the changed paths need, in DRY_RUNS order."""
    result = {}
    for key in DRY_RUNS:
        if all_runs:
            result[key] = key != "note_tool"
        else:
            result[key] = any(matches(path, PATTERNS[key]) for path in paths)
    if not all_runs and result["recipe_build"]:
        # A full recipe-build dry run builds the note tool already.
        result["note_tool"] = False
    return result


def changed(base, head):
    """The paths git says differ between two commits, both names of a rename kept."""
    diff = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", "-z", base, head],
        capture_output=True,
        text=True,
        check=True,
    )
    return [path for path in diff.stdout.split("\0") if path]


def reported(key, env):
    """What a successful dry run did not report, as environment variable names."""
    if key == "recipe_build":
        recipes = env.get("RECIPE_BUILD_RECIPES", "")
        if recipes == "[]":
            return []
        missing = []
        if not recipes:
            missing.append("RECIPE_BUILD_RECIPES")
        missing += [name for name in PROOFS[key][1:] if not env.get(name)]
        return missing
    if key == "recipe_bump":
        recipes = env.get("RECIPE_BUMP_RECIPES", "")
        if not recipes:
            return ["RECIPE_BUMP_RECIPES"]
        if recipes != "[]" and not env.get("RECIPE_BUMP_PLANNED"):
            return ["RECIPE_BUMP_PLANNED"]
        return []
    return [name for name in PROOFS[key] if not env.get(name)]


def verdict(env):
    """What is wrong with the dry runs' results; an empty list means the check passes."""
    plan = env.get("PLAN_RESULT", "")
    if plan != "success":
        return [f"the plan job did not succeed (result: {plan or 'missing'})"]
    problems = []
    for key in DRY_RUNS:
        prefix = key.upper()
        label = LABELS[key]
        was_needed = env.get(f"{prefix}_NEEDED", "")
        if was_needed not in ("true", "false"):
            problems.append(
                f"{label}: the plan did not say whether it was needed ({was_needed or 'missing'})"
            )
            continue
        result = env.get(f"{prefix}_RESULT", "") or "missing"
        if was_needed == "true":
            if result != "success":
                problems.append(f"{label}: needed, but its result was {result}")
                continue
            missing = reported(key, env)
            if missing:
                problems.append(
                    f"{label}: reported success but its dry run did not report what it ran "
                    f"({', '.join(missing)} empty)"
                )
        elif result != "skipped":
            problems.append(f"{label}: not needed, but its result was {result}")
    return problems


USAGE = "dry_runs: usage: helpers/dry_runs.py plan <base> <head> | plan --all | verdict"


def outputs(plan):
    """The KEY=VALUE lines the workflow writes into $GITHUB_OUTPUT."""
    for key in DRY_RUNS:
        print(f"{key}={'true' if plan[key] else 'false'}")


def explain(paths, plan):
    """Say on stderr which changed paths made each dry run needed."""
    said = False
    for key in DRY_RUNS:
        if not plan[key]:
            continue
        hit = [path for path in paths if matches(path, PATTERNS[key])]
        print(f"dry_runs: {LABELS[key]} is needed: {', '.join(hit)}", file=sys.stderr)
        said = True
    if not said:
        print("dry_runs: no dry-run path changed; no dry run is needed.", file=sys.stderr)


def main(argv):
    """`plan <base> <head>`, `plan --all` or `verdict`; see the module docstring."""
    if argv[:1] == ["plan"]:
        rest = argv[1:]
        if rest == ["--all"]:
            plan = needed([], all_runs=True)
            outputs(plan)
            print("dry_runs: started by hand; running every dry run.", file=sys.stderr)
            return 0
        if len(rest) == 2:
            base, head = rest
            try:
                paths = changed(base, head)
            except subprocess.CalledProcessError as error:
                message = (error.stderr or "").strip()
                print(f"dry_runs: git diff {base} {head} failed: {message}", file=sys.stderr)
                return 1
            plan = needed(paths)
            outputs(plan)
            explain(paths, plan)
            return 0
        print(USAGE, file=sys.stderr)
        return 1
    if argv == ["verdict"]:
        problems = verdict(os.environ)
        for problem in problems:
            print(f"::error::{problem}")
        if problems:
            return 1
        for key in DRY_RUNS:
            state = "passed" if os.environ.get(f"{key.upper()}_NEEDED") == "true" else "not needed"
            print(f"{LABELS[key]}: {state}")
        return 0
    print(USAGE, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
