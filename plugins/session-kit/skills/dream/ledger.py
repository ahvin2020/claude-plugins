#!/usr/bin/env python3
"""Dream's record of which memory files were judged, so none is skipped and none is re-read for nothing.

  todo     the files that need a verdict now, each with the reasons: never judged, changed since its last
           verdict, or a new staleness_audit.py flag. Read-only. --all lists every file.
  check    --verdicts F: the todo files F has no verdict for. Exit 1 while any is missing.
  record   --verdicts F: write the verdicts, once the user has answered and the edits are done. A file that
           is gone leaves the ledger. A proposal the user turned down is recorded as keep, with that reason.

F is TSV without a header: file name, verdict (keep | fix | merge | remove), reason. --verdicts can repeat.
The ledger is <memory dir>/.dream-ledger.json. Prints JSON.
"""
import argparse, datetime as dt, hashlib, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import staleness_audit as sa

LEDGER = ".dream-ledger.json"
VERDICTS = ("keep", "fix", "merge", "remove")


def digest(path):
    return hashlib.sha1(open(path, "rb").read()).hexdigest()[:12]


def memory_files(mdir):
    return sorted(n for n in os.listdir(mdir) if n.endswith(".md") and n != "MEMORY.md")


def load(mdir):
    try:
        return json.load(open(os.path.join(mdir, LEDGER), encoding="utf-8"))
    except (OSError, ValueError):
        return {"last_run": None, "files": {}}


def flags(repo, mdir, led):
    """{file name: [flag]} from the staleness audit."""
    judged = {n: dt.datetime.fromisoformat(e["judged"]) for n, e in led["files"].items()
              if os.path.exists(os.path.join(mdir, n)) and digest(os.path.join(mdir, n)) == e["hash"]}
    rep, out = sa.audit(repo, mdir, judged), {}
    for kind in ("dead_paths", "deleted", "gone_names", "code_moved", "dated", "open_claims"):
        for name, hits in rep[kind].items():
            out.setdefault(name, []).extend(f"{kind}: {h}" for h in hits)
    for c in rep["conflicts"]:
        out.setdefault(c["rule_in"], []).append(f"conflicts: {c['target']} also in {', '.join(c['newer'])}")
    return out


def todo(repo, mdir, led, everything=False):
    found, res = flags(repo, mdir, led), {}
    for n in memory_files(mdir):
        e, now = led["files"].get(n), found.get(n, [])
        if not e:
            why = ["never judged"] + now
        elif digest(os.path.join(mdir, n)) != e["hash"]:
            why = ["changed since its last verdict"] + now
        else:
            why = [f for f in now if f not in e.get("flags", [])]
        if why or everything:
            res[n] = why
    return res


def read_verdicts(paths):
    out, bad = {}, []
    for p in paths:
        for line in open(p, encoding="utf-8"):
            if not line.strip():
                continue
            c = [x.strip() for x in line.rstrip("\n").split("\t")]
            if len(c) < 3 or c[1] not in VERDICTS or not c[2]:
                bad.append(line.strip()[:160])
            else:
                out[os.path.basename(c[0])] = (c[1], c[2])
    return out, bad


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["todo", "check", "record"])
    ap.add_argument("--verdicts", action="append", default=[])
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--repo")
    ap.add_argument("--memory-dir")
    a = ap.parse_args()
    repo, mdir = sa.locate(a.repo, a.memory_dir)
    led = load(mdir)

    if a.mode == "todo":
        t = todo(repo, mdir, led, a.all)
        print(json.dumps({"last_run": led["last_run"], "memories": len(memory_files(mdir)), "to_judge": len(t),
                          "files": t}, indent=1, ensure_ascii=False))
        return 0

    verdicts, bad = read_verdicts(a.verdicts)
    if a.mode == "check":
        missing = [n for n in todo(repo, mdir, led, a.all) if n not in verdicts]
        print(json.dumps({"judged": len(verdicts), "missing": missing, "bad_lines": bad}, indent=1, ensure_ascii=False))
        return 1 if missing or bad else 0

    if bad:
        print(json.dumps({"error": "bad lines, nothing written", "bad_lines": bad}, ensure_ascii=False))
        return 1
    now, here = dt.datetime.now(dt.timezone.utc), set(memory_files(mdir))
    led["files"] = {n: e for n, e in led["files"].items() if n in here}
    for n, (v, why) in verdicts.items():
        if n in here:
            led["files"][n] = {"hash": digest(os.path.join(mdir, n)), "verdict": v, "reason": why,
                               "judged": now.isoformat(timespec="seconds")}
    left = flags(repo, mdir, led)   # what still shows after this verdict was seen: only a new flag reopens a file
    for n in verdicts:
        if n in here:
            led["files"][n]["flags"] = left.get(n, [])
    led["last_run"] = now.date().isoformat()
    path = os.path.join(mdir, LEDGER)
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(led, fh, indent=1, ensure_ascii=False, sort_keys=True)
        fh.write("\n")
    os.replace(path + ".tmp", path)
    print(json.dumps({"ledger": path, "recorded": sum(n in here for n in verdicts), "in_ledger": len(led["files"]),
                      "memories": len(here)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
