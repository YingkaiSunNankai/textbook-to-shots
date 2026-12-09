---
name: textbook-to-shots
slug: textbook-to-shots
displayName: "Textbook to Shots"
version: 1.0.0
summary: "把教科书或期刊论文转成微调数据集：逐页转 LaTeX、按定理切出可执行样例、按覆盖矩阵扩充、带原文行号与检索段、分层切训练/测试。"
description: Convert a textbook or journal article (PDF) into a skill dataset for LLM fine-tuning: page-accurate LaTeX transcription, chunked extraction of executable worked examples, coverage-driven expansion, source-line provenance, retrieval/MCP sections, and a cell-stratified train/test split. Use when the task is to turn a book or paper into fine-tuning data, a RAG-cited dataset, or a set of reusable "shots" for a domain model.
license: MIT
agent_created: true
triggers:
  - 教科书转数据集
  - 论文转微调数据
  - 书籍转 skill
  - textbook to dataset
  - pdf to fine-tuning data
  - latex transcription pipeline
---

# textbook-to-shots

Turn one book (or one paper) into a dataset a model can *learn a skill* from — one
row per worked example, every row anchored to the source, every row executable,
every row testable.

```
PDF ──► LaTeX fragments ──► chunks ──► core shots ──► QC ──► expansion ──► dedupe
                                                                             │
        train.jsonl + test.jsonl ◄── audit ◄── RAG/MCP sections ◄── metadata ◄┘
```

The output is not a quiz. It is a curated set of **shots**: situation → what to
construct/compute → the code that does it → how to verify it → which page of the
book says so. A model fine-tuned on 1–2k such rows learns a construction method,
not just the book's answers.

## What you get

| file | what it is |
| --- | --- |
| `_work/chunks.json` | verbatim line-range chunks of the assembled LaTeX, with env labels, tags, token counts |
| `…/core.jsonl` | shots extracted from the book by subagents, one JSON object per line |
| `…/expanded/` | shots generated per coverage cell, disjoint from the core |
| `…/merged.jsonl` | deduplicated (instruction + design-fingerprint) union |
| `…/train.jsonl`, `…/test.jsonl` | cell-stratified split; core rows always train |
| `…/train_rag.jsonl`, `…/test_rag.jsonl` | final files: metadata + retrieval sections added |
| `…/audit.json` | schema, provenance, marker, code, leakage and coverage report |

## When this applies

Use it when all of the following hold:

* the source is a PDF whose value is in *procedures and worked examples* (design
  construction, estimation, algorithm steps, proofs that end in a computation);
* the answers can be **executed** — the domain has a reference implementation or
  the book's numbers can be recomputed;
* you need provenance: a deployment where the model must cite the source, or a
  review where someone will ask "which page says this?".

Do not use it for pure prose, for literature reviews, or where the "answer" is an
opinion. The pipeline's gates are all executable; they cannot help you there.

## The five stages

| stage | script | gate you cannot skip |
| --- | --- | --- |
| 0. reconnaissance + page transcription | `pdf_pages.py`, `check_page_tex.py` | page fragments compile, no construct leaks across a page |
| 1. chunking | `chunk_tex.py` | chunks never cut a float/theorem; line ranges are exact |
| 2. extraction (agents) + QC | `extract_batches.py`, `validate_entries.py` | every code block runs; every record keeps the contract |
| 3. metadata, split, retrieval sections | `add_meta.py`, `make_split.py`, `add_rag.py` | line ranges exist; citations resolve |
| 4. expansion + integration | `expand_plan.py`, `dedupe_merge.py`, `verify_dataset.py` | every cell covered, no duplicate designs, audit PASS |

Every stage writes a machine-readable report. **Nothing advances on a red gate.**
That rule is the whole method: the model sees only what the gates let through.

## Quick start (self test)

The repository ships a two-chapter demo book written for this skill (MIT licensed,
no third-party text) so you can run the entire chain before touching a real book.

```bash
python scripts/selftest.py          # ~20 s, exits 0 only if every gate works
python scripts/selftest.py --keep   # keep the temp dir to look at the artifacts
```

The self test also proves the gates are not decorative: it feeds in a record with
no verification section, a page fragment with an unclosed environment and a
reworded duplicate design, and requires all three to be rejected.

For a real book, follow `examples/demo_book/README.md` and replace the demo paths.

