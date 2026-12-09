# 08 — Orchestration

The pipeline is agent-heavy: 28 Writers, ~52 Extractors and 5 expansion families in
the reference run on a 345-page book. This file is what worked, including the prompts,
so you can run the same shape without rediscovering it.

## Principles

1. **One artifact per agent.** A Writer owns a page shard and writes `pNNN.tex` files.
   An Extractor owns a batch and writes `_work/raw/batch_NNNN.jsonl`. No two agents
   write the same file — a merge cannot detect interleaved lines.
2. **The contract travels with the task.** `extract_batches.py` inlines the spec and
   the output contract into every batch file. An orchestrator that "remembers" the
   contract for the agent gets drift at batch 40.
3. **Disjoint scopes, shared gates.** Agents never need to coordinate because scopes
   are disjoint by construction (page ranges, batches, families); correctness comes
   from the gates, not from communication.
4. **One retry with the error.** When an agent's output fails a gate, send back the
   failing rows and the error, not a general "try again". One targeted retry fixes
   ~80% of failures; a second retry usually means the chunk is not extractable.
5. **Checkpoint on files, not on prose.** Progress is what is on disk and what the
   report says. If the session dies, resume from the last green gate.

## Prompt shapes

### Writer (page transcription)

```
You are transcribing pages 41-60 of "Orthogonal Arrays" into LaTeX page fragments.
Read SPEC (below), then read pages 40 and 61 as context before writing.
Write _work/tex/p041.tex ... p060.tex. One construct per page; a theorem that starts
on page 43 is finished on page 43. First line of every file: % pNNN | book page B.
Doubts go to _work/notes/writer-03.md. Do not invent content; do not summarise.
SPEC: <templates/SPEC_page_transcription.md>
```

### Extractor (batch)

The batch file is the prompt; do not add prose around it. Launch with:
"Read `_work/batches/batch_0007.md` and follow it exactly. Write your records to
`_work/raw/batch_0007.jsonl`, one JSON object per line. If a chunk yields nothing,
write an empty file and a note in `_work/raw/batch_0007.notes.md`."

### Expansion family

Each `fam-NN-*.md` contains the cell table, the anchors and the seeds. The launch line
adds only the output path (`_work/expand/exp_fam_NN.jsonl`) and "every number must be
recomputed by your code; the RESULT object must include the checkable output".

### Reviewer

```
You are reviewing a generated dataset. Read _work/audit.json first.
For each of the 20 sampled records in sample.jsonl: open the chunk it cites (chunks.json),
and answer (a) does the chunk justify the steps, (b) is the code's RESULT the answer
claimed, (c) is anything invented?
Return PASS/REJECT per record with a one-line reason. Do not edit records.
```

## Batching and parallelism

| stage | unit | typical concurrency | notes |
| --- | --- | --- | --- |
| transcription | 20-page shard | 8–12 writers | 16–28 shards for a book |
| extraction | 6-chunk batch | 8–16 extractors | 50 batches for a 300-page book |
| expansion | family | 4–6 agents | disjoint cells |
| review | one reviewer | 1 | sees the audit + a sample |

Run in waves, not all at once: 8–16 concurrent agents is the practical ceiling before
the orchestrator's own context becomes the bottleneck (each completion lands in your
context). Wave size 10, then a gate, then the next wave.

## Cost and timing (reference numbers)

* Transcription: ~50% of total effort. 345 pages took two days of wall clock with
  interruptions; a clean run is roughly 6–10 hours of agent time.
* Extraction + QC: ~30%. 50 batches, ~180 accepted, 2–3 hours.
* Expansion + merge + audit: ~20%. 5 families, 1,200 additional rows, ~4 hours
  including retries.
* Tokens: ~12M for the 345-page book including retries and reviews.

The demo book (`scripts/selftest.py`) is 20 seconds because it has 6 records; it is
there to validate the toolchain, not to estimate cost.

## Resuming and bookkeeping

* Keep `_work/reports/` with one JSON per gate run, timestamped. When something breaks
  a week later, the report is the only witness.
* Keep `_work/raw/` until the dataset ships. Rejected batches are re-run from them.
* Never delete `_work/tex/` (page fragments) before the assembled book compiles. It is
  the only lossless artifact of the transcription.
* If a book is processed in multiple sessions, record the chunk-store hash in the
  session notes; a re-chunk invalidates every downstream `chunk_id`.

## Windows and portability notes

* Paths with spaces and CJK are fine, but use `-LiteralPath` in PowerShell and avoid
  string-interpolated paths inside `-replace` operations.
* `ThreadPoolExecutor` is used in `run_code.py` instead of processes: on Windows, a
  process pool re-imports the parent module and can deadlock when the script is invoked
  from a harness.
* Snippets often need a different interpreter than the toolchain (numpy, scipy). Pass
  `--python` explicitly everywhere; do not rely on `sys.executable`.
* Some PDFs are locked for text extraction but render fine. `pdf_pages info` reports
  this honestly; do not fight it — transcribe from images.

## What not to delegate

* The decision of what counts as a shot for *this* book (you write the spec).
* Tag rules (they define the coverage space; an agent will over-tag).
* The final audit interpretation. Read `audit.json` yourself.
* Any hand-edit of a record. If a record is wrong, fix the chunk, the spec, or the
  prompt, and re-run — hand-edits are invisible to the next rebuild.
