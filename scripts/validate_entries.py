#!/usr/bin/env python
"""Structural QC for freshly extracted records.

Checks every record against the output contract (five tagged sections, one
Python block, sane length, confidence floor), removes near-duplicate
instructions, and optionally executes the code.

    python validate_entries.py --input _work/raw/*.jsonl \
        --out _work/accepted.jsonl --report _work/validate_report.json --run

Exit code is non-zero when anything that should have passed did not, so the
orchestrator cannot silently ship a broken batch.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tts_common import (  # noqa: E402
    check_keys, dump_json, expand_paths, first_python_block, iter_jsonl, lang_setup,
    markers, missing_markers, similarity, write_jsonl,
)
from run_code import run_rows  # noqa: E402

MIN_CHARS = 350
MAX_CHARS = 9000


def validate_one(row, lang, require_rag, min_chars, max_chars, min_conf):
    problems = check_keys(row)
    out = row.get("output") or ""
    if not problems:
        miss = missing_markers(out, lang, require_rag=require_rag)
        if miss:
            problems.append("missing markers: %s" % ",".join(miss))
        if len(out) < min_chars:
            problems.append("output too short (%d < %d)" % (len(out), min_chars))
        if len(out) > max_chars:
            problems.append("output too long (%d > %d)" % (len(out), max_chars))
        if not first_python_block(out):
            problems.append("no python code block")
        conf = row.get("confidence", 1.0)
        try:
            conf = float(conf)
        except (TypeError, ValueError):
            problems.append("confidence not numeric")
        else:
            if conf < min_conf:
                problems.append("confidence %.2f < %.2f" % (conf, min_conf))
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", default="")
    ap.add_argument("--lang", default="zh", choices=("zh", "en"))
    ap.add_argument("--no-rag", action="store_true",
                    help="records are not expected to carry [retrieved evidence] yet")
    ap.add_argument("--min-chars", type=int, default=MIN_CHARS)
    ap.add_argument("--max-chars", type=int, default=MAX_CHARS)
    ap.add_argument("--min-confidence", type=float, default=0.50)
    ap.add_argument("--dedupe", type=float, default=0.95,
                    help="drop a record whose instruction is >= this similar to a kept one")
    ap.add_argument("--run", action="store_true", help="execute every code block")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=120)
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--allow-rejects", action="store_true",
                    help="do not fail on structural rejects (only code failures fail)")
    ap.add_argument("--allow-empty", action="store_true",
                    help="allow writing an empty dataset when every record is rejected")
    args = ap.parse_args(argv)
    lang_setup(args.lang)
    require_rag = not args.no_rag

    rows, rejected, reasons = [], [], Counter()
    for path in expand_paths(args.input):
        for row in iter_jsonl(path):
            row.setdefault("_source", os.path.basename(path))
            problems = validate_one(row, args.lang, require_rag, args.min_chars,
                                    args.max_chars, args.min_confidence)
            if problems:
                rejected.append({"instruction": (row.get("instruction") or "")[:90],
                                 "problems": problems, "source": row["_source"]})
                for p in problems:
                    reasons[p.split("(")[0].strip()] += 1
            else:
                rows.append(row)

    kept, dropped = [], []
    if args.dedupe < 1.0:
        for row in rows:
            hit = None
            for prev in kept:
                if similarity(row.get("instruction", ""), prev.get("instruction", "")) >= args.dedupe:
                    hit = prev
                    break
            if hit is None:
                kept.append(row)
            else:
                dropped.append({"instruction": row.get("instruction", "")[:90],
                                "duplicate_of": hit.get("instruction", "")[:90]})
    else:
        kept = rows

    run_report = None
    if args.run:
        results = run_rows(kept, timeout=args.timeout, jobs=args.jobs,
                           python=args.python)
        passed, failed = [], []
        for row, res in zip(kept, results):
            checks = {"executable": res["ok"], "schema": True,
                      "markers": True, "dedupe": True}
            row["_check"] = checks
            (passed if res["ok"] else failed).append((row, res))
        run_report = {
            "n": len(kept), "passed": len(passed), "failed": len(failed),
            "failures": [{"instruction": r.get("instruction", "")[:80],
                          "stderr": res["stderr_tail"][-600:]} for r, res in failed[:30]],
        }
        kept = [r for r, _ in passed]

    if rows and not kept and not args.allow_empty:
        print("abort: every record was rejected - refusing to overwrite %s with an "
              "empty dataset (inspect the report, fix the records, or pass "
              "--allow-empty)" % args.out)
        return 2

    n_written = write_jsonl(args.out, kept)
    report = {
        "inputs": args.input,
        "lang": args.lang,
        "counts": {"read": len(rows) + len(rejected), "structural_reject": len(rejected),
                   "duplicate_reject": len(dropped), "accepted": n_written},
        "reject_reasons": dict(reasons),
        "rejected": rejected[:60],
        "duplicates": dropped[:60],
        "run": run_report,
    }
    if args.report:
        dump_json(args.report, report)

    print("read %d -> accepted %d (structural reject %d, duplicate %d)"
          % (report["counts"]["read"], n_written, len(rejected), len(dropped)))
    for reason, n in reasons.most_common(8):
        print("  reject %-28s %d" % (reason, n))
    code_ok = True
    if run_report:
        code_ok = run_report["failed"] == 0
        print("  code: %d/%d execute" % (run_report["passed"], run_report["n"]))
        for item in run_report["failures"][:5]:
            print("    FAIL %s" % item["instruction"])
            tail = [l for l in item["stderr"].strip().splitlines() if l.strip()]
            print("         " + (tail[-1][:160] if tail else "(no stderr)"))

    if n_written == 0:
        return 1
    if not code_ok:
        return 1
    if rejected and not args.allow_rejects:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
