#!/usr/bin/env python
"""Turn chunks.json into self-contained extraction batches for subagents.

One batch file = one subagent prompt: the extraction spec, N chunks (usually
4-6, ~12k tokens), and the exact output contract.  Keeping the contract in the
prompt, not in the orchestrator's head, is what makes parallel extraction
produce mergeable records.

    python extract_batches.py --chunks _work/chunks.json --out-dir _work/batches \
        --spec templates/EXTRACT_SPEC.md --per-batch 6 --lang zh
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tts_common import dump_json, markers, read_json, read_text, write_text  # noqa: E402

OUTPUT_CONTRACT = """\
## Output contract (strict)

Return **JSONL**, one JSON object per line, nothing else.  Every object has:

| field | meaning |
|---|---|
| `instruction` | the task a downstream model should learn, one sentence, imperative |
| `input` | the parameters / data the task starts from (short text or compact JSON) |
| `output` | the tagged answer built from sections {cond}, {steps}, {code}, {verify} |
| `chunk_id` | id of the chunk this record came from (copy exactly) |
| `confidence` | 0-1, how much of the construction you could verify from the text |
| `role` | `core` for records taken from the source text |

Rules:
1. `output` must contain exactly these four headings, in order:
   {cond} ... {steps} ... {code} ... {verify} ...
2. `{code}` holds one fenced ```python block that runs standalone and prints
   a `RESULT` line with the numbers the record claims.
3. Never invent a construction the source does not contain. If the source
   states a result without a construction, set `confidence` <= 0.6 and say so
   inside {steps}.
4. Skip material with no computable content (indexes, reference lists,
   pure prose, exercise lists, proofs with no usable construction).
5. Prose language: {lang_name}; keep technical terms in the source language.
"""

LANG_NAMES = {"zh": "Chinese (中文)", "en": "English"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--chunks", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--spec", default="", help="extraction spec markdown inlined into every batch")
    ap.add_argument("--per-batch", type=int, default=6)
    ap.add_argument("--max-batch-tokens", type=int, default=12500)
    ap.add_argument("--lang", default="zh", choices=("zh", "en"))
    ap.add_argument("--only", default="", help="comma separated chunk ids")
    ap.add_argument("--include-low-value", action="store_true")
    ap.add_argument("--index", default="", help="batch index json (default: <out-dir>/index.json)")
    args = ap.parse_args(argv)

    data = read_json(args.chunks)
    book = data["meta"].get("book", "book")
    chunks = data["chunks"]
    if args.only:
        want = {c.strip() for c in args.only.split(",") if c.strip()}
        chunks = [c for c in chunks if c["id"] in want]
    if not args.include_low_value:
        chunks = [c for c in chunks if not c.get("low_value")]
    if not chunks:
        raise SystemExit("no chunks selected")

    spec = read_text(args.spec) if args.spec else ""
    mk = markers(args.lang)
    contract = OUTPUT_CONTRACT.format(cond=mk["cond"], steps=mk["steps"],
                                      code=mk["code"], verify=mk["verify"],
                                      lang_name=LANG_NAMES[args.lang])

    batches, cur, tok = [], [], 0
    for c in chunks:
        cost = c["est_tokens"] + 220
        if cur and (len(cur) >= args.per_batch or tok + cost > args.max_batch_tokens):
            batches.append(cur)
            cur, tok = [], 0
        cur.append(c)
        tok += cost
    if cur:
        batches.append(cur)

    os.makedirs(args.out_dir, exist_ok=True)
    index = []
    for n, group in enumerate(batches, 1):
        bid = "b%04d" % n
        total = sum(c["est_tokens"] for c in group)
        parts = ["# Extraction batch %s  (book: %s)" % (bid, book), "",
                 "This batch holds %d chunks (%d tokens). Extract training-ready "
                 "records from them, following the spec and the output contract "
                 "below." % (len(group), total), ""]
        if spec:
            parts += ["---", "", spec.strip(), ""]
        parts += ["---", "", "## Chunks", ""]
        for c in group:
            parts += [
                "### %s" % c["id"],
                "`%s` lines %d-%d | %d tokens | envs: %s | section: %s"
                % (c["source_file"], c["line_start"], c["line_end"], c["est_tokens"],
                   ", ".join(sorted(c.get("env_types", {}))) or "-",
                   c.get("section_title") or "-"),
                "", "```latex", c["text"].rstrip(), "```", "",
            ]
        parts += ["---", "", contract]
        path = os.path.join(args.out_dir, "batch_%s.md" % bid)
        write_text(path, "\n".join(parts) + "\n")
        index.append({"batch_id": bid, "file": os.path.basename(path),
                      "chunk_ids": [c["id"] for c in group],
                      "chunks": len(group), "tokens": total})

    dump_json(args.index or os.path.join(args.out_dir, "index.json"),
              {"book": book, "lang": args.lang, "batches": index})
    print("%d batches -> %s (avg %.1f chunks, %.1f tokens)"
          % (len(index), args.out_dir,
             sum(b["chunks"] for b in index) / len(index),
             sum(b["tokens"] for b in index) / len(index)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
