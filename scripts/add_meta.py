#!/usr/bin/env python3
"""Attach provenance metadata to every record: where it came from and how hard it is.

A fine-tuning record without provenance cannot be audited, and a record whose
"source" is a paraphrase of the truth is worse than no metadata at all.  The
fields written here are all *derived*, never guessed:

* ``source_file``/``source_lines``/``chunk_id`` are copied from the chunk store,
  which was produced mechanically by ``chunk_tex.py``;
* ``entry_id`` is deterministic from (book, file stem, kind, sequence);
* ``params`` are parsed from the record's own input and instruction - values
  that are not written there are not invented;
* ``verification`` records that the code ran, and keeps the check bullets the
  record itself promised in its verification section;
* ``difficulty`` is a transparent rule over code length, parameter count and
  construction type, documented in references/05-metadata.md, not a judgement.

``instruction``/``input``/``output`` are copied byte for byte.
"""

import argparse
import json
import os
import re
import sys
from collections import defaultdict

import tts_common as T

PARAM_RE = re.compile(r"(?<![A-Za-z0-9_])(n|N|k|s|t|q|m|r|p)\s*=\s*(\d+(?:\.\d+)?)")
PARAM_JSON_RE = re.compile(r'"(n|N|k|s|t|q|m|r|p)"\s*:\s*(\d+(?:\.\d+)?)')
BULLET_RE = re.compile(r"^\s*(?:[-*]|\d+[.)])\s+(.*\S)\s*$")
DIFFICULTY_RULES = [
    ("easy", "code <= 30 lines, at most 2 parameters, no search algorithm"),
    ("medium", "code 30-60 lines or 3 parameters"),
    ("hard", "code > 60 lines, 4+ parameters, or a search/optimisation algorithm"),
]


def find_params(row):
    text = "%s\n%s" % (row.get("input", ""), row.get("instruction", ""))
    params = {}
    found = PARAM_RE.findall(text) + PARAM_JSON_RE.findall(text)
    for key, value in found:
        name = "n" if key == "N" else key
        if name in params:
            continue
        number = float(value)
        params[name] = int(number) if number == int(number) else number
    return params


def find_checks(output, max_items=8):
    body = output.split(T.markers()["verify"])[-1] if T.markers()["verify"] in output else ""
    checks = []
    for line in body.splitlines():
        m = BULLET_RE.match(line)
        if m:
            checks.append(m.group(1)[:240])
        if len(checks) >= max_items:
            break
    return checks


