# textbook-to-shots

Turn a textbook (or a journal article) into fine-tuning data where every example is
a worked procedure you can actually run.

I built this while converting two design-theory books into training data. The first
attempt produced the usual question–answer pairs, and they were bad: the model learned
to recite answers it had no way to derive. So the format changed to something closer
to what a person learns from a textbook — a situation, the construction that handles
it, the code, a check, and a pointer to the page it came from. Three books later that
format has held up, and this repo is the toolchain plus the method around it.

```
PDF ──► LaTeX page fragments ──► verbatim chunks ──► extracted shots ──► QC
                                                          │
                 train/test split ◄── RAG/MCP sections ◄── metadata ◄── expansion + dedupe
```

Two ways to get it: `git clone https://github.com/YingkaiSunNankai/textbook-to-shots`
for everything, or install the packaged copy from
[SkillHub](https://skillhub.cn/skills/textbook-to-shots) if you only want your agent to
load the skill. The SkillHub packager drops `.tex` files, so the demo chapters travel
there as `examples/demo_book/sources.json`; the self test rebuilds them when the `.tex`
files are missing.

## What one row looks like

```
【适用条件】 ...when this construction applies, and when it doesn't
【构造/验证步骤】 ...the procedure, parameterised
【Python代码】 ...one block that prints a RESULT JSON object
【验证方案】 ...how to check it, including the case that must fail
```

plus `meta` with the source file, the exact line range, the chunk id, parsed
parameters, a difficulty class, and (after the RAG pass) the tool calls a deployed
model should make.

A 345-page book yields around 180 rows of this. That number disappoints people who
expect thousands, but it is roughly the number of genuinely executable procedures in
the book. Padding it with paraphrases makes fine-tuning worse, and the merge gate
throws most of them away anyway.

## The five steps

0. **Transcribe.** Render every page, split the PDF into shards, give each shard to a
   writer agent. Pages are the unit, and a construct that starts on a page is written
   completely on that page — that rule is what lets dozens of agents write into one
   book without visible seams. `check_page_tex.py` enforces it.
1. **Chunk.** Slice the assembled LaTeX at top-level block boundaries, never inside a
   theorem, table or display formula. Chunks keep their line numbers, which is what
   makes every later citation checkable.
2. **Extract.** One batch prompt per 4–6 chunks, one agent per batch, a fixed output
   contract. Then the gate: sections present, code runs, no duplicate instructions.
3. **Expand.** Measure which capability cells the book covers poorly, plan items for
   the gaps, and let one agent own one cell family. Merge with dedupe on instruction
   similarity, plus an optional fingerprint of whatever the code computes.
4. **Split and audit.** Stratify train/test over the capability cells, keep all
   textbook rows in train, then rerun everything — schema, provenance, code, leakage —
   as a final check.

`SKILL.md` has the full instructions; `references/` explains each step and the bugs
that motivated it.

## Quick start

```bash
python scripts/selftest.py        # ~20 s, runs the whole chain on the demo book
```

It exits 0 only if the pipeline ends with `verdict: PASS` and three deliberately
broken inputs get rejected along the way (a record missing its verification section,
a page fragment with an unclosed environment, a duplicate design hidden under new
wording). If you are changing the scripts, run this before and after.

## Running it on a real book

```bash
# 0. look before you write anything
python scripts/pdf_pages.py info --pdf book.pdf --json _work/pdf_info.json
python scripts/pdf_pages.py png  --pdf book.pdf --pages 1-120 --out-dir _work/pages --dpi 300
python scripts/pdf_pages.py shards --pdf book.pdf --span 20 --out-dir _work/shards

# 1. transcription (agents, one shard each, contract = templates/SPEC_page_transcription.md)
python scripts/check_page_tex.py --src _work/tex --report _work/pages_report.json

# 2. chunk + extract
python scripts/chunk_tex.py --src tex_output --book mybook --namespace mybook \
    --order prefix,chapter01,chapter02 --out _work/chunks.json
python scripts/extract_batches.py --chunks _work/chunks.json --out-dir _work/batches \
    --spec templates/EXTRACT_SPEC.md --per-batch 6
python scripts/validate_entries.py --input _work/raw/*.jsonl --out _work/core.jsonl \
    --lang zh --no-rag --run

# 3. metadata on the extracted set (the expansion planner reads it)
python scripts/add_meta.py --input _work/core.jsonl --out _work/core_meta.jsonl \
    --chunks _work/chunks.json --book mybook --namespace mybook --src tex_output --split train

# 4. plan, generate, merge
python scripts/expand_plan.py --core _work/core_meta.jsonl --chunks _work/chunks.json \
    --dims example_type,construction --out-dir _work/expand
python scripts/dedupe_merge.py --core _work/core_meta.jsonl --extra _work/expand/*.jsonl \
    --out _work/merged.jsonl --run --lang zh

# 5. split, then metadata + retrieval sections on the final files, then audit
python scripts/make_split.py --input _work/merged.jsonl --out-dir _work
python scripts/add_meta.py --input _work/train.jsonl --out _work/train_meta.jsonl \
    --chunks _work/chunks.json --book mybook --namespace mybook --src tex_output --split train
python scripts/add_meta.py --input _work/test.jsonl --out _work/test_meta.jsonl \
    --chunks _work/chunks.json --book mybook --namespace mybook --src tex_output --split test
python scripts/add_rag.py --input _work/train_meta.jsonl --out _work/train_rag.jsonl --lang zh
python scripts/add_rag.py --input _work/test_meta.jsonl --out _work/test_rag.jsonl --lang zh
python scripts/verify_dataset.py --train _work/train_rag.jsonl --test _work/test_rag.jsonl \
    --chunks _work/chunks.json --report _work/audit.json
```

Metadata is attached twice on purpose: once to the extracted set so the planner can
see tags, and once to the final split files so that generated rows carry the same
fields as textbook rows.

## The three runs this came from

| source | transcription | extracted | after expansion | train / test | what the gates caught |
| --- | --- | --- | --- | --- | --- |
| orthogonal arrays, 345 pp | 14 `.tex`, compiles clean | 182 | 1,455 | 1,206 / 249 | three seam defects, a table missing 40 cells, a theorem that is false unless the Hadamard matrix is normalised |
| uniform designs, 293 pp | 9 `.tex`, compiles clean | 79 | 243 | 210 / 33 | 15 errata in the book, 9 duplicate designs, a table row shifted by one |
| demo book, 2 chapters | 2 chapters | 4 | 2 | 5 / 1 | a "delete any column" theorem that fails on a counterexample, a duplicate hidden under rewritten prose |

The first two took about two days each, mostly waiting on writers. The cost is agent
tokens, not compute — budget a few thousand subagent calls for a 300-page book.

## Things that will bite you

- **The PDF text layer lies.** In one book the prose extracted perfectly and every
  formula came out garbled. `pdf_pages.py info` probes for this, but the decision is
  still yours: if formulas matter, transcribe from rendered pages.
- **Page seams are where defects live.** Two of the three bugs that reached the final
  book were pages where a table continued and the writer on the next page started a
  new one.
- **A gate that passes can be vacuous.** A record once "verified" a theorem by testing
  the one case where it happens to hold. Every construction record now needs a case
  that must fail.
- **Line numbers drift.** Re-assembling the LaTeX after extraction breaks stored
  ranges. `add_meta.py --src` checks the chunk text against the file and refuses to
  write rather than storing wrong citations.
- **Two books in one dataset will collide** unless you pass `--namespace` from the
  start. Retrofitting it is a rename across every file and every id.

## Requirements

Python 3.9+ and the standard library only. `pdftoppm` (poppler) or `gs` (ghostscript)
to render pages, `pdftotext` for the probe. The toolchain never imports numpy; point
`--python` at whatever interpreter your example snippets need. Developed on Windows,
also used on Linux.

## Repository map

| path | what's there |
| --- | --- |
| `SKILL.md` | the skill: stages, commands, invariants, journal adaptation |
| `references/` | the method in depth, starting with `01-pipeline.md` |
| `scripts/` | the toolchain (chunker, gate, planner, merger, splitter, RAG rewrite, audit, self test) |
| `templates/` | the prompts handed to writer/extractor/reviewer agents |
| `examples/demo_book/` | a small original book with 6 verified rows and the commands that made them |

If you only read one file besides this one, read `references/01-pipeline.md`; it walks
all six stages with the commands and the expected output. `references/09-failure-modes.md`
is the one I would keep if the rest were lost.

## License

MIT. The demo book is original text written for this repo, so you can copy and modify
it freely.
