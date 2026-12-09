# 01 — The pipeline, end to end

This is the operational walkthrough. Each numbered stage lists its command, the gate
that must go green, and the human checkpoint that a script cannot replace.

Working convention: keep everything intermediate under `_work/` next to the project,
and keep exactly one directory that is allowed to be deleted (`_work/`). The
deliverables are `tex_output/`, `_work/*.jsonl`, `_work/audit.json` and the reports.

---

## Stage 0a — reconnaissance

```bash
python scripts/pdf_pages.py info --pdf book.pdf --json _work/pdf_info.json
```

Output tells you three things you need before planning any work:

* **page count**, and whether the PDF has cover pages / a separate printed numbering;
* **page-size classes** — mixed sizes usually mean scanned inserts or foldouts, which
  need their own handling;
* **text-layer probe** — `usable for prose` means paragraphs can be copied and then
  verified; `garbled` means every formula must be read from a rendered page.

Render and shard:

```bash
python scripts/pdf_pages.py png --pdf book.pdf --pages 1-345 --dpi 300 --out-dir _work/pages
python scripts/pdf_pages.py shards --pdf book.pdf --span 20 --out-dir _work/shards
```

`shards/` contains `shards.json` plus a Markdown table you can paste into agent
briefs. A 300-page book becomes ~16 shards of 20 pages; each shard is one Writer.

**Human checkpoint.** Look at three rendered pages: title page, a dense table page,
and a page with displayed equations. If the equations are unreadable at 300 dpi,
raise dpi or find a better source — transcription quality is capped here.

## Stage 0b — transcription

Hand each Writer the shard and `templates/WRITER_BRIEF.md` plus
`templates/SPEC_page_transcription.md`. A Writer writes `pNNN.tex` files into
`_work/tex/`, and writes doubts to `_work/notes/writer-NN.md`.

Gate:

```bash
python scripts/check_page_tex.py --src _work/tex --report _work/pages_report.json
```

Expected output on success:

```
fragments 345 (pages 1-345), errors 0, dangling refs 0
```

The gate catches: missing/duplicated page numbers, a fragment whose first line
disagrees with its filename, unbalanced braces, display math or environments at page
end, book-level commands inside a fragment, placeholder text, duplicate labels, and
a page that starts by repeating the previous page's tail (double transcription).

Fix failures by sending the specific fragment back to its Writer, with the error line
and the neighbouring pages. Do not hand-edit: the Writer holds the context.

Then assemble (a small script of your own, or `_work/tools/assemble.py` in the
reference projects): concatenate the fragments in page order under a preamble, add
`\chapter` at the chapter starts, strip per-page comments. Compile. Expect **0
errors** and no overfull box over ~20pt. A book that compiles to 345 pages but warns
on 40 overfull boxes is fine; a book with one error is not.

**Human checkpoint.** Read the assembled table of contents against the scanned one,
and diff the heading list (`grep -c '\\section'`). In the reference run, 136 headings
matched and 30 "missing" headings turned out to be exercises that the spec explicitly
excluded — the comparison was still worth doing.

## Stage 1 — chunks

```bash
python scripts/chunk_tex.py --src tex_output --book bookA --namespace bookA \
    --order prefix,chapter01,chapter02,chapter03,chapter04,chapter05,\
chapter06,chapter07,chapter08,chapter09,chapter10,chapter11,chapter12,appendix \
    --out _work/chunks.json --stats _work/chunk_stats.json \
    --tag-rules _work/tag_rules.json
```

Read `chunk_stats.json` before going further:

| field | healthy | what to do when it is not |
| --- | --- | --- |
| `median_tokens` | 900–1300 | below 700: chunks are too small to hold a procedure — merge sections; above 1600: extraction agents truncate |
| `low_value_count` | < 10% | exclude them from extraction (`extract_batches` skips them by default) |
| `oversized` | a handful | leave them; they are single monster paragraphs or giant tables |
| `n_env_example` | matches the book's example count | mismatch means `--envs` misses an environment name |

**Human checkpoint.** Open 5 random chunks and 5 adjacent chunk pairs. Boundaries
must fall at headings or between paragraphs, never inside a display equation, an
`align`, a table, a theorem or a problems list. A chunk that starts mid-proof is
acceptable if it still holds a complete unit downstream; a chunk that starts inside
`\begin{table}` is a bug.

## Stage 2 — extraction

```bash
python scripts/extract_batches.py --chunks _work/chunks.json --out-dir _work/batches \
    --spec templates/EXTRACT_SPEC.md --per-batch 6 --max-batch-tokens 12500 --lang zh
```

`_work/batches/index.json` lists the batches; `batch_0001.md` … are self-contained
prompts. Launch one Extractor per batch. Each writes `_work/raw/batch_0001.jsonl`.

Gate:

