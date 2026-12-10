#!/usr/bin/env python3
"""Staleness audit for dream Phase 1 (read-only).

Reads every memory file and reports three things a skim misses:
  dead_paths  - backticked repo paths a memory cites that no longer exist
  deleted     - code deleted from git AFTER the memory was last written, that the memory still names
  conflicts   - a "never"/"don't" rule in one memory whose target (a backticked path or folder) is
                named again in a NEWER memory: the model reads both and decides if they contradict

Usage: python3 staleness_audit.py [--memory-dir DIR] [--repo DIR]
Prints JSON. Exit 0 always (it is a report, not a gate).
"""
import argparse, datetime as dt, json, os, re, subprocess

PATH_RE = re.compile(r"`([~A-Za-z0-9_.][^`\s<>*{}|]*/[^`\s<>*{}|]*)`")
NEG_RE = re.compile(r"\b(?:never|don't|do not|must not)\b", re.I)
TICK_RE = re.compile(r"`([^`\n]+)`")
RARE = 3  # a conflict target named in more memories than this is treated as a shared pointer


def default_memory_dir(repo):
    return os.path.expanduser("~/.claude/projects/" + repo.replace("/", "-") + "/memory")


def git(repo, *args):
    try:
        return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=120).stdout
    except Exception:
        return ""


def memory_date(path, text):
    m = re.search(r"^\s*modified:\s*(\d{4}-\d{2}-\d{2})", text, re.M)
    if m:
        return dt.datetime.fromisoformat(m.group(1)).replace(tzinfo=dt.timezone.utc)
    return dt.datetime.fromtimestamp(os.path.getmtime(path), dt.timezone.utc)


def body(text):
    if text.startswith("---"):
        i = text.find("\n---", 3)
        if i != -1:
            return text[i + 4:]
    return text


def resolve(repo, p):
    """Absolute path for a cited path, or None when it isn't checkable (URL, fragment)."""
    p = p.rstrip(".,:;)")
    if "://" in p or p.startswith("//"):
        return None
    if p.startswith("~"):
        return os.path.expanduser(p)
    if p.startswith("/"):
        return p
    # Only repo-rooted paths are checkable: "graphics/" or "kvli.link/x" are fragments/URLs.
    if not os.path.isdir(os.path.join(repo, p.split("/")[0])):
        return None
    return os.path.join(repo, p)


def target(tok):
    """A rule's target, normalised: cut at the first placeholder so `x/<project>/` matches `x/abc/`."""
    return re.split(r"[<{*]", tok)[0].rstrip("/ ").lower()


def deleted_paths(repo):
    """{path: deletion datetime} for files deleted in git history and absent now."""
    out = git(repo, "log", "--diff-filter=D", "--name-only", "--format=@@%cI")
    when, res = None, {}
    for line in out.splitlines():
        if line.startswith("@@"):
            when = dt.datetime.fromisoformat(line[2:])
        elif line.strip() and when and not os.path.exists(os.path.join(repo, line)):
            res.setdefault(line, when)  # log is newest first: keep the latest deletion
    dirs = {}
    for p, w in res.items():
        parts = p.split("/")
        for k in range(2, len(parts)):
            d = "/".join(parts[:k])
            if not os.path.exists(os.path.join(repo, d)):
                dirs[d] = max(dirs.get(d, w), w)
    return res, dirs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.getcwd())
    ap.add_argument("--memory-dir")
    a = ap.parse_args()
    repo = git(a.repo, "rev-parse", "--show-toplevel").strip() or os.path.abspath(a.repo)
    mdir = a.memory_dir or default_memory_dir(repo)
    files, dirs = deleted_paths(repo)
    base_count = {}
    for p in files:
        b = os.path.basename(p)
        base_count[b] = base_count.get(b, 0) + 1

    report = {"memory_dir": mdir, "dead_paths": {}, "deleted": {}, "conflicts": []}
    mem = {}
    for name in sorted(os.listdir(mdir)):
        if not name.endswith(".md") or name == "MEMORY.md" or name.startswith("index"):
            continue
        path = os.path.join(mdir, name)
        text = open(path, encoding="utf-8").read()
        b, mdate = body(text), memory_date(path, text)

        dead = sorted({p for p in PATH_RE.findall(b)
                       if (r := resolve(repo, p)) and not os.path.exists(r.rstrip("/"))})
        if dead:
            report["dead_paths"][name] = dead

        hits = set()
        for d, w in dirs.items():
            if w > mdate and re.search(r"(?<![\w/])" + re.escape(d) + r"(?![\w])", b):
                hits.add(f"{d}/ (deleted {w.date()})")
        for p, w in files.items():
            bn = os.path.basename(p)
            if w <= mdate or any(p.startswith(d + "/") for d in dirs if d in " ".join(hits)):
                continue
            named = p in b or (base_count[bn] == 1 and len(bn) >= 8 and "." in bn
                               and re.search(r"(?<![\w.-])" + re.escape(bn) + r"(?![\w])", b))
            if named:
                hits.add(f"{p} (deleted {w.date()})")
        if hits:
            report["deleted"][name] = sorted(hits)

        # A rule is a paragraph with a negative; its targets are the paths it names anywhere in it
        # ("Never write outside X. Reading `~/a/b/` is fine; writing there is not.").
        rules = [para.strip() for para in re.split(r"\n\s*\n", b) if NEG_RE.search(para)]
        mem[name] = (b.lower(), mdate, rules, b)

    for name, (_, mdate, rules, _) in mem.items():
        for rule in rules:
            for tok in {target(t).strip('" ') for t in TICK_RE.findall(rule) if "/" in t}:
                if len(tok) < 8 or tok.count("/") < 1:
                    continue
                naming = [n for n, (bb, _, _, _) in mem.items() if n != name and tok in bb]
                # A target many memories cite (a shared rules file, the output root) is a pointer, not
                # a contested place: only rarely named targets are worth a contradiction read.
                if not naming or len(naming) > RARE:
                    continue
                newer = sorted(n for n in naming if mem[n][1] > mdate)
                if newer:
                    report["conflicts"].append({
                        "rule_in": name, "rule": re.sub(r"\s+", " ", rule)[:220], "target": tok,
                        "newer": {n: [l.strip()[:200] for l in mem[n][3].splitlines() if tok in l.lower()][:2]
                                  for n in newer[:4]}})

    print(json.dumps(report, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
