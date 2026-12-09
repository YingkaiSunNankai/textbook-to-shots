#!/usr/bin/env python3
"""Insert a retrieval-evidence section into every record, without a model call.

Fine-tuned models learn to answer from memory.  When the same skill is deployed
behind an MCP tool surface, the model must instead learn *when to look*: which
question needs a definition from the source, which one is pure computation, and
what to say when the retrieval comes back empty.  This script adds that third
behaviour to the records, deterministically:

* a ``retrieved evidence`` section between the use-condition and the
  construction steps, naming the exact locator (``chunk_id`` and a line-range
  fallback) that points back into the textbook;
* two comment lines at the top of the code block showing the intended call
  order (retrieve to confirm the basis, then compute);
* two extra bullets in the verification section (alignment check and the
  empty-retrieval branch);
* ``meta.mcp_rag`` describing the tool mapping used by the deployment runtime.

The rewrite is idempotent: a record that already carries the section is copied
through unchanged.  Run it on train and test with the same options so both
sides see the same tool contract.
"""

import argparse
import json
import re
import sys

import tts_common as T

TEXT = {
    "zh": {
        "section": [
            "【检索与依据】",
            "- 触发条件：当定义、定理表述、参数范围或「教材是否给出该算法」决定答案时，先检索再作答。",
            "- 检索动作（依据类，rag_search）：{primary}",
            "- 检索结果用途：{purpose}",
            "- 检索失败处理：rag_search 返回空或参数不符时，明确回答「不确定」，不编造定理编号、参数范围或结论；数值计算可继续执行，但须标注「依据未确认」。",
            "- 工具分工：依据类问题用 rag_search，计算类问题用 python_exec；先检索后计算，两者不得互相替代。",
        ],
        "primary_core": '先以 chunk_id="{chunk_id}" 定位本题来源块；若需核对具体行，再用 source_file="{source_file}", lines=[{start}, {end}] 复查。',
        "primary_ext": '先以 chunk_id="{derived_from}" 定位派生自的理论块；若需核对具体行，再用 source_file="{source_file}", lines=[{start}, {end}] 复查。',
        "purpose_core": "核对定义与定理编号、参数取值和构造步骤的书面表述；检索结果只用于确认依据，不改变题目要求。",
        "purpose_ext": "本题由该块理论派生，检索用于确认理论依据与参数前提；检索结果只用于确认依据，不改变题目要求。",
        "comments": [
            '# 依据确认（示意）：rag_search(chunk_id="{chunk_id}") -> 核对定义/定理',
            "# 执行方式（示意）：python_exec(code=...) -> RESULT",
        ],
        "verify": [
            "- 检索对齐检查：题目中引用的定义、定理或参数必须能在 rag_search 返回的块中找到；找不到时回答须降级为「依据未确认」。",
            "- 检索失败分支检查：断言 rag_search 返回空时，回答包含「不确定」，且不出现虚构的定理编号或参数。",
        ],
        "locator": "chunk_id 或 source_file+lines",
    },
    "en": {
        "section": [
            "## Retrieved evidence",
            "- Trigger: when a definition, theorem statement, parameter range, or the claim that the textbook contains this algorithm decides the answer, retrieve before answering.",
            "- Retrieval (evidence call, rag_search): {primary}",
            "- Use of the result: {purpose}",
            "- If retrieval fails: state \"uncertain\" explicitly and do not invent theorem numbers, parameter ranges or conclusions; numeric computation may continue but must be marked \"evidence unconfirmed\".",
            "- Tool split: rag_search for evidence, python_exec for computation; retrieve first, compute second, neither replaces the other.",
        ],
        "primary_core": 'locate the source block with chunk_id="{chunk_id}"; to check exact lines use source_file="{source_file}", lines=[{start}, {end}].',
        "primary_ext": 'locate the theory block with chunk_id="{derived_from}"; to check exact lines use source_file="{source_file}", lines=[{start}, {end}].',
        "purpose_core": "confirm definitions, theorem numbers, parameter values and the written form of the construction; retrieval never changes the task.",
        "purpose_ext": "this item was derived from that theory block, so retrieval confirms the basis and the parameter premises; it never changes the task.",
        "comments": [
            '# evidence check (illustrative): rag_search(chunk_id="{chunk_id}") -> confirm definition/theorem',
            "# execution (illustrative): python_exec(code=...) -> RESULT",
        ],
        "verify": [
            "- Evidence alignment: every definition, theorem or parameter cited in the item must be found in the block returned by rag_search; if not, the answer must be downgraded to \"evidence unconfirmed\".",
            "- Empty-retrieval branch: when rag_search returns nothing, the answer must contain \"uncertain\" and must not contain an invented theorem number or parameter.",
        ],
        "locator": "chunk_id, or source_file+lines",
    },
}