## Stage 0 — reconnaissance and transcription

**Probe before you plan.** `pdf_pages.py info` gives page count, page-size classes,
rotation and a text-layer probe. The probe answers one question: do formulas have to
be *read from an image*? In one of the reference books the prose text layer was
clean and every formula in it was garbage — copying text would have produced
plausible-looking nonsense. `png` renders pages with poppler or ghostscript.

Then split the PDF into shards and hand each shard to a Writer agent with
`templates/WRITER_BRIEF.md`; the contract itself is
`templates/SPEC_page_transcription.md`.

The two transcription modes:

| mode | when | per-page gate |
| --- | --- | --- |
| page-fragment | math-heavy, tables, multi-agent, any book where a stitch bug would be invisible | `check_page_tex.py` — one file per page, first line `% pNNN | book page B` |
| whole-unit | clean text, prose-heavy, single writer | compile + spot-check only |

Invariants that survive both modes:

* **One construct, one page.** A theorem, table, algorithm or proof that starts on
  page N is written completely on page N. The next page never re-transcribes it.
  This is what makes multi-agent stitching possible at all.
* **The printed page number goes in the first line**, because PDF pages ≠ printed
  pages. Record the offset once, in the spec.
* **Keep the numbering system.** In design-theory books, tables share the counter
  with theorem-like environments (`Table 7.2` after `Theorem 7.1`). One shared
  counter in the preamble; never renumber to make it look tidy.
* **Figures may be dropped, captions may not.** A sentence that says "as Figure 3.1
  shows" is part of the argument; keep the caption as text.
* **Doubt goes to a notes file, never into the text.** Writers write
  `_work/notes/writer-07.md` and continue.

Verify with `check_page_tex.py --src _work/tex`. It catches the failures that are
otherwise invisible until assembly: unclosed `theorem`, unbalanced `\[`, a page
that starts with the previous page's last line, a duplicated `\label`.

## Stage 1 — chunking

```bash
python scripts/chunk_tex.py --src tex_output --book mybook --namespace mybook \
    --order prefix,chapter01,chapter02,chapter03,appendix \
    --out _work/chunks.json --stats _work/chunk_stats.json \
    --tag-rules _work/tag_rules.json
```

Chunks are **verbatim line ranges**, never rewritten. That is why every later
record can cite `source_file` + `source_lines` and a reviewer can open the page.
Boundaries are only placed at top-level block boundaries; display math, floats,
theorem-like environments and problems lists are atomic. A chunk is prefixed with
the chapter/section headings that give it context (and, with `--overlap`, the tail
of the previous chunk marked as context only).

Always pass `--namespace`. Two books in one dataset whose files are both
`chapter01.tex` will silently cross-link; the namespace prefix makes file names
globally unique at intake instead of at merge time (see `references/09`).

`--tag-rules` is where domain vocabulary lives, e.g.

```json
{"discrepancy": {"CD2": "CD|centered", "WD2": "wrap"},
 "construction": {"doubling": "Sylvester|doubling|Kronecker"}}
```

Check `chunk_stats.json` before extraction: median chunk size, the `low_value`
count (too short to hold a procedure) and the `oversized` list (single monster
paragraphs — leave them oversized, splitting them creates worse records).

## Stage 2 — extraction

```bash
python scripts/extract_batches.py --chunks _work/chunks.json --out-dir _work/batches \
    --spec templates/EXTRACT_SPEC.md --per-batch 6 --max-batch-tokens 12500 --lang zh
```

One batch file = one subagent prompt: the spec, 4–6 chunks (~12k tokens), and the
output contract. Launch one agent per batch file, in parallel, and have each agent
append its records to its own JSONL. **The contract lives in the prompt, not in the
orchestrator's head** — that is what makes dozens of parallel writers produce
mergeable records.

The output contract (four sections now; `add_rag.py` inserts the fifth — the retrieval
section — between the first and second):

```text
【适用条件】 when this procedure applies, and when it does not
【构造/验证步骤】 the construction/computation, parameterised, no numbers invented
【Python代码】 exactly one runnable block that prints a RESULT JSON object
【验证方案】 how to check the answer, including the degenerate/boundary case
```

Skip rules matter as much as the contract: proofs with no computation, literature
reviews, indexes, exercise lists and pure restatements are not shots. A book of 345
pages yields ~180 genuinely executable procedures — not 1000. That is expected.

