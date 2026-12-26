#!/usr/bin/env python3
"""Unused-code scan for cleanup Phase 1 (read-only).

Finds code nothing else names: Python functions, classes and methods, JavaScript/TypeScript exports,
and whole code files. It searches for names, it does not run anything, so every hit is a lead to check.

  unused_symbols   no other code names it
  only_tests       only test files name it
  unused_files     no other code imports or names the file
  run_by_hand      same, but the file is a runnable script: someone may start it themselves
  only_in_docs     only a document (.md) names it: still documented, or the document is out of date
Each hit has `check` when something could still reach it without naming it. Each whole file has `last_run`: when a person
or an AI chat last ran it on this machine (last_runs.py), null when no run was found since `history.since`.

What it cannot see: a name that is also used for something else (it stays silent), a name built from
pieces at run time, use from another repo. An import on its own does not count as use.
Left out on purpose: methods of a class with a parent class, and `pytest_*` hooks (called by name from outside).

Usage: python3 unused_code.py [--repo DIR] [--exclude PREFIX ...]
  --exclude  folders that hold outputs, data or generated copies, not code (repeatable)
  --history  where to look for past runs, instead of this machine's terminal history and AI sessions (repeatable)
Prints JSON. Exit 0 always (it is a report, not a gate).
"""
import argparse, ast, collections, hashlib, io, json, os, re, subprocess, tokenize

from last_runs import last_runs

JS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
CODE = (".py", *JS, ".sh", ".html", ".css", ".json", ".toml", ".yml", ".yaml", ".cfg", ".ini", ".plist")
DOCS = (".md", ".mdx", ".rst", ".txt")
BIG = 1_500_000
SKIP_DIRS = re.compile(r"(^|/)(node_modules|dist|build|vendor|\.venv|venv|__pycache__)/")
# Names a framework or the language calls by itself.
ENTRY_FILES = re.compile(r"(^|/)(__init__|__main__|conftest|setup|manage|index|main|app|root)\.\w+$|\.config\.\w+$|\.d\.ts$")
HARMLESS_DECORATORS = {"dataclass", "staticmethod", "classmethod", "property", "lru_cache", "cache",
                       "cached_property", "contextmanager", "wraps", "abstractmethod"}
WORD = re.compile(r"[A-Za-z_$][\w$]*")
JS_EXPORT = re.compile(r"^export\s+(?:default\s+)?(?:declare\s+)?(?:async\s+)?(?:abstract\s+)?"
                       r"(function\*?|const|let|var|class|type|interface|enum)\s+([A-Za-z_$][\w$]*)", re.M)
JS_IMPORT = re.compile(r"^\s*(?:import|export)\b[^;'\"`]*?\bfrom\s*(['\"])([^'\"]+)\1;?", re.M)
JS_COMMENT = re.compile(r"/\*.*?\*/|(?<![:'\"`/])//[^\n]*", re.S)


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, errors="replace")
    return r.stdout


def is_test(path):
    b = os.path.basename(path).lower()
    return bool(re.match(r"test_|conftest", b) or re.search(r"(_test|\.test|\.spec)\.\w+$", b)
                or re.search(r"(^|/)(tests?|__tests__|e2e|fixtures)/", path.lower()))


class PyFile:
    """Names used in one Python file, by line, without comments, docstrings, plain imports or definitions."""

    def __init__(self, text):
        self.uses = collections.defaultdict(list)
        self.defs = []         # (name, first line, last line, kind)
        self.modules = set()   # words in import statements
        self.runnable = '__name__ == "__main__"' in text or "__name__ == '__main__'" in text or text.startswith("#!")
        self.tree = ast.parse(text)
        skip = set()           # lines of imports and docstrings
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                skip.update(range(node.lineno, node.end_lineno + 1))
                for w in WORD.findall(getattr(node, "module", None) or ""):
                    self.modules.add(w)
                for a in node.names:
                    self.modules.update(WORD.findall(a.name))
                    if a.asname and a.asname != a.name:      # used under another name from here on
                        self.uses[a.name.split(".")[-1]].append(node.lineno)
            body = getattr(node, "body", None)
            if isinstance(body, list) and body and isinstance(body[0], ast.Expr) \
                    and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                skip.update(range(body[0].lineno, body[0].end_lineno + 1))
        prev = ""
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            line = tok.start[0]
            if tok.type == tokenize.NAME:
                if prev not in ("def", "class") and line not in skip:
                    self.uses[tok.string].append(line)
            elif tok.type != tokenize.COMMENT and tok.type != tokenize.OP and line not in skip:
                for w in WORD.findall(tok.string):           # strings: getattr, registries, commands
                    self.uses[w].append(line)
            if tok.type not in (tokenize.NL, tokenize.COMMENT):
                prev = tok.string
        for node in self.tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._add(node, "function")
            elif isinstance(node, ast.ClassDef):
                self._add(node, "class")
                for m in [] if node.bases else node.body:    # a parent class may call an override
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and not m.name.startswith("__"):
                        self._add(m, "method")

    def _add(self, node, kind):
        if node.name.startswith("pytest_"):
            return
        for d in node.decorator_list:
            f = d.func if isinstance(d, ast.Call) else d
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if name not in HARMLESS_DECORATORS:
                return                                       # a decorator can register it (route, fixture)
        self.defs.append((node.name, node.lineno, node.end_lineno, kind))


