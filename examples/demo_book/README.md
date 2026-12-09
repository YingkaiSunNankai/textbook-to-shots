# Demo book

A 20-page-scale miniature used by `scripts/selftest.py` and as a reading example. It is
**original text** written for this repository (MIT licence, same as the rest): two tiny
chapters on orthogonal arrays and Hadamard matrices, written in textbook style so every
pipeline stage has something real to chew on.

## Contents

| file | what it exercises |
| --- | --- |
| `chapters/chapter01.tex` | a definition with a parameter table (shared counter), a theorem with a proof, a worked example, a problem list (low-value chunk) |
| `chapters/chapter02.tex` | a second chapter (chapter-counter state across files), a doubling construction, a canonical-form definition |
| `entries_raw.jsonl` | 4 core records: index/certificate; Hadamard array with a negative control; doubling orders; canonical form with relabelling checks |
| `entries_expanded.jsonl` | 2 derived records: index quantisation for n ∈ {4, 8, 16}; duplicate-design detection |
| `sources.json` | the same two chapters in JSON, because the SkillHub packager drops `.tex`; keep it in sync with `python scripts/pack_demo_sources.py` (CI runs `--check`) |

The dataset is intentionally small: it is the smallest corpus that runs every gate
(chunk → extract → validate → merge → split → meta → rag → audit). `selftest.py` appends
a reworded copy of one record on the fly, which is what demonstrates the design-fingerprint
drop; the committed files contain no duplicate.

## Run it

```bash
python scripts/selftest.py           # the whole pipeline in a temp dir, ~20 s
```

Or reproduce the canonical demo output by hand:

```bash
# the demo records use the English marker set, so every stage gets --lang en
python scripts/chunk_tex.py --src examples/demo_book/chapters --book demo \
    --namespace demo --order chapter01,chapter02 \
    --max-tokens 400 --min-tokens 60 --out _work/demo/chunks.json
python scripts/validate_entries.py --input examples/demo_book/entries_raw.jsonl \
    --out _work/demo/core.jsonl --lang en --no-rag --run
python scripts/dedupe_merge.py --core examples/demo_book/entries_raw.jsonl \
    --extra examples/demo_book/entries_expanded.jsonl --lang en --out _work/demo/merged.jsonl --run
python scripts/make_split.py --input _work/demo/merged.jsonl --out-dir _work/demo
python scripts/add_meta.py --input _work/demo/train.jsonl --chunks _work/demo/chunks.json \
    --book demo --namespace demo --src examples/demo_book/chapters --out _work/demo/train_meta.jsonl
python scripts/add_meta.py --input _work/demo/test.jsonl --chunks _work/demo/chunks.json \
    --book demo --namespace demo --src examples/demo_book/chapters --split test --out _work/demo/test_meta.jsonl
python scripts/add_rag.py --input _work/demo/train_meta.jsonl --lang en --out _work/demo/train_rag.jsonl
python scripts/add_rag.py --input _work/demo/test_meta.jsonl --lang en --out _work/demo/test_rag.jsonl
python scripts/verify_dataset.py --train _work/demo/train_rag.jsonl \
    --test _work/demo/test_rag.jsonl --chunks _work/demo/chunks.json --lang en
```

The expected end state is 5 train records and 1 test record, all code green, audit PASS.

## Reading the records

`entries_raw.jsonl`, first record: instruction "Certify that a given OA(N, k, 2, 2) is
an orthogonal array and report its index", input `{"design": ..., "N": 8, "k": 7}`. Its
code recomputes pair counts for all 21 column pairs, asserts each equals `N/4`, and
prints a `RESULT` containing `index`, `pair_counts`, `is_oa`. The negative control
deletes a column and asserts the pair counts *fail* — which is why the record is safe to
train on.

The second record is the one to read closely if you are adapting an existing QA dataset:
it carries the negative control that proves the "delete any column" phrasing of the
theorem is false, and the record's steps use the correct normalised statement.
