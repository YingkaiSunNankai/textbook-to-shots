---
name: textbook-to-shots
slug: textbook-to-shots
displayName: "Textbook to Shots"
version: 1.0.3
summary: "把教科书或期刊论文转成微调数据集：逐页转 LaTeX、按定理切出可执行样例、按覆盖矩阵扩充、带原文行号与检索段、分层切训练/测试。"
description: Convert a textbook or journal article (PDF) into a skill dataset for LLM fine-tuning: page-accurate LaTeX transcription, chunked extraction of executable worked examples, coverage-driven expansion, source-line provenance, retrieval/MCP sections, and a cell-stratified train/test split. Use when the task is to turn a book or paper into fine-tuning data, a RAG-cited dataset, or a set of reusable "shots" for a domain model.
license: MIT
agent_created: true
triggers:
  - 教科书转数据集
  - 论文转微调数据
  - 书籍转 skill
  - textbook to dataset
  - pdf to fine-tuning data
  - latex transcription pipeline
---

# textbook-to-shots

把一本书（或一篇论文）变成一份能训练出某项技能的数据集：一行一条完整的例题，每条都能追溯到原文，每条代码都能运行、都能验收。

```
PDF ──► 逐页 LaTeX ──► 切块 ──► 核心样本 ──► 质检 ──► 扩充 ──► 去重合并
                                                                  │
        train.jsonl + test.jsonl ◄── 终检 ◄── 检索段 ◄── 元数据 ◄──┘
```

每一行是一条可以跑起来的例题：情境、要构造或计算什么、可执行的代码、验收方式、原文页码。在 1–2k 条这样的样本上微调，模型学到的是构造方法；书里的具体答案只是训练材料的一部分。

## 产出什么

| 文件 | 内容 |
| --- | --- |
| `_work/chunks.json` | 组装后 LaTeX 的逐行区间块，带环境标签、主题标签、token 数 |
| `_work/core.jsonl` | 子 agent 从书里抽出的核心样本 |
| `_work/expand/*.jsonl` | 按覆盖单元生成的扩充样本，与核心集不重叠 |
| `_work/merged.jsonl` | 去重后的合集（按措辞相似度，外加可选的输出指纹） |
| `_work/train.jsonl`、`test.jsonl` | 按覆盖单元分层的训练/测试划分，核心样本只进训练集 |
| `_work/train_rag.jsonl`、`test_rag.jsonl` | 最终文件：元数据与检索段已补齐 |
| `_work/audit.json` | schema、行号、标记、代码、泄漏、覆盖的终检报告 |

## 适用条件

同时满足以下几条时再用：

* 源文件是 PDF，价值在于**流程与例题**（设计构造、参数估计、算法步骤、以计算收尾的证明）；
* 答案可以**执行**：领域里有参考实现，或者书上的数值能重新算出来；
* 需要出处：部署时模型要给出引用，或者评审会问"这是哪一页写的"。

纯叙述性文本、文献综述、答案取决于观点的题目都不适用。流水线的门禁依赖可执行性，在这些场景里帮不上忙。

## 六个阶段

| 阶段 | 脚本 | 不能跳过的门禁 |
| --- | --- | --- |
| 0 探查与转写 | `pdf_pages.py`、`check_page_tex.py` | 逐页片段能编译；没有结构体跨页断裂 |
| 1 切块 | `chunk_tex.py` | 不在公式/定理/表格内部切；行号与源文件一致 |
| 2 抽取与质检 | `extract_batches.py`、`validate_entries.py` | 每段代码都能运行；每条记录都满足契约 |
| 3 核心集元数据 | `add_meta.py` | 行号在源文件中真实存在；每条都能定位 |
| 4 扩充与合并 | `expand_plan.py`、`dedupe_merge.py` | 覆盖单元补齐；没有重复样本 |
| 5 划分、检索段与终检 | `make_split.py`、`add_rag.py`、`verify_dataset.py` | 训练/测试不泄漏；审计 PASS |

