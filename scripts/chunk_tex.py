#!/usr/bin/env python
"""Structure-preserving chunker for transcribed LaTeX books and papers.

Splits assembled .tex files into retrieval / extraction chunks that never cut
through a float, a display equation, a theorem-like environment or a problems
list.  Chunks are *verbatim* line ranges of the source, so every record built
on top of them can cite exact ``source_file`` + ``source_lines``.

    python chunk_tex.py --src tex_output --book hadayat \
        --out _work/chunks.json --stats _work/chunk_stats.json

Design rules (learned the hard way, see references/02-chunk.md):
  * a chunk boundary is only ever placed at a top-level block boundary;
  * a chunk shorter than --min-tokens is merged into its successor;
  * a chunk longer than --max-tokens is emitted whole and flagged oversized
    (single monster paragraphs and giant tables cannot be split cleanly);
  * each chunk is prefixed with the chapter/section headings that give it
    context, and with a short tail of the previous chunk ("上文承接").
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tts_common import (  # noqa: E402
    DEFAULT_ENVS, ENV_TOKEN_RE, HEAD_RE, dump_json, est_tokens, read_json,
    read_text, tex_files, title_of, env_scan,
)

ENV_RE = ENV_TOKEN_RE


def build_blocks(lines, start, envs):
    """Partition lines[start:] into atomic blocks: head / env / para."""
    blocks = []
    i, n = start, len(lines)
    while i < n:
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("%"):
            i += 1
            continue
        if HEAD_RE.match(line):
            j = i + 1
            while j < n and re.match(r"^\s*\\label\{", lines[j]):
                j += 1
            blocks.append(("head", i, j - 1))
            i = j
            continue
        m = ENV_RE.search(line)
        if m and m.group(1) == "begin" and m.group(2) in envs:
            stack, j = [], i
            while j < n:
                env_scan(lines[j], stack)
                j += 1
                if not stack:
                    break
            blocks.append(("env", i, j - 1))
            i = j
            continue
        j, disp = i, 0
        while j < n:
            ln = lines[j]
            if not ln.strip() and disp == 0:
                break
            if HEAD_RE.match(ln) and disp == 0:
                break
            mm = ENV_RE.search(ln)
            if disp == 0 and mm and mm.group(1) == "begin" and mm.group(2) in envs:
                break
            disp += ln.count("\\[") - ln.count("\\]")
            j += 1
            if j == i:  # defensive: never stall
                break
        if j == i:
            j = i + 1
        blocks.append(("para", i, j - 1))
        i = j
    return blocks


def block_text(lines, b):
    _, i, j = b
    return "\n".join(lines[i:j + 1])


def annotate(blocks, lines, state):
    """Attach chapter/section state to each block (1-based numbering).

    ``state`` persists across files so that a book split into one file per
    chapter keeps increasing chapter numbers.
    """
    out = []
    for kind, i, j in blocks:
        if kind == "head":
            m = HEAD_RE.match(lines[i])
            name, title = m.group(1), title_of(lines[i])
            starred = "*" in m.group(0).split("{")[0]
            if not starred:
                if name == "chapter":
                    state["chapter"] += 1
                    state["section"] = state["subsection"] = 0
                    state.update(chapter_title=title, section_title="",
                                 subsection_title="")
                elif name == "section":
                    state["section"] += 1
                    state["subsection"] = 0
                    state.update(section_title=title, subsection_title="")
                else:
                    state["subsection"] += 1
                    state["subsection_title"] = title
        out.append({"kind": kind, "i": i, "j": j,
                    "chapter": state["chapter"],
                    "chapter_title": state["chapter_title"],
                    "section": state["section"],
                    "section_title": state["section_title"],
                    "subsection": state["subsection"],
                    "subsection_title": state["subsection_title"]})
    return out


def pack(ann, lines, max_tokens, min_tokens):
    """Greedy packing at block granularity, then merge the short chunks."""
    groups, cur, cur_tok = [], [], 0

    def flush():
        nonlocal cur, cur_tok
        if cur:
            groups.append(cur)
            cur, cur_tok = [], 0

    for bi, b in enumerate(ann):
        text = block_text(lines, (b["kind"], b["i"], b["j"]))
        t = est_tokens(text)
        if b["kind"] == "head" and cur:
            flush()
        if cur and cur_tok + t > max_tokens:
            flush()
        cur.append(bi)
        cur_tok += t
    flush()

    merged = []
    for g in groups:
        if merged:
            prev = merged[-1]
            prev_tokens = sum(est_tokens(block_text(lines, (ann[k]["kind"], ann[k]["i"], ann[k]["j"])))
                              for k in prev)
            if prev_tokens < min_tokens:
                merged[-1] = prev + g
                continue
        merged.append(g)
    return merged


def collect_envs(lines, chunk_start, chunk_end):
    """Environment spans (1-based lines) wholly or partly inside the range."""
    spans, stack = [], []  # stack items: [name, lineno]
    for ln_no in range(chunk_start, chunk_end + 1):
        line = lines[ln_no - 1]
        for m in ENV_RE.finditer(line):
            kind, name = m.group(1), m.group(2)
            if kind == "begin":
                stack.append([name, ln_no])
            elif stack and stack[-1][0] == name:
                spans.append({"env": name, "line_start": stack.pop()[1], "line_end": ln_no})
            elif any(item[0] == name for item in stack):
                while stack:
                    item = stack.pop()
                    spans.append({"env": item[0], "line_start": item[1], "line_end": ln_no})
                    if item[0] == name:
                        break
    for item in stack:  # unclosed at chunk end: record what we know
        spans.append({"env": item[0], "line_start": item[1], "line_end": chunk_end, "open": True})
    return spans


def labels_in(lines, lo, hi):
    out = []
    for ln_no in range(lo, hi + 1):
        out += re.findall(r"\\label\{([^}]+)\}", lines[ln_no - 1])
    return out


def apply_rules(text, rules):
    tags = {}
    for dim, label_rules in (rules or {}).items():
        hits = [lab for lab, pat in label_rules.items() if re.search(pat, text, re.I)]
        tags[dim] = hits[:3] if hits else ["na"]
    return tags


def chunk_id(book, chap, sec, seq):
    return "%s_ch%02d_s%02d_c%03d" % (book, chap, sec, seq)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", required=True, help="directory of assembled .tex files (or one file)")
    ap.add_argument("--book", required=True, help="namespace slug, e.g. hadayat / uniform / jasa2024_li")
    ap.add_argument("--namespace", default="",
                    help="prefix every source_file (e.g. hadayat -> hadayat_chapter01.tex) so "
                         "that several books can share one dataset without name collisions")
    ap.add_argument("--out", required=True, help="chunks.json output path")
    ap.add_argument("--order", default="",
                    help="comma separated file stems in reading order (prefix,chapter01,...,appendix)")
    ap.add_argument("--max-tokens", type=int, default=2000)
    ap.add_argument("--min-tokens", type=int, default=120)
    ap.add_argument("--overlap", type=int, default=400,
                    help="tokens of the previous chunk echoed as context (0 disables)")
    ap.add_argument("--envs", default="", help="extra environment names, comma separated")
    ap.add_argument("--tag-rules", default="", help="JSON: {dim: {label: regex}}")
    ap.add_argument("--stats", default="", help="optional chunk_stats.json path")
    args = ap.parse_args(argv)

    envs = set(DEFAULT_ENVS)
    envs.update(e.strip() for e in args.envs.split(",") if e.strip())
    rules = read_json(args.tag_rules) if args.tag_rules else {}
    order = [s.strip() for s in args.order.split(",")] if args.order else None

    files = tex_files(args.src, order)
    if not files:
        raise SystemExit("no .tex files under %s" % args.src)

    chunks, example_index, env_dist, tag_dist = [], [], {}, {}
    seq_by_section = {}
    tail_para = ""
    state = {"chapter": 0, "section": 0, "subsection": 0,
             "chapter_title": "", "section_title": "", "subsection_title": ""}
    for path in files:
        stem = os.path.splitext(os.path.basename(path))[0]
        src_name = ("%s_%s.tex" % (args.namespace, stem)) if args.namespace else stem + ".tex"
        lines = read_text(path).splitlines()
        start = 0
        for idx, ln in enumerate(lines):
            if re.search(r"\\begin\{document\}", ln):
                start = idx + 1
                break
        ann = annotate(build_blocks(lines, start, envs), lines, state)
        for group in pack(ann, lines, args.max_tokens, args.min_tokens):
            first, last = ann[group[0]], ann[group[-1]]
            lo, hi = first["i"] + 1, last["j"] + 1
            body = "\n".join(lines[lo - 1:hi])
            prefix = []
            if first["chapter_title"] and "\\chapter" not in body:
                prefix.append("\\chapter{%s}" % first["chapter_title"])
            if first["section_title"] and first["section"] and "\\section" not in body:
                prefix.append("\\section{%s}" % first["section_title"])
            if tail_para and args.overlap:
                prefix.append("%% 上文承接（仅供理解上下文，不要重复转写）\n" + tail_para)
            text = ("\n".join(prefix) + "\n" if prefix else "") + body

            key = (first["chapter"], first["section"])
            seq_by_section[key] = seq_by_section.get(key, 0) + 1
            cid = chunk_id(args.book, first["chapter"], first["section"], seq_by_section[key])

            spans = collect_envs(lines, lo, hi)
            env_types = {}
            for sp in spans:
                env_types[sp["env"]] = env_types.get(sp["env"], 0) + 1
                env_dist[sp["env"]] = env_dist.get(sp["env"], 0) + 1
            ex_labels = []
            for sp in spans:
                if sp["env"] in ("example", "example*"):
                    labs = labels_in(lines, sp["line_start"], sp["line_end"])
                    sp["label"] = labs[0] if labs else ""
                    ex_labels.append(sp["label"])
                    example_index.append({
                        "label": sp["label"], "chunk_id": cid, "source_file": src_name,
                        "line_start": sp["line_start"], "line_end": sp["line_end"],
                        "section_title": first["section_title"],
                        "subsection_title": first["subsection_title"],
                    })
            tags = apply_rules(text, rules)
            for dim, labels in tags.items():
                for lab in labels:
                    tag_dist["%s:%s" % (dim, lab)] = tag_dist.get("%s:%s" % (dim, lab), 0) + 1

            toks = est_tokens(text)
            chunks.append({
                "id": cid,
                "source_file": src_name,
                "chapter": first["chapter"],
                "chapter_title": first["chapter_title"],
                "section": first["section"],
                "section_title": first["section_title"],
                "subsection": first["subsection"],
                "subsection_title": first["subsection_title"],
                "line_start": lo,
                "line_end": hi,
                "env_types": env_types,
                "env_labels": ex_labels,
                "env_spans": spans,
                "est_tokens": toks,
                "chars": len(text),
                "tags": tags,
                "low_value": toks < 250 and not env_types,
                "oversized": toks > args.max_tokens * 1.4,
                "text": text,
            })
            paras = [ann[k] for k in group if ann[k]["kind"] == "para"]
            if paras:
                tail = block_text(lines, (paras[-1]["kind"], paras[-1]["i"], paras[-1]["j"]))
                tail_para = tail[-args.overlap * 4:] if args.overlap else ""

    n_example = sum(1 for e in example_index)
    toks = [c["est_tokens"] for c in chunks]
    meta = {
        "book": args.book,
        "strategy": "chapter>section>subsection headings; atomic float/display/theorem blocks; greedily packed",
        "params": {"max_tokens": args.max_tokens, "min_tokens": args.min_tokens,
                   "overlap": args.overlap},
        "n_chunks": len(chunks),
        "n_env_example": n_example,
        "files": [os.path.basename(f) for f in files],
        "tag_distribution": dict(sorted(tag_dist.items(), key=lambda kv: -kv[1])),
        "env_distribution": dict(sorted(env_dist.items(), key=lambda kv: -kv[1])),
    }
    dump_json(args.out, {"meta": meta, "example_index": example_index, "chunks": chunks})

    stats = {
        "n_chunks": len(chunks),
        "tokens_median": statistics.median(toks) if toks else 0,
        "tokens_mean": round(statistics.fmean(toks), 1) if toks else 0,
        "tokens_max": max(toks) if toks else 0,
        "tokens_min": min(toks) if toks else 0,
        "n_low_value": sum(1 for c in chunks if c["low_value"]),
        "oversized": [{"id": c["id"], "tokens": c["est_tokens"]} for c in chunks if c["oversized"]],
        "example_index": example_index,
    }
    if args.stats:
        dump_json(args.stats, stats)

    print("%s  %d chunks  %d example envs  median %d tok  max %d tok"
          % (os.path.basename(args.out), len(chunks), n_example,
             stats["tokens_median"], stats["tokens_max"]))
    if stats["oversized"]:
        print("  oversized (kept whole): %s" % ", ".join(
            "%s/%d" % (o["id"], o["tokens"]) for o in stats["oversized"][:8]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
