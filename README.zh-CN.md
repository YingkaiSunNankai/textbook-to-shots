# textbook-to-shots

把一本教科书（或一篇期刊论文）转成微调数据：每一条都是一个能跑起来的方法示例，而不是一问一答。

这套流程是我在做两本试验设计教科书的训练数据时磨出来的。第一版做的是常见的问答对，效果很差——模型背下了答案，却不知道答案怎么来。后来改成教科书真正的教法：什么情况下用、步骤怎么走、代码怎么写、怎么验、出自哪一页。三本书跑下来这个格式站得住，仓库里是这套方法和配套脚本。

```
PDF ──► LaTeX 页面分片 ──► 原样切块 ──► 抽取 shots ──► 质检
                                                    │
              训练/测试划分 ◄── RAG/MCP 检索段 ◄── 元数据 ◄── 扩充 + 去重
```

两种拿法：`git clone https://github.com/YingkaiSunNankai/textbook-to-shots` 拿全量（含 demo 书）；只想让 agent 加载这个技能，就装 [SkillHub](https://skillhub.cn/skills/textbook-to-shots) 上的打包版。SkillHub 的打包会过滤掉 `.tex`，所以 demo 的两章在那里是 `examples/demo_book/sources.json`，自检发现 `.tex` 不在时会自动从它还原。

## 一条样本长什么样

```
【适用条件】……这个方法什么时候能用，什么时候不能用
【构造/验证步骤】……参数化的步骤
【Python代码】……一段代码，打印一个 RESULT JSON
【验证方案】……怎么验，包括必须失败的那个反例
```

再带上 `meta`：源文件、精确行号、chunk id、解析出的参数、难度等级，以及经过 RAG 改写后模型部署时该调用的工具。

一本 345 页的书大约出 180 条。这个数字经常让人失望，但它差不多就是书里真正可执行的方法数目。硬凑到两千条只会得到一堆改写，合并门禁会把它们扔掉。

## 六个阶段

0. **转写**。逐页渲染，把 PDF 切成 shard，一个子 agent 负责一个 shard。以"页"为单位，而且一条定理/表格从哪页开始就在那页写完——这条规矩是几十个 agent 同时写一本书还不露缝的前提。`check_page_tex.py` 负责守它。
1. **切块**。在顶层块边界切，绝不切进定理、表格、独立公式内部。块保留行号，后面所有引用才查得回去。
2. **抽取**。4–6 个块拼一个批次提示词，一个 agent 一个批次，输出格式固定。然后是门禁：四段齐不齐、代码跑不跑、有没有重复指令。
3. **扩充**。先量出书里哪些能力格覆盖得差，再按格规划，一个 agent 认领一族。合并时按指令相似度去重，代码产出能比较的（矩阵、向量、计数表）再按输出指纹去重。
4. **划分与审计**。按能力格分层切 train/test，教科书原题只进训练集，最后把结构、溯源、代码、泄漏全部重跑一遍。

详细步骤在 `SKILL.md`，每一步背后的坑在 `references/` 里。

## 先跑自测

```bash
python scripts/selftest.py        # 约 20 秒，在演示书上跑完整链路
```

它只有在链路最后是 `verdict: PASS`、并且三份故意做坏的输入都被拒绝时才返回 0（缺验证段的样本、环境没闭合的页面、换了说法但输出相同的重复样本）。改脚本之前之后都建议先跑它。

## 用在真书上

```bash
# 0. 先看清楚再动手
python scripts/pdf_pages.py info --pdf book.pdf --json _work/pdf_info.json
python scripts/pdf_pages.py png  --pdf book.pdf --pages 1-120 --out-dir _work/pages --dpi 300
python scripts/pdf_pages.py shards --pdf book.pdf --span 20 --out-dir _work/shards

# 1. 转写（子 agent 按 shard 分工，契约见 templates/SPEC_page_transcription.md）
python scripts/check_page_tex.py --src _work/tex --report _work/pages_report.json

# 2. 切块 + 抽取
python scripts/chunk_tex.py --src tex_output --book mybook --namespace mybook \
    --order prefix,chapter01,chapter02 --out _work/chunks.json
python scripts/extract_batches.py --chunks _work/chunks.json --out-dir _work/batches \
    --spec templates/EXTRACT_SPEC.md --per-batch 6
python scripts/validate_entries.py --input _work/raw/*.jsonl --out _work/core.jsonl \
    --lang zh --no-rag --run

# 3. 给抽出来的样本挂元数据（扩充规划要读这些标签）
python scripts/add_meta.py --input _work/core.jsonl --out _work/core_meta.jsonl \
    --chunks _work/chunks.json --book mybook --namespace mybook --src tex_output --split train

# 4. 规划、生成、合并
python scripts/expand_plan.py --core _work/core_meta.jsonl --chunks _work/chunks.json \
    --dims example_type,construction --out-dir _work/expand
python scripts/dedupe_merge.py --core _work/core_meta.jsonl --extra _work/expand/*.jsonl \
    --out _work/merged.jsonl --run --lang zh

# 5. 划分，再对最终文件补元数据和检索段，最后审计
python scripts/make_split.py --input _work/merged.jsonl --out-dir _work
python scripts/add_meta.py --input _work/train.jsonl --out _work/train_meta.jsonl \
    --chunks _work/chunks.json --book mybook --namespace mybook --src tex_output --split train
python scripts/add_meta.py --input _work/test.jsonl --out _work/test_meta.jsonl \
    --chunks _work/chunks.json --book mybook --namespace mybook --src tex_output --split test
python scripts/add_rag.py --input _work/train_meta.jsonl --out _work/train_rag.jsonl --lang zh
python scripts/add_rag.py --input _work/test_meta.jsonl --out _work/test_rag.jsonl --lang zh
python scripts/verify_dataset.py --train _work/train_rag.jsonl --test _work/test_rag.jsonl \
    --chunks _work/chunks.json --report _work/audit.json
```

元数据故意挂两次：一次给抽出来的集合，让规划器能读标签；一次给最终的 train/test，让扩充生成的样本和书里原题字段一致。

## 三次真实运行

| 书 | 转写 | 抽出 | 扩充后 | 训练 / 测试 | 门禁抓到的问题 |
| --- | --- | --- | --- | --- | --- |
| 正交表（345 页） | 14 个 `.tex`，编译干净 | 182 | 1455 | 1206 / 249 | 三处跨页接缝缺陷、一张表丢 40 个单元格、一条只在 Hadamard 矩阵规范形下成立的假定理 |
| 均匀设计（293 页） | 9 个 `.tex`，编译干净 | 79 | 243 | 210 / 33 | 15 处原书勘误、9 条重复输出、一张错行表 |
| 演示书（2 章） | 2 章 | 4 | 2 | 5 / 1 | "任意删列"假定理的反例、换了说法的重复样本 |

前两本各花了两天左右，时间基本都花在等 writer 上。成本是 agent token，不是算力——300 页的书按几千次子 agent 调用预留。

## 会踩的坑

- **PDF 的文本层会骗人。** 有一本书正文抽取得很干净，公式却全是乱码。`pdf_pages.py info` 能探出来，但要不要从图片重读，得自己判断。
- **接缝最容易出事。** 最后进书里的三个 bug 有两个是表格跨页、下一页的 writer 另起了一张表。
- **通过的门禁可能是空过的。** 有条样本"验证"了一条定理，其实只测了它恰好成立的那一个情形。现在每条构造类样本都必须带一个必须失败的反例。
- **行号会漂。** 抽取之后重新拼装 LaTeX，存的区间就失效了。`add_meta.py --src` 会拿块文本回查源文件，对不上就不写，而不是默默存错引用。
- **两本书进一个数据集一定会撞名**，`--namespace` 得在入口就加上；事后再补是给所有文件和数据 id 改名。

## 环境要求

Python 3.9+，只用标准库。渲染页面要 `pdftoppm`（poppler）或 `gs`（ghostscript），探测文本层要 `pdftotext`。工具链不 import numpy，示例代码需要什么解释器就用 `--python` 指过去。在 Windows 上开发，也在 Linux 上跑过。

## 仓库结构

| 路径 | 内容 |
| --- | --- |
| `SKILL.md` | skill 主体：阶段、命令、约束、期刊适配 |
| `references/` | 方法详解，从 `01-pipeline.md` 读起 |
| `scripts/` | 工具链：切块、门禁、规划、合并、划分、RAG 重写、审计、自测 |
| `templates/` | 给 writer / extractor / reviewer 的提示词 |
| `examples/demo_book/` | 一本原创小书，6 条已校验样本和生成它们的命令 |

除了这份说明，如果只读一个文件，读 `references/01-pipeline.md`，六个阶段带命令和预期输出走一遍。`references/09-failure-modes.md` 是那种"其他都丢了也要留着"的文档。

## 许可

MIT。`examples/demo_book/` 里的演示书是为这个仓库原创写的，可以随便用、随便改。
