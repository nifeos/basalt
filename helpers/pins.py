#!/usr/bin/env python3
"""Read and rewrite pins.toml, the one place basalt says which commit of each component it builds.

Both workflows go through this file so the manifest has one parser. Reading uses tomllib, so a
malformed manifest fails here rather than being half-read by sed. Rewriting replaces the one
`commit = "..."` line inside the named table and nothing else, so comments and layout survive; it
refuses rather than guesses when that line is not exactly where it should be.

Usage:
    helpers/pins.py get <component>            print repository=, slug= and commit= lines
    helpers/pins.py set <component> <commit>   rewrite that component's commit in place
    helpers/pins.py only-bump <base> <head>    exit 0 if base..head is a pin bump and nothing else
    helpers/pins.py on-main <commit>           exit 0 if each pin there is on its repository's main

`get` prints in the KEY=VALUE shape GitHub Actions reads from $GITHUB_OUTPUT. `slug` is the
`owner/name` form actions/checkout wants; only github.com repositories are accepted for now.

`only-bump` is the pin-bump workflow's test before it arms auto-merge, and arm.yml's before it lets
the app change these files: every changed file is either pins.toml or an existing recipe. pins.toml
changed only in its `commit = "..."` lines, and a recipe only in the `key = "sha256:..."` lines of
its `[package_digest]` table, with the other text byte-identical and the parsed tables equal. It
prints one line per refusal and exits 1, so a reason can go straight into the pull request.

`on-main` is the second test before either workflow arms: a pin never points at an unmerged branch,
and a changed `commit` value alone cannot show that. It asks GitHub's compare API through `gh`,
which needs GH_TOKEN in a workflow, and prints refusals as `only-bump` does. An answer it cannot
read is a refusal.

Name and interface provisional.
"""

import pathlib
import re
import subprocess
import sys
import tomllib

MANIFEST = pathlib.Path(__file__).resolve().parent.parent / "pins.toml"
FULL_COMMIT = re.compile(r"[0-9a-f]{40}")
GITHUB = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?")


def fail(message):
    print(f"pins: {message}", file=sys.stderr)
    sys.exit(1)


def component(name, text=None):
    pins = tomllib.loads(MANIFEST.read_text() if text is None else text)
    if name not in pins:
        fail(f"{MANIFEST.name} has no [{name}] table (it has: {', '.join(pins) or 'nothing'})")
    entry = pins[name]
    for key in ("repository", "commit"):
        if not isinstance(entry.get(key), str):
            fail(f"[{name}] needs a string `{key}`")
    if not FULL_COMMIT.fullmatch(entry["commit"]):
        fail(f"[{name}] commit {entry['commit']!r} is not a full 40-character lowercase commit id")
    match = GITHUB.fullmatch(entry["repository"])
    if not match:
        fail(f"[{name}] repository {entry['repository']!r} is not a https://github.com/ URL")
    return entry["repository"], match.group(1), entry["commit"]


def get(name):
    repository, slug, commit = component(name)
    print(f"repository={repository}")
    print(f"slug={slug}")
    print(f"commit={commit}")


def set_commit(name, new):
    if not FULL_COMMIT.fullmatch(new):
        fail(f"{new!r} is not a full 40-character lowercase commit id")
    _, _, old = component(name)
    lines = MANIFEST.read_text().splitlines(keepends=True)
    table = None
    hits = []
    for i, line in enumerate(lines):
        header = re.fullmatch(r"\s*\[([^\]]+)\]\s*", line)
        if header:
            table = header.group(1).strip()
        elif table == name and re.fullmatch(rf'\s*commit\s*=\s*"{old}"\s*', line):
            hits.append(i)
    if len(hits) != 1:
        fail(f"expected exactly one `commit = \"{old}\"` line in [{name}], found {len(hits)}")
    lines[hits[0]] = lines[hits[0]].replace(old, new)
    MANIFEST.write_text("".join(lines))
    if component(name)[2] != new:
        fail("the rewrite did not take; pins.toml is unchanged in meaning")


COMMIT_LINE = re.compile(r'commit = "[0-9a-f]{40}"')
DIGEST_LINE = re.compile(r'[A-Za-z0-9_]+ = "sha256:[0-9a-f]{64}"')
TABLE_HEADER = re.compile(r"\s*\[([^\]]+)\]\s*")


def git(*args):
    # Decoded here, not with text=True, which would hide a changed line ending.
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout.decode()


