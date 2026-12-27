"""helpers/record_readers.py picks the nife lint sections that read the record, and only those.

The fixture is a small nife tree: a script/lint of five sections split by a stand-in for nife's
helpers/lint-no-cargo.awk, and helpers that reach the record directly, through an import, through
a shell helper, or not at all. `Override` proves the `env` command points git and `RECORD_TREE` at
the proposed pins and refuses another commit, and `TheGate` holds the gate workflow's wiring of the
proposed record pin into the nife job.
"""

import contextlib
import io
import os
import pathlib
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import record_readers
from test_workflow_caches import WORKFLOWS, jobs

# A stand-in for nife's splitter: a section starts at a column-0 `echo "==> ` line; a section is a
# cargo section when a line starts with `cargo `. It writes the files `split` mode writes.
AWK = r'''
function flush() {
    if (name == "") return
    n++; f = sprintf("%s/%03d", dir, n); printf "%s", body > f; close(f)
    printf "%03d\t%d\t-\t-\t0\t-\t%s\n", n, !cargo, name >> (dir "/index")
}
/^echo "==> / { flush(); name = $0; sub(/^echo "==> /, "", name); sub(/"$/, "", name);
                body = ""; cargo = 0 }
/^cargo / { cargo = 1 }
{ body = body $0 "\n" }
END { flush() }
'''

LINT = '''\
#!/bin/sh
echo "==> reads the record itself"
python3 helpers/record_root.py --check
echo "==> imports a reader"
python3 helpers/census.py --check
echo "==> calls a shell reader"
helpers/block.sh
echo "==> clippy, which reads the record too"
cargo clippy
python3 helpers/census.py
echo "==> reads only code"
# helpers/record_root.py is named in this comment only
python3 helpers/plain.py
'''

FILES = {
    "helpers/lint-no-cargo.awk": AWK,
    "script/lint": LINT,
    "helpers/record_root.py": "import qualified_paths\n",
    "helpers/qualified_paths.py": "",
    "helpers/rules.py": "import qualified_paths\n",
    "helpers/census.py": "import rules\n",
    "helpers/block.sh": 'record="$(python3 helpers/record_root.py)"\n',
    "helpers/plain.py": '"""Mentions helpers/record_root.py in prose and imports nothing."""\nimport os\n',
}


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True,
                          text=True).stdout.strip()


class Selection(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.nife = pathlib.Path(self.tmp.name)
        for path, text in FILES.items():
            p = self.nife / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(textwrap.dedent(text))

    def tearDown(self):
        self.tmp.cleanup()

    def test_reaching_follows_imports_and_calls(self):
        self.assertEqual(record_readers.reaching(self.nife), {
            "helpers/record_root.py", "helpers/rules.py",
            "helpers/census.py", "helpers/block.sh"})

    def test_sections(self):
        selected, skipped = record_readers.sections(self.nife)
        self.assertEqual(selected, ["reads the record itself", "imports a reader",
                                    "calls a shell reader"])
        self.assertEqual(skipped, ["clippy, which reads the record too"])

    def test_no_reader_fails(self):
        (self.nife / "script" / "lint").write_text('echo "==> only code"\ntrue\n')
        with self.assertRaises(SystemExit):
            record_readers.sections(self.nife)


class Signing(unittest.TestCase):
    """`check` commits the proposed pins to a scratch repository, unsigned whatever the caller's own
    git configuration asks for."""

    def test_check_never_signs_its_scratch_commit(self):
        with tempfile.TemporaryDirectory() as d:
            top = pathlib.Path(d)
            scratch = top / "scratch"
            scratch.mkdir()

            def git(*args):
                return subprocess.run(["git", *args], check=True, capture_output=True,
                                      text=True).stdout.strip()

            # A configuration that signs every commit, with a program that cannot: a commit that
            # is asked to sign fails.
            config = top / "gitconfig"
            config.write_text("[user]\n\tname = a\n\temail = a@example.invalid\n"
                              "[commit]\n\tgpgsign = true\n"
                              "[gpg]\n\tformat = openpgp\n\tprogram = false\n")
            # Nothing else of the caller's git environment reaches the test.
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            env |= {"GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_NOSYSTEM": "1", "HOME": d,
                    "LC_ALL": "C"}
            with mock.patch.dict(os.environ, env, clear=True):
                nife, record = top / "nife", top / "record"
                for tree in (nife, record):
                    git("init", "-q", "-b", "main", str(tree))
                    git("-C", str(tree), "-c", "commit.gpgsign=false", "commit", "-q",
                        "--allow-empty", "-m", "a tree")
                    # The configuration does refuse an ordinary commit.
                    with self.assertRaises(subprocess.CalledProcessError) as refused:
                        git("-C", str(tree), "commit", "-q", "--allow-empty", "-m", "signed")
                    self.assertIn("failed to sign", refused.exception.stderr)
                head = git("-C", str(record), "rev-parse", "HEAD")
                manifest = top / "pins.toml"
                manifest.write_text("[record]\n"
                                    'repository = "https://github.com/nifeos/record"\n'
                                    f'commit = "{head}"\n')
                for path, text in {
                    "helpers/lint-no-cargo.awk": AWK,
                    "helpers/record_root.py": f"print({head!r})\n",
                    "script/lint": '#!/bin/sh\necho "==> reads the record"\n'
                                   "python3 helpers/record_root.py --check\n",
                }.items():
                    p = nife / path
                    p.parent.mkdir(exist_ok=True)
                    p.write_text(text)
                (nife / "script" / "lint").chmod(0o755)
                out, err = io.StringIO(), io.StringIO()
                with (mock.patch.object(record_readers, "MANIFEST", manifest),
                      mock.patch.object(tempfile, "mkdtemp", return_value=str(scratch)),
                      contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)):
                    try:
                        status = record_readers.check(nife, record)
                    except SystemExit:
                        self.fail(err.getvalue())
                self.assertEqual(status, 0, out.getvalue())
                commit = git("-C", str(scratch / "basalt"), "cat-file", "commit", "main")
                self.assertNotIn("gpgsig", commit)


