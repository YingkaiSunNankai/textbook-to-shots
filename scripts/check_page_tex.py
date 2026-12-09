#!/usr/bin/env python3
"""Contract check for the page-fragment stage of a LaTeX transcription.

Each page of the source PDF becomes one fragment file (by default ``pNNN.tex``
in a directory).  The first line must be a mapping comment::

    % pNNN | book page 42

This script checks the invariants that a page-boundary stitch can be trusted:

* page numbering is complete and unique (optionally over a fixed page range);
* every fragment declares its page in the first-line comment and agrees with
  its file name;
* braces, display math (``\\[ \\]``/``$$``) and ``\\begin``/``\\end`` stack are
  balanced at the end of the page (a construct may not leak across a page);
* no book-level commands (``\\documentclass``, ``\\begin{document}``), no
  placeholder text, no duplicate ``\\label``, and no dangling ``\\ref``
  (reported as warnings - cross-references may resolve in a later assembly);
* a page does not start with a duplicate of the previous page's tail (the
  classic sign that the writer re-transcribed an overlapping line).

Exit code 0 when no error is found, 1 otherwise, 2 when the directory is
unreadable.  Warnings never change the exit code unless ``--strict`` is given.
"""

import argparse
import glob
import json
import os
import re
import sys
from collections import Counter

PAGE_FILE_RE = re.compile(r"^p(\d{3,5})\.tex$")
PAGE_MARK_RE = re.compile(r"^\s*%\s*p?(\d{3,5})\s*\|\s*book\s+page\s+(\d+)\s*$", re.I)
FORBIDDEN = (r"\documentclass", r"\begin{document}", r"\end{document}",
             r"\usepackage", r"\newcommand")
PLACEHOLDERS = (r"TODO", r"\[omitted\]", r"omitted", "此处省略", "内容省略",
                "略", "待补", "to be filled")
LABEL_RE = re.compile(r"\\label\{([^}]+)\}")
REF_RE = re.compile(r"\\(?:ref|eqref|cref|Cref|pageref)\{([^}]+)\}")
ENV_RE = re.compile(r"\\(begin|end)\s*\{([^}]+)\}")

WARN = Counter()
ERRORS = []


def load_pages(src, pattern):
    paths = sorted(glob.glob(os.path.join(src, pattern)))
    pages = []
    for path in paths:
        m = PAGE_FILE_RE.search(os.path.basename(path))
        if not m:
            continue
        pages.append((int(m.group(1)), path))
    pages.sort()
    return pages


def strip_comment(line):
    out, i = [], 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            out.append(line[i:i + 2])
            i += 2
            continue
        if ch == "%":
            break
        out.append(ch)
        i += 1
    return "".join(out)


