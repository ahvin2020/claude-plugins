#!/usr/bin/env python3
"""Staleness audit for dream Phase 1 (read-only).

Reads every memory file and reports what a skim misses:
  dead_paths  - backticked repo paths a memory cites that no longer exist
  deleted     - code deleted from git AFTER the memory was last written, that the memory still names
  conflicts   - a "never"/"don't" rule in one memory whose target (a backticked path or folder) is
                named again in a NEWER memory: the model reads both and decides if they contradict
  gone_names  - backticked function, setting or flag names that used to be in the repo and no longer are
  code_moved  - files a memory cites that were committed to after the memory was last written or judged
  dated       - "as of / checked / verified <date>" stamps more than DATED_DAYS old
  open_claims - a line in a project memory that says "waiting", "pending", "not yet", "TODO" and was written
                more than OPEN_DAYS ago (its own age, from git blame): is it still open?

A memory's age is its last git commit (or its last dream verdict, see ledger.py), else `modified:`, else mtime.
Every hit is a lead to check against the code, not a verdict.

Usage: python3 staleness_audit.py [--memory-dir DIR] [--repo DIR]
Prints JSON. Exit 0 always (it is a report, not a gate).
"""
import argparse, datetime as dt, json, os, re, subprocess
from concurrent.futures import ThreadPoolExecutor

PATH_RE = re.compile(r"`([~A-Za-z0-9_.][^`\s<>*{}|]*/[^`\s<>*{}|]*)`")
NEG_RE = re.compile(r"\b(?:never|don't|do not|must not)\b", re.I)
TICK_RE = re.compile(r"`([^`\n]+)`")
NAME_RE = re.compile(r"^(--[a-z][a-z0-9-]{2,}|[A-Za-z_]\w*(?:_\w+|[a-z][A-Z]\w*))(?:\(\))?$")
STAMP_RE = re.compile(r"\b(?:as of|as at|checked|verified|measured|updated)\b[^\n]{0,20}?(\d{1,2} [A-Z][a-z]{2,8} \d{4}|\d{4}-\d{2}-\d{2})", re.I)
OPEN_RE = re.compile(r"\b(waiting (?:for|on)|pending|not yet|(?-i:TODO)|to be (?:done|built|decided)|in progress|still open|next step)\b", re.I)
DATED_DAYS, OPEN_DAYS = 60, 10
SNAPSHOTS = 8  # past commits searched for a name that is gone today
RARE = 3  # a conflict target named in more memories than this is treated as a shared pointer


def default_memory_dir(repo):
    return os.path.expanduser("~/.claude/projects/" + repo.replace("/", "-") + "/memory")


def git(repo, *args):
    try:
        return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=120).stdout
    except Exception:
        return ""


def commit_dates(mdir):
    """{file name: last commit datetime} for memory files under git with no uncommitted change."""
    real = os.path.realpath(mdir)
    dirty = {os.path.basename(l[3:].strip('"')) for l in git(real, "status", "--porcelain", "--", ".").splitlines()}
    when, res = None, {}
    for line in git(real, "log", "--name-only", "--format=@@%cI", "--", ".").splitlines():
        if line.startswith("@@"):
            when = dt.datetime.fromisoformat(line[2:])
        elif line.strip():
            res.setdefault(os.path.basename(line), when)  # newest first
    return {n: w for n, w in res.items() if n not in dirty}


def commits_by_file(repo):
    """{repo path: [commit datetime, newest first]}"""
    when, res = None, {}
    for line in git(repo, "log", "--name-only", "--format=@@%cI").splitlines():
        if line.startswith("@@"):
            when = dt.datetime.fromisoformat(line[2:])
        elif line.strip():
            res.setdefault(line, []).append(when)
    return res


