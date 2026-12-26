#!/usr/bin/env python3
"""Tests for the session-kit scripts, each on a throwaway git repo. Run: python3 tests/test_session_kit.py"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "plugins/session-kit/skills"


def run(script, *args, cwd):
    r = subprocess.run([sys.executable, str(SKILLS / script), *map(str, args)], cwd=cwd, capture_output=True, text=True)
    return r.returncode, json.loads(r.stdout)


def repo(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    if not (root / ".git").exists():
        subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)


class UnusedCode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        repo(root, {
            "app/main.py": "import importlib\nfrom app import lib\n"
                           "lib.used()\nimportlib.import_module('app.plugin_a')\nHANDLER = 'by_string'\nprint(HANDLER)\n",
            "app/lib.py": "import flask\napp = flask.Flask('x')\n\ndef used():\n    return 1\n\ndef dead_one():\n    return 2\n\n"
                          "def by_string():\n    return 3\n\ndef tested_only():\n    return 4\n\n"
                          "@app.route('/x')\ndef routed():\n    return 5\n\n"
                          "class Child(flask.Base):\n    def framework_calls_this(self):\n        return 6\n\nprint(app, Child)\n",
            "app/plugin_a.py": "VALUE = 1\nprint(VALUE)\n",
            "app/tool.py": "import argparse\nif __name__ == '__main__':\n    argparse.ArgumentParser().parse_args()\n",
            "app/job.py": "if __name__ == '__main__':\n    print(2)\n",
            "run.sh": "python3 -m app.job\n",
            "app/documented.py": "if __name__ == '__main__':\n    print(1)\n",
            "app/old_lib.py": "LIMIT = 1\nprint(LIMIT)\n",
            "README.md": "Run `python3 app/main.py`, or `python3 app/documented.py`. Limits: `app/old_lib.py`.\n",
            "tests/test_lib.py": "from app.lib import tested_only\n\ndef test_it():\n    assert tested_only() == 4\n",
            "conftest.py": "def pytest_configure(config):\n    pass\n",
            "web/a.ts": "export function usedTs() { return 1 }\nexport function deadTs() { return 2 }\n",
            "web/b.ts": "import { usedTs } from './a'\nconsole.log(usedTs())\n",
        })
        cls.logs = Path(tempfile.mkdtemp(dir=root.parent))
        cd = {"cwd": str(root.resolve())}
        said = lambda ts, cmd, **kw: json.dumps({"timestamp": ts, **kw, "message": {"content": [{"input": {"command": cmd}}]}})
        (cls.logs / "s.jsonl").write_text("\n".join([
            said("2026-01-02T12:00:00Z", "cd x && python3 app/tool.py --go", **cd),
            said("2026-01-03T12:00:00Z", "python3 -u app/tool.py", **cd),
            said("2026-01-09T12:00:00Z", "python3 app/tool.py --help", **cd),            # looking, not using
            said("2026-01-09T12:00:00Z", "cat app/tool.py; edit('app/tool.py', 1)", **cd),
            said("2026-01-09T12:00:00Z", "python3 old_lib.py", cwd="/another/repo"),      # same name, another repo
        ]))
        (cls.logs / "zsh_history").write_text(": 1767441600:0;ls\n")
        cls.code, cls.out = run("cleanup/unused_code.py", "--history", cls.logs, "--history", cls.logs / "zsh_history", cwd=root)
        cls.unused = {r["name"] for r in cls.out["unused_symbols"]}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        shutil.rmtree(cls.logs)

    def test_last_run(self):
        runs = {r["file"]: r["last_run"] for k in ("run_by_hand", "only_in_docs") for r in self.out[k] if "file" in r}
        self.assertEqual(runs["app/tool.py"], {"last": "2026-01-03", "times": 2, "by": "AI session"})
        self.assertIsNone(runs["app/documented.py"])
        self.assertIsNone(runs["app/old_lib.py"])
        self.assertEqual(self.out["history"]["files"], 2)

    def test_dead_code_is_listed(self):
        self.assertEqual(self.code, 0)
        self.assertLessEqual({"dead_one", "deadTs"}, self.unused)

    def test_live_code_is_not(self):
        self.assertFalse(self.unused & {"used", "usedTs", "by_string", "routed", "framework_calls_this",
                                        "pytest_configure", "tested_only", "test_it"})

    def test_only_a_test_uses_it(self):
        self.assertIn("tested_only", {r.get("name") for r in self.out["only_tests"]})

    def test_scripts(self):
        by_hand = {r["file"]: r.get("docs") for r in self.out["run_by_hand"]}
        self.assertIn("app/tool.py", by_hand)
        self.assertEqual(by_hand.get("app/documented.py"), ["README.md"])   # says which document names it
        self.assertIn("app/old_lib.py", {r["file"] for r in self.out["only_in_docs"]})
        self.assertNotIn("app/job.py", by_hand)
        self.assertNotIn("app/plugin_a.py", {r["file"] for r in self.out["unused_files"]})


class Dream(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.mem = self.root / "memory"
        repo(self.root, {
            "src/a.py": "def old_helper():\n    return '--old-flag'\n",
            "memory/MEMORY.md": "- [a](a.md)\n- [b](b.md)\n- [c](project-c.md)\n",
            "memory/a.md": "Call `old_helper` with `--old-flag` for this.\n",
            "memory/b.md": "He likes short emails.\n",
            "memory/project-c.md": "Take it off the todo list.\n",
        })

    def tearDown(self):
        self.tmp.cleanup()

    def ledger(self, *args):
        return run("dream/ledger.py", *args, "--memory-dir", self.mem, cwd=self.root)

    def verdicts(self, text):
        p = self.root / "v.tsv"
        p.write_text(text)
        return p

    def test_names_gone_from_the_code(self):
        args = ("dream/staleness_audit.py", "--memory-dir", self.mem)
        self.assertEqual(run(*args, cwd=self.root)[1]["gone_names"], {})
        repo(self.root, {"src/a.py": "def new_helper():\n    return 1\n"})
        out = run(*args, cwd=self.root)[1]
        self.assertEqual(set(out["gone_names"]), {"a.md"})
        self.assertIn("old_helper", out["gone_names"]["a.md"])
        self.assertFalse(out["open_claims"])   # "todo list" is not a TODO

    def test_every_memory_needs_a_verdict(self):
        self.assertEqual(self.ledger("todo")[1]["to_judge"], 3)
        code, out = self.ledger("check", "--verdicts", self.verdicts("a.md\tkeep\tin src/a.py\nb.md\tkeep\this words\n"))
        self.assertEqual((code, out["missing"]), (1, ["project-c.md"]))

    def test_a_bad_line_writes_nothing(self):
        code, _ = self.ledger("record", "--verdicts", self.verdicts("a.md\tmaybe\tx\n"))
        self.assertEqual((code, (self.mem / ".dream-ledger.json").exists()), (1, False))

    def test_only_what_moved_comes_back(self):
        v = self.verdicts("a.md\tkeep\tx\nb.md\tkeep\tx\nproject-c.md\tkeep\tx\n")
        self.assertEqual(self.ledger("check", "--verdicts", v)[0], 0)
        self.ledger("record", "--verdicts", v)
        self.assertEqual(self.ledger("todo")[1]["to_judge"], 0)
        (self.mem / "b.md").write_text("He likes long emails.\n")
        self.assertEqual(list(self.ledger("todo")[1]["files"]), ["b.md"])
        repo(self.root, {"src/a.py": "def new_helper():\n    return 1\n"})
        self.assertIn("a.md", self.ledger("todo")[1]["files"])


if __name__ == "__main__":
    unittest.main()
