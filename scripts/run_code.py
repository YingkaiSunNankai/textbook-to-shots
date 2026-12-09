#!/usr/bin/env python
"""Execute the first Python code block of every record; the gate everything
else in this pipeline depends on.

    python run_code.py --input _work/accepted.jsonl --report _work/run_report.json

A record whose code does not run is not a training example, it is a rumour.
The runner keeps one working directory per record so file-producing examples
do not collide, gives every snippet a wall-clock timeout, and compares nothing
but the exit status (values are checked by the record's own assertions or by
a domain oracle).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tts_common import (  # noqa: E402
    dump_json, first_python_block, iter_jsonl, write_jsonl, read_json,
)

DEFAULT_TIMEOUT = 120


def run_snippet(code: str, timeout: int = DEFAULT_TIMEOUT, workdir=None,
                python: str | None = None, tail: int = 4000) -> dict:
    """Run one snippet in a fresh temp directory (or ``workdir``)."""
    python = python or sys.executable
    tmp = None
    if workdir is None:
        tmp = tempfile.mkdtemp(prefix="tts_run_")
        workdir = tmp
    os.makedirs(workdir, exist_ok=True)
    script = os.path.join(workdir, "snippet.py")
    with open(script, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(code if code.endswith("\n") else code + "\n")
    env = dict(os.environ)
    env.update({"PYTHONIOENCODING": "utf-8", "PYTHONHASHSEED": "0",
                "MPLBACKEND": "Agg"})
    started = time.time()
    timed_out = False
    try:
        proc = subprocess.run([python, script], cwd=workdir, env=env,
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout)
        rc, out, err = proc.returncode, proc.stdout or "", proc.stderr or ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        rc = -9
        out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        err = "TIMEOUT after %ss" % timeout
    except OSError as exc:  # bad interpreter path
        rc, out, err = -1, "", "OSError: %s" % exc
    finally:
        if tmp is not None:
            for name in os.listdir(tmp):
                path = os.path.join(tmp, name)
                try:
                    os.remove(path) if os.path.isfile(path) else None
                except OSError:
                    pass
    return {
        "ok": rc == 0 and not timed_out,
        "returncode": rc,
        "timed_out": timed_out,
        "seconds": round(time.time() - started, 2),
        "stdout_tail": out[-tail:],
        "stderr_tail": err[-tail:],
        "workdir": workdir,
    }


def run_rows(rows, timeout=DEFAULT_TIMEOUT, jobs=4, python=None, keep_dir=False):
    """Run a list of records in parallel; returns per-index results."""
    results = [None] * len(rows)

    def work(idx):
        code = first_python_block(rows[idx].get("output", ""))
        if not code:
            results[idx] = {"ok": False, "returncode": None, "timed_out": False,
                            "seconds": 0.0, "stdout_tail": "",
                            "stderr_tail": "no python code block",
                            "workdir": ""}
            return
        workdir = None
        if keep_dir:
            base = os.environ.get("TTS_RUN_DIR") or tempfile.mkdtemp(prefix="tts_runs_")
            workdir = os.path.join(base, "c%04d" % idx)
        results[idx] = run_snippet(code, timeout=timeout, workdir=workdir,
                                   python=python)

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        list(pool.map(work, range(len(rows))))
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", required=True, help="JSONL of records with output")
    ap.add_argument("--report", default="", help="run_report.json")
    ap.add_argument("--out", default="", help="optional: write only the passing records")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--python", default=sys.executable,
                    help="interpreter used for snippets (e.g. an env with numpy)")
    ap.add_argument("--keep-dir", action="store_true", help="keep per-record workdirs")
    args = ap.parse_args(argv)

    rows = list(iter_jsonl(args.input))
    results = run_rows(rows, timeout=args.timeout, jobs=args.jobs,
                       python=args.python, keep_dir=args.keep_dir)
    passed = [r for r, res in zip(rows, results) if res["ok"]]
    failed = [(i, r, res) for i, (r, res) in enumerate(zip(rows, results)) if not res["ok"]]

    report = {
        "input": args.input,
        "n": len(rows),
        "passed": len(passed),
        "failed": len(failed),
        "pass_rate": round(len(passed) / len(rows), 4) if rows else 0.0,
        "timeout": args.timeout,
        "python": args.python,
        "failures": [{"index": i, "instruction": r.get("instruction", "")[:80],
                      "stderr": res["stderr_tail"][-800:],
                      "seconds": res["seconds"]} for i, r, res in failed[:40]],
    }
    if args.report:
        dump_json(args.report, report)
    if args.out:
        write_jsonl(args.out, passed)

    print("%d/%d records execute (%s)" % (len(passed), len(rows),
                                          "ok" if not failed else "FAILURES"))
    for item in report["failures"][:10]:
        print("  [%d] %s" % (item["index"], item["instruction"]))
        print("      " + item["stderr"].strip().splitlines()[-1][:160] if item["stderr"].strip() else "      (no stderr)")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
