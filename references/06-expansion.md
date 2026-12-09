# 06 — Expansion, deduplication and the split

Expansion is where a 150-row core becomes a 1,200-row dataset. It is also where
datasets quietly rot: agents re-derive the same array under new prose, invent
parameters, and fill the space with near-copies. The three scripts in this stage exist
to make that rot visible and to remove it.

## 1. Measure the coverage matrix

```bash
python scripts/expand_plan.py --core _work/core_meta.jsonl --chunks _work/chunks.json \
    --dims example_type,construction --per-cell 4 --out-dir _work/expand
```

The matrix is the cross-classification of tag dimensions. In the reference book:

| | doubling | cutting | level-perm | mixed-level | … |
| --- | --- | --- | --- | --- | --- |
| lower_bound | 3 | 1 | 0 | 0 | |
| projection | 2 | 0 | 1 | 0 | |
| mixed_level | 0 | 0 | 0 | 4 | |

Cells with 0 are *declared gaps* — the book has no such example, or extraction missed
it. The planner puts them in `plan.json` with `existing: 0`, a target and the theory
anchors (chunk ids) whose tags could justify an item in that cell. If a cell cannot be
justified by any chunk, the planner flags it: **an expansion item without a theory
anchor is a fabrication with a citation-shaped hole**.

Where do targets come from? `--per-cell` for cells that already exist,
`--min-per-cell` for declared gaps. The reference runs used 4 and 1, yielding a 6–8×
expansion. Higher targets in a cell with one anchor produce variations on one
construction; that is acceptable only if the variations are genuinely different
parameter regimes, which the dedupe gate will verify.

## 2. Assign families

Cells are grouped into families along `--family-dim` (the first dimension by default),
and each family becomes one agent's work order (`fam-NN-<value>.md`). Two properties
matter:

* **Disjointness.** Each cell belongs to exactly one family, so parallel agents never
  produce colliding targets and never need to talk.
* **Shared anchor.** All cells in a family share the anchor chunk(s), so one agent can
  read one piece of theory and produce consistent items across the family.

This is the difference between "50 agents generating examples" and "5 agents each
owning a construction family". The reference run used five families (code, search,
mixed, statistical, Hadamard) and each produced 70–100 accepted rows.

## 3. Deduplicate by instruction *and* design

```bash
python scripts/dedupe_merge.py --core _work/core_meta.jsonl \
    --extra _work/expand/*.jsonl --out _work/merged.jsonl \
    --run --lang zh --report _work/merge_report.json
```

Two records are the same shot when:

* their instructions are near-identical (`--sim 0.98`, normalised text), or
* their code returns the same comparable **output** and parameters, even under
  different prose.

The second test is optional, and it is deliberately general. Every record's code
prints a `RESULT` JSON object; the merger takes whatever comparable value that object
carries — a design matrix, a coefficient vector, a table of counts, a dict of
estimates — picks it with `--fingerprint-key` when you name one and otherwise from a
short list of common names, then:

1. executes the code,
2. canonicalises the value — numbers rounded, matrices compared up to row order,
   dicts key-sorted; vectors keep their order, because order carries meaning and a
   false merge is worse than a missed duplicate,
3. hashes it together with the parameters, and drops the later duplicate.

The report separates the two cases and also counts `missing_fingerprint`: rows whose
code returns no comparable value (bounds, counts, a single scalar). Those are
deduplicated on instruction only. See that number as a coverage hint, not a defect:
most book exercises print a number, not a matrix, and demanding a matrix for every row
would push extractors toward inventing one. The requirement is that what remains does
not overlap, not that every row can be fingerprinted.

Priority is `core` > expansion, so an expansion item that re-derives a book example
is the one dropped — and the report says so.

## 4. Split, stratified by cell

```bash
python scripts/make_split.py --input _work/merged.jsonl --out-dir _work --test-ratio 0.2
```

Rules, in order:

1. core rows go to train, always;
2. within each cell, shuffle with a fixed seed and take `max(1, round(ratio·n))` for
   test;
3. a cell with < 2 rows stays entirely in train (a lone test row measures noise);
4. the resulting split must have no instruction overlap across the two files.

Consequence: the test set contains only *generated* rows, distributed over the same
capability cells as the training rows. The model is tested on the skill, not on the
book's examples — and because every cell is represented, a per-cell metric is
meaningful.

`verify_dataset.py` re-checks all of this at the end: `meta.split` vs file, cross-file
instruction leakage, and a per-cell table with the number of test rows per cell.

## What "good expansion" looks like

| signal | healthy | what it means when it is not |
| --- | --- | --- |
| accepted / staged | ≥ 70% | below 50%: the family brief or the anchors are bad |
| duplicate rate (same output) | 5–15% | high: families overlap despite disjoint cells (same result reached by two routes) |
| `missing_fingerprint` | any value, explained | 100%: no family prints a comparable value; fine for numeric-only books, suspicious for construction-heavy ones |
| per-cell test rows | ≥ 1 in ≥ 80% of cells | low: the split is too small for the matrix |
| difficulty mix | all three present | one label dominates: the expansion drifted to one shape |

The reference run on book B: 137 generated, 9 dropped as duplicate outputs, 164 total
extension rows, core/extension = 79/164, and 6.07 expansion items per core row. That
ratio is at the upper end of useful; beyond ~8×, duplicate rate climbs steeply.

## Failure modes this stage is designed around

* **Prose-level duplicates.** "Construct the OA via Sylvester doubling" vs "Build the
  same array by doubling a Hadamard matrix" — text similarity ~0.6, same output. Caught
  by fingerprint.
* **Row permutations.** Same matrix written with different row order — caught by
  canonicalisation, not by comparing values directly.
* **Parameter drift.** Expansion item claims `n = 12` but the code loops `n = 8`.
  Caught at the gate by `params` extraction and by the reviewer; prevent it by putting
  the parameter table in the family brief.
* **Single-witness cells in test.** A cell with one row sampled into test means the
  metric for that cell is one sample. The splitter refuses.
