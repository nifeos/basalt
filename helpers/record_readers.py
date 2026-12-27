#!/usr/bin/env python3
"""Run nife's record-reading lint sections against the record and nife commits this checkout pins.

nife's lint reads the design record at the commit the `[record]` table of `pins.toml` on basalt's
main names (nife's `helpers/record_root.py`), and it reads the record's two generated mutation pages
from nife at the `[nife]` commit basalt pins. So a pin that nife's main fails against goes red in
nife, on every pull request, only after it merges here. This helper runs those checks before it
merges: nife's own lint sections, at a nife checkout, with the record read at the commit this
checkout's `pins.toml` proposes and both proposed pins given to nife through the pins override. The
selected sections already include the two that check the mutation pages, so no algorithm change
holds a nife pin bump: the check fails when those pages are not a regeneration from the proposed
nife commit. The gate's nife job uses the same override, so nife's system test reads the record the
pull request proposes.

Usage:
    helpers/record_readers.py sections <nife>        print the sections it would run, one per line
    helpers/record_readers.py check <nife> <record>  run them; exit 1 when any fails
    helpers/record_readers.py env <record>           print the override environment, as KEY=VALUE lines

`<nife>` is a checkout of nifeos/nife and `<record>` a checkout of nifeos/record at this
checkout's `[record]` commit. `check` and `env` refuse a `<record>` at any other commit.

**Which sections.** nife's `script/lint` is a list of sections (split by nife's own
`helpers/lint-no-cargo.awk`), and a section reaches the record when its code does. A file reaches
the record when its text names `record_root` or `qualified_paths` (the module that reads basalt's
pins for `nifeos/record:<path>` citations), or names another file that reaches it: a Python import
of a `helpers/` module, a `helpers/<name>.py` or `helpers/<name>.sh` path, or a `script/<name>`
called by path. A section is selected when its own code names such a file or `record_root`. The
set is worked out from the nife tree each run, so a section nife adds that reads the record is run
here without a change to basalt. The match is textual and errs toward running too much: a file
that names `record_root` only in prose is counted too. A section that runs clippy or any other
cargo build is left out and named, since it needs the whole toolchain and does not read the record
for what it builds.

**How the record is pinned for nife.** nife reads the pins from `pins.toml` on basalt's main, which
it finds with `git ls-remote` and `git fetch` of basalt's URL (`qualified_paths._pins`). `override`
commits this checkout's `pins.toml` alone to a scratch repository and points that URL at it
through git's `url.<base>.insteadOf`, set in the environment (`GIT_CONFIG_COUNT`), so every git
nife runs sees the proposed pins as basalt's main, and a merge to the real main during the run
changes nothing. It also gives nife a fresh `$NIFE_PINNED_TREES` and sets `RECORD_TREE` to
`<record>`, which `record_root` reads only when it is at the pinned commit. `env` prints that
environment as `KEY=VALUE` lines for a later workflow step. Before any section
runs it asks nife's
`helpers/record_root.py --commit` which record commit it sees and stops unless that is the proposed
one, so a change in how nife reads the pins fails here loudly instead of checking the wrong record.

Name and interface provisional.
"""

import os
import pathlib
import re
import subprocess
import sys
import tempfile
import tomllib

MANIFEST = pathlib.Path(__file__).resolve().parent.parent / "pins.toml"
ORGANIZATION = "nifeos"
BASALT = f"https://github.com/{ORGANIZATION}/basalt"
PREFIX = f"https://github.com/{ORGANIZATION}/"

# Names that read the record themselves: the reader of the record, and the reader of the pins.
ROOTS = ("record_root", "qualified_paths")


def fail(message):
    print(f"record_readers: {message}", file=sys.stderr)
    sys.exit(1)


def code(text):
    """`text` without its whole-line comments, so a section's prose does not select it."""
    return "\n".join(line for line in text.split("\n") if not line.lstrip().startswith("#"))


