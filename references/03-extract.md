# 03 — Extraction

Extraction turns chunks into shots. It is the stage where a model writes the content,
so it is also the stage where contracts matter most: the extractor must produce
records that (a) merge, (b) validate, and (c) are worth training on. Ambiguity here
becomes garbage downstream.

## The spec and the contract

`templates/EXTRACT_SPEC.md` is inlined verbatim into every batch by
`extract_batches.py`. It defines what a shot is, what to skip, and the exact output
format. The per-batch file also carries the OUTPUT_CONTRACT, because an agent that
forgets the contract mid-batch produces records that a later merge will reject
silently. Keep both texts in the prompt.

The four content sections (plus the optional retrieval section added later):

```
【适用条件】 when the procedure applies — and the boundary where it stops applying
【构造/验证步骤】 the construction, parameterised by symbols, no concrete numbers invented
【Python代码】 exactly ONE runnable block that prints RESULT {...}
【验证方案】 how to check, including the degenerate/boundary case
```

Fields per record: `instruction`, `input`, `output`, `chunk_id`, `confidence`,
`role` (`core` for textbook-derived, `extension` for generated). `meta` is added by a
script, never by the agent — a model that writes its own provenance produces
confident fiction.

## What is a shot, and what is not

A shot must contain a **procedure with an outcome that can be computed**:

* a construction (build the array / matrix / design from parameters);
* a computation (compute the criterion, the bound, the estimator);
* a decision procedure with a computable check;
* a proof step that ends in an executable verification (e.g. counting column pairs).

Not shots: pure theorem statements, literature discussion, indexes, lists of
exercises, historical notes, and proofs that are only algebra on symbols already in
the text with no computational content. When in doubt, skip — a validator that keeps
80% of a chunk is more valuable than one that keeps 95% and is wrong.

## Batching

`--per-batch 6 --max-batch-tokens 12500` gives an agent ~12k tokens of source and a
contract it can hold. Larger batches lose the contract at the end; smaller batches
waste orchestration overhead and produce inconsistent tagging. Keep the 4–6 range.

Batches are packed in reading order, so an extractor sees a contiguous piece of the
book. That is intentional: an example and the theorem it uses are often adjacent, and
the extractor can use the neighbour chunk as context without it becoming a separate
shot.

## Output discipline

The agent writes one JSON object per line, nothing else, to its own file. Never have
two agents write the same file — the merge stage cannot detect an interleaved line.
Agents that need to explain a skip write a sibling `.notes.md`, not a comment in the
JSONL.

`confidence` is the agent's own estimate that the record is a faithful, executable
shot. It is not decoration: `validate_entries` drops rows below `--min-confidence`
(default 0.5), and expansion planning weights low-confidence cells down. Ask for
honest values; a batch where every record is 0.95 is telling you the agent did not
read the definition.

## Common extractor failures and the fix

| failure | how it shows | fix |
| --- | --- | --- |
| invents parameters | `params` in meta disagree with input; code uses numbers not in the input | the spec must say: every numeric parameter appears in the input or is derived in code |
| copies the chunk | output length > 9,000 chars, steps contain prose paragraphs | lower `--max-chars`, restate "the steps are an algorithm, not a summary" |
| no RESULT | code prints tables but no final JSON | validator requires `RESULT {` in output; the contract already says it |
| two records for one example | duplicate instructions after merge | fine — dedupe keeps the first; investigate only if it exceeds ~5% |
| code assumes a library | `ModuleNotFoundError` at the gate | the spec names the allowed import set; anything else needs a note |
| wrong chunk_id | the record cites a chunk it did not see | keep chunk ids in the batch table; validate_entries can only check existence, so make the agent copy-paste it |

## After the first pass

Extraction is iterative. A typical first pass on a 300-page book:

1. 160 chunks → 50 batches → 180 candidates.
2. Gate rejects ~10%, code fails ~5% (environment, not logic).
3. Re-run the ~8 weak batches with a stricter spec paragraph inlined.
4. Accepted core stabilises at 160–180.

The core set is deliberately small. It defines the *capability space*; the expansion
stage scales it. A run that extracts 900 "core" shots has usually produced 900
paraphrases of 200 procedures.

## Prompt anatomy that works

The batch file contains, in this order: role line ("You are extracting reusable
procedures from a textbook chapter"), the contract, the chunks with metadata headers,
the output contract, and one worked example of a *good* record and one of a *bad* one.
The bad example matters: agents imitate structure, and a bad example labelled as bad
teaches the skip rules better than prose.
