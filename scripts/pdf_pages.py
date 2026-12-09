#!/usr/bin/env python3
"""PDF reconnaissance and page rendering with no Python dependencies.

Three jobs, all of which the transcription stage needs before a single page is
written:

``info``    page count, page-size classes, rotation, and a text-layer probe
            (a page whose extracted text is mostly punctuation/replacement
            characters has a garbled text layer, which means the math must be
            read from an image, not copied from text);
``png``     render a page range to PNG files (needs poppler's ``pdftoppm`` or
            ghostscript's ``gs``; the script tells you which one is missing);
``shards``  split the page range into contiguous shards for writer agents and
            write ``shards.json`` plus a Markdown table of page spans.

Everything that can be done with the PDF bytes is done in pure Python; only
rasterisation and full text extraction shell out.  No third-party package is
imported.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

PAGE_OBJ_RE = re.compile(rb"/Type\s*/Page[^s]")
MEDIABOX_RE = re.compile(rb"/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]")
ROTATE_RE = re.compile(rb"/Rotate\s+(-?\d+)")


def which(names):
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


def page_count_bytes(path):
    data = open(path, "rb").read()
    n = len(PAGE_OBJ_RE.findall(data))
    if n:
        return n, data
    m = re.search(rb"/Count\s+(\d+)", data)
    return (int(m.group(1)) if m else 0), data


def page_sizes(data, count):
    boxes = MEDIABOX_RE.findall(data)
    sizes = {}
    for x0, y0, x1, y1 in boxes:
        w = round(abs(float(x1) - float(x0)), 1)
        h = round(abs(float(y1) - float(y0)), 1)
        key = "%gx%g" % (min(w, h), max(w, h))
        sizes[key] = sizes.get(key, 0) + 1
    return sizes


def text_probe(path, first, last, pdftotext):
    if not pdftotext:
        return {"available": False, "reason": "pdftotext not found (poppler)"}
    proc = subprocess.run([pdftotext, "-f", str(first), "-l", str(last), path, "-"],
                          capture_output=True)
    text = proc.stdout.decode("utf-8", "replace")
    if proc.returncode != 0:
        return {"available": True, "ok": False, "stderr": proc.stderr.decode("utf-8", "replace")[-400:]}
    letters = sum(1 for ch in text if ch.isalnum())
    spaces = text.count(" ") + text.count("\n") + text.count("\t")
    nonspace = max(1, len(text) - spaces)
    weird = sum(1 for ch in text if ch in "\ufffd?")
    lines = [l for l in text.splitlines() if l.strip()]
    words = len(text.split())
    ratio = letters / nonspace
    usable = ratio > 0.65 and weird < max(1, len(text) * 0.01)
    return {
        "available": True,
        "chars": len(text),
        "alnum_ratio_nonspace": round(ratio, 3),
        "replacement_or_question": weird,
        "words": words,
        "lines": len(lines),
        "avg_word_len": round(sum(len(w) for w in text.split()) / max(1, words), 2),
        "sample": "\n".join(lines[:12])[:800],
        "verdict": "text layer usable for prose - still verify formulas visually"
        if usable else "text layer is probably garbled; transcribe from rendered pages",
    }


def render(path, out_dir, first, last, dpi, engine):
    os.makedirs(out_dir, exist_ok=True)
    pdftoppm = which(["pdftoppm", "pdftoppm.exe"])
    gs = which(["gs", "gswin64c", "gswin32c", "gswin64c.exe", "gswin32c.exe"])
    chosen = engine
    if chosen == "auto":
        chosen = "pdftoppm" if pdftoppm else ("gs" if gs else "")
    if not chosen:
        print("no rasteriser found: install poppler (pdftoppm) or ghostscript (gs)")
        return 3, []
    written = []
    if chosen == "pdftoppm":
        prefix = os.path.join(out_dir, "page")
        cmd = [pdftoppm, "-r", str(dpi), "-png", "-f", str(first), "-l", str(last),
               path, prefix]
        proc = subprocess.run(cmd, capture_output=True)
        if proc.returncode != 0:
            print(proc.stderr.decode("utf-8", "replace")[-800:])
            return 4, []
        written = sorted(f for f in os.listdir(out_dir) if f.endswith(".png"))
    else:
        for page in range(first, last + 1):
            target = os.path.join(out_dir, "p%03d.png" % page)
            cmd = [gs, "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=png16m",
                   "-r%d" % dpi, "-dFirstPage=%d" % page, "-dLastPage=%d" % page,
                   "-sOutputFile=" + target, path]
            proc = subprocess.run(cmd, capture_output=True)
            if proc.returncode != 0:
                print(proc.stderr.decode("utf-8", "replace")[-800:])
                return 4, written
            written.append(os.path.basename(target))
    return 0, written


def shards(count, span, parts):
    if parts:
        span = max(1, -(-count // parts))
    out = []
    first = 1
    while first <= count:
        last = min(count, first + span - 1)
        out.append({"first": first, "last": last, "pages": last - first + 1})
        first = last + 1
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("info", "png", "shards"))
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--pages", default="", help="first-last, 1-based, e.g. 1-120")
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--engine", default="auto", choices=("auto", "pdftoppm", "gs"))
    ap.add_argument("--span", type=int, default=15, help="pages per shard")
    ap.add_argument("--parts", type=int, default=0, help="number of shards instead of --span")
    ap.add_argument("--json", default="", help="write the report/JSON here")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.pdf):
        print("not a file: %s" % args.pdf)
        return 2
    count, data = page_count_bytes(args.pdf)
    if not count:
        print("cannot count pages from the PDF structure (compressed object streams?). "
              "Try pdfinfo, or pass --pages explicitly.")
        return 3

    if args.command == "info":
        sizes = page_sizes(data, count)
        pdftotext = which(["pdftotext", "pdftotext.exe"])
        probe = text_probe(args.pdf, 1, min(count, 3), pdftotext)
        report = {
            "pdf": args.pdf,
            "bytes": os.path.getsize(args.pdf),
            "pages": count,
            "page_sizes": sizes,
            "rotations": [int(x) for x in ROTATE_RE.findall(data)][:10],
            "rasteriser": ("pdftoppm" if which(["pdftoppm", "pdftoppm.exe"])
                           else "gs" if which(["gs", "gswin64c"]) else None),
            "text_probe": probe,
        }
        print(json.dumps({k: v for k, v in report.items() if k != "text_probe"},
                         ensure_ascii=False, indent=2))
        print("text probe:", json.dumps(probe, ensure_ascii=False, indent=2))
        if args.json:
            open(args.json, "w", encoding="utf-8", newline="\n").write(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        return 0

    first, last = 1, count
    if args.pages:
        m = re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", args.pages)
        if not m:
            print("--pages must look like 1-120")
            return 3
        first, last = int(m.group(1)), int(m.group(2))
        if not (1 <= first <= last <= count):
            print("page range outside 1-%d" % count)
            return 3

    if args.command == "png":
        if not args.out_dir:
            print("--out-dir is required for png")
            return 3
        code, written = render(args.pdf, args.out_dir, first, last, args.dpi, args.engine)
        if code == 0:
            print("rendered %d pages (%d-%d) at %d dpi into %s"
                  % (len(written), first, last, args.dpi, args.out_dir))
            print("first files:", ", ".join(written[:3]))
        return code

    parts = shards(last - first + 1, args.span, args.parts)
    for item in parts:
        item["first"] += first - 1
        item["last"] += first - 1
    payload = {"pdf": args.pdf, "pages": count, "range": [first, last],
               "shards": parts}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if args.out_dir:
        os.makedirs(args.out_dir, exist_ok=True)
        open(os.path.join(args.out_dir, "shards.json"), "w", encoding="utf-8",
             newline="\n").write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        with open(os.path.join(args.out_dir, "shards.md"), "w", encoding="utf-8",
                  newline="\n") as fh:
            fh.write("| shard | pages | count |\n|---|---|---|\n")
            for i, item in enumerate(parts, 1):
                fh.write("| s%02d | %d-%d | %d |\n"
                         % (i, item["first"], item["last"], item["pages"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
