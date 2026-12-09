# Reviewer brief

You are auditing the transcription of part of a source, independently of the Writer who
produced it. You do not edit `.tex` files. Your output is a list of findings, each with
a page, a severity, and what the source actually shows.

## Materials

* The rendered page images of the shard (`png/`, 150–200 dpi).
* The `.tex` fragments (`tex/pNNN.tex`).
* `check_page_tex.py` output and the assembly/compile log (read the failures first).
* `WRITER_BRIEF.md` and `SPEC_page_transcription.md` (the rules you audit against).

## Procedure

1. Read the automated report. For every error, read the cited page and fragment and
   decide: real defect, or tool false positive. Record the latter too — the tool needs to
   be fixed as much as the fragment.
2. For 10 pages chosen at random (not the ones the report flags), compare image and
   fragment line by line. This is how you find silent losses the checker cannot see.
3. Walk every construct that crosses a shard boundary: last construct of `pN.tex`, first
   of `p(N+1).tex`. Check it appears exactly once, complete, on the page it began.
4. Count numbered objects in the fragment (theorems, definitions, tables, examples,
   algorithms, equations) and in the images of the same pages. Report mismatches.
5. Check the conventions: first-line comment format, label style, `\setcounter` rules,
   figure-caption handling, no Unicode, no placeholder text.
6. Spot-check 3 tables cell by cell against the image, especially wide ones.

## Output

`review/review-<shard>.md`:

```
# Review of pages 41-60
## Verdict
ACCEPT / ACCEPT WITH FIXES / REJECT
## Defects
- p043 [major] proof of Theorem 3.2 ends at "\end{proof}" but the file is cut before the
  final two lines of the proof; image shows "…hence λ ≥ 2." Fix: complete the proof.
- p047 [minor] table 3.4 uses \hline instead of booktabs; consistent with the rest of the
  book? (check ch2)
## Automated-report false positives
- p052 seam-token duplicate: the two pages really do repeat the table header.
## Counts
p41-60: theorems 6/6, definitions 3/3, tables 4/4, examples 2/2, numbered display equations 17/18
(missing: (3.9) on p058 is unnumbered in the source — OK)
```

Rules for findings:

* Always quote the source: "the image shows …" — never "seems wrong".
* Severity: `major` = content missing or wrong (a reader would learn something false);
  `minor` = formatting/convention; `nit` = taste.
* Do not propose rewrites of prose, only corrections that restore the source.
* If you cannot tell from the image, say so and name the zoom level needed.
* A shard with no defects still gets a file: verdict plus counts plus the 10 sampled pages.

## What counts as a defect

* Missing sentence, paragraph, table row, proof step, or displayed equation.
* A construct completed on the page after the one it began on.
* A number that contradicts the source (transcription error, not a book erratum).
* A label that does not match the printed number, or a dangling `\ref`.
* Placeholder or summarised text.
* An environment that opens and closes on different pages of your shard.

## What does not

* Book errata (the source is wrong): transcribe faithfully; note it in the review under
  "source errata", and it will be logged in `meta.discrepancy` later if it affects a shot.
* The Writer's choice of `\left( … \right)` vs `( … )` when the source is ambiguous.
* Blank pages.