def locator_values(row, lang):
    meta = row.get("meta") or {}
    chunk_id = meta.get("chunk_id") or row.get("chunk_id") or ""
    derived = meta.get("derived_from") or row.get("derived_from") or chunk_id
    source_file = meta.get("source_file") or ""
    lines = meta.get("source_lines") or [0, 0]
    kind = meta.get("kind") or ("core" if row.get("role") == "core" else "extension")
    tpl = TEXT[lang]
    if kind == "core":
        primary = tpl["primary_core"].format(chunk_id=chunk_id, source_file=source_file,
                                             start=lines[0], end=lines[-1])
        purpose = tpl["purpose_core"]
    else:
        primary = tpl["primary_ext"].format(derived_from=derived, chunk_id=derived,
                                            source_file=source_file,
                                            start=lines[0], end=lines[-1])
        purpose = tpl["purpose_ext"]
    return primary, purpose, chunk_id, derived


def insert_code_comments(output, lang, chunk_id):
    m = T.PY_BLOCK_RE.search(output)
    if not m:
        return output
    body_start = m.start(1)
    comments = "\n".join(line.format(chunk_id=chunk_id) for line in TEXT[lang]["comments"])
    before = output[:body_start]
    body = output[body_start:]
    if body.startswith(comments.splitlines()[0]):
        return output
    return before + comments + "\n" + body


def rewrite(row, lang):
    marks = T.markers(lang)
    output = row.get("output", "")
    if marks["rag"] in output:
        return row, False
    primary, purpose, chunk_id, derived = locator_values(row, lang)
    section = [line.format(primary=primary, purpose=purpose) for line in TEXT[lang]["section"]]
    anchor = marks["steps"] if marks["steps"] in output else marks["code"]
    if anchor not in output:
        return row, False
    pos = output.index(anchor)
    output = output[:pos] + "\n".join(section) + "\n\n" + output[pos:]
    output = insert_code_comments(output, lang, chunk_id)
    if not output.endswith("\n"):
        output += "\n"
    output += "\n" + "\n".join(TEXT[lang]["verify"]) + "\n"

    new = dict(row)
    new["output"] = output
    meta = dict(new.get("meta") or {})
    meta["mcp_rag"] = {
        "tool": "rag_search",
        "locator": TEXT[lang]["locator"],
        "target": meta.get("derived_from") if (meta.get("kind") == "extension") else meta.get("chunk_id"),
        "exec_tool": "python_exec",
        "fallback": "uncertain",
    }
    new["meta"] = meta
    return new, True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--lang", default="zh", choices=("zh", "en"))
    ap.add_argument("--report", default="")
    args = ap.parse_args(argv)

    rows = list(T.iter_jsonl(args.input))
    out_rows, changed = [], 0
    for row in rows:
        new, ok = rewrite(row, args.lang)
        out_rows.append(new)
        changed += 1 if ok else 0
    out = args.out or args.input
    n = T.write_jsonl(out, out_rows)
    if args.report:
        T.dump_json(args.report, {"input": args.input, "out": out, "n": n,
                                  "rewritten": changed, "skipped": n - changed,
                                  "lang": args.lang})
    print("rewrote %d of %d records -> %s (already had the section: %d)"
          % (changed, n, out, n - changed))
    if changed != n and n - changed > 0:
        print("note: skipped records either already carry the section or lack the "
              "step/code marker; inspect with --report")
    return 0


if __name__ == "__main__":
    sys.exit(main())
