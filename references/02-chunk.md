# 02 — Chunking

`chunk_tex.py` cuts assembled LaTeX into the units that extraction consumes. It is a
*structural* chunker: it never rewrites text, never re-flows a paragraph, and never
cuts inside a construct. Each chunk is a verbatim line range of one source file.

## The rules

1. **Block first, then pack.** Lines are grouped into atomic blocks: headings, display
   math (`\[…\]`, `$$…$$`, `equation`, `align`), floats, theorem-like environments,
   lists, paragraph runs. Blocks are never split.
2. **Pack greedily.** Blocks are appended until the next one would exceed
   `--max-tokens`, then a chunk is closed. A chunk below `--min-tokens` (default 120)
   is merged into the next, because a 40-token fragment cannot hold a procedure.
3. **Never split a single monster block.** A 4,000-token paragraph or a giant Hadamard
   table stays in one oversized chunk and is flagged in `chunk_stats.json`. Splitting
   it produces two records that each reference a table they only partially contain.
4. **Annotate with context.** Each chunk is prefixed (in its `text`) with the chapter,
   section and subsection lines that enclose it, so an extractor that sees only the
   chunk still knows what it belongs to. `--overlap` additionally appends the previous
   chunk's tail, explicitly marked "context only, do not re-transcribe" — that marker
   matters, otherwise extractors extract the same example twice.
5. **Ids are positional and stable.** `id = "<book>_ch%02d_s%02d_c%03d"` over
   chapter, section ordinal, chunk ordinal. A chapter-opening chunk is `_s00_`;
   sections are numbered by order of appearance, not by the printed number, so a
   missing section cannot shift every later id.

## Token counting

`est_tokens = ceil(len(text) / 4)`. It overestimates for German, underestimates for
CJK-heavy text with few spaces; both are acceptable because the threshold is a budget,
not a measurement. The reference books used `--max-tokens 2000 --min-tokens 120`
(subagents then saw 4,800–12,500 tokens per batch, comfortably inside a 32k-context
batch).

## Tag rules

Tags drive three later decisions: the coverage matrix (which cells exist), the
expansion plan (what to generate) and the split (what a cell is). They are defined
per book, and a tag dimension that has only one label is useless.

```json
{
  "example_type": {
    "lower_bound": "lower bound|cannot be smaller|at least",
    "projection":  "projection|marginal",
    "mixed_level": "mixed level|mixed-level"
  },
  "discrepancy": { "CD2": "centered|CD\\b", "WD2": "wrap|WD\\b" },
  "construction": { "doubling": "Sylvester|Kronecker|doubling",
                    "cutting":  "cutting|delete (a )?(row|column)" },
  "algorithm": { "TA": "threshold accepting", "SA": "simulated annealing" }
}
```

Rules are evaluated on the chunk text; a label is attached when any regex matches.
Keep dimensions to 2–4 for the coverage matrix: four dimensions with four labels each
is 256 cells, which no 150-row core can fill. The reference run used
`example_type × construction` for expansion planning and all four for reporting.

## Reading `chunk_stats.json`

```json
{"n_chunks": 317, "median_tokens": 1076, "mean_tokens": 1150, "max_tokens": 4834,
 "low_value": 21, "oversized": [{"id": "…_c117", "tokens": 4834}, …],
 "env_distribution": {"example": 183, "theorem": 96, …},
 "tag_distribution": {"construction": {"doubling": 22, …}}}
```

* `low_value` chunks (short and without environments) are skipped by
  `extract_batches` unless `--include-low-value`. They usually hold prose,
  references, or page furniture.
* `oversized` chunks are extracted as-is; the extractor is told to emit at most one
  record per oversized chunk and to say `confidence: 0.7` when it had to summarise.
* `env_distribution` is your cross-check on the transcription: if the book has 183
  examples and the chunk store sees 120, page fragments were skipped.

## Failure signs

| symptom | cause | fix |
| --- | --- | --- |
| chunks start inside `\begin{align}` | heading/paragraph splitting ran before env scanning | this is a bug; report it, the block scanner must consume envs by depth |
| every chunk id has `_s01_` | `\chapter` regex did not match `\chapter*` | extend `HEAD_RE` (already handled) |
| two books' chunks collide in metadata | no `--namespace` | re-chunk with `--namespace bookA` |
| line ranges drift by a few lines | chunk store stale after a tex edit | re-run `chunk_tex`, then re-run `add_meta` |
| median tokens ≈ 300 | `--max-tokens` too small or `--min-tokens` too high relative to it | restore the 2000/120 defaults |

## Why not chunk by the PDF's own sections?

Because the PDF's sections are produced by layout, not by the domain: a two-column
paper flows sections around figures and footnotes, and a scanned book has no reliable
structure at all. The LaTeX transcription is the first artifact that has *semantic*
boundaries — `\section`, `\begin{theorem}`, `\begin{table}` — so chunk on that. This
is also why the transcription stage must be finished before chunking: chunk quality
inherits transcription quality, not the other way round.
