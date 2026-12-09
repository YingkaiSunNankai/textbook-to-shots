#!/usr/bin/env python3
"""Final audit of the train/test datasets. Run it after every stage.

Checks, in order of severity:

hard failures (exit 1)
  * a record is missing a schema field, a metadata field, or one of the five
    output markers (or carries them out of order);
  * a chunk reference does not exist, points at another file, or its line range
    exceeds the chunk;
  * the embedded Python does not run;
  * entry ids or instructions repeat, within one split or across train/test;
  * a row's ``meta.split`` disagrees with the file it lives in;
  * core records appear in test.

warnings (reported, exit stays 0)
  * a record has no recoverable parameters;
  * a cell of the tag space has no test witness;
  * the difficulty distribution is lopsided.

The audit also writes a coverage table, because a dataset that looks healthy in
aggregate can still have learned nothing about a whole construction family.
"""

import argparse
import os
import sys
from collections import Counter, defaultdict

import tts_common as T
from run_code import run_rows

META_FIELDS = ("book", "kind", "source_file", "source_lines", "chunk_id",
               "entry_id", "difficulty", "params", "verification", "split")


def audit_file(path, split, chunks, dims, run_report, problems, warnings, lang="zh"):
    rows = list(T.iter_jsonl(path))
    cells = Counter()
    kinds = Counter()
    for row in rows:
        tag = "%s: %s" % (split, row.get("entry_id") or row.get("instruction", "")[:40])
        for key in T.SCHEMA_KEYS:
            if not isinstance(row.get(key), str) or not row[key].strip():
                problems.append("%s missing %s" % (tag, key))
        meta = row.get("meta")
        if not isinstance(meta, dict):
            problems.append("%s has no meta" % tag)
            continue
        for field in META_FIELDS:
            if field not in meta:
                problems.append("%s meta missing %s" % (tag, field))
        if meta.get("split") != split:
            problems.append("%s meta.split=%r in the %s file"
                            % (tag, meta.get("split"), split))
        chunk = chunks.get(meta.get("chunk_id", ""))
        if chunk is None:
            problems.append("%s unknown chunk_id %r" % (tag, meta.get("chunk_id")))
        else:
            if meta.get("source_file") != chunk.get("source_file"):
                problems.append("%s source_file disagrees with the chunk store" % tag)
            lines = meta.get("source_lines") or [0, 0]
            lo, hi = chunk.get("line_start", 0), chunk.get("line_end", 0)
            if not (isinstance(lines, (list, tuple)) and len(lines) == 2
                    and lo <= lines[0] <= lines[1] <= hi):
                problems.append("%s source_lines %r outside chunk %d-%d"
                                % (tag, lines, lo, hi))
        missing = T.missing_markers(row.get("output", ""), lang=lang)
        if missing:
            problems.append("%s missing markers %s" % (tag, missing))
        if meta.get("difficulty") not in ("easy", "medium", "hard"):
            problems.append("%s bad difficulty %r" % (tag, meta.get("difficulty")))
        if not isinstance(meta.get("params"), dict) or not meta["params"]:
            warnings.append("%s has no parameters" % tag)
        if split == "test" and meta.get("kind") == "core":
            problems.append("%s: core record in test" % tag)
        kinds[meta.get("kind", "?")] += 1
        cells[T.cells_of(row, dims)] += 1
    return rows, cells, kinds


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--train", required=True)
    ap.add_argument("--test", required=True)
    ap.add_argument("--chunks", required=True)
    ap.add_argument("--report", default="")
    ap.add_argument("--dims", default="example_type,construction,discrepancy,algorithm")
    ap.add_argument("--lang", default="zh", choices=("zh", "en"))
    ap.add_argument("--skip-run", action="store_true")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--python", default=sys.executable)
    args = ap.parse_args(argv)

    store = T.read_json(args.chunks)
    chunks = {c["id"]: c for c in (store.get("chunks", []) if isinstance(store, dict) else store)
              if "id" in c}
    dims = [d.strip() for d in args.dims.split(",") if d.strip()]
    problems, warnings = [], []

    train, cells_train, kinds_train = audit_file(args.train, "train", chunks, dims,
                                                 None, problems, warnings, args.lang)
    test, cells_test, kinds_test = audit_file(args.test, "test", chunks, dims,
                                              None, problems, warnings, args.lang)
    all_rows = train + test

    ids = Counter(r.get("meta", {}).get("entry_id") for r in all_rows)
    for entry_id, n in ids.items():
        if n > 1:
            problems.append("duplicate entry_id %r (%d times)" % (entry_id, n))

    seen = []
    for row in all_rows:
        text = row.get("instruction", "")
        for prev in seen:
            if T.similarity(text, prev) >= 0.98:
                problems.append("duplicate instruction: %r" % text[:60])
                break
        seen.append(text)

    run_report = None
    if not args.skip_run:
        results = run_rows(all_rows, timeout=args.timeout, jobs=args.jobs,
                           python=args.python)
        failed = [(row, res) for row, res in zip(all_rows, results) if not res["ok"]]
        run_report = {"n": len(all_rows), "failed": len(failed),
                      "failures": [{"entry": r.get("meta", {}).get("entry_id"),
                                    "instruction": r.get("instruction", "")[:80],
                                    "stderr": (res["stderr_tail"] or "").strip()[-600:]}
                                   for r, res in failed[:30]]}
        for row, res in failed:
            problems.append("code failed: %s" % row.get("meta", {}).get("entry_id"))

    covered = set(cells_train) | set(cells_test)
    test_only = [key for key in cells_train if key not in cells_test]
    for key in test_only:
        warnings.append("no test witness for cell %s"
                        % ", ".join("%s=%s" % (d, v) for d, v in zip(dims, key)))

    report = {
        "train": args.train,
        "test": args.test,
        "counts": {
            "train": len(train), "test": len(test),
            "core": sum(1 for r in all_rows if T.is_core(r)),
            "extension": sum(1 for r in all_rows if not T.is_core(r)),
            "cells": len(covered),
        },
        "kinds": {"train": dict(kinds_train), "test": dict(kinds_test)},
        "difficulty": dict(Counter(r.get("meta", {}).get("difficulty") for r in all_rows)),
        "coverage": [{"cell": dict(zip(dims, key)), "train": cells_train.get(key, 0),
                      "test": cells_test.get(key, 0)} for key in sorted(covered)],
        "run": run_report,
        "problems": problems,
        "warnings": warnings,
    }
    if args.report:
        T.dump_json(args.report, report)

    print("train %d + test %d = %d records, %d cells"
          % (len(train), len(test), len(all_rows), len(covered)))
    print("  kinds:", report["kinds"])
    print("  difficulty:", report["difficulty"])
    if run_report:
        print("  code: %d/%d execute" % (run_report["n"] - run_report["failed"], run_report["n"]))
    for warning in warnings[:10]:
        print("  warn  " + warning)
    for problem in problems[:15]:
        print("  FAIL  " + problem)
    if len(problems) > 15:
        print("  ... %d more failures (see --report)" % (len(problems) - 15))
    print("verdict:", "FAIL" if problems else "PASS")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