def check_fragment(page, wants_page, text, all_labels):
    local_labels = []
    stack = []
    brace_depth = 0
    display = 0
    dollar_open = False
    lines = text.splitlines()
    first = lines[0] if lines else ""
    m = PAGE_MARK_RE.match(first)
    if not m:
        ERRORS.append("p%03d: first line must be '%% pNNN | book page B', got %r"
                      % (page, first[:60]))
    else:
        if int(m.group(1)) != page:
            ERRORS.append("p%03d: mapping comment says page %s" % (page, m.group(1)))
        if wants_page is not None and int(m.group(2)) != wants_page:
            ERRORS.append("p%03d: book page %s, expected %s"
                          % (page, m.group(2), wants_page))

    for no, raw in enumerate(lines, 1):
        line = strip_comment(raw)
        if "\\[" in line:
            display += line.count("\\[")
        if "\\]" in line:
            display -= line.count("\\]")
        if "$$" in line:
            if line.count("$$") % 2:
                dollar_open = not dollar_open
        for ch in line.replace("\\{", "").replace("\\}", ""):
            if ch == "{":
                brace_depth += 1
            elif ch == "}":
                brace_depth -= 1
                if brace_depth < 0:
                    ERRORS.append("p%03d:%d: unbalanced '}'" % (page, no))
                    brace_depth = 0
        for kind, name in ENV_RE.findall(line):
            if kind == "begin":
                stack.append(name)
            else:
                if not stack or stack[-1] != name:
                    ERRORS.append("p%03d:%d: \\end{%s} closes %s"
                                  % (page, no, name, stack[-1] if stack else "nothing"))
                else:
                    stack.pop()
        for label in LABEL_RE.findall(line):
            local_labels.append(label)
            if label in all_labels:
                ERRORS.append("p%03d:%d: duplicate label %s" % (page, no, label))
            all_labels.add(label)
    if brace_depth:
        ERRORS.append("p%03d: %d unclosed braces" % (page, brace_depth))
    if display:
        ERRORS.append("p%03d: display math unbalanced by %d" % (page, display))
    if dollar_open:
        ERRORS.append("p%03d: inline math $ unbalanced (odd count)" % page)
    if stack:
        ERRORS.append("p%03d: environment left open across page boundary: %s"
                      % (page, ", ".join(stack)))

    plain = "\n".join(strip_comment(l) for l in text.splitlines())
    for token in FORBIDDEN:
        if token in plain:
            ERRORS.append("p%03d: forbidden command %s in a page fragment" % (page, token))
    for token in PLACEHOLDERS:
        if token in text:
            ERRORS.append("p%03d: placeholder text %r" % (page, token))
    return local_labels


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", required=True)
    ap.add_argument("--pattern", default="p*.tex")
    ap.add_argument("--pages-from", type=int, default=0)
    ap.add_argument("--pages-to", type=int, default=0)
    ap.add_argument("--page-offset", type=int, default=0,
                    help="printed page = fragment number + offset")
    ap.add_argument("--strict", action="store_true", help="warnings are errors")
    ap.add_argument("--report", default="")
    args = ap.parse_args(argv)

    pages = load_pages(args.src, args.pattern)
    if not pages:
        print("no page fragments matched %s in %s" % (args.pattern, args.src))
        return 2

    numbers = [p for p, _ in pages]
    dup = [n for n, c in Counter(numbers).items() if c > 1]
    if dup:
        ERRORS.append("duplicate page numbers: %s" % dup)
    lo = args.pages_from or numbers[0]
    hi = args.pages_to or numbers[-1]
    missing = [n for n in range(lo, hi + 1) if n not in set(numbers)]
    if missing:
        ERRORS.append("missing pages %s" % missing[:20])
    extra = [n for n in numbers if n < lo or n > hi]
    if extra:
        WARN["pages_outside_range"] += len(extra)

    all_labels = set()
    refs = []
    prev_tail = ""
    for i, (page, path) in enumerate(pages):
        text = open(path, encoding="utf-8").read()
        wants = page + args.page_offset
        local = check_fragment(page, wants, text, all_labels)
        for no, raw in enumerate(text.splitlines(), 1):
            for ref in REF_RE.findall(strip_comment(raw)):
                refs.append((page, no, ref))
        head = next((strip_comment(l).strip() for l in text.splitlines()
                     if strip_comment(l).strip()), "")
        if prev_tail and head and head[:40] == prev_tail[:40]:
            WARN["duplicate_seam"] += 1
            ERRORS.append("p%03d: head duplicates the previous page tail (%r)"
                          % (page, head[:40]))
        prev_tail = "\n".join(text.splitlines()[-3:])

    dangling = [(p, no, r) for p, no, r in refs if r not in all_labels]
    if dangling:
        WARN["dangling_refs"] += len(dangling)

    report = {
        "src": args.src,
        "fragments": len(pages),
        "pages": [numbers[0], numbers[-1]],
        "missing": missing,
        "errors": ERRORS,
        "warnings": dict(WARN),
        "dangling_refs": [{"page": p, "line": no, "ref": r} for p, no, r in dangling[:50]],
    }
    if args.report:
        with open(args.report, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
            fh.write("\n")

    print("fragments %d (pages %d-%d), errors %d, dangling refs %d"
          % (len(pages), numbers[0], numbers[-1], len(ERRORS), len(dangling)))
    for err in ERRORS[:20]:
        print("  ERROR  " + err)
    if len(ERRORS) > 20:
        print("  ... %d more errors (see --report)" % (len(ERRORS) - 20))
    if dangling:
        for p, no, r in dangling[:8]:
            print("  warn   p%03d:%d dangling \\ref{%s}" % (p, no, r))

    if ERRORS or (args.strict and WARN):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
