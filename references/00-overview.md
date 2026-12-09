# 00 — Overview

This skill turns one source (book or paper) into a dataset of **shots**. A shot is a
self-contained unit of a domain procedure:

```
when to use it  →  the construction/computation  →  runnable Python  →  how to verify
                          ↑                                  ↓
                    which chunk/line range                RESULT JSON
                    of the book justifies it              (fingerprint, audit)
```

Everything in the pipeline exists to protect three properties of a shot:

1. **Traceability** — a reviewer can jump from the row to the exact source lines.
2. **Executability** — the code runs, and its output is the claimed answer.
3. **Coverage** — the dataset spans the capability space, and the test split
   measures generalisation inside each capability.

## The pipeline

```
                 +------------ stage 0 ------------+
 book.pdf  -->   | pdf_pages info / png / shards   |
                 | agents write page fragments     |--> check_page_tex --+
                 +---------------------------------+                      |
                                                                          v
                 +------------ stage 1 ------------+
 tex_output -->  | chunk_tex -> chunks.json        |--> chunk_stats (median,
                 +---------------------------------+    low_value, oversized)
                                                                          |
                 +------------ stage 2 ------------+                      v
 chunks.json --> | extract_batches -> agents -> raw|
                 +---------------------------------+--> validate_entries
                                                        (structure + code)
                                                                          |
                 +------------ stage 3a -----------+                      v
 core.jsonl  --> | add_meta                        |--> core_meta.jsonl
                 +---------------------------------+    (planner input)
                                                                          |
                 +------------ stage 4 ------------+                      v
 core_meta   --> | expand_plan -> agents ->        |
                 | dedupe_merge                    |--> merged.jsonl
                 +---------------------------------+
                                                                          |
                 +------------ stage 3b -----------+                      v
 merged      --> | make_split -> add_meta ->       |--> train_rag.jsonl,
                 | add_rag                         |     test_rag.jsonl
                 +---------------------------------+
                                                                          |
                                                                          v
                                                          verify_dataset (gate)

```

## Artifacts

| artifact | produced by | consumed by | what it proves |
| --- | --- | --- | --- |
| `_work/pdf_info.json` | `pdf_pages info` | you, before transcription | page count, text-layer quality |
| `_work/tex/pNNN.tex` | writer agents | `check_page_tex` | one construct per page |
| `_work/pages_report.json` | `check_page_tex` | assembly | no page leaks, no duplicates |
| `tex_output/*.tex` | assembly script | `chunk_tex` | compiles, 0 errors |
| `_work/chunks.json` | `chunk_tex` | extraction, metadata, audit | verbatim line ranges |
| `_work/batches/*.md` | `extract_batches` | extraction agents | contract is in the prompt |
| `_work/core.jsonl` | agents + `validate_entries` | `add_meta` | runs, has 5 sections |
| `_work/core_meta.jsonl` | `add_meta` (stage 3a) | `expand_plan`, merge | provenance + planner tags |
| `_work/expand/plan.json` | `expand_plan` | expansion agents | coverage gaps are named |
| `_work/merged.jsonl` | `dedupe_merge` | `make_split` | no duplicate designs |
| `_work/train.jsonl`, `test.jsonl` | `make_split` | `add_meta` | stratified, leak-free |
| `_work/train_rag.jsonl`, `test_rag.jsonl` | `add_meta` + `add_rag` | training, `verify_dataset` | retrieval behaviour taught |
| `_work/audit.json` | `verify_dataset` | you | the dataset is shippable |

## Scale reference (real runs)

| | book A (345 pp) | book B (293 pp) | demo |
| --- | --- | --- | --- |
| transcription agents | 28 writers, ~6 reviewers | 16 writers, 1 reviewer | — |
| tex files | 14 | 9 | 2 |
| chunks | 317 | 160 | 6 |
| core shots | 182 | 79 | 4 |
| expansion | 1455 total | 164 generated | 2 |
| final rows | 1455 (1206/249) | 243 (210/33) | 6 (5/1) |
| wall clock | ~2 days, interrupted | ~1 day | 20 s |

The ratio to internalise: **a 300-page book yields 80–180 executable core shots**.
If a run produces 1,000 core shots from one book, the extraction contract was too
loose and the validator is being fed prose.

## Roles

The pipeline assumes an orchestrator (you) and three kinds of subagents:

* **Writer** — transcribes 15–25 pages into page fragments under the contract.
* **Extractor** — reads one batch of chunks and emits JSONL records.
* **Reviewer** — audits a finished dataset against the source, with the power to
  reject (but not to edit records; edits go back to the orchestrator).

Prompt templates for all three are in `templates/`; the orchestration patterns and
the exact prompts that worked are in `08-orchestration.md`.

## Where to start

* New to the pipeline: `01-pipeline.md` (walkthrough with commands).
* Writing the tag rules for your domain: `02-chunk.md`.
* Launching extraction: `03-extract.md`.
* Something looks right but fails the audit: `09-failure-modes.md`.
* Adapting to a paper: `10-journal-articles.md`.
