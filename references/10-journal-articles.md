# 10 — Journal articles and other non-book sources

Books and papers differ less than they appear. Both contain definitions, worked
constructions, theorems with proofs, and numerical examples. What changes is scale,
numbering, and where the reproducible content lives. This file is the delta sheet: run
the same five stages, with the adjustments below.

## What stays identical

* Page-fragment transcription with `check_page_tex.py` (a paper is 20–60 pages, so one
  Writer or two).
* Chunking with `chunk_tex.py`, `--order` listing the article's section files.
* Spec-driven extraction, code execution gate, independent oracle for numbers.
* Metadata with source lines, split by cells, RAG rewrite, final audit.
* The namespace rule: `<author><year>_secNN.tex` or `<journal><year>_...` so the article
  does not collide with books in the same dataset.

## What changes

### Structure: sections, not chapters

Papers have `\section` (often numbered 1–8) and no `\chapter`. Point the chunker at the
section files and pass `--order`: chunk ids become `<book>_chNN_...`, which is fine —
the "chapter" counter simply counts sections. Alternatively set the book id to
`smith2024` and treat `ch01` as "section 1"; document whichever you choose once.

### Scale: one pass, no waves

20–40 pages means 5–10 chunks: one extraction batch, no orchestration. Most papers yield
5–20 core records. Do not inflate the corpus to book size by expanding into unrelated
territory; a 15-record dataset from a paper is a legitimate outcome.

### Proofs live in appendices

Papers often state a proposition and push the proof to an appendix, or omit it. Two
consequences:

* The appendix must be transcribed too (`--order` includes `appendixA`), otherwise the
  proof-anchored records have no chunk to cite.
* "Proof omitted" is data: the record's steps must not invent a proof. Either skip the
  record, or include it with the contract "the paper states the result without proof;
  present the verification procedure instead" and a `note`.

### Experiments are the densest shots

A paper's Section 5 ("Numerical experiments" / "Simulation study") usually contains the
most valuable records: a stated experimental design, a table of results, and enough
algorithmic detail to reproduce the table. Treat each experiment as a record whose
`input` names the setting and whose `output` reproduces the published numbers — that is
a shot with a built-in oracle (the paper's own table).

Watch out: papers often tune parameters in the text ("we set `λ = 0.5` after a grid
search") and report only the best run. The record must carry those settings explicitly
in `input`, and `meta.note` should say "setting fixed as reported; the grid search
itself is not reproduced" if that is the case.

### Figures carry information

Books can drop figures (captions survive as text). Papers cannot always: a design plot
or a convergence curve may be the only statement of a result. If the figure's content is
needed, transcribe the numbers you can read off it and tag the record with the figure
number; state in `meta.note` that the figure was read visually. Do not fabricate data
points for a smooth curve.

### Numbering is flat and local

`Theorem 1`, `Table 2`, `Algorithm 1` — no `1.2.3` hierarchy, and numbering restarts
per paper. The shared theorem/table counter problem from books usually disappears
(papers number tables separately), so `\setcounter` hacks are rare. Chunk ids still need
the article prefix because a corpus may contain several papers.

### References and supplementary material

* Bibliography: skip (not a shot). Keep `\cite` keys as text if they appear in a
  transcribed sentence.
* Online supplement: if it exists and is reachable, transcribe it as an extra section
  file; its numbering (`S1`, `S2`) must appear in `source` so records are traceable.
* Errata/corrections published separately: treat as a second source with its own id,
  and record disagreements in `meta.discrepancy`.

## Journal-specific spec deltas

Add to `templates/SPEC_page_transcription.md`:

```
This source is a journal article.
- Sections, not chapters: do not insert \chapter.
- Numbering restarts per article; keep printed numbers (Theorem 1, Table 2, Algorithm 1)
  and labels \label{thm:1}, \label{tab:2}.
- Transcribe the abstract and keywords as text at the top (no macros).
- Include the experiment section in full: parameter settings and reported numbers matter.
- Appendix proofs are in scope; "proof omitted" stays as written.
- References section: skip; keep \cite keys if they occur in a sentence.
```

## A worked mini-plan (a 30-page paper)

1. `pdf_pages info paper.pdf`, then `png` the page range, look at two formula-heavy pages.
2. Two Writers over pages 1–15 and 16–30; `check_page_tex --strict`; assemble; compile.
3. `chunk_tex --src paper_tex --book smith2024 --namespace smith2024 --order sec01,sec02,…,appendixA --max-tokens 1500`.
4. One extraction batch (spec: the "no proof invented" clause); validate with `--no-rag`.
5. Oracle: recompute every table entry; log the paper's own inconsistency if any.
6. 5–15 core records; expansion only if the paper's method has an obvious parameter
   family (e.g. vary `n` and `k`, vary the penalty) — one family, 10–30 records.
7. `add_meta --src`, `dedupe_merge --run`, `make_split` (per-section cells; a paper often
   yields a single cell ⇒ test stays train; force a test row only if a family exists).
8. `add_rag --lang zh|en`, `verify_dataset --run`.

## Multiple sources in one corpus

* One namespace per source, recorded in `meta.book`.
* Split and audit are corpus-wide; cells are `(source, example_type, …)` if you want the
  split to be stratified per source.
* Never let two sources share a chunk id or an `entry_id` prefix.
* Keep a `sources.csv` (id, year, title, pages, hash of the PDF) next to the dataset so
  provenance survives.