每个阶段都写一份机器可读的报告，上一道门禁是红的就不往下走。模型只见到门禁放行的内容，这条规则构成了整套方法的核心。

## 先跑自测

仓库自带一本为本技能写的两章演示书（MIT 许可，无第三方文本），可以先跑通整条链路再上真书：

```bash
python scripts/selftest.py          # 约 20 秒，全部门禁通过才退出 0
python scripts/selftest.py --keep   # 保留临时目录，方便看产物
```

自测同时验证门禁确实会拦人：它会喂进一条缺验收段的记录、一个环境未闭合的页面片段、一条改写过措辞、输出相同的重复样本，三样都必须被拒。

真书的完整命令流程见 `examples/demo_book/README.md`，把演示路径换掉即可。

## 阶段 0 探查与转写

**目标**：动手之前确认 PDF 能不能转、按什么单位转。

**做什么**

* 探查。`pdf_pages.py info` 输出页数、页面尺寸类别、旋转角度和文本层探测结果。文本层探测只回答一件事：公式要不要从渲染图里读。参考书里出现过正文文本层干净、公式全是乱码的情况，直接复制文本会得到读起来通顺的错误内容。
* 渲染与切片。`png` 用 poppler 或 ghostscript 出图；`shards` 按 20 页一段切分。300 页的书约 16 个分片，一个分片交给一个 Writer。
* 转写。每个 Writer 拿分片和 `templates/WRITER_BRIEF.md`，契约是 `templates/SPEC_page_transcription.md`。

两种转写模式：

| 模式 | 适用 | 逐页门禁 |
| --- | --- | --- |
| 逐页片段 | 公式多、表格多、多 agent 并行、拼接错误肉眼不可见 | `check_page_tex.py`：一页一个文件，首行 `% pNNN \| book page B` |
| 整章转写 | 文本干净、以叙述为主、单人完成 | 编译加抽查 |

两种模式共用的几条约定：

* **一个结构体写在一页里。** 从第 N 页开始的定理、表格、算法或证明，整段写在第 N 页；下一页不再重复。多 agent 拼接能成立，靠的就是这条。
* **首行写印刷页码**，因为 PDF 页码与印刷页码经常不一致；偏移量在契约里记录一次。
* **保留原书的编号体系。** 设计理论类的书里，表格与定理类环境共用计数器（`Theorem 7.1` 之后是 `Table 7.2`）。preamble 里放一个共享计数器，不要为了好看重新编号。
* **图可以省略，图注不能省。** "如图 3.1 所示"这类句子是论证的一部分，图注按文本保留。
* **疑问写进 notes 文件**，不要写进正文：`_work/notes/writer-07.md`，然后继续。

**命令**

```bash
python scripts/pdf_pages.py info --pdf book.pdf --json _work/pdf_info.json
python scripts/pdf_pages.py png --pdf book.pdf --pages 1-345 --dpi 300 --out-dir _work/pages
python scripts/pdf_pages.py shards --pdf book.pdf --span 20 --out-dir _work/shards
# 子 agent 按分片写 _work/tex/pNNN.tex

python scripts/check_page_tex.py --src _work/tex --report _work/pages_report.json
```

**通过条件**：`check_page_tex.py` 输出 `fragments N (pages 1-N), errors 0, dangling refs 0`；拼装后编译 0 error，overfull box 不超过 20pt；目录与扫描件逐条对应。

## 阶段 1 切块

**目标**：把 LaTeX 切成 900–1300 token、边界干净的块，作为抽取和引用定位的基本单位。

**做什么**

1. 先分块（block），再打包（chunk）。标题、环境、公式、表格各自成块，段落按空行切。
2. 贪心打包到 token 上限；合并后仍小于下限的块并入相邻块。
3. 单个超大块（整页定理列表、巨型表格）保持完整，宁可超长也不切。
4. 每块带上下文前缀：章节标题、小节标题，以及可选的上一块结尾（标记为仅供理解，不要重复转写）。
5. 编号 `<book>_chNN_sNN_cNNN`；章首导语记为 `s00`。

