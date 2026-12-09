# 05 — Metadata

Every final record carries a `meta` object. It is written by `add_meta.py`, never by
an extraction agent. A model that writes its own provenance produces confident
fiction; a script that copies from the chunk store produces something a reviewer can
check in ten seconds.

## Schema

| field | type | source | notes |
| --- | --- | --- | --- |
| `book` | string | `--book` | namespace slug, e.g. `bookA` |
| `kind` | `core` \| `extension` | record `role` | core = extracted from the source, extension = generated |
| `source` | string | derived | `bookA §3.2` — human-readable citation |
| `source_file` | string | chunk | namespace-prefixed file name, e.g. `bookA_chapter03.tex` |
| `source_path` | string | chunk | the same name without the namespace, as it exists on disk |
| `source_lines` | `[start, end]` | chunk | 1-based, closed range in `source_path` |
| `chunk_id` | string | record | must exist in `chunks.json` |
| `entry_id` | string | derived | `<book>_<stem>_<core|ext>_<nnn>`, deterministic |
| `params` | object | parsed | `n`, `k`, `s`, `t`, … as written in the record |
| `difficulty` | `easy` \| `medium` \| `hard` | rule | see below |
| `verification` | object | derived | `run_ok`, and the bullets the record promised |
| `topic_tags` | list | chunk tags | sorted union of tag labels |
| `discrepancy`, `construction`, `algorithm`, `example_type` | string | chunk tags | one field per configured tag dimension |
| `split` | `train` \| `test` | `--split` | must agree with the file it lives in |
| `family`, `derived_from`, `note` | string | record | extensions only |
| `mcp_rag` | object | `add_rag.py` | tool mapping for deployment |

`instruction`, `input` and `output` are copied byte for byte. If a post-processing
step rewrites them, the audit will notice only if you keep the previous file around —
so keep `*.bak` or rely on the fact that `add_meta` refuses to overwrite the input.

## Line numbers

The chunk store is the single source of truth: `chunk.line_start` and `line_end` are
the verbatim range of the chunk in the assembled file, so metadata copies them. The
`--src` option verifies the claim: the chunk text (minus its heading-context prefix
and overlap tail) must equal the file's range exactly, otherwise the record is
rejected with "re-run chunk_tex". This is the difference between provenance and
decoration — a line range that drifted by 3 lines still looks plausible.

If you edit the transcription after chunking, **re-chunk**, then re-run `add_meta`,
`add_rag` and the audit. Everything downstream is derived and cheap to rebuild.

## Parameters

`params` is filled by two narrow regexes over `input` and `instruction` — one for prose
(`n = 8`, `s=2`) and one for JSON-shaped inputs (`{"n": 8, "k": 7}`):

```
(?<![A-Za-z0-9_])(n|N|k|s|t|q|m|r|p)\s*=\s*(\d+(?:\.\d+)?)
"(n|N|k|s|t|q|m|r|p)"\s*:\s*(\d+(?:\.\d+)?)
```

Only values actually written in the record appear. If a parameter is implied by the
code but absent from the text, it stays absent — a guessed parameter is worse than a
missing one, because downstream analysis (coverage, difficulty, split) starts
believing it. `verify_dataset` warns about records with no parameters at all; a
handful is normal (fingerprint checks, duplication detectors), a third of the dataset
means the extraction prompt stopped writing `n = …` explicitly.

## Difficulty

A documented rule, not a judgement call:

| rule | label |
| --- | --- |
| code ≤ 30 lines, ≤ 2 parameters, no search algorithm | `easy` |
| code 30–60 lines or 3 parameters | `medium` |
| code > 60 lines, ≥ 4 parameters, or a search/optimisation algorithm | `hard` |

The rule is transparent so that difficulty distributions can be compared across
books. A dataset that is 90% `hard` is usually one where every agent wrote a full
optimiser; a dataset that is 90% `easy` is usually one where examples are one-liners.
The reference runs landed around 25% / 45% / 30% — not because that ratio is
"correct", but because it means the set spans simple and nontrivial procedures.

## Entry ids

`<book>_<stem>_<core|ext>_<nnn>` with a per-(stem, kind) counter in file order. Stable
across re-runs of `add_meta` on the same input; **not** stable across re-extraction,
because a new extraction reorders records. If you need stable ids across rebuilds,
key on `chunk_id` + instruction hash instead of the counter.

## What metadata is *not* for

* Not labels for supervised training. `meta` is for auditing, filtering and analysis;
  strip it before training if your loader does not expect it.
* Not a place to store model rationales. `verification.checks` keeps the bullets the
  record itself wrote; the reviewer's opinion belongs in the review report.
* Not authoritative for line numbers after a tex edit — that is what `--src` and
  re-chunking are for.