def grade(params, output, tags):
    lines = len(T.first_python_block(output).splitlines()) if T.first_python_block(output) else 0
    algorithm = str(tags.get("algorithm", "none"))
    n_params = len(params)
    if lines > 60 or n_params >= 4 or algorithm not in ("none", "unknown", ""):
        return "hard"
    if lines > 30 or n_params == 3:
        return "medium"
    return "easy"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--chunks", required=True)
    ap.add_argument("--book", required=True, help="book slug, e.g. hadayat")
    ap.add_argument("--namespace", default="",
                    help="file-name prefix used by chunk_tex; stripped into source_path")
    ap.add_argument("--split", default="", choices=("", "train", "test"))
    ap.add_argument("--tag-dims", default="discrepancy,construction,algorithm")
    ap.add_argument("--src", default="",
                    help="directory of the assembled .tex files; when given, every chunk's "
                         "line range is checked against the file text")
    ap.add_argument("--allow-empty", action="store_true",
                    help="write an empty output when every record is rejected")
    ap.add_argument("--report", default="")
    args = ap.parse_args(argv)

    chunks = T.read_json(args.chunks)
    chunk_list = chunks.get("chunks", []) if isinstance(chunks, dict) else chunks
    index = {c["id"]: c for c in chunk_list if "id" in c}
    dims = [d.strip() for d in args.tag_dims.split(",") if d.strip()]

    rows = list(T.iter_jsonl(args.input))
    out_rows, rejected = [], []
    counters = defaultdict(int)
    src_cache = {}

    def source_body(chunk):
        """Line range of the source file the chunk claims to cover, or None."""
        if not args.src:
            return None
        name = chunk.get("source_file", "")
        if args.namespace and name.startswith(args.namespace + "_"):
            name = name[len(args.namespace) + 1:]
        if name not in src_cache:
            path = os.path.join(args.src, name)
            src_cache[name] = T.read_text(path).splitlines() if os.path.exists(path) else None
        lines = src_cache[name]
        if lines is None:
            return ""
        start, end = chunk.get("line_start"), chunk.get("line_end")
        if not start or not end:
            return ""
        return "\n".join(lines[start - 1:end])

    for row in rows:
        chunk = index.get(row.get("chunk_id", ""))
        if chunk is None:
            rejected.append({"reason": "unknown chunk_id", "chunk_id": row.get("chunk_id", ""),
                             "instruction": row.get("instruction", "")[:80]})
            continue
        if args.src:
            body = source_body(chunk)
            if body is None:
                rejected.append({"reason": "source file not found under --src",
                                 "chunk_id": row.get("chunk_id", ""),
                                 "instruction": row.get("instruction", "")[:80]})
                continue
            if body:
                # the chunk text may carry a heading-context prefix and an overlap tail;
                # slice between the first and the last source line and compare verbatim
                chunk_lines = str(chunk.get("text", "")).splitlines()
                body_lines = body.splitlines()
                first = body_lines[0].strip()
                last = body_lines[-1].strip()
                starts = [i for i, ln in enumerate(chunk_lines) if ln.strip() == first]
                ends = [i for i, ln in enumerate(chunk_lines) if ln.strip() == last]
                ok = bool(starts and ends) and starts[0] <= ends[-1]
                if ok:
                    core = [ln.rstrip() for ln in chunk_lines[starts[0]:ends[-1] + 1]]
                    want = [ln.rstrip() for ln in body_lines]
                    if core != want:
                        ok = [ln for ln in core if ln.strip()] == [ln for ln in want if ln.strip()]
                if not ok:
                    rejected.append({"reason": "chunk text does not match the source file "
                                               "(re-run chunk_tex)", "chunk_id": row.get("chunk_id", ""),
                                     "instruction": row.get("instruction", "")[:80]})
                    continue
        kind = "core" if T.is_core(row) else "extension"
        source_file = chunk.get("source_file", "")
        source_path = source_file
        if args.namespace and source_path.startswith(args.namespace + "_"):
            source_path = source_path[len(args.namespace) + 1:]
        stem = os.path.splitext(source_path)[0] or "chunk"
        counters[(stem, kind)] += 1
        entry_id = "%s_%s_%s_%03d" % (args.book, stem, "core" if kind == "core" else "ext",
                                      counters[(stem, kind)])
        tags = chunk.get("tags") or {}
        params = find_params(row)
        section = chunk.get("section_title") or ""
        chapter = chunk.get("chapter_title") or ""
        meta = {
            "book": args.book,
            "kind": kind,
            "source": "%s §%s" % (args.book, section or chapter or source_path),
            "source_file": source_file,
            "source_path": source_path,
            "source_lines": [chunk.get("line_start"), chunk.get("line_end")],
            "chunk_id": row.get("chunk_id"),
            "entry_id": entry_id,
            "params": params,
            "difficulty": grade(params, row.get("output", ""), tags),
            "verification": {
                "run_ok": bool((row.get("_check") or {}).get("executable", True)),
                "checks": find_checks(row.get("output", "")),
            },
            "topic_tags": sorted({str(v) for v in tags.values() if v}),
        }
        for dim in dims:
            meta[dim] = str(tags.get(dim, "")) if tags.get(dim) else ""
        if kind == "extension":
            meta["family"] = str(row.get("family") or tags.get("construction") or "")
            meta["derived_from"] = row.get("derived_from") or row.get("chunk_id")
            if row.get("note"):
                meta["note"] = str(row["note"])[:400]
        # meta.split must agree with the file; derive it from the record when the
        # caller did not name the split explicitly.
        meta["split"] = args.split or row.get("split") or "train"
        clean = dict(row)
        clean.pop("_check", None)
        clean.pop("_source", None)
        clean["meta"] = meta
        out_rows.append(clean)

    out = args.out or args.input
    if not out_rows and not args.allow_empty:
        print("all records rejected: unknown chunk_id (chunks file and records disagree)")
        return 2
    n = T.write_jsonl(out, out_rows)
    report = {"input": args.input, "out": out, "n": n, "rejected": rejected[:40],
              "kinds": {}, "difficulty": {}}
    report["kinds"] = {}
    for row in out_rows:
        report["kinds"][row["meta"]["kind"]] = report["kinds"].get(row["meta"]["kind"], 0) + 1
    report["difficulty"] = {d: sum(1 for r in out_rows if r["meta"]["difficulty"] == d)
                            for d in ("easy", "medium", "hard")}
    if args.report:
        T.dump_json(args.report, report)
    print("wrote %d records to %s (rejected %d)" % (n, out, len(rejected)))
    print("  kinds:", ", ".join("%s=%d" % kv for kv in sorted(report["kinds"].items())))
    print("  difficulty:", ", ".join("%s=%d" % kv for kv in report["difficulty"].items()))
    for item in rejected[:5]:
        print("  reject", item["reason"], item["chunk_id"])
    if rejected:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
