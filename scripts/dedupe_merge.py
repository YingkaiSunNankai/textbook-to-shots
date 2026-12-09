#!/usr/bin/env python3
"""Merge extraction and expansion outputs and drop duplicate designs.

Two records are the same item when

* their instructions are near-identical (``--sim``), or
* their Python code returns the same design matrix and parameters, even though
  the prose differs - this is the important case: an expansion agent that
  re-derives an array the core stage already found produces a duplicate that
  text similarity cannot see.

Design identity is read from the code's RESULT JSON: if it contains a matrix
under ``--design-key`` (default ``design``), that matrix is canonicalised
(rows sorted, then columns sorted by content, numbers rounded) and hashed
together with the parameters the run agrees on.  Records whose RESULT has no
matrix are deduplicated on instruction only, and the report says how many fell
into that bucket, because silent under-deduplication is worse than a visible
number.

Core records are kept before expansion records, so an expansion duplicate is
always the one dropped.
"""

import argparse
import json
import os
import sys
from collections import Counter

import tts_common as T
from run_code import run_rows

REQUIRED = ("instruction", "input", "output")
DIMS = ("example_type", "construction", "discrepancy", "algorithm")


def structure_rejects(rows, lang="zh"):
    kept, rejected = [], []
    for row in rows:
        missing = [k for k in REQUIRED if not isinstance(row.get(k), str) or not row.get(k).strip()]
        if missing:
            rejected.append({"reason": "missing fields", "fields": missing,
                             "instruction": row.get("instruction", "")[:80]})
            continue
        if not row.get("chunk_id"):
            rejected.append({"reason": "missing chunk_id",
                             "instruction": row.get("instruction", "")[:80]})
            continue
        if T.missing_markers(row["output"], lang=lang, require_rag=False):
            rejected.append({"reason": "missing markers",
                             "missing": T.missing_markers(row["output"], lang=lang, require_rag=False),
                             "instruction": row["instruction"][:80]})
            continue
        kept.append(row)
    return kept, rejected


def params_of(obj):
    if not isinstance(obj, dict):
        return {}
    out = {}
    for key in ("n", "N", "k", "s", "t", "q", "m", "r", "p"):
        if key in obj and isinstance(obj[key], (int, float, str)):
            out[key.lstrip("N") if key == "N" else key] = obj[key]
    if "N" in obj and "n" not in out:
        out["n"] = obj["N"]
    return out


def fingerprint(row, res, design_key):
    obj = T.result_json(res["stdout_tail"] or "")
    if obj is None:
        return None, "no RESULT json"
    fp = T.design_fingerprint(obj, params_of(obj), design_key)
    if fp is None:
        return None, "RESULT has no design matrix"
    return fp, ""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--core", nargs="+", required=True, help="validated extraction records")
    ap.add_argument("--extra", nargs="*", default=[], help="expansion records, in priority order")
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", default="")
    ap.add_argument("--sim", type=float, default=0.98)
    ap.add_argument("--lang", default="zh", choices=("zh", "en"))
    ap.add_argument("--design-key", default="design")
    ap.add_argument("--run", action="store_true", help="execute code (required for design dedupe)")
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--allow-code-failures", action="store_true",
                    help="do not fail when some records' code does not run")
    args = ap.parse_args(argv)

    staged = []
    for tag, paths in (("core", T.expand_paths(args.core)),
                       ("extra", T.expand_paths(args.extra))):
        for path in paths:
            for row in T.iter_jsonl(path):
                row = dict(row)
                row["_stage"] = tag
                row["_file"] = os.path.basename(path)
                staged.append(row)
    if not staged:
        print("nothing to merge")
        return 1

    rows, struct_rejected = structure_rejects(staged, args.lang)

    failures = []
    fingerprints = {}
    if args.run:
        results = run_rows(rows, timeout=args.timeout, jobs=args.jobs, python=args.python)
        survivors = []
        no_design = 0
        for row, res in zip(rows, results):
            if not res["ok"]:
                failures.append({"instruction": row["instruction"][:90],
                                 "stderr": (res["stderr_tail"] or "").strip().splitlines()[-1:] or ["(no stderr)"]})
                continue
            fp, why = fingerprint(row, res, args.design_key)
            if fp is None:
                no_design += 1
            else:
                fingerprints[id(row)] = fp
            survivors.append(row)
        rows = survivors
    else:
        no_design = len(rows)
        why = "run skipped (--run not given)"

    kept, duplicates = [], []
    seen_instr = []
    seen_design = {}
    for row in rows:
        key = T.norm_instr(row["instruction"])
        dup = None
        for prev, prev_key in seen_instr:
            if T.similarity(row["instruction"], prev["instruction"]) >= args.sim:
                dup = ("instruction", prev)
                break
        if dup is None:
            fp = fingerprints.get(id(row))
            if fp is not None and fp in seen_design:
                dup = ("design", seen_design[fp])
        if dup is None:
            seen_instr.append((row, key))
            fp = fingerprints.get(id(row))
            if fp is not None:
                seen_design.setdefault(fp, row)
            kept.append(row)
        else:
            kind, prev = dup
            duplicates.append({
                "reason": kind,
                "kept": prev["instruction"][:90],
                "kept_chunk": prev.get("chunk_id"),
                "dropped": row["instruction"][:90],
                "dropped_chunk": row.get("chunk_id"),
            })

    for row in kept:
        for private in ("_stage", "_file", "_check", "_source"):
            row.pop(private, None)
    n = T.write_jsonl(args.out, kept)

    report = {
        "inputs": {"core": args.core, "extra": args.extra},
        "counts": {"staged": len(staged), "structurally_rejected": len(struct_rejected),
                   "code_failed": len(failures), "kept": n, "duplicates": len(duplicates),
                   "result_without_design": no_design},
        "structurally_rejected": struct_rejected[:40],
        "code_failures": failures[:40],
        "duplicates": duplicates[:100],
        "design_dedupe": bool(args.run),
    }
    if args.report:
        T.dump_json(args.report, report)

    print("staged %d -> kept %d (struct reject %d, code fail %d, duplicates %d)"
          % (len(staged), n, len(struct_rejected), len(failures), len(duplicates)))
    print("duplicate designs dropped: %d; RESULT without design matrix: %d (%s)"
          % (sum(1 for d in duplicates if d["reason"] == "design"), no_design,
             "run skipped" if not args.run else "checked"))
    for dup in duplicates[:6]:
        print("  dup[%s] %s" % (dup["reason"], dup["dropped"]))
    if failures:
        for item in failures[:5]:
            print("  FAIL", item["instruction"], "|", (item["stderr"] or [""])[-1][:120])

    if n == 0:
        return 1
    if failures and not args.allow_code_failures:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
