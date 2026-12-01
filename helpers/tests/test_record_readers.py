"""helpers/record_readers.py picks the nife lint sections that read the record, and only those.

The fixture is a small nife tree: a script/lint of five sections split by a stand-in for nife's
helpers/lint-no-cargo.awk, and helpers that reach the record directly, through an import, through
a shell helper, or not at all.
"""

import pathlib
import sys
import tempfile
import textwrap
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import record_readers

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


if __name__ == "__main__":
    unittest.main()