token 估算用 `ceil(len/4)`，中英文混排时够用。`--tag-rules` 传一个 JSON 文件，按维度给正则标签，扩充规划靠这些标签划分覆盖单元。

**命令**

```bash
python scripts/chunk_tex.py --src tex_output --book bookA --namespace bookA \
    --order prefix,chapter01,chapter02,chapter03,chapter04,chapter05,chapter06,\
chapter07,chapter08,chapter09,chapter10,chapter11,chapter12,appendix \
    --out _work/chunks.json --stats _work/chunk_stats.json \
    --tag-rules _work/tag_rules.json
```

`chunk_stats.json` 先看一眼再往下走：

| 字段 | 健康值 | 异常时怎么办 |
| --- | --- | --- |
| `median_tokens` | 900–1300 | 低于 700 说明块太小装不下一个流程，合并小节；高于 1600 抽取 agent 会截断 |
| `low_value_count` | < 10% | 抽取时跳过（`extract_batches` 默认跳过） |
| `oversized` | 少量 | 保留，通常是整段列表或大表 |
| `n_env_example` | 与书里例题数一致 | 不一致说明 `--envs` 漏了环境名 |

**通过条件**：中位数落在 900–1300；低价值块少于 10%；随机抽 5 块和 5 对相邻块，边界都落在标题或段落之间；每块的 `line_start`/`line_end` 在源文件里能对上原文。

## 阶段 2 抽取与质检

**目标**：每块抽出 0–3 条可执行样本，并让所有样本的代码跑通。

**做什么**

* 组批次：4–6 块、不超过 12.5k token 一批，把抽取契约（`templates/EXTRACT_SPEC.md`）内联进提示词，一个 agent 负责一批，输出一个 JSONL。
* 抽取契约规定的四段：适用条件、构造/验证步骤、Python 代码、验证方案。代码必须打印一行 `RESULT {...}`。
* 门禁 A 查结构：四段齐全、字段完整、长度在 350–9000 字符、置信度不低于 0.50。
* 门禁 B 跑代码：每条记录的代码块都执行，失败即淘汰。
* 负对照：每条构造类记录都要给出一个应当失败的边界情形或反例，否则门禁空过。

判别标准很朴素：一个业务水平相当的读者，只拿 input 里的信息，能不能做出 output。做不到就不是一条好样本。

**命令**

```bash
python scripts/extract_batches.py --chunks _work/chunks.json --out-dir _work/batches \
    --spec templates/EXTRACT_SPEC.md --per-batch 6 --max-batch-tokens 12500 --lang zh

python scripts/validate_entries.py --input _work/raw/*.jsonl --out _work/core.jsonl \
    --lang zh --no-rag --run --report _work/core_report.json
```

**通过条件**：报告给出 `read N -> accepted M` 与 `code: M/M execute`；被拒条目的原因都能解释；抽查 3 条，input 里没有未给出的表格或参数。

## 阶段 3 核心集元数据

**目标**：给核心集挂上扩充规划要用的标签，以及可追溯的定位信息。

**做什么**

* 为什么要早做：扩充规划的覆盖单元由 meta 里的标签组合决定，核心集没有元数据就排不出计划。
* 字段来源：`source_file`、`source_lines`、`chunk_id` 从块库里取；`entry_id` 由脚本确定性生成；`params` 从记录自身的文本里解析，解析不到就留空；`difficulty` 按代码行数、参数个数、构造类型套规则（见 `references/05-metadata.md`）。
* `--src` 会拿每个块和组装后的 `.tex` 文件逐行比对，对不上就以退出码 2 拒绝，防止重新拼装后行号悄悄漂移。

**命令**

```bash
python scripts/add_meta.py --input _work/core.jsonl --out _work/core_meta.jsonl \
    --chunks _work/chunks.json --book bookA --namespace bookA \
    --src tex_output --split train --report _work/core_meta_report.json
```

