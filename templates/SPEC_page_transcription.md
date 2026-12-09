# Page transcription contract

Fill the `{{…}}` placeholders, delete the notes you do not need, and give this file to
every Writer together with `WRITER_BRIEF.md`. The contract applies to books and to
journal articles (see the article delta at the end).

---

Book: **{{BOOK_TITLE}}** — source PDF: **{{PDF}}** — shard: pages **{{PAGE_FROM}}–{{PAGE_TO}}**
Book page offset: printed page = PDF page − **{{OFFSET}}** — output dir: **{{TEX_DIR}}**

## 1. Units

* One file per book page: `{{TEX_DIR}}/p{{'%03d' % p}}.tex`.
* First line of every file, exactly:
  `% p{{'%03d' % p}} | book page {{'%d' % (p - OFFSET)}}`
* A page containing no text (blank, full-page figure, plate) is still written:

  ```latex
  % p217 | book page 209
  % [blank page in source]
  ```

  An empty file is never acceptable — it is indistinguishable from a Writer that
  stopped.

## 2. What goes on which page

1. **One construct, one page.** A theorem, proof, example, table, algorithm that
   *begins* on page N is written in full in `pN.tex`, even if the printed text
   continues on N+1. Never finish a construct in `pN+1.tex`.
2. A construct that *began* on N−1 is not re-transcribed — skip its continuation.
3. Read `p(N−1).tex` and the printed page N+1 before writing page N. The seam is the
   only place this pipeline loses information, and it loses it silently.
4. If a sentence continues across the page break, end `pN.tex` with a single newline
   (no blank line) so the paragraph continues; if the page break falls between
   paragraphs, end with a blank line. `assemble.py` joins fragments on this rule.
5. Never drop content because it is "unimportant" or looks like a repeat — re-read the
   page instead. If the source itself repeats text, reproduce it.

## 3. Environments and numbering

* The book numbers tables and theorem-like environments in **one shared counter**. Define
  the environments in the preamble so that `\begin{table}` also advances the counter.
  Do not hand-number tables.
* Keep the printed number: `\begin{theorem}[3.1]` → the optional argument carries the
  printed number. If the printed number disagrees with what the counter would produce,
  emit `\setcounter{theorem}{<printed - 1>}` immediately before the environment.
  Never use `\setcounter` to make tables match — tables share the counter already.
* Every `\section` gets `\label{sec:X.Y}` using the printed number.
* Labels: `\label{thm:X.Y}`, `\label{lem:X.Y}`, `\label{cor:X.Y}`, `\label{def:X.Y}`,
  `\label{ex:X.Y}`, `\label{tab:X.Y}`, `\label{eq:X.Y.Z}`, `\label{alg:X.Y}`,
  `\label{prob:X.Y}`. Rewrite `\ref`/`\eqref` to those labels.

## 4. Figures

* Omit figures themselves (no `\includegraphics`).
* If a caption says more than the body text, keep it as a one-line italic note:
  `\textit{Figure 3.1. <caption text>}`.
* Sentences in the body that refer to figures ("as Figure 3.1 shows") keep the literal
  reference `Figure~3.1` — do not delete the sentence.
* If a table is too wide, use `sidewaystable` and keep every column: missing columns are
  worse than an ugly page.

## 5. Forbidden

* `\documentclass`, `\begin{document}`, `\usepackage`, `\newcommand` inside page
  fragments (preamble is provided).
* Placeholders: `TODO`, `[...]`, `[omitted]`, "content omitted", `\ldots` standing for
  text. Every such occurrence must be a real omission of the source, marked as
  `% [source omitted: <what the source itself omits>]`.
* Unicode text from PDF copy-paste (ligatures as `ﬁ`, CJK quotes, en-dashes). Use LaTeX
  (`fi`, `` ``, `'`, `--`).
* Translating, summarising, or "fixing" the book's errors. Transcribe faithfully.

## 6. Doubts

Anything you cannot resolve — an unreadable symbol, a number that contradicts the text,
a table whose columns do not add up — goes into `{{TEX_DIR}}/../notes/writer-<NN>.md`
with page number and what you see. Do not guess silently and do not stop.

## 7. Acceptance

* `check_page_tex.py --pages-from {{PAGE_FROM}} --pages-to {{PAGE_TO}}` reports no errors.
* `assemble.py` then `latexmk` reports no errors, no undefined references, no duplicate
  labels.
* Two independent reads of your shard (you, then the reviewer) agree on the count of
  numbered objects (theorems, definitions, tables, examples, algorithms).

---

### Journal-article delta

For a paper: sections not chapters (`\section`, no `\chapter`); numbering restarts per
article (`Theorem 1`, `Table 2`) with labels `\label{thm:1}`, `\label{tab:2}`;
transcribe abstract and keywords as text; appendices (with proofs) are in scope;
"proof omitted" stays as written; skip the reference list but keep `\cite` keys that
occur inside transcribed sentences; if a separate online supplement is used, give it its
own id (`{{ID}}S`) and prefix (`S1` numbering).