def is_python(path, text):
    return path.endswith(".py") or text.startswith("#!") and "python" in text.split("\n", 1)[0]


def imports(text, module):
    """Whether Python `text` imports the `helpers/` module `module`."""
    return re.search(rf"^\s*(import|from)\s+{re.escape(module)}\b", text, re.MULTILINE) is not None


def calls(text, path):
    """Whether shell `text` (a section, or a shell script) runs the nife file at `path`.

    A section's heredocs are Python run by the shell, so an import there counts too.
    """
    name = pathlib.PurePosixPath(path).name
    if path.startswith("helpers/") and name.endswith(".py") and imports(text, name[:-3]):
        return True
    if path.startswith("helpers/"):
        return re.search(rf"(\bhelpers/|\)/){re.escape(name)}(?![\w.-])", text) is not None
    # A script runs as script/<name>, or as "$(dirname "$0")/<name>" from script/ itself.
    return re.search(rf"(\bscript/|\)/){re.escape(name)}(?![\w.-])", text) is not None


def mentions(path, text, other):
    """Whether the nife file at `path`, whose code is `text`, uses the nife file `other`."""
    if is_python(path, text):
        return other.startswith("helpers/") and other.endswith(".py") and imports(
            text, pathlib.PurePosixPath(other).stem)
    return calls(text, other)


def reads_directly(path, text):
    """Whether the nife file at `path` reads the record or basalt's pins itself."""
    if is_python(path, text):
        return any(imports(text, root) for root in ROOTS)
    return any(re.search(rf"\b{root}\.py\b", text) or imports(text, root) for root in ROOTS)


def reaching(nife):
    """The nife files, relative to its top, whose code reaches the record.

    script/lint is left out: it is the list of sections, and it is split rather than followed.
    """
    files = {}
    for pattern in ("helpers/*.py", "helpers/*.sh", "script/*"):
        for p in sorted(nife.glob(pattern)):
            rel = p.relative_to(nife).as_posix()
            if p.is_file() and rel != "script/lint":
                files[rel] = code(p.read_text(errors="replace"))
    found = {f for f, text in files.items() if reads_directly(f, text)}
    grew = True
    while grew:
        grew = False
        for f, text in files.items():
            if f not in found and any(mentions(f, text, g) for g in found if g != f):
                found.add(f)
                grew = True
    return found


def split(nife):
    """nife's lint sections, in order, as (name, keep, text); keep is 0 for a cargo section."""
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["awk", "-v", "mode=split", "-v", f"dir={tmp}", "-f",
                        str(nife / "helpers" / "lint-no-cargo.awk"), str(nife / "script" / "lint")],
                       check=True)
        out = []
        for line in pathlib.Path(tmp, "index").read_text().splitlines():
            fields = line.split("\t")
            number, keep, name = fields[0], fields[1], fields[-1]
            out.append((name, keep == "1", pathlib.Path(tmp, number).read_text(errors="replace")))
    if not out:
        fail(f"nife's script/lint at {nife} split into no sections")
    return out


def sections(nife):
    """(selected, skipped): the names of the record-reading sections, and the cargo ones left out."""
    found = reaching(nife)
    selected, skipped = [], []
    for name, keep, text in split(nife):
        body = code(text)
        if reads_directly("script/lint", body) or any(calls(body, f) for f in found):
            (selected if keep else skipped).append(name)
    if not selected:
        fail("no section of nife's script/lint reads the record, which cannot be right; "
             "the selection in helpers/record_readers.py no longer matches nife")
    return selected, skipped


def pins():
    """This checkout's pins, as nife reads them: {repository name: commit}."""
    with MANIFEST.open("rb") as f:
        manifest = tomllib.load(f)
    return {t["repository"][len(PREFIX):].removesuffix(".git"): t["commit"]
            for t in manifest.values()
            if isinstance(t, dict) and t.get("repository", "").startswith(PREFIX)}