**通过条件**：退出码 0 且 `rejected` 为空；抽 3 条核对 `source_lines` 确实落在对应 tex 的原文上；`params` 缺失的条目都有说得通的原因（例如这一条本来就不带数值参数）。

## 阶段 4 扩充与合并

**目标**：按覆盖矩阵补短板，并保证扩充样本与核心集不重复。

**做什么**

* 规划：`expand_plan.py` 统计每个覆盖单元（默认 `example_type × construction`）的现状、目标与缺口，把单元分成若干 family，每个 family 附上能支撑新样本的理论锚点（块 id）。
* 生成：一个 family 交给一个 agent，family 之间不相交，并行不会撞车；每份工作单都带同一份契约和"数字必须算出来"的约束。
* 合并：`dedupe_merge.py` 先做结构与执行检查，再去重。两条规则：措辞相似度；以及**输出指纹**——执行代码，从 `RESULT` 里取一个可比较的值（设计矩阵、系数向量、计数表、估计量字典都行），数值四舍五入、矩阵按行排序后连同参数一起哈希。措辞不同但算出同一个结果的记录会被认出来。指纹只覆盖那些能给出可比输出的记录，用 `--fingerprint-key` 可以指定字段，不给就自动挑。
* 扩充倍率：参考运行做到核心集的 6–8 倍（180 条核心约 1.0–1.5k 条）。再往上，记录开始用不同措辞重复同一个结果，正好被合并门禁拒掉。

**命令**

```bash
python scripts/expand_plan.py --core _work/core_meta.jsonl --chunks _work/chunks.json \
    --dims example_type,construction --per-cell 4 --out-dir _work/expand
# 启动各 family 的 agent，写出 _work/expand/exp_fam_NN.jsonl

python scripts/dedupe_merge.py --core _work/core_meta.jsonl \
    --extra _work/expand/exp_fam_*.jsonl --out _work/merged.jsonl \
    --run --lang zh --report _work/merge_report.json
```

**通过条件**：合并报告里措辞重复、输出重复、代码失败各有计数；`RESULT without a comparable value` 的数量可以解释（很多题本来就没有可比输出，属于正常）；每个覆盖单元达到目标数量。去重不必做绝——剩下的样本彼此不重合即可，漏掉一条近似样本的代价，比错删两条不同结果的代价小。

## 阶段 5 划分、检索段与终检

**目标**：产出 train/test 两个最终文件，训练与测试不泄漏，元数据和检索段齐全。

**做什么**

* 划分：按覆盖单元分层，每个单元至少留一条在训练集；只有一条样本的单元不放进测试集；核心样本一律进训练集。测试集只放扩充样本，测的是同一类能力上的泛化，避免变成考书上的原题。
* 元数据补挂：对 `train.jsonl` 和 `test.jsonl` 各跑一次 `add_meta.py`，核心行得到与阶段 3 一致的值，扩充行第一次得到自己的值。
* 检索段：`add_rag.py` 以模板方式插入（不调用模型）。每条记录多出五条要点——检索触发条件、精确定位（`chunk_id`，外加 `source_file`+`lines` 兜底）、检索结果的用途、检索为空时的行为（回答"不确定"，不得编造定理编号）、检索与计算两类工具的分工。代码块顶部加两行注释说明 `rag_search` 与 `python_exec` 的调用顺序。脚本幂等，重复执行结果不变。
* 终检：`verify_dataset.py` 检查 schema、元数据、标记顺序、块是否存在、行号区间、代码执行、id 唯一性、跨文件泄漏、核心样本是否混入测试集，以及覆盖表。

**命令**

