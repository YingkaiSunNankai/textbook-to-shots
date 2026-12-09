# 07 — Retrieval sections (RAG / MCP)

A fine-tuned model learns to answer from memory. Deployed behind a tool surface, the
same skill must instead learn **when to look, where to look, and what to say when the
look fails**. Those three behaviours have to be in the training data — a prompt cannot
reliably add them after the fact, because "should I have retrieved here?" is exactly
the decision the fine-tune is supposed to internalise.

`add_rag.py` inserts that behaviour deterministically. No model call, no judgement:
every record gets the same five-part evidence section, anchored to the record's own
chunk.

## The section (Chinese)

```
【检索与依据】
- 触发条件：当定义、定理表述、参数范围或「教材是否给出该算法」决定答案时，先检索再作答。
- 检索动作（依据类，rag_search）：先以 chunk_id="..." 定位本题来源块；若需核对具体行，
  再用 source_file="...", lines=[s, e] 复查。
- 检索结果用途：核对定义与定理编号、参数取值和构造步骤的书面表述；检索结果只用于确认依据，
  不改变题目要求。
- 检索失败处理：rag_search 返回空或参数不符时，明确回答「不确定」，不编造定理编号、参数范围
  或结论；数值计算可继续执行，但须标注「依据未确认」。
- 工具分工：依据类问题用 rag_search，计算类问题用 python_exec；先检索后计算，两者不得互相替代。
```

It is inserted between the use-condition and the construction steps, and the writing
pattern continues in the code block:

```python
# 依据确认（示意）：rag_search(chunk_id="...") -> 核对定义/定理
# 执行方式（示意）：python_exec(code=...) -> RESULT
```

Two verification bullets are appended:

```
- 检索对齐检查：题目中引用的定义、定理或参数必须能在 rag_search 返回的块中找到；
  找不到时回答须降级为「依据未确认」。
- 检索失败分支检查：断言 rag_search 返回空时，回答包含「不确定」，且不出现虚构的定理编号或参数。
```

The English variant (`--lang en`) says the same thing in the English markers
(`## Retrieved evidence`, "Trigger", "If retrieval fails: state uncertain…").

## Why each part exists

| part | what it teaches |
| --- | --- |
| trigger | retrieval is not step 0 of every answer; it is conditional on the question |
| locator (`chunk_id` + line fallback) | retrieval is *specific*: the model should ask for the block it needs, not "the book" |
| use of the result | retrieved text confirms the basis; it does not replace the computation or change the task |
| failure branch | empty retrieval ⇒ "uncertain", never a fabricated theorem number — the single most damaging failure mode in a book-grounded model |
| tool split | evidence via `rag_search`, computation via `python_exec`; the model must not answer a construction question with a lookup, or a lookups question with code |
| code comments | the intended call order is *retrieve → verify basis → compute → RESULT* |
| verification bullets | the record itself asserts the alignment and the empty-retrieval behaviour, so the behaviour is testable |

## Locators

* **Core record** — `chunk_id="<its own chunk>"`, with `source_file`, `lines=[s,e]`
  as the line-level fallback. A model that gets a bad `chunk_id` can recover by
  requesting exact lines.
* **Extension record** — `chunk_id="<derived_from>"`, the theory chunk the family was
  anchored to, and the section says "this item was derived from that block". This is
  what makes generated items auditable: their evidence points at real text, not at
  themselves.

`meta.mcp_rag` records the mapping used at deployment:

```json
{"tool": "rag_search", "locator": "chunk_id 或 source_file+lines",
 "target": "<chunk id>", "exec_tool": "python_exec", "fallback": "uncertain"}
```

## Idempotency and ordering

* The rewrite is idempotent: a record already carrying the evidence marker is copied
  through unchanged, so re-running the stage after expansion is safe and cheap.
* Run it on train **and** test with the same `--lang`. A test set whose tool contract
  differs from training measures the contract, not the skill.
* Do not hand-edit the inserted section per record. If the wording is wrong for your
  domain, edit the template in `add_rag.py` and re-run; per-record prose defeats the
  determinism the rest of the pipeline relies on.

## Verifying the result

`verify_dataset.py` checks the marker order (`cond < rag < steps < code < verify`) and
that `meta.mcp_rag` exists. Beyond the mechanical check, sample three records and ask:

1. Does the locator point at the chunk that actually justifies the steps? (For
   extensions: at a chunk whose tags match the item's family.)
2. If retrieval returned nothing, would the answer still be correct except for the
   "uncertain" downgrade? If not, the record depends on retrieval in a way that makes
   the failure branch meaningless.
3. Is the tool split plausible — no `rag_search` for a pure computation, no
   `python_exec` for a definition question?

## Deployment note

The section is written for an MCP-style surface (`rag_search`, `python_exec`). If your
runtime exposes different tools, keep the *behaviour* and rename the calls: the
training signal is the conditional-retrieval decision and the failure branch, not the
tool names. If your runtime has no retrieval tool at all, this stage is still useful —
it teaches the model to say "uncertain" instead of inventing a citation, which is the
same failure mode in a different costume.
