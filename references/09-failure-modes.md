# 09 — Failure modes

Every entry below happened on a real run. Each is written as
**symptom → cause → what catches it → fix**, because the useful part is the detector,
not the anecdote.

## Transcription

### The text layer is a liar

Symptom: `pdftotext` returns fluent prose, so you skip rendering; the extraction
stage then produces theorems with mangled symbols.
Cause: PDFs store formulas as positioned glyph runs with no semantic structure; text
extraction interleaves superscripts and subscripts into apparently valid prose.
Detector: `pdf_pages info` text-layer probe (`alnum ratio`, weird-character share), plus
one manual look at a formula page.
Fix: render every page and transcribe visually; treat the text layer as a lookup for
prose spelling only.

### A construct is split across a page boundary

Symptom: page 44 ends `\end{theorem}` for a theorem that began on 43; assembly produces
duplicate theorems or a proof attached to the wrong statement.
Cause: the Writer treated the page as a viewport instead of a container.
Detector: `check_page_tex.py` — env stack left open, duplicate head/tail across
consecutive pages, unclosed display math.
Fix: restate rule 1 of the spec ("one construct, one page") and rewrite the affected
fragment with both neighbours in view. Never hand-stitch two fragments.

### A table loses its right-hand columns

Symptom: compiled table looks plausible but the review agent reports "Table 12.2 has 40
missing cells", or column counts differ from the caption.
Cause: the page renders a wide table rotated (`sidewaystable`) or the Writer cropped the
page to fit the context window.
Detector: table column count versus header row; reviewer sampling; a 600-dpi crop of the
table region.
Fix: transcribe wide tables into `sidewaystable`, one row per line, and count
`&` per row during assembly review.

### The book's own errata

Symptom: an independent oracle disagrees with the printed formula by a sign or an
exponent.
Cause: the book is wrong (both reference books had errata: a missing exponent `s`, a
transposed index, a shifted table row).
Detector: second implementation of the definition; `meta.discrepancy` counts.
Fix: transcribe faithfully, compute correctly, record the disagreement in
`meta.discrepancy` (`printed`, `computed`, `note`). Do not silently "correct" the source.

## Chunking

### Chunks start inside an environment

Symptom: a chunk's first line is `\midrule` or mid-`\begin{align}`.
Cause: heading detection ran before environment-depth scanning.
Detector: `chunk_stats` env distribution looks too high; opening chunks at random.
Fix: the block scanner must consume environments by depth. This is implemented; if you
see it, the chunker was modified.

### Chapter counter restarts per file

Symptom: every file's first chunk is `chXX_s00_`, so two chunks share an id.
Cause: per-file counters instead of a cross-file state dict.
Detector: duplicate chunk ids; the metadata stage then maps both records to one chunk.
Fix: shared state across files (implemented), and assert unique ids after chunking.

## Extraction and QC

### The model's "verified" claim is unverified

Symptom: a record asserts a property, its assertions all pass, and the property is
false (e.g. "delete any column of a Hadamard matrix to get an OA").
Cause: a test that cannot fail — the assertion only checks the easy case.
Detector: negative control: the same code must show that the *wrong* case fails.
Fix: require a boundary/negative assertion in the spec; add it to the demo record so
extractors copy the pattern.

### A number was never computed

Symptom: `RESULT` contains a value that appears nowhere in the code's computation
(hard-coded, or a value the model recalled).
Cause: the agent wrote the answer it expected, then a plausible-looking script.
Detector: independent oracle for a sample; grep for numeric literals equal to the
RESULT value.
Fix: make the contract "RESULT must be computed from `input`", and have the validator
execute the code on a perturbed input when feasible (the expansion stage's parameter
sweep does this naturally).

### The agent outputs a poem around the JSON

Symptom: JSONL parse fails at line 3; a record contains "Here are the records:".
Cause: no output contract in the prompt, or a truncated prompt.
Detector: JSONL parse in the merge stage (it counts parse errors).
Fix: inline the contract per batch; parse with a permissive reader that skips prose
lines but counts them, and re-run batches with parse errors.

### Tuple keys in JSON

Symptom: `TypeError: Object of type tuple is not JSON serializable`.
Cause: the snippet used `(i, j)` witnesses as dict keys and dumped them with `json.dumps`.
Detector: code execution gate (it fails loudly).
Fix: format witness sets as strings before dumping; the gate is correct to reject the
record — a record that cannot serialise its own result cannot be audited.

### The gate itself is wrong

Symptom: a perfectly good dataset fails the audit with `missing markers ['order']`.
Cause: the checker's expected order did not match the order the rewrite produces
(the evidence section was inserted before the steps but checked last).
Detector: the self test — it exercises a known-good dataset end to end, so a checker
bug shows up as a false failure on clean data.
Fix: fix the checker, add the case to `selftest.py`. A gate without a known-good case
is untrustworthy in both directions.

## Integration

### Two books collide on file names

Symptom: after adding a second book, records cite `chapter03.tex` and nobody knows which
book's chapter 3; the audit's line ranges point at the wrong text.
Cause: no namespace, discovered only at merge.
Detector: the audit's `source_file` exists in two source directories.
Fix: namespace at intake (`<book>_chapterNN.tex`); retrofitting requires re-chunking and
re-running metadata for the first book — cheap only if done early.

### Duplicate designs under different prose

Symptom: expansion grows, test accuracy grows, and the model still fails on new `n` —
the dataset is full of the same array described twice.
Cause: text-similarity dedupe cannot see through rewordings.
Detector: `dedupe_merge --run` design fingerprint count; duplicates by reason.
Fix: require `design` in RESULT for construction records; drop by fingerprint.

### Line ranges drift after an edit

Symptom: `source_lines` points 3 lines off; a reviewer opens the file and finds
unrelated text.
Cause: the tex file was edited after chunking.
Detector: `add_meta --src` verification (rejects with "re-run chunk_tex").
Fix: re-chunk, re-run metadata → RAG → split → audit. Never patch numbers.

### The quick fix empties the dataset

Symptom: `validate_entries` writes an empty `core.jsonl` because a marker rename rejected
every row; the next stage happily processes zero records.
Cause: overwrite-on-empty.
Detector: the tool refuses to write an empty dataset over a non-empty input
(`abort: every record was rejected`); the merge stage also refuses.
Fix: keep the refusal. An empty dataset is never a legitimate stage output.

### Path assumptions

Symptom: `python scripts/chunk_tex.py --src tex_output` works for you and fails for the
next person because the directory is `1999  Orthogonal Arrays拆分` (two spaces) or the
snippets hard-code `C:\...`.
Detector: run `selftest.py` from a fresh clone; grep records for absolute paths.
Fix: all scripts take explicit paths; snippets must compute paths from `input` or use
relative names; forbid absolute paths in the extraction spec.

## The meta-failure

The most expensive failure is not any of the above; it is **trusting a stage because it
ran**. Each gate in this repository exists because someone believed a plausible artifact.
Keep the gates, keep the negative cases in `selftest.py`, and when a gate fires, assume
the artifact is wrong until the gate is proven wrong — both have happened.