Then QC, which is where most of the value is:

```bash
python scripts/validate_entries.py --input _work/raw/*.jsonl --out _work/core.jsonl \
    --lang zh --no-rag --run --report _work/core_report.json
```

It removes records that miss a section, that are too thin or too bloated, that
duplicate another record's instruction, and — the decisive filter — whose code does
not run. Two lessons from the reference runs, both worth keeping:

* A record that *looks* right can be wrong. One demo record asserted "delete any
  column of a Hadamard matrix to get an OA" — false, and the assertion failed only
  because the code also tested the non-normalised case. Every record must carry a
  **negative control** or a boundary check, otherwise the gate passes vacuously.
* A number produced by the model must be re-derived by an *independent* oracle
  (a second implementation, or a printed value from the book), never by the same
  code path that produced it. The reference run cross-checked 252/252 numbers
  against an independent implementation and found 15 book errata and 9 duplicates.

## Stage 3 — metadata, split, retrieval sections

```bash
# 3a. metadata for the core set: needed before planning, because cells come from meta tags
python scripts/add_meta.py --input _work/core.jsonl --out _work/core_meta.jsonl \
    --chunks _work/chunks.json --book mybook --namespace mybook --src tex_output --split train

# 3b. after stage 4 produced and merged the expansion, split the union, then attach
# metadata + retrieval sections to the final files (core rows get identical values again,
# generated rows get theirs for the first time)
python scripts/make_split.py --input _work/merged.jsonl --out-dir _work
python scripts/add_meta.py --input _work/train.jsonl --out _work/train_meta.jsonl \
    --chunks _work/chunks.json --book mybook --namespace mybook --src tex_output --split train
python scripts/add_meta.py --input _work/test.jsonl --out _work/test_meta.jsonl \
    --chunks _work/chunks.json --book mybook --namespace mybook --src tex_output --split test
python scripts/add_rag.py  --input _work/train_meta.jsonl --out _work/train_rag.jsonl --lang zh
python scripts/add_rag.py  --input _work/test_meta.jsonl  --out _work/test_rag.jsonl  --lang zh
```

`add_meta.py --src` re-checks every chunk against the assembled `.tex` file and refuses
with exit 2 when the chunk store no longer matches the source — that is the guard against
silently shifted line numbers after a re-assembly.

Metadata is **derived, never guessed**: `source_file`/`source_lines`/`chunk_id`
come from the chunk store; `entry_id` is deterministic; `params` are parsed from the
record's own text and are absent when absent; `difficulty` is a documented rule over
code length, parameter count and construction type (`references/05`). If a value
cannot be recovered, it is missing — not invented.

`add_rag.py` inserts the retrieval section deterministically (no model call). It
exists because a model trained only on memory answers "what is the lower bound for
this N?" from vibes, while the same skill behind an MCP surface must learn *when to
look*. Every record gains: a trigger, the exact locator (`chunk_id` plus a
`source_file`+`lines` fallback), what the retrieved text is used for, and the
required behaviour when retrieval returns nothing — say `uncertain`, do not
fabricate a theorem number. The code block gains two comment lines documenting the
`rag_search` → `python_exec` order. The rewrite is idempotent and runs on train and
test with identical options.

`make_split.py` stratifies on the tag cross-classification, keeps at least one row
per cell in train, never puts a single-witness cell in test, and never puts a core
(textbook) record in test. A test set that contains the book's own examples measures
memorisation of the book, not the skill.

## Stage 4 — expansion and integration

```bash
python scripts/expand_plan.py --core _work/core_meta.jsonl --chunks _work/chunks.json \
    --dims example_type,construction --per-cell 4 --out-dir _work/expand
```

The core set is unevenly distributed: some constructions, criteria and example
types are absent. `expand_plan.py` measures the coverage matrix, assigns targets,
and groups cells into **families** — one family per agent, each with the theory
anchors (chunk ids) that justify items in that family. Families are disjoint, so
parallel agents cannot collide; each family brief carries the same contract and the
same "never invent a number" rule.

Target a sensible expansion factor (the reference runs used 6–8× the core, i.e.
~1.0–1.5k rows for a 180-row core). Beyond that, records start repeating the same
design with different prose, which is exactly what the merge gate rejects.