def tables(text):
    """Split a recipe's text into [header, lines] pairs; header is None before the first table."""
    out = [[None, []]]
    for line in text.split("\n"):
        header = TABLE_HEADER.fullmatch(line)
        if header:
            out.append([header.group(1).strip(), []])
        else:
            out[-1][1].append(line)
    return out


def non_digest(lines):
    return [line for line in lines if not DIGEST_LINE.fullmatch(line)]


def recipe_refusals(path, old_text, new_text):
    old, new = tables(old_text), tables(new_text)
    if [h for h, _ in old] != [h for h, _ in new]:
        return [f"{path}: its tables were added, removed or reordered"]
    refusals = []
    for (header, a), (_, b) in zip(old, new):
        if header != "package_digest":
            if a != b:
                where = header or "top"
                refusals.append(f"{path}: changed outside [package_digest] (in [{where}])")
        elif non_digest(a) != non_digest(b):
            refusals.append(f"{path}: [package_digest] changed a line that is not a digest")
    # The text test above reads table headers by line; this one reads TOML, so a header hidden in a
    # multi-line string cannot pass the first and fool the second.
    try:
        old_data, new_data = tomllib.loads(old_text), tomllib.loads(new_text)
    except tomllib.TOMLDecodeError as error:
        return refusals + [f"{path}: not valid TOML ({error})"]
    old_data.pop("package_digest", None)
    new_data.pop("package_digest", None)
    if old_data != new_data:
        refusals.append(f"{path}: its parsed tables differ outside [package_digest]")
    return refusals


def pins_refusals(old_text, new_text):
    name = MANIFEST.name

    def rest(text):
        return [None if COMMIT_LINE.fullmatch(line) else line for line in text.split("\n")]

    refusals = []
    if rest(old_text) != rest(new_text):
        refusals.append(f"{name}: changed a line that is not a commit")
    # As in recipe_refusals: the parse catches a commit line hidden in a multi-line string.
    try:
        tables_of = [tomllib.loads(text) for text in (old_text, new_text)]
    except tomllib.TOMLDecodeError as error:
        return refusals + [f"{name}: not valid TOML ({error})"]
    for data in tables_of:
        for entry in data.values():
            if isinstance(entry, dict):
                entry.pop("commit", None)
    if tables_of[0] != tables_of[1]:
        refusals.append(f"{name}: its parsed tables differ outside `commit`")
    return refusals


def report(refusals):
    for refusal in refusals:
        print(refusal)
    sys.exit(1 if refusals else 0)


def only_bump(base, head):
    refusals = []
    for row in git("diff", "--name-status", "--no-renames", base, head).splitlines():
        status, path = row.split("\t", 1)
        is_manifest = path == MANIFEST.name
        if status != "M" or not (is_manifest or re.fullmatch(r"recipes/[^/]+\.toml", path)):
            refusals.append(f"{path}: {status}, and only pins.toml and existing recipes may change")
            continue
        old, new = git("show", f"{base}:{path}"), git("show", f"{head}:{path}")
        refusals += pins_refusals(old, new) if is_manifest else recipe_refusals(path, old, new)
    report(refusals)


def on_main(at):
    text = git("show", f"{at}:{MANIFEST.name}")
    refusals = []
    for name in tomllib.loads(text):
        _, slug, commit = component(name, text)
        # `ahead`: main holds the commit and more. `behind` and `diverged`: main does not hold it.
        ran = subprocess.run(
            ["gh", "api", f"repos/{slug}/compare/{commit}...main", "--jq", ".status"],
            check=False,
            capture_output=True,
            text=True,
        )
        status = ran.stdout.strip() if ran.returncode == 0 else "no answer"
        if status not in ("ahead", "identical"):
            refusals.append(f"[{name}] {commit} is not on {slug}'s main (compare: {status})")
    report(refusals)


def main(argv):
    if len(argv) == 2 and argv[0] == "get":
        get(argv[1])
    elif len(argv) == 3 and argv[0] == "set":
        set_commit(argv[1], argv[2])
    elif len(argv) == 3 and argv[0] == "only-bump":
        only_bump(argv[1], argv[2])
    elif len(argv) == 2 and argv[0] == "on-main":
        on_main(argv[1])
    else:
        fail(
            "usage: helpers/pins.py get <component> | set <component> <commit>"
            " | only-bump <base> <head> | on-main <commit>"
        )


if __name__ == "__main__":
    main(sys.argv[1:])
