#!/usr/bin/env python3
"""Split a merged dataset into train/test, stratified by design-space cells.

The split is *cell-stratified*: the cross-classification of tag dimensions is
the stratum, every stratum is split with the same ratio, and each stratum keeps
at least one row in train.  Two consequences matter for fine-tuning:

* every capability that exists in the data is represented on both sides, so the
  test set measures generalisation inside a capability, not the absence of one;
* a stratum with a single witness stays in train - a lone test item cannot be
  verified against any sibling and is noise in the metric.

Core (textbook-derived) records always go to train.  If they appear in test,
the test set stops measuring whether the model can reconstruct theory it was
never taught, which is the entire point of the skill.
"""

import argparse
import os
import sys
from collections import Counter

import tts_common as T


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", required=True, help="merged jsonl (dedupe_merge output)")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--test-ratio", type=float, default=0.2)
    ap.add_argument("--seed", type=int, default=20251204)
    ap.add_argument("--dims", default="example_type,construction,discrepancy,algorithm")
    ap.add_argument("--train-name", default="train.jsonl")
    ap.add_argument("--test-name", default="test.jsonl")
    args = ap.parse_args(argv)

    rows = list(T.iter_jsonl(args.input))
    if not rows:
        print("empty input: %s" % args.input)
        return 2
    dims = [d.strip() for d in args.dims.split(",") if d.strip()]
    train, test = T.stratified_split(rows, dims, ratio=args.test_ratio, seed=args.seed)
    if not test:
        print("warning: no row landed in test (every cell has a single row?)")

    os.makedirs(args.out_dir, exist_ok=True)
    n_train = T.write_jsonl(os.path.join(args.out_dir, args.train_name), train)
    n_test = T.write_jsonl(os.path.join(args.out_dir, args.test_name), test)

    cells = Counter()
    for row in test:
        cells[T.cells_of(row, dims)] += 1
    total = Counter()
    for row in rows:
        total[T.cells_of(row, dims)] += 1
    table = [{"cell": dict(zip(dims, key)), "total": total[key], "test": cells.get(key, 0)}
             for key in sorted(total)]

    report = {
        "input": args.input,
        "dims": dims,
        "seed": args.seed,
        "test_ratio": args.test_ratio,
        "counts": {"train": n_train, "test": n_test, "total": len(rows),
                   "core_in_train": sum(1 for r in train if T.is_core(r)),
                   "core_in_test": sum(1 for r in test if T.is_core(r))},
        "cells": table,
        "test_share": round(n_test / max(1, len(rows)), 3),
    }
    T.dump_json(os.path.join(args.out_dir, "40_split_report.json"), report)

    print("train %d, test %d (%d cells)" % (n_train, n_test, len(table)))
    for item in table:
        desc = ", ".join("%s=%s" % (d, v) for d, v in item["cell"].items())
        flag = "" if item["test"] else "  <- test-less cell"
        print("  %-58s %2d / %2d%s" % (desc, item["test"], item["total"], flag))
    if report["counts"]["core_in_test"]:
        print("error: %d core records landed in test" % report["counts"]["core_in_test"])
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
