# Family work order

`expand_plan.py` writes one of these per family (cells that share a `family_dim` value,
e.g. the same example type or construction). This file explains the shape and the rules,
so you can launch the family agent with one line and no further context.

## What the agent receives

* The cell table: each cell is one combination of tag values with an existing count, a
  target, and a deficit (target − existing). The deficit is the number of *distinct*
  items the cell still needs.
* Theory anchors: for each cell, the chunk ids whose text justifies items in that cell,
  with `source_file`, `lines`, `section_title`. These are the only permitted sources of
  theory.
* Style seeds: two or three existing records that the new items should match in shape,
  specificity, and length.
* The output contract: one JSON object per line, fields as below.

## Output contract

```json
{"instruction": "…", "input": "…", "output": "…",
 "chunk_id": "<anchor chunk>", "derived_from": "<family tag>",
 "family": "fam-3", "note": "…", "confidence": 0.8}
```

`chunk_id` must be one of the anchors given for that cell. `derived_from` names the
theory anchor (usually the same id) so the item's provenance survives merging.

The `output` uses the same four sections as core records. The code must:

* recompute every reported number from `input` (never copy a number);
* include the design/data in `RESULT` (e.g. `{"design": [[…]], "cd2": …}`) so the merge
  stage can fingerprint it;
* assert its claims, including one negative control.

## Rules

1. **Stay inside the cell.** An item whose tags do not match the cell is not wanted, even
   if it is good. Tag the item honestly — the merge stage re-derives tags from the text.
2. **Parameter sweep, not prose variation.** Diversity comes from `input` (different n,
   k, s, q, m, penalty, construction variant), not from rewording the instruction. Ten
   rewordings of one array are one item.
3. **No fabrication.** Every definition, bound, or theorem reference must come from the
   anchor chunks. If the cell needs theory the anchors do not contain, write a note and
   return fewer items — the cell will show up in the next plan with a larger deficit.
4. **All-green code.** The family agent runs its own validator (`run_code.py` or the
   project's `runcheck.py`) before writing the file; a family that reports red items is
   not merged.
5. **Report.** Write `<family>.report.md`: cells covered, items per cell, rejected items
   with reasons, and anything the anchors could not support.

## What the orchestrator does with it

* The file goes to `_work/expand/exp_<family>.jsonl` (one agent per family, disjoint).
* Acceptance: code executes, tags match the cell, design present (or the note explains
  why not), instruction is not a near-duplicate of an existing item.
* Merge drops duplicate designs by fingerprint and de-duplicates instructions; a family
  with < 70% acceptance is re-planned rather than re-run.

## Anti-pattern: the "helpful" family

A family that extends the book's theory into other topics produces items the book does
not support — untraceable, unverifiable, and they teach the model to hallucinate. The
deficit is a target, not an instruction to leave the source. It is correct for a cell to
stay under target when the source has nothing more to give; put the reason in the report.
