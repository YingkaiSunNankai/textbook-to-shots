#!/usr/bin/env python3
"""End-to-end self test for the textbook-to-shots toolchain.

Runs the whole chain on the bundled demo book inside a temporary directory,
then runs three negative checks that must fail.  Nothing is written into the
repository.

    python scripts/selftest.py
    python scripts/selftest.py --keep        # keep the temp dir for inspection
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEMO = ROOT / "examples" / "demo_book"


class Step:
    def __init__(self, verbose: bool = False) -> None:
        self.n = 0
        self.verbose = verbose

    def run(self, label: str, args: list, expect: int = 0) -> None:
        self.n += 1
        cmd = [sys.executable] + [str(a) for a in args]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
        ok = proc.returncode == expect
        head = f"[{self.n:02d}] {label}: " + ("ok" if ok else "FAILED")
        print(head)
        if not ok or self.verbose:
            print("    " + " ".join(cmd[1:]))
            for stream in (proc.stdout, proc.stderr):
                for line in (stream or "").strip().splitlines()[-8:]:
                    print("    " + line)
        if not ok:
            raise SystemExit("self test failed at step %d (%s)" % (self.n, label))



def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def demo_chapters(work, force_json=False):
    """Return a directory holding the demo ``.tex`` chapters.

    The SkillHub package filter drops ``.tex`` files, so the demo text also
    ships as ``examples/demo_book/sources.json``; when the ``.tex`` files are
    absent (or ``force_json`` is set) the chapters are rebuilt from the bundle.
    """
    src = DEMO / "chapters"
    have = sorted(src.glob("*.tex")) if src.is_dir() else []
    if have and not force_json:
        return src, "from examples/demo_book/chapters (%d files)" % len(have)

    bundle = DEMO / "sources.json"
    if not bundle.exists():
        raise SystemExit("demo sources missing: neither chapters/*.tex nor sources.json")
    data = json.loads(bundle.read_text(encoding="utf-8"))
    out = work / "demo_chapters"
    out.mkdir(parents=True, exist_ok=True)
    for item in data["files"]:
        write(out / item["name"], item["text"])
    return out, "rebuilt from sources.json (%d files)" % len(data["files"])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--from-json", action="store_true",
                    help="rebuild the demo chapters from sources.json even when "
                         "the .tex files are present (what a SkillHub install sees)")
    args = ap.parse_args(argv)

    work = Path(tempfile.mkdtemp(prefix="tts_selftest_"))
    print("work dir:", work)
    s = Step(args.verbose)
    py = args.python
    chunks = work / "chunks.json"
    chapters, how = demo_chapters(work, args.from_json)
    print("demo chapters:", how)

    try:
        s.run("chunking demo chapters", [
            HERE / "chunk_tex.py", "--src", chapters, "--book", "demo",
            "--namespace", "demo", "--order", "chapter01,chapter02",
            "--out", chunks, "--max-tokens", "400", "--min-tokens", "60"])

        s.run("validating core records", [
            HERE / "validate_entries.py", "--input", DEMO / "entries_raw.jsonl",
            "--out", work / "11_core.jsonl", "--lang", "en", "--no-rag", "--run",
            "--python", py, "--report", work / "11_report.json"])

        s.run("validating expansion records", [
            HERE / "validate_entries.py", "--input", DEMO / "entries_expanded.jsonl",
            "--out", work / "20_expanded.jsonl", "--lang", "en", "--no-rag", "--run",
            "--python", py])

        # a duplicate of a core record, reworded: the design fingerprint must catch it
        core = [json.loads(l) for l in (work / "11_core.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        extra = [json.loads(l) for l in (work / "20_expanded.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        dup = dict(core[1])
        dup["instruction"] = "Rebuild the same OA(8,7,2,2) via Sylvester doubling, reworded"
        extra.append(dup)
        dupfile = work / "20_expanded_dup.jsonl"
        write(dupfile, "\n".join(json.dumps(r, ensure_ascii=False) for r in extra) + "\n")

        s.run("merging with duplicate detection", [
            HERE / "dedupe_merge.py", "--core", work / "11_core.jsonl", "--extra", dupfile,
            "--out", work / "30_merged.jsonl", "--run", "--lang", "en",
            "--python", py, "--report", work / "30_report.json"])
        report = json.loads((work / "30_report.json").read_text(encoding="utf-8"))
        if not report.get("duplicates"):
            raise SystemExit("self test failed: the reworded duplicate was not detected")
        print("    duplicate dropped:", report["duplicates"][0]["reason"])

        s.run("splitting train/test", [
            HERE / "make_split.py", "--input", work / "30_merged.jsonl",
            "--out-dir", work, "--test-ratio", "0.2"])

        for split in ("train", "test"):
            s.run("attaching metadata (%s)" % split, [
                HERE / "add_meta.py", "--input", work / ("%s.jsonl" % split),
                "--out", work / ("50_%s.jsonl" % split), "--chunks", chunks,
                "--book", "demo", "--namespace", "demo", "--split", split,
                "--src", chapters])

        for split in ("train", "test"):
            s.run("inserting RAG/MCP sections (%s)" % split, [
                HERE / "add_rag.py", "--input", work / ("50_%s.jsonl" % split),
                "--out", work / ("60_%s.jsonl" % split), "--lang", "en"])

        s.run("auditing the final dataset", [
            HERE / "verify_dataset.py", "--train", work / "60_train.jsonl",
            "--test", work / "60_test.jsonl", "--chunks", chunks, "--lang", "en",
            "--python", py, "--report", work / "99_audit.json"])

        # a stale chunk store must not be able to attach line numbers silently
        store = json.loads(chunks.read_text(encoding="utf-8"))
        store["chunks"][0]["text"] = store["chunks"][0]["text"].replace(
            "orthogonal", "ORTHOGONAL", 1)
        drifted = work / "chunks_drift.json"
        write(drifted, json.dumps(store, ensure_ascii=False))
        s.run("rejecting a chunk store that drifted from the source", [
            HERE / "add_meta.py", "--input", work / "train.jsonl",
            "--out", work / "50_drift.jsonl", "--chunks", drifted, "--book", "demo",
            "--namespace", "demo", "--split", "train", "--src", chapters],
            expect=2)

        # ------------------------------------------------------------------
        # negative checks: each of these must be rejected
        # ------------------------------------------------------------------
        bad = work / "bad_records.jsonl"
        rows = [core[0], dict(core[1])]
        rows[1]["output"] = rows[1]["output"].replace("## Verification plan", "## Notes")
        write(bad, "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
        s.run("rejecting a record with no verification section", [
            HERE / "validate_entries.py", "--input", bad, "--out", work / "bad1.jsonl",
            "--lang", "en", "--no-rag", "--run", "--python", py, "--allow-rejects"],
            expect=0)
        kept = [l for l in (work / "bad1.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()] if (work / "bad1.jsonl").exists() else []
        if len(kept) != 1:
            raise SystemExit("self test failed: the broken record was not the only one dropped")

        pages = work / "pages"
        pages.mkdir()
        write(pages / "p001.tex",
              "% p001 | book page 1\n\\section{Definition}\\label{sec:1.1}\n"
              "Let $A$ be an array.\n")
        write(pages / "p002.tex",
              "% p002 | book page 2\nThe array $A$ has strength two.\n")
        s.run("accepting two valid page fragments", [
            HERE / "check_page_tex.py", "--src", pages])

        write(pages / "p002.tex",
              "% p002 | book page 3\n\\begin{theorem}\nThe array $A$ has strength two.\n")
        s.run("rejecting a broken page fragment", [
            HERE / "check_page_tex.py", "--src", pages], expect=1)

        print("\nself test passed: dataset pipeline green, gates reject broken input")
        return 0
    finally:
        if args.keep:
            print("kept:", work)
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