class Override(unittest.TestCase):
    """`env` prints the environment that points nife's readers at the pins this checkout proposes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.top = pathlib.Path(self.tmp.name)
        self.record = self.top / "record"
        git("init", "-q", "-b", "main", str(self.record))
        (self.record / "a").write_text("a\n")
        git("-C", str(self.record), "add", "a")
        git("-C", str(self.record), "-c", "user.name=tests", "-c",
            "user.email=tests@example.invalid", "-c", "commit.gpgsign=false", "commit", "-q",
            "-m", "the record")
        self.head = git("-C", str(self.record), "rev-parse", "HEAD")

    def manifest(self, commit):
        manifest = self.top / "pins.toml"
        manifest.write_text("[record]\n"
                            'repository = "https://github.com/nifeos/record"\n'
                            f'commit = "{commit}"\n')
        return manifest

    def test_env_points_git_and_record_at_the_proposed_pins(self):
        manifest = self.manifest(self.head)
        scratch = self.top / "scratch"
        scratch.mkdir()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(record_readers, "MANIFEST", manifest), \
                mock.patch.object(tempfile, "mkdtemp", return_value=str(scratch)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = record_readers.main(["env", str(self.record)])
        self.assertEqual(status, 0, err.getvalue())
        env = dict(line.split("=", 1) for line in out.getvalue().splitlines())
        self.assertEqual(env["RECORD_TREE"], str(self.record.resolve()))
        self.assertEqual(env["GIT_CONFIG_COUNT"], "1")
        clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_CONFIG_")}
        remote = subprocess.run(
            ["git", "ls-remote", "https://github.com/nifeos/basalt", "refs/heads/main"],
            env=clean | env, check=True, capture_output=True, text=True).stdout
        sha = remote.split()[0]
        self.assertEqual(sha, git("-C", str(scratch / "basalt"), "rev-parse", "main"))
        shown = subprocess.run(["git", "-C", str(scratch / "basalt"), "show", f"{sha}:pins.toml"],
                               check=True, capture_output=True, text=True).stdout
        self.assertEqual(shown, manifest.read_text())

    def test_env_refuses_a_record_at_another_commit(self):
        manifest = self.manifest("0" * 40)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(record_readers, "MANIFEST", manifest), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as refused:
                record_readers.main(["env", str(self.record)])
        self.assertEqual(refused.exception.code, 1)
        self.assertIn("pins the record at", err.getvalue())


class TheGate(unittest.TestCase):
    def test_nife_job_reads_the_proposed_record_pin(self):
        text = (WORKFLOWS / "gate.yml").read_text()
        block = "\n".join(next(lines for name, lines, _ in jobs(text) if name == "nife"))
        for needle in [
            "helpers/pins.py get record | sed 's/^/record_/'",
            "repository: ${{ steps.pin.outputs.record_slug }}",
            "ref: ${{ steps.pin.outputs.record_commit }}",
            "path: record",
            'helpers/record_readers.py env record >> "$GITHUB_ENV"',
        ]:
            self.assertIn(needle, block)
        override = block.index('helpers/record_readers.py env record >> "$GITHUB_ENV"')
        confirm = block.index("python3 nife/helpers/record_root.py --commit")
        build = block.index("run: script/ci-build test")
        self.assertLess(override, confirm)
        self.assertLess(confirm, build)


if __name__ == "__main__":
    unittest.main()
