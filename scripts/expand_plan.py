#!/usr/bin/env python3
"""Plan a dataset expansion: coverage matrix, per-cell targets, agent families.

The extraction stage produces a small core set that is unevenly distributed
over the design space (some constructions, some criteria, some example types
are absent).  This script measures that distribution and turns it into work
orders:

* every cell of the cross-classified tag space gets an ``existing`` count and a
  ``target`` count (``--per-cell`` for non-empty cells, ``--min-per-cell`` for
  cells declared with ``--cells`` but not yet witnessed);
* each cell is anchored to the textbook chunks that can justify an item in that
  cell (a chunk whose tags cover the cell's dimensions);
* cells are grouped into *families* along ``--family-dim`` so that each family
  can be handed to one agent as one pipeline with a shared theory anchor, which
  is what keeps expansion items consistent instead of 200 unrelated snippets.

Outputs ``plan.json`` and one prompt file per family under ``--out-dir``.
Nothing here executes model calls; the prompts are for the agent runtime.
"""

import argparse
import json
import os
import sys
from collections import Counter, defaultdict

import tts_common as T


def load_core(paths):
    rows = []
    for path in paths:
        rows.extend(T.iter_jsonl(path))
    return rows


def load_chunks(path):
    data = T.read_json(path)
    chunks = data.get("chunks", []) if isinstance(data, dict) else data
    return {c["id"]: c for c in chunks if "id" in c}


