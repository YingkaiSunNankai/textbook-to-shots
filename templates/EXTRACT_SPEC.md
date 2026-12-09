# Extraction spec — from book chunks to executable shots

`extract_batches.py --spec templates/EXTRACT_SPEC.md` inlines this file at the top of
every batch prompt. Placeholders: `{{BOOK}}` (display title), `{{CHUNK_COUNT}}`.

---

You are converting text from **{{BOOK}}** into training records. A record is a
*replayed reasoning trajectory with executable verification* — not a question-answer
pair, and not a summary of the chunk.

## What counts as a record

Include a chunk passage only when it shows **a construction or a verification that the
text actually carries out**:

* a definition of a mathematical object the later steps manipulate;
* a construction (an algorithm, a recursive build, an explicit formula, a table of
  values) that can be executed;
* a theorem or proposition whose statement constrains an implementation, followed by a
  proof or a numerical check;
* a worked example with numbers, a table, or a bound;
* a computational remark ("for n = 8 one obtains …") that can be recomputed.

## What does not count

* pure proofs with no object to construct (keep them only as the verification half of a
  construction record);
* literature reviews, historical remarks, index/notation lists, acknowledgements;
* exercise lists with no worked answer (they are prompts, not shots);
* anything whose numbers the text does not determine (cannot verify ⇒ do not invent).

## The record

Four headings, in this order, no others, no text outside them:

```
【适用条件】
When this applies, in one or two sentences: the object, the parameters, the
assumptions. Name the parameters explicitly (N, k, s, t, q, n, m, r, p …).

【构造/验证步骤】
Numbered steps a reader can follow. Each step states what is done and why it is valid
(cite the definition/theorem by its printed number). Steps must be self-contained: a
reader with the same `input` can reproduce the same `output`.

【Python代码】
One fenced block, language `python`, stdlib + numpy + scipy only (say so if you use
another library). It reads `input` from a module-level variable, computes, and prints
`RESULT` followed by one JSON object containing the answer and the design/data needed
to audit it. All assertions must pass. No network, no filesystem writes outside the
working directory, no plotting.

【验证方案】
How to check the output independently of the printed numbers: the invariants it must
satisfy, the boundary cases, the negative control (a case that must fail, or an
obviously wrong variant that the check rejects), and the tolerance for floating point.
```

Optional `【检索与依据】` is inserted later by `add_rag.py`; do not write it yourself.

## `input`

A JSON object or a short spec string that fixes every parameter the steps need — not a
copy of the book's text. If the text says "for example, n = 8, N = 16" put
`{"n": 8, "N": 16}`. If the record is the general construction, `input` states the
parameters symbolically with a default instantiation.

## Output fields

Write one JSON object per line (JSONL), in the order the chunks appear:

```json
{"instruction": "…", "input": "…", "output": "…", "chunk_id": "…", "confidence": 0.85, "role": "core"}
```

* `instruction` — the task in the book's own conceptual vocabulary; one task, no
  multi-part questions. It must be answerable from `output` alone.
* `input` — as above.
* `output` — the four sections, verbatim as specified.
* `chunk_id` — the id given in the batch (never invent one; `add_meta.py` rejects unknown
  ids).
* `confidence` — 0–1. Use < 0.5 when the chunk is ambiguous (a formula you had to
  interpret, a step the text skips); the validator drops those.
* `role` — `"core"` for records from the book's own text.

## Quality bar

* Every number in `output` appears in, or is computed from, `input` — no recalled values.
* Every step is justified by a named result from the chunk, or is self-evidently
  arithmetic.
* The code runs as-is (it will be executed) and prints `RESULT` in the last lines.
* The verification section contains at least one assertion that would fail for a
  plausible wrong implementation (negative control), not just "the answer is X".
* Nothing is invented: no theorem numbers, parameter ranges, or algorithms that the
  chunk does not state. If the book does not give an algorithm, say so in the steps and
  use the book's procedure.

## If a chunk is not extractable

Write an empty file and `{"chunk_id": "...", "reason": "..."}` to `<batch>.notes.md`.
Skipping is correct; padding is not.

---

Chunks in this batch: **{{CHUNK_COUNT}}**. Read the spec, then the chunks, then write.
