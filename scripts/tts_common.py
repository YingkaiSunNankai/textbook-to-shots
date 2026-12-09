"""Shared helpers for the textbook-to-shots toolchain.

Everything here is standard library only, so the pipeline runs on a bare
Python install.  Optional PDF rendering lives in ``pdf_pages.py`` (pdftoppm/gs).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys

# --------------------------------------------------------------------------
# Output contract markers
# --------------------------------------------------------------------------
# Every accepted record carries five tagged sections.  The Chinese marker set
# is the one used by the reference datasets; the English set is a drop-in
# replacement for English-only corpora.  Both are checked by the same code.
MARKERS = {
    "zh": {
        "cond": "【适用条件】",
        "steps": "【构造/验证步骤】",
        "code": "【Python代码】",
        "verify": "【验证方案】",
        "rag": "【检索与依据】",
    },
    "en": {
        "cond": "## When to use",
        "steps": "## Construction and verification steps",
        "code": "## Python code",
        "verify": "## Verification plan",
        "rag": "## Retrieved evidence",
    },
}

LANGS = tuple(MARKERS)

SCHEMA_KEYS = ("instruction", "input", "output")


def lang_setup(lang: str) -> None:
    """Force UTF-8 on the stdio streams (Chinese markers break cp1252)."""
    if lang not in MARKERS:
        raise SystemExit("unknown --lang %r (choose from %s)" % (lang, ", ".join(LANGS)))
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):  # pragma: no cover - exotic hosts
            pass


def markers(lang: str = "zh") -> dict:
    try:
        return MARKERS[lang]
    except KeyError:
        raise SystemExit("unknown lang %r" % (lang,))


# --------------------------------------------------------------------------
# Small IO helpers
# --------------------------------------------------------------------------
def read_text(path: str) -> str:
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def read_json(path: str):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def dump_json(path: str, obj, indent: int = 2) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=indent)
        fh.write("\n")


def iter_jsonl(path: str):
    with open(path, encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                raise SystemExit("%s:%d: %s" % (path, lineno, exc))


def write_jsonl(path: str, rows) -> int:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    n = 0
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
    return n


def expand_paths(paths) -> list:
    """Expand shell-style wildcards portably (Windows shells do not glob)."""
    import glob as _glob
    out = []
    for path in paths:
        if any(ch in path for ch in "*?["):
            hits = sorted(_glob.glob(path))
            out.extend(hits if hits else [path])
        else:
            out.append(path)
    return out


# --------------------------------------------------------------------------
# Text utilities
# --------------------------------------------------------------------------
def est_tokens(text: str) -> int:
    """Crude but stable bilingual token estimate (matches the reference runs)."""
    return max(1, math.ceil(len(text) / 4))


def norm_instr(text: str) -> str:
    """Normalise an instruction for duplicate / leakage comparison."""
    return re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]+", "", text or "").lower()


def digest(text: str, n: int = 16) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:n]


def similarity(a: str, b: str) -> float:
    """Cheap ratio on normalised instructions (difflib, prefixed fast path)."""
    from difflib import SequenceMatcher

    na, nb = norm_instr(a), norm_instr(b)
    if not na or not nb:
        return 0.0
    sm = SequenceMatcher(None, na, nb)
    if sm.real_quick_ratio() < 0.9 or sm.quick_ratio() < 0.9:
        return sm.quick_ratio()
    return sm.ratio()


def strip_comments(tex: str) -> str:
    return re.sub(r"(?<!\\)%.*", "", tex)


PY_BLOCK_RE = re.compile(r"```(?:python|py)[ \t]*\r?\n(.*?)```", re.S)


def python_blocks(text: str) -> list:
    return [m.group(1) for m in PY_BLOCK_RE.finditer(text or "")]


def first_python_block(text: str):
    blocks = python_blocks(text)
    return blocks[0] if blocks else None


def marker_positions(output: str, lang: str = "zh") -> dict:
    want = markers(lang)
    return {name: (output or "").find(tag) for name, tag in want.items()}


def missing_markers(output: str, lang: str = "zh", require_rag: bool = True) -> list:
    pos = marker_positions(output, lang)
    # the evidence section sits between "when to use" and the steps
    order = ["cond"] + (["rag"] if require_rag else []) + ["steps", "code", "verify"]
    missing = [name for name in order if pos[name] < 0]
    seq = [pos[name] for name in order if pos[name] >= 0]
    if seq != sorted(seq):
        missing.append("order")
    return missing


def check_keys(row: dict) -> list:
    """Return schema problems for one record (meta and private fields allowed)."""
    problems = []
    for key in SCHEMA_KEYS:
        if not isinstance(row.get(key), str) or not row[key].strip():
            problems.append("missing/empty %s" % key)
    extra = [k for k in row if k not in SCHEMA_KEYS and not k.startswith("_")
             and k not in ("meta", "role", "family", "chunk_id", "chunk_index",
                           "confidence", "tags", "derived_from", "note")]
    if extra:
        problems.append("unexpected keys: %s" % sorted(extra)[:6])
    return problems


# --------------------------------------------------------------------------
# LaTeX structure helpers
# --------------------------------------------------------------------------
HEAD_RE = re.compile(
    r"^\s*\\(chapter|section|subsection|subsubsection)\*?(\[[^\]]*\])?\{(.+)\}\s*$")
ENV_TOKEN_RE = re.compile(r"\\(begin|end)\{([A-Za-z*]+)\}")

DEFAULT_ENVS = (
    "example", "theorem", "lemma", "corollary", "proposition", "conjecture",
    "definition", "remark", "note", "condition", "assumption", "problem",
    "property", "principle", "algorithm", "table", "table*", "sidewaystable",
    "equation", "align", "gather", "eqnarray", "multline", "alignat",
    "problems", "proof", "figure", "figure*",
)


def tex_files(src: str, order=None) -> list:
    """Ordered list of .tex files: explicit stem order, else natural sort."""
    if os.path.isfile(src):
        return [src]
    names = sorted(f for f in os.listdir(src) if f.endswith(".tex"))
    if order:
        stems = [o.strip() for o in order if o.strip()]
        by_stem = {os.path.splitext(f)[0]: f for f in names}
        picked = [by_stem[s] for s in stems if s in by_stem]
        rest = [f for f in names if f not in picked]
        return [os.path.join(src, f) for f in picked + rest]
    return [os.path.join(src, f) for f in names]


def env_scan(line: str, stack: list) -> None:
    for m in ENV_TOKEN_RE.finditer(line):
        kind, name = m.group(1), m.group(2)
        if kind == "begin":
            stack.append(name)
        elif stack and stack[-1] == name:
            stack.pop()
        elif name in stack:  # recover from a malformed close
            while stack and stack.pop() != name:
                pass


def title_of(heading_line: str) -> str:
    m = HEAD_RE.match(heading_line)
    return m.group(3).strip() if m else ""


def result_json(output: str):
    """First JSON value printed on a line that starts with RESULT (or None)."""
    decoder = json.JSONDecoder()
    for line in (output or "").splitlines():
        head = line.strip()
        if not head.upper().startswith("RESULT"):
            continue
        rest = head[6:].lstrip(": \t=")
        for start in range(len(rest)):
            if rest[start] in "[{":
                try:
                    obj, _ = decoder.raw_decode(rest[start:])
                    return obj
                except ValueError:
                    continue
    return None


def _scalar(value):
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, (int, str)):
        return value
    return str(value)


def canonical_value(value):
    """Order-independent, float-tolerant form of any RESULT value.

    Matrices (a list of equal-length lists) compare up to row order; other
    containers keep their order, because in a vector the order usually carries
    meaning and a false merge costs more than a missed duplicate.
    """
    if value is None or isinstance(value, bool) or isinstance(value, int):
        return value
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return {str(k): canonical_value(v)
                for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        items = [canonical_value(v) for v in value]
        if items and all(isinstance(v, (list, tuple)) for v in value) \
                and len({len(v) for v in value}) == 1:
            return sorted(items, key=lambda r: json.dumps(r, sort_keys=True,
                                                          separators=(",", ":"), default=str))
        return items
    return str(value)


def canonical_design(rows) -> str:
    """Canonical JSON form of a design matrix (kept for older callers)."""
    return json.dumps(canonical_value(rows), separators=(",", ":"))


FINGERPRINT_KEYS = ("design", "matrix", "array", "table", "output", "result",
                    "values", "value", "coefficients", "vectors", "estimates",
                    "construction", "oa")


def result_fingerprint(obj, params=None, keys=None):
    """Stable id of a record's computational output, when RESULT carries one.

    Works for any comparable value: a design matrix, a list of coefficients, a
    dict of estimates, a table of counts. With ``keys`` the lookup is restricted
    to those fields; otherwise a list of common names is tried first, then every
    other key. Returns None when nothing comparable is present, and callers then
    fall back to instruction-level deduplication only.
    """
    if not isinstance(obj, dict):
        return None
    if keys:
        order = list(keys)
    else:
        order = list(FINGERPRINT_KEYS) + [k for k in obj if k not in FINGERPRINT_KEYS]
    for key in order:
        value = obj.get(key)
        if isinstance(value, (list, tuple, dict)) and value:
            payload = {"value": canonical_value(value), "params": params or {}}
            return digest(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                     default=str))
    return None


def design_fingerprint(obj, params=None, design_key="design"):
    """Backwards-compatible alias for result_fingerprint(keys=[design_key])."""
    return result_fingerprint(obj, params, keys=[design_key])


def tags_of(row) -> dict:
    tags = row.get("tags")
    if isinstance(tags, dict):
        return tags
    meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
    tags = meta.get("tags")
    if isinstance(tags, dict):
        return tags
    return {}


def cells_of(row, dims) -> tuple:
    tags = tags_of(row)
    return tuple(str(tags.get(dim, "unknown")) for dim in dims)


def is_core(row) -> bool:
    if row.get("role") == "core":
        return True
    meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
    return meta.get("kind") == "core"


def stratified_split(rows, dims, ratio=0.2, seed=20251204, test_field="split"):
    """Split extension rows per cell; core rows always go to train.

    A cell keeps at least one row in train.  Cells with a single row stay in
    train so that no test item is the only witness of its cell.  Returns
    (train, test) in the original order with ``test_field`` set.
    """
    import random

    rng = random.Random(seed)
    cells = {}
    for idx, row in enumerate(rows):
        if is_core(row):
            continue
        cells.setdefault(cells_of(row, dims), []).append(idx)
    in_test = set()
    for key in sorted(cells):
        members = cells[key]
        n_te = max(1, int(round(ratio * len(members))))
        if len(members) < 2 or n_te >= len(members):
            continue
        members = sorted(members, key=lambda i: str(rows[i].get("entry_id")
                                                   or rows[i].get("chunk_id")
                                                   or rows[i].get("instruction", "")[:60]))
        picked = rng.sample(range(len(members)), n_te)
        for pos in picked:
            in_test.add(members[pos])
    train, test = [], []
    for idx, row in enumerate(rows):
        copy = dict(row)
        if idx in in_test:
            copy[test_field] = "test"
            test.append(copy)
        else:
            copy[test_field] = "train"
            train.append(copy)
    return train, test