```bash
python scripts/validate_entries.py --input _work/raw/*.jsonl --out _work/core.jsonl \
    --lang zh --no-rag --run --report _work/core_report.json
```

Expected shape of the report:

```
read 183 -> accepted 182 (structural reject 1, duplicate 0)
  code: 182/182 execute
```

Reject reasons to expect and what they mean:

| reason | meaning | action |
| --- | --- | --- |
| `missing markers` | an Extractor ignored the contract | re-run that batch with the spec restated |
| `too short` | a restatement, not a procedure | usually correct to drop |
| `too long` | the agent pasted the whole chunk | drop; the shot is not atomic |
| `code failed` | the example is wrong or the environment is missing | fix the environment first, then re-run |
| `duplicate` | two agents extracted the same worked example | fine, keep the first |

**Human checkpoint.** Read three accepted records end to end. The decisive question
is not "is this true?" but "could a competent reader, given only the input, produce
this output?" — a record that assumes a table that is not in the input is a bad shot.

## Stage 3 — core metadata

Metadata is applied twice: once here, to the core set, because the planner in stage 4
reads its tag fields; and once in stage 5, to the final `train.jsonl` / `test.jsonl`,
so every row — extracted or generated — carries the same fields.

```bash
python scripts/add_meta.py --input _work/core.jsonl --out _work/core_meta.jsonl \
    --chunks _work/chunks.json --book bookA --namespace bookA --split train \
    --src tex_output --report _work/core_meta_report.json
```

`add_meta` copies line numbers from the chunk store and — when `--src` is given —
verifies that each chunk still matches the assembled `.tex` file it claims to cover.
If a tex file changed after chunking, the script rejects the affected records with
`chunk text does not match the source file (re-run chunk_tex)` and exits 2. Never
patch line numbers by hand; re-chunk and re-run.

The split is computed after merge (stage 4), because the expansion rows participate.

## Stage 4 — expansion and merge

```bash
python scripts/expand_plan.py --core _work/core_meta.jsonl --chunks _work/chunks.json \
    --dims example_type,construction --per-cell 4 --out-dir _work/expand
```

`plan.json` names every coverage cell, its current count, its target, the deficit and
the theory anchors (chunk ids) that can justify new items. Each `fam-NN-*.md` is one
agent's work order, and families are disjoint by construction.

Run the families in parallel, each writing `_work/expand/exp_fam_NN.jsonl`. Then:

```bash
python scripts/dedupe_merge.py --core _work/core_meta.jsonl \
    --extra _work/expand/exp_fam_*.jsonl --out _work/merged.jsonl \
    --run --lang zh --report _work/merge_report.json
```

Read `merge_report.json` before moving on: the duplicate counts (instruction, design)
and the `RESULT without a comparable value` count tell you whether the expansion agents
produced real designs or only rephrasing.

## Stage 5 — split, retrieval sections, audit

```bash
python scripts/make_split.py --input _work/merged.jsonl --out-dir _work
python scripts/add_meta.py --input _work/train.jsonl --out _work/train_meta.jsonl \
    --chunks _work/chunks.json --book bookA --namespace bookA --src tex_output --split train
python scripts/add_meta.py --input _work/test.jsonl --out _work/test_meta.jsonl \
    --chunks _work/chunks.json --book bookA --namespace bookA --src tex_output --split test
python scripts/add_rag.py --input _work/train_meta.jsonl --out _work/train_rag.jsonl --lang zh
python scripts/add_rag.py --input _work/test_meta.jsonl --out _work/test_rag.jsonl --lang zh
python scripts/verify_dataset.py --train _work/train_rag.jsonl --test _work/test_rag.jsonl \
    --chunks _work/chunks.json --lang zh --report _work/audit.json
```

`add_rag` is deterministic and idempotent; if it runs twice on the same rows the
already-processed ones pass through unchanged.

Expected audit tail:

```
train 1206 + test 249 = 1455 records, 68 cells
  code: 1455/1455 execute
verdict: PASS
```

**Human checkpoint.** Read the audit's coverage table. A cell with 0 test rows means
the capability is untestable; a cell with 40 train and 1 test row means the split is
noisy there. Both are acceptable if conscious; neither is acceptable unnoticed.

---

## The refusal rule

Each script exits non-zero on a red gate, and the next stage reads the previous
report. If `validate_entries` says 3 code failures, you do not "fix them by
deleting the rows" — you fix the environment or the record. The whole point of the
pipeline is that the model is not the only QA layer.

## Time and cost

Reference run: 345-page book, 28 Writers + ~52 Extractors + 5 expansion families,
about 2 days of wall clock with interruptions, roughly 12M tokens of agent work. The
demo book runs in 20 seconds. Plan for the transcription to be ~50% of the effort
and extraction+QC ~30%; the rest is expansion and iteration.
