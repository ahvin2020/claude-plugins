#!/usr/bin/env python3
"""Map every memory file to the index that points at it, so the dream audit can fan out
one reader per cluster and catch orphans both ways. Read-only; prints JSON.

An index is MEMORY.md, or any memory file that MEMORY.md links to AND that itself links
to 3+ other memory files (a sub-index, e.g. index-editor.md). Every other memory file
belongs to the first index that links it; MEMORY.md's own direct links are split by its
`### ` section headings so a big index still yields audit-sized clusters.

Run from the repo root:  python3 <skill dir>/cluster_map.py [--max-files 70]
Output: {memory_dir, total_files, total_bytes, clusters: [{name, files, bytes}],
         orphan_files (no index links them), dead_pointers (link → missing file)}
"""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

LINK = re.compile(r"\]\(([^)\s/#]+\.md)\)")


def memory_dir() -> Path:
    return Path.home() / ".claude/projects" / os.getcwd().replace("/", "-") / "memory"


def links(text: str) -> list[str]:
    return LINK.findall(text)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--max-files", type=int, default=70, help="split clusters bigger than this")
    args = ap.parse_args()
    mdir = memory_dir()
    index = mdir / "MEMORY.md"
    if not index.exists():
        print(json.dumps({"error": f"no MEMORY.md in {mdir}"}))
        return 1
    files = {p.name: p.stat().st_size for p in mdir.glob("*.md") if p.name != "MEMORY.md"}
    text = index.read_text(encoding="utf-8")

    sub_indexes = [n for n in dict.fromkeys(links(text))
                   if n in files and len(set(links((mdir / n).read_text(encoding="utf-8"))) & files.keys()) >= 3]
    owner: dict[str, str] = {}
    dead: list[dict] = []
    clusters: dict[str, list[str]] = {}

    section = "MEMORY.md"
    for line in text.splitlines():
        if line.startswith("#"):
            section = "MEMORY.md › " + line.lstrip("#").strip()
            continue
        for n in links(line):
            if n not in files:
                dead.append({"index": "MEMORY.md", "link": n})
            elif n not in sub_indexes and n not in owner:
                owner[n] = section
                clusters.setdefault(section, []).append(n)
    for sx in sub_indexes:
        owner[sx] = sx
        clusters.setdefault(sx, []).append(sx)
        for n in links((mdir / sx).read_text(encoding="utf-8")):
            if n not in files:
                dead.append({"index": sx, "link": n})
            elif n not in owner:
                owner[n] = sx
                clusters[sx].append(n)

    out = []
    for name, members in clusters.items():
        for i in range(0, len(members), args.max_files):
            chunk = members[i:i + args.max_files]
            label = name if len(members) <= args.max_files else f"{name} (part {i // args.max_files + 1})"
            out.append({"name": label, "files": chunk, "bytes": sum(files[f] for f in chunk)})
    orphans = sorted(set(files) - set(owner))
    print(json.dumps({"memory_dir": str(mdir), "total_files": len(files),
                      "total_bytes": sum(files.values()) + index.stat().st_size,
                      "clusters": out, "orphan_files": orphans, "dead_pointers": dead}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