def scan(repo, exclude=(), history=None):
    keep = lambda f: f and not SKIP_DIRS.search(f) and not any(f.startswith(x.rstrip("/") + "/") for x in exclude)
    tracked = [f for f in git(repo, "ls-files").splitlines() if keep(f)]
    new = [f for f in git(repo, "ls-files", "-o", "--exclude-standard").splitlines() if keep(f)]
    text, seen = {}, set()
    for f in [*tracked, *new]:
        p = os.path.join(repo, f)
        if not f.endswith(CODE + DOCS) or ".min." in f or not os.path.isfile(p) or os.path.getsize(p) > BIG:
            continue
        t = open(p, encoding="utf-8", errors="replace").read()
        h = hashlib.sha1(t.encode()).hexdigest()
        if t.strip() and h in seen:                          # a generated or synced copy is not a second user
            continue
        seen.add(h)
        text[f] = t

    py, code_words, doc_words, js_imports = {}, {}, {}, {}
    for f, t in text.items():
        if f.endswith(".py"):
            try:
                py[f] = PyFile(t)
                code_words[f] = {w: len(n) for w, n in py[f].uses.items()}
                continue
            except (SyntaxError, tokenize.TokenError, ValueError):
                pass
        if f.endswith(JS):
            t = JS_COMMENT.sub(" ", t)
            js_imports[f] = [m.group(2) for m in JS_IMPORT.finditer(t)]
            js_imports[f] += re.findall(r"(?:import|require)\(\s*['\"]([^'\"]+)", t)
            js_imports[f] += re.findall(r"^\s*import\s+['\"]([^'\"]+)", t, re.M)
            # drop import lines, but keep what is renamed there: it is used under the new name
            t = JS_IMPORT.sub(lambda m: " ".join(re.findall(r"([\w$]+)\s+as\s", m.group(0))), t)
        (doc_words if f.endswith(DOCS) else code_words)[f] = collections.Counter(WORD.findall(t))

    users = collections.defaultdict(set)
    for f, words in code_words.items():
        for w in words:
            users[w].add(f)
    docs = collections.defaultdict(set)
    for f, words in doc_words.items():
        for w in words:
            docs[w].add(f)

    out = {k: [] for k in ("unused_symbols", "only_tests", "unused_files", "run_by_hand", "only_in_docs")}
    tracked_set, n_defs = set(tracked), 0

    def report(f, line, name, kind, size, others, note):
        tests = sorted(o for o in others if is_test(o))
        if len(tests) < len(others):
            return
        row = {"at": f"{f}:{line}", "name": name, "kind": kind, "lines": size}
        if note:
            row["check"] = note
        if tests:
            out["only_tests"].append({**row, "tests": tests[:3]})
        elif docs.get(name):
            out["only_in_docs"].append({**row, "docs": sorted(docs[name])[:3]})
        else:
            out["unused_symbols"].append(row)

    for f, p in py.items():
        if is_test(f) or f not in tracked_set:
            continue
        for name, a, b, kind in p.defs:
            n_defs += 1
            if any(not a <= n <= b for n in p.uses.get(name, ())):   # its own body does not count
                continue
            report(f, a, name, kind, b - a + 1, users[name] - {f}, "")
    for f in js_imports:
        if is_test(f) or f not in tracked_set:
            continue
        for m in JS_EXPORT.finditer(text[f]):
            n_defs += 1
            name = m.group(2)
            if code_words[f][name] > 1:
                continue
            note = "a framework may load the default export by file" if "default" in m.group(0) else ""
            report(f, text[f].count("\n", 0, m.start()) + 1, name, "export " + m.group(1), None, users[name] - {f}, note)

    # Whole files
    sources = [f for f in text if f.endswith((".py", *JS)) and f in tracked_set]
    stems = collections.Counter(os.path.basename(f).rsplit(".", 1)[0] for f in sources)
    names = collections.Counter(os.path.basename(f) for f in text)
    blob = {f: t for f, t in text.items() if not f.endswith(DOCS)}
    lister = re.compile(r"\b(i?r?glob|listdir|iterdir|scandir|readdir(Sync)?)\b")
    list_lines = [(f, line) for f, t in blob.items() for line in t.splitlines() if len(line) < 400 and lister.search(line)]
    js_targets = collections.defaultdict(set)
    for f, specs in js_imports.items():
        for s in specs:
            s = s.split("?")[0]
            t = os.path.normpath(os.path.join(os.path.dirname(f), s)) if s.startswith(".") else s
            js_targets[re.sub(r"\.(tsx?|jsx?|mjs|cjs)$", "", t)].add(f)
    for f in sources:
        if is_test(f) or ENTRY_FILES.search(f):
            continue
        base = os.path.basename(f)
        stem, folder = base.rsplit(".", 1)[0], os.path.basename(os.path.dirname(f))
        plain = names[base] == 1
        path_re = re.compile((r"(?<![\w-])" if plain else r"(?<![\w-])" + re.escape(folder) + r"[/\\.]")
                             + re.escape(base) + r"(?![\w])")
        others = {o for o, t in blob.items() if o != f and base in t and path_re.search(t)}
        if f.endswith(".py"):
            for o, p in py.items():
                if o != f and stem in p.modules and (stems[stem] == 1 or folder in p.modules
                                                     or os.path.dirname(o) == os.path.dirname(f)):
                    others.add(o)
        else:
            noext = f.rsplit(".", 1)[0]
            for t, src in js_targets.items():
                if t == noext or (not t.startswith("..") and noext.endswith("/" + re.sub(r"^[@~]/", "", t))):
                    others |= src - {f}
        # loaded by name: a registry's "wheel" -> kits/wheel.py, import_module("app.wheel"), "app.wheel:run", python -m app.wheel
        by_name = re.compile(r"(?:['\"`]|-m[\s'\",]+)(?:[\w$-]+\.)*" + re.escape(stem) + r"(?:['\"`:\s]|$)")
        others |= {o for o in users.get(stem, ()) if o != f and by_name.search(blob.get(o, ""))}
        tests = sorted(o for o in others if is_test(o))
        if len(tests) < len(others):
            continue
        row = {"file": f, "lines": text[f].count("\n") + 1,
               "last_changed": git(repo, "log", "-1", "--format=%cs", "--", f).strip()}
        by_pattern = sorted({g for g, line in list_lines if g != f and folder
                             and re.search(r"['\"/]" + re.escape(folder) + r"['\"/]", line)})
        if by_pattern:
            row["check"] = f"{by_pattern[0]} lists the files in {folder}/: it may load this one that way"
        cited = sorted(d for d in doc_words if path_re.search(text[d]))
        if tests:
            row["tests"] = tests[:3]
        if cited:
            row["docs"] = cited[:3]
        runnable = py[f].runnable if f in py else text[f].startswith("#!")
        out["run_by_hand" if runnable else "only_tests" if tests else "only_in_docs" if cited else "unused_files"].append(row)

    rows = [r for k in ("unused_files", "run_by_hand", "only_tests", "only_in_docs") for r in out[k] if "file" in r]
    past = last_runs(repo, [r["file"] for r in rows], history)
    for r in rows:
        r["last_run"] = past["runs"][r["file"]]
    out["history"] = past["searched"]
    out["scanned"] = {"files": len(text), "definitions": n_defs, "excluded": list(exclude)}
    out["counts"] = {k: len(v) for k, v in out.items() if isinstance(v, list)}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=os.getcwd())
    ap.add_argument("--exclude", action="append", default=[], metavar="PREFIX")
    ap.add_argument("--history", action="append", metavar="DIR_OR_FILE")
    a = ap.parse_args()
    repo = git(a.repo, "rev-parse", "--show-toplevel").strip() or os.path.abspath(a.repo)
    print(json.dumps(scan(repo, a.exclude, a.history), indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