def gone_names(repo, mdir, names):
    """The names no tracked file outside the memory dir has today, but a past commit had."""
    if not names:
        return set()
    real, top = os.path.realpath(mdir), os.path.realpath(repo)
    skip = [f":(exclude){os.path.relpath(real, top)}"] if real.startswith(top + os.sep) else []

    # Every word in the tree, matched here: git is very slow at searching for many names at once.
    def present(wanted, *rev):
        out = set(git(repo, "grep", "-IohE", "-e", r"--[a-z][a-z0-9_-]{2,}|[A-Za-z0-9_]+", *rev, "--", ".", *skip).split("\n"))
        return wanted & (out | {w for t in out if t.startswith("--") for w in t.split("-")})

    absent = names - present(names)
    log = git(repo, "log", "--format=%H").split()
    revs = log[::max(1, len(log) // SNAPSHOTS)] + log[-1:]
    with ThreadPoolExecutor(4) as pool:
        return set().union(*pool.map(lambda rev: present(absent, rev), revs))


def line_dates(mdir, name):
    """[datetime each line was last written], or [] when the file isn't in git."""
    out = git(os.path.realpath(mdir), "blame", "--line-porcelain", "--", name)
    return [dt.datetime.fromtimestamp(int(t), dt.timezone.utc) for t in re.findall(r"^committer-time (\d+)$", out, re.M)]


def parse_day(s):
    for f in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, f).date()
        except ValueError:
            pass
    return None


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


def locate(repo=None, memory_dir=None):
    repo = repo or os.getcwd()
    repo = git(repo, "rev-parse", "--show-toplevel").strip() or os.path.abspath(repo)
    return repo, memory_dir or default_memory_dir(repo)


def audit(repo, mdir, judged=None):
    """`judged` = {file name: datetime of its last dream verdict}: later of that and its last write counts."""
    judged = judged or {}
    today = dt.date.today()
    with ThreadPoolExecutor(3) as pool:
        jobs = [pool.submit(f, x) for f, x in ((commit_dates, mdir), (commits_by_file, repo), (deleted_paths, repo))]
        committed, history, (files, dirs) = (j.result() for j in jobs)
    base_count = {}
    for p in files:
        b = os.path.basename(p)
        base_count[b] = base_count.get(b, 0) + 1

    report = {"memory_dir": mdir, "dead_paths": {}, "deleted": {}, "gone_names": {}, "code_moved": {},
              "dated": {}, "open_claims": {}, "conflicts": []}
    ticked = {}
    mem = {}
    for name in sorted(os.listdir(mdir)):
        if not name.endswith(".md") or name == "MEMORY.md" or name.startswith("index"):
            continue
        path = os.path.join(mdir, name)
        text = open(path, encoding="utf-8").read()
        b, mdate = body(text), committed.get(name) or memory_date(path, text)
        mdate = max(mdate, judged.get(name, mdate))

        dead = sorted({p for p in PATH_RE.findall(b)
                       if (r := resolve(repo, p)) and not os.path.exists(r.rstrip("/"))})
        if dead:
            report["dead_paths"][name] = dead

        hits = set()
        for d, w in dirs.items():
            if w > mdate and d in b and re.search(r"(?<![\w/])" + re.escape(d) + r"(?![\w])", b):
                hits.add(f"{d}/ (deleted {w.date()})")
        for p, w in files.items():
            bn = os.path.basename(p)
            if w <= mdate or any(p.startswith(d + "/") for d in dirs if d in " ".join(hits)):
                continue
            named = p in b or (base_count[bn] == 1 and len(bn) >= 8 and "." in bn and bn in b
                               and re.search(r"(?<![\w.-])" + re.escape(bn) + r"(?![\w])", b))
            if named:
                hits.add(f"{p} (deleted {w.date()})")
        if hits:
            report["deleted"][name] = sorted(hits)

        ticked[name] = {m.group(1) for t in TICK_RE.findall(b) if (m := NAME_RE.match(t.strip()))}
        moved = {}
        for p in {p.rstrip(".,:;)/") for p in PATH_RE.findall(b)}:
            n = sum(w > mdate for w in history.get(p.split(":")[0], []))
            if n:
                moved[p] = n
        if moved:
            report["code_moved"][name] = dict(sorted(moved.items(), key=lambda kv: (-kv[1], kv[0]))[:6])
        old = sorted({m.group(0) for m in STAMP_RE.finditer(b)
                      if (d := parse_day(m.group(1))) and (today - d).days > DATED_DAYS})
        if old:
            report["dated"][name] = old
        if (name.startswith("project") or re.search(r"^\s*type:\s*project\b", text, re.M)) and OPEN_RE.search(b):
            ages, seen = line_dates(mdir, name), judged.get(name)
            opens = []
            for i, l in enumerate(text.splitlines()):
                wrote = ages[i] if i < len(ages) else mdate
                if OPEN_RE.search(l) and l.strip() in b and (today - max(wrote, seen or wrote).date()).days > OPEN_DAYS:
                    opens.append(l.strip()[:200])
            if opens:
                report["open_claims"][name] = opens[:5]

        # A rule is a paragraph with a negative; its targets are the paths it names anywhere in it
        # ("Never write outside X. Reading `~/a/b/` is fine; writing there is not.").
        rules = [para.strip() for para in re.split(r"\n\s*\n", b) if NEG_RE.search(para)]
        mem[name] = (b.lower(), mdate, rules, b)

    gone = gone_names(repo, mdir, set().union(*ticked.values()) if ticked else set())
    for name, names in ticked.items():
        if names & gone:
            report["gone_names"][name] = sorted(names & gone)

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

    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo")
    ap.add_argument("--memory-dir")
    a = ap.parse_args()
    print(json.dumps(audit(*locate(a.repo, a.memory_dir)), indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