def git(*args, cwd=None):
    run = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                         check=False)
    if run.returncode:
        fail(f"git {' '.join(args)}: {run.stderr.strip() or 'failed'}")
    return run.stdout.strip()


def override(record):
    """(want, scratch, env): the proposed record commit, scratch repository and environment."""
    proposed = pins()
    want = proposed.get("record") or fail(f"{MANIFEST.name} has no [record] table")
    have = git("-C", str(record), "rev-parse", "HEAD")
    if have != want:
        fail(f"{record} is at {have}, and {MANIFEST.name} pins the record at {want}")

    scratch = pathlib.Path(tempfile.mkdtemp(prefix="record-readers-"))
    basalt = scratch / "basalt"
    git("init", "-q", "-b", "main", str(basalt))
    (basalt / MANIFEST.name).write_bytes(MANIFEST.read_bytes())
    git("-C", str(basalt), "add", MANIFEST.name)
    # Signing off: the scratch commit must not ask for the key a developer's own config names.
    git("-C", str(basalt), "-c", "user.name=record readers", "-c",
        "user.email=record-readers@example.invalid", "-c", "commit.gpgsign=false", "commit", "-q",
        "-m", "the proposed pins")
    (scratch / "pinned-trees").mkdir()
    env = dict(os.environ, NIFE_PINNED_TREES=str(scratch / "pinned-trees"),
               RECORD_TREE=str(record.resolve()), GIT_CONFIG_COUNT="1",
               GIT_CONFIG_KEY_0=f"url.{basalt.as_uri()}.insteadOf", GIT_CONFIG_VALUE_0=BASALT)
    return want, scratch, env


def print_env(record):
    """Print `override(record)`'s environment as `KEY=VALUE` lines for a later workflow step."""
    _, _, env = override(record)
    for key in ("NIFE_PINNED_TREES", "RECORD_TREE", "GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0",
                "GIT_CONFIG_VALUE_0"):
        print(f"{key}={env[key]}")


def check(nife, record):
    selected, skipped = sections(nife)
    want, _, env = override(record)
    seen = subprocess.run([sys.executable, "helpers/record_root.py", "--commit"], cwd=nife,
                          env=env, capture_output=True, text=True, check=False)
    if seen.returncode or seen.stdout.strip() != want:
        fail(f"nife's helpers/record_root.py --commit answered {seen.stdout.strip()!r} "
             f"({seen.stderr.strip()}), not the proposed record commit {want}, so the sections "
             "would not read the proposed record; nife's way of reading basalt's pins changed")

    print(f"record_readers: nife at {git('-C', str(nife), 'rev-parse', 'HEAD')}, "
          f"record at {want}")
    for name in skipped:
        print(f"record_readers: skipped (runs cargo builds): {name}")
    failed = []
    for name in selected:
        print(f"::group::{name}", flush=True)
        run = subprocess.run(["script/lint", "--section", name], cwd=nife, env=env,
                             check=False)
        print("::endgroup::", flush=True)
        verdict = "passed" if run.returncode == 0 else f"FAILED (exit {run.returncode})"
        print(f"record_readers: {verdict}: {name}", flush=True)
        if run.returncode:
            failed.append(name)
    print(f"record_readers: {len(selected) - len(failed)} of {len(selected)} sections passed")
    for name in failed:
        print(f"record_readers: failed: {name}", file=sys.stderr)
    return 1 if failed else 0


def main(argv):
    if len(argv) == 2 and argv[0] == "sections":
        selected, skipped = sections(pathlib.Path(argv[1]).resolve())
        print("\n".join(selected))
        for name in skipped:
            print(f"skipped (runs cargo builds): {name}", file=sys.stderr)
        return 0
    if len(argv) == 2 and argv[0] == "env":
        print_env(pathlib.Path(argv[1]).resolve())
        return 0
    if len(argv) == 3 and argv[0] == "check":
        return check(pathlib.Path(argv[1]).resolve(), pathlib.Path(argv[2]).resolve())
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