def chunk_matches(chunk, wanted):
    tags = chunk.get("tags") or {}
    return all(str(tags.get(dim)) == value for dim, value in wanted.items())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--core", nargs="+", required=True)
    ap.add_argument("--chunks", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--dims", default="example_type,construction",
                    help="comma separated tag dimensions that define a cell")
    ap.add_argument("--per-cell", type=int, default=4,
                    help="target item count for a cell that already has items")
    ap.add_argument("--min-per-cell", type=int, default=1,
                    help="target item count for a declared but empty cell")
    ap.add_argument("--cells", default="",
                    help="JSON file listing cells to force into the plan, "
                         "e.g. [{\"example_type\": \"lower_bound\"}]")
    ap.add_argument("--family-dim", default="",
                    help="dimension used to group cells into agent families "
                         "(default: the first --dims entry)")
    ap.add_argument("--seeds", type=int, default=2, help="seed records per family")
    ap.add_argument("--book", default="", help="book slug used in prompt titles")
    args = ap.parse_args(argv)

    dims = [d.strip() for d in args.dims.split(",") if d.strip()]
    fam_dim = args.family_dim or dims[0]
    if fam_dim not in dims:
        dims = [fam_dim] + dims
    core = load_core(args.core)
    chunks = load_chunks(args.chunks)
    if not core:
        print("no core records: run the extraction stage first")
        return 2

    observed = Counter()
    by_cell = defaultdict(list)
    for row in core:
        key = T.cells_of(row, dims)
        observed[key] += 1
        by_cell[key].append(row)

    declared = []
    if args.cells:
        for spec in T.read_json(args.cells):
            key = tuple(str(spec.get(dim, "unknown")) for dim in dims)
            declared.append(key)

    cells = []
    for key in sorted(set(observed) | set(declared)):
        wanted = dict(zip(dims, key))
        existing = observed.get(key, 0)
        target = args.per_cell if existing else args.min_per_cell
        anchors = [cid for cid, chunk in chunks.items() if chunk_matches(chunk, wanted)]
        if not anchors:
            partial = [(sum(1 for d, v in wanted.items() if str((chunk.get("tags") or {}).get(d)) == v), cid)
                       for cid, chunk in chunks.items()]
            best = max((n for n, _ in partial), default=0)
            anchors = [cid for n, cid in partial if n == best and best > 0][:3]
        seeds = [row.get("instruction", "")[:120] for row in by_cell.get(key, [])[:args.seeds]]
        cells.append({
            "key": wanted,
            "existing": existing,
            "target": target,
            "deficit": max(0, target - existing),
            "anchor_chunks": anchors[:3],
            "seeds": seeds,
        })

    families = defaultdict(lambda: {"cells": [], "chunks": defaultdict(int), "seeds": []})
    for cell in cells:
        if not cell["deficit"]:
            continue
        fam = str(cell["key"].get(fam_dim, "unknown"))
        entry = families[fam]
        entry["cells"].append(cell)
        for cid in cell["anchor_chunks"]:
            entry["chunks"][cid] += 1
        for seed in cell["seeds"][:args.seeds]:
            if seed not in entry["seeds"] and len(entry["seeds"]) < args.seeds * 3:
                entry["seeds"].append(seed)

    os.makedirs(args.out_dir, exist_ok=True)
    family_docs = []
    for i, (fam, entry) in enumerate(sorted(families.items()), 1):
        anchors = sorted(entry["chunks"], key=lambda c: -entry["chunks"][c])[:6]
        slug = "".join(ch if ch.isalnum() else "-" for ch in fam)[:40]
        path = os.path.join(args.out_dir, "fam-%02d-%s.md" % (i, slug))
        lines = [
            "# Expansion family %02d: %s" % (i, fam),
            "",
            "You are writing training records for the same textbook skill as the",
            "extraction stage. Every record must be *derivable from the cited chunk*:",
            "if the arithmetic or the claim cannot be checked against the chunk, skip it.",
            "",
            "## Cells to fill",
            "",
            "| cell | existing | target | deficit |",
            "|---|---|---|---|",
        ]
        for cell in entry["cells"]:
            desc = ", ".join("%s=%s" % (d, v) for d, v in cell["key"].items())
            lines.append("| %s | %d | %d | %d |"
                         % (desc, cell["existing"], cell["target"], cell["deficit"]))
        lines += [
            "",
            "## Theory anchors (read these chunks first)",
            "",
        ]
        for cid in anchors:
            chunk = chunks.get(cid, {})
            lines.append("- `%s` %s lines %s-%s, section %r"
                         % (cid, chunk.get("source_file", "?"), chunk.get("line_start"),
                            chunk.get("line_end"), chunk.get("section_title", "")))
        if entry["seeds"]:
            lines += ["", "## Style seeds (do not copy their numbers)", ""]
            lines += ["- " + s for s in entry["seeds"]]
        lines += [
            "",
            "## Contract",
            "",
            "Each item is one JSON object with `instruction`, `input`, `output`,",
            "`chunk_id` and `confidence`; `output` carries the four sections",
            "(use, construction/verification steps, python code, verification plan)",
            "in the marker set of the run; the code block must print a RESULT JSON",
            "line; every number in the code must be recomputed, never invented.",
            "Return items as one JSON object per line, nothing else.",
            "",
        ]
        T.write_text(path, "\n".join(lines))
        family_docs.append({"family": fam, "file": os.path.basename(path),
                            "cells": len(entry["cells"]),
                            "deficit": sum(c["deficit"] for c in entry["cells"])})

    plan = {
        "book": args.book,
        "dims": dims,
        "family_dim": fam_dim,
        "n_core": len(core),
        "n_cells": len(cells),
        "cells_nonempty": sum(1 for c in cells if c["existing"]),
        "cells": cells,
        "families": family_docs,
        "totals": {"existing": sum(c["existing"] for c in cells),
                   "target": sum(c["target"] for c in cells),
                   "deficit": sum(c["deficit"] for c in cells)},
    }
    T.dump_json(os.path.join(args.out_dir, "plan.json"), plan)

    print("core %d, cells %d (%d non-empty), target %d, deficit %d, families %d"
          % (len(core), len(cells), plan["cells_nonempty"], plan["totals"]["target"],
             plan["totals"]["deficit"], len(family_docs)))
    print("dimensions:", ", ".join(dims))
    for cell in cells:
        if not cell["existing"]:
            print("  empty cell:", ", ".join("%s=%s" % (d, v) for d, v in cell["key"].items()))
    for fam in family_docs:
        print("  %-28s %-46s deficit %d"
              % (fam["family"], fam["file"], fam["deficit"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
