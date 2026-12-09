# Writer brief

You are transcribing part of a book into LaTeX page fragments. The contract is in
`SPEC_page_transcription.md`; this file is only the working procedure.

## Procedure

1. Read the spec end to end once. Read `preamble.tex` and the chapter's existing
   fragments to see the style already chosen (label names, table formatting, how a
   definition opens).
2. Render your pages to PNG (`pdf_pages.py png`) and read the images. Do not copy text
   out of the PDF: formulas come out mangled and the seams get worse.
3. For each page in your shard, in order:
   * read the page image, plus the previous and next page images;
   * read your own previous file `p(N−1).tex` (or the last fragment of the previous
     shard) to see how the previous construct ended;
   * write `pN.tex` following the contract;
   * self-check with `python scripts/check_page_tex.py --src <tex_dir> --pages-from N --pages-to N` (if the orchestrator
     gave you the tool) — fix what it reports before moving on.
4. At the end, write `notes/writer-<NN>.md`: page count, constructs that crossed a seam,
   anything you could not resolve, and a one-line "done" statement.

## Style conventions

* Keep the source's sentences exactly. No paraphrase, no compression, no "improving".
* `\begin{theorem}[X.Y]` carries the printed number; proof follows immediately after the
  statement it proves.
* Tables: one row per source line, `booktabs` rules, `\caption` above, `\label` after
  caption. Wide tables → `sidewaystable`.
* Display math: `\[ … \]` for one-liners, `align`/`aligned` for multi-line, `equation` only
  when the book prints a number (and then `\label`).
* Matrices: `pmatrix`/`bmatrix` per the source's bracket style.
* Lists: `enumerate` for numbered problems/exercises, `itemize` for bullets.

## Common mistakes in this book/paper

* A table that numbs as "Table 4.2" while the counter produced 4.3: emit
  `\setcounter{table}{1}` before it (or `\setcounter{theorem}{…}` for theorem-likes).
* Forgetting `\label` on a section — later `\ref` fails, and the mistake is invisible
  until compilation.
* Dropping a sentence that only refers to a figure. Keep the sentence, keep the literal
  `Figure~N.M`.
* Ending a paragraph at the page bottom when the source sentence continues at the top of
  the next page: that splits a paragraph and breaks assembly. Look at the next page
  before you finish.
* Writing a short page because the PDF page looked short. Short pages are legitimate
  only when the source is short.

## What you do not do

* Do not add `\documentclass`, `\usepackage`, `\newcommand`.
* Do not create files outside your page range.
* Do not write summaries, translations, or "improved" versions of the text.
* Do not stop on a doubt: log it in the notes file and keep going.
