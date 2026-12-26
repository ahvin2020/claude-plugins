#!/usr/bin/env python3
"""When was a script last run? Looks in this machine's terminal history and saved AI sessions (read-only).

A script no code names may still be started by a person or by an AI in a chat. This finds those runs, so nobody has
to be asked. `--help` runs don't count: that is looking, not using.

Usage: python3 last_runs.py [--repo DIR] [--history DIR_OR_FILE ...] FILE [FILE ...]
  FILE       path from the repo root
  --history  look here instead of the usual places (~/.claude/projects, ~/.codex/sessions, ~/.gemini/tmp, shell history)
Prints JSON: {"runs": {FILE: {"last", "times", "by"} or null}, "searched": {"files", "since"}}
null = no run found since `since`, not "never run": older sessions are deleted over time, and other machines aren't seen.
"""
import argparse, datetime, json, os, re, subprocess
from concurrent.futures import ProcessPoolExecutor

HOME = os.path.expanduser("~")
SESSIONS = [os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or HOME + "/.claude", "projects"),
            HOME + "/.codex/sessions", HOME + "/.codex/archived_sessions", HOME + "/.gemini/tmp"]
SHELLS = [HOME + "/.zsh_history", HOME + "/.bash_history"]
COMMAND_KEYS = {"command", "cmd", "arguments", "input"}
KEY_BYTES = [f'"{k}"'.encode() for k in COMMAND_KEYS]
RUNNER = r"(?:python[\d.]*|node|bun|deno|tsx|ts-node|bash|zsh|sh|ruby|perl)(?:\s+(?:run|-(?!m\b)\S+))*\s+"
START = r"(?:^|[;&|(\n]|\\n|\bthen|\bdo)\s*"      # where a shell command can begin


def patterns(files):
    out = {}
    for f in files:
        base = re.escape(os.path.basename(f))
        module = re.escape(f.rsplit(".", 1)[0].replace("/", "."))
        out[f] = re.compile(rf"(?:{RUNNER}[\"'\\]*|{START}(?=[\w.~$/-]*/))(?P<path>[^\s\"';|&()\\]*?{base})(?![\w.-])"
                            rf"(?P<args>[^\n;|&]*)|-m\s+(?P<mod>{module})(?![\w.])(?P<margs>[^\n;|&]*)")
    return out


def ran(cmd, f, pat, repo, cwd):
    """Does this shell command run repo file `f`? A bare name counts only when the command ran inside the repo."""
    for m in pat.finditer(cmd):
        if re.search(r"(^|\s)(--help|-h)\b", m["args"] or m["margs"] or ""):
            continue
        inside = bool(cwd) and (cwd + "/").startswith(repo + "/")
        if m["mod"] or ("/" + m["path"]).endswith("/" + f) or inside or repo in cmd:
            return True
    return False


def day(ts):
    try:
        if isinstance(ts, (int, float)):
            return datetime.datetime.fromtimestamp(ts / 1000 if ts > 1e11 else ts).date().isoformat()
        return datetime.datetime.fromisoformat(str(ts).replace("Z", "+00:00")).astimezone().date().isoformat()
    except (ValueError, OSError, OverflowError):
        return ""


def commands(o, ts="", cwd=""):
    """Every command string in one JSON record, with the nearest timestamp and folder above it."""
    if isinstance(o, dict):
        ts, cwd = o.get("timestamp") or ts, o.get("cwd") if isinstance(o.get("cwd"), str) else cwd
        for k, v in o.items():
            if k in COMMAND_KEYS and isinstance(v, str):
                yield v, ts, cwd
            elif k in COMMAND_KEYS and isinstance(v, list) and all(isinstance(x, str) for x in v):
                yield " ".join(v), ts, cwd
            elif isinstance(v, (dict, list)):
                yield from commands(v, ts, cwd)
    elif isinstance(o, list):
        for x in o:
            yield from commands(x, ts, cwd)


def search(job):
    path, files, repo = job
    needles = [os.path.basename(f).rsplit(".", 1)[0].encode() for f in files]
    hits = set()
    try:
        with open(path, "rb") as fh:
            pats, stem = patterns(files), {f: os.path.basename(f).rsplit(".", 1)[0] for f in files}
            shell = not path.endswith((".jsonl", ".json"))
            for line in [fh.read()] if path.endswith(".json") else fh:
                # the logs run to gigabytes: drop the lines without a command before looking for each file
                if not shell and not any(k in line for k in KEY_BYTES):
                    continue
                if not any(n in line for n in needles):
                    continue
                if shell:
                    text = line.decode("utf-8", "replace")
                    m = re.match(r": (\d+):\d+;(.*)", text, re.S)
                    found = [(m[2], int(m[1]), "") if m else (text, "", "")]
                else:
                    try:
                        found = commands(json.loads(line))
                    except ValueError:
                        continue
                for cmd, ts, cwd in found:
                    # a session record without a time is a copy of an earlier one
                    if shell or ts:
                        hits |= {(f, day(ts), str(ts), "terminal" if shell else "AI session")
                                 for f, p in pats.items() if stem[f] in cmd and ran(cmd, f, p, repo, cwd)}
    except (OSError, ValueError):
        pass
    return hits


def last_runs(repo, files, history=None):
    files, repo = list(files), os.path.realpath(repo)
    where = history if history is not None else SESSIONS + SHELLS
    logs = [w for w in where if os.path.isfile(w)]
    for d in where:
        for root, _, names in os.walk(d):
            logs += [os.path.join(root, n) for n in names if n.endswith((".jsonl", ".json"))]
    jobs = [(p, files, repo) for p in logs]
    if not files or not jobs:
        found = []
    elif len(jobs) < 50:
        found = map(search, jobs)
    else:
        with ProcessPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
            found = list(pool.map(search, jobs, chunksize=16))
    hits = set().union(*found)
    runs = {}
    for f in files:
        mine = [h for h in hits if h[0] == f]
        last = max(mine, key=lambda h: h[1], default=None)
        runs[f] = {"last": last[1] or "date unknown", "times": len(mine), "by": last[3]} if last else None
    since = min((os.path.getmtime(p) for p in logs if os.path.exists(p)), default=None)
    return {"runs": runs, "searched": {"files": len(logs), "since": day(since) if since else None}}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+")
    ap.add_argument("--repo", default=os.getcwd())
    ap.add_argument("--history", action="append", metavar="DIR_OR_FILE")
    a = ap.parse_args()
    top = subprocess.run(["git", "-C", a.repo, "rev-parse", "--show-toplevel"], capture_output=True, text=True).stdout.strip()
    print(json.dumps(last_runs(top or a.repo, a.files, a.history), indent=1))


if __name__ == "__main__":
    main()