```bash
python scripts/dedupe_merge.py --core _work/core_meta.jsonl --extra _work/expand/*.jsonl \
    --out _work/merged.jsonl --run --lang zh --report _work/merge_report.json
# then 3b above: make_split -> add_meta on train/test -> add_rag on train/test
python scripts/verify_dataset.py --train _work/train_rag.jsonl --test _work/test_rag.jsonl \
    --chunks _work/chunks.json --report _work/audit.json
```

`dedupe_merge.py` drops duplicates by instruction similarity *and* by **design
fingerprint**: it executes the code, reads the design matrix out of the RESULT JSON,
canonicalises it (rows sorted, columns sorted by content) and hashes it with the
parameters. Two records that produce the same OA under different prose are the same
shot — text similarity cannot see that, the fingerprint can. The report counts
records whose RESULT has no matrix, so under-deduplication is visible rather than
silent.

`verify_dataset.py` is the final gate: schema, metadata, marker order, chunk
existence and line range, code execution, id uniqueness, leakage across splits,
core-in-test, and a coverage table. `verdict: PASS` or the dataset does not ship.

## Ten rules that the gates encode

1. **Verbatim source ranges.** Chunks and citations are line ranges of the LaTeX,
   not paraphrases of it.
2. **One code block, executed.** A record whose code does not run is not an example.
3. **RESULT is JSON.** Every snippet prints one `RESULT {...}` object with the
   quantities the answer claims; the fingerprint, dedupe and audit all read it.
4. **No invented numbers.** Parameters come from the record's own input or from the
   code's computation; a missing value stays missing.
5. **Negative controls.** Every construction claim is paired with a case that must
   fail, or the gate is vacuous.
6. **Provenance is mechanical.** Line numbers are located by searching the chunk
   text, never typed by hand.
7. **Namespace at intake.** `<slug>_chapterNN.tex` everywhere, from the first file.
8. **Idempotent post-processing.** Metadata, RAG and split scripts must be safe to
   re-run on already-processed rows.
9. **Core is train.** Test measures generalisation over the same capability cells,
   not recall of the book.
10. **Reports are the interface.** Each stage leaves a report; the next stage reads
    it and refuses to run when the previous gate is red.

## Adapting to journal articles

A paper is a book with one chapter, no exercises, and a much higher density of
tables. The same five stages apply with these changes (full checklist in
`references/10-journal-articles.md`):

* **Stage 0:** 8–40 pages; page fragments are still the right unit, but the
  `% pNNN | journal page B` offset is usually 1:1 with the PDF page.
* **Stage 1:** order `prefix,body,appendix`; tag rules from the paper's own
  vocabulary; expect 20–60 chunks, most of them small.
* **Stage 2:** extraction focuses on the *method* section, the worked example, and
  any algorithm box; the appendix often holds the construction that the main text
  only sketches — chunk it, it is frequently the most executable part.
* **Stage 3:** `source` becomes `Author (Year) §3.2`; the RAG locator stays
  `chunk_id` + lines; a paper has no theorem numbering shared with tables, so the
  counter rule relaxes.
* **Stage 4:** expansion by parameter sweep (different `N`, `s`, `t` from the paper's
  own family) rather than by treatment family; the coverage matrix is usually
  `example_type × parameter regime`.
* A paper rarely justifies more than 100–300 shots; do not inflate it. One strong
  paper is a *seed*, not a corpus — combine 3–5 papers of one research line into one
  namespace family and let the fingerprints dedupe across them.

## Repository layout

```
SKILL.md                     this file
README.md / README.zh-CN.md  project overview
references/                  the method in depth (read 01 first)
scripts/                     the toolchain (stdlib only, Windows-tested)
templates/                   the contracts handed to subagents
examples/demo_book/          a two-chapter MIT demo book with 6 verified shots
```

Start with `references/01-pipeline.md` for the end-to-end walkthrough, then
`02-chunk.md`, `03-extract.md`, `04-qc.md`. `08-orchestration.md` has the subagent
prompts and parallel patterns; `09-failure-modes.md` lists the specific bugs this
pipeline was built to survive.

## Requirements

Python 3.9+ (stdlib only; no numpy required by the toolchain itself — snippets may
use any interpreter you point at with `--python`). `pdftoppm` (poppler) or `gs`
(ghostscript) for rendering, `pdftotext` for the text-layer probe. No GPU, no API
key: the model work is done by the agent runtime you run the pipeline in.