```bash
python scripts/make_split.py --input _work/merged.jsonl --out-dir _work

python scripts/add_meta.py --input _work/train.jsonl --out _work/train_meta.jsonl \
    --chunks _work/chunks.json --book bookA --namespace bookA --src tex_output --split train
python scripts/add_meta.py --input _work/test.jsonl --out _work/test_meta.jsonl \
    --chunks _work/chunks.json --book bookA --namespace bookA --src tex_output --split test

python scripts/add_rag.py --input _work/train_meta.jsonl --out _work/train_rag.jsonl --lang zh
python scripts/add_rag.py --input _work/test_meta.jsonl --out _work/test_rag.jsonl --lang zh

python scripts/verify_dataset.py --train _work/train_rag.jsonl --test _work/test_rag.jsonl \
    --chunks _work/chunks.json --lang zh --report _work/audit.json
```

**通过条件**：

```
train 1206 + test 249 = 1455 records, 68 cells
  code: 1455/1455 execute
verdict: PASS
```

另外逐项确认：训练/测试没有相同指令；核心样本全部在训练集；每个测试覆盖单元在训练集里有同类样本；审计的覆盖表里没有意外为零的单元。

## 十条门禁规则

1. **行号引用原文。** 块与引用是 LaTeX 的行区间，不是转述。
2. **一段可执行代码。** 代码跑不通的记录不算例题。
3. **RESULT 是 JSON。** 每段代码打印一行 `RESULT {...}`，指纹、去重、审计都读它。
4. **不编数字。** 参数来自输入或代码计算；缺就缺着。
5. **负对照。** 每条构造声明都要配一个必须失败的情形，否则门禁空过。
6. **出处靠检索。** 行号由搜索块文本得到，不靠手写。
7. **入库即命名。** 从第一个文件起就用 `<slug>_chapterNN.tex`。
8. **后处理幂等。** 元数据、检索段、划分脚本都要能对已处理过的行重复运行。
9. **核心只进训练集。** 测试集测的是同类能力上的泛化。
10. **报告就是接口。** 每个阶段留下报告，下一阶段读它，前一阶段红着就拒绝运行。

## 期刊论文怎么改

一篇论文相当于一章的书：没有习题，表格密度更高。六个阶段照用，改动如下（完整清单见 `references/10-journal-articles.md`）：

* **阶段 0**：8–40 页；逐页片段仍然是合适的单位，`% pNNN | journal page B` 的偏移通常与 PDF 页码一致。
* **阶段 1**：顺序用 `prefix,body,appendix`；主题标签取自论文自己的术语；通常 20–60 块，多数块偏小。
* **阶段 2**：抽取重点放在方法节、算例和算法框；附录里常放着正文只提了一句的构造，往往是最可执行的部分。
* **阶段 3**：`source` 写成 `作者 (年份) §3.2`；检索定位仍是 `chunk_id` 加行号；论文的定理编号通常不与表格共用，计数器规则可以放宽。
* **阶段 4**：扩充靠参数扫描（论文自己家族里不同的 `N`、`s`、`t`）；覆盖矩阵一般是 `example_type × 参数区间`。
* **阶段 5**：划分按参数区间分层，论文原例只进训练集；单篇论文超过 100–300 条就会开始注水，一篇论文是种子，三四篇同一研究线的论文并成一个命名空间，靠输出指纹互相去重（能比就比较，不能比就按措辞去重）。

## 仓库结构

```
SKILL.md                     本文件
README.md / README.zh-CN.md  项目说明
references/                  方法细节（先读 01）
scripts/                     工具链（纯标准库，Windows 上测过）
templates/                   交给子 agent 的契约
examples/demo_book/          两章 MIT 演示书，含 6 条已验收样本
```

建议先读 `references/01-pipeline.md` 走一遍端到端流程，再读 `02-chunk.md`、`03-extract.md`、`04-qc.md`。子 agent 的提示词与并行模式在 `08-orchestration.md`，这套流水线专门防的那些坑在 `09-failure-modes.md`。

## 环境要求

Python 3.9+，只用标准库；代码片段的解释器可以用 `--python` 指定。渲染需要 `pdftoppm`（poppler）或 `gs`（ghostscript），文本层探测需要 `pdftotext`。不需要 GPU，也不需要 API key：模型工作由你运行流水线的 agent 环境完成。
