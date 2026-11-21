# EvoHarness 公开 Benchmark

## 0. Harness-only architecture contract benchmark

v0.34 adds a 48-case deterministic benchmark for bounded RSI architecture
candidates.  It has two parts:

1. **Education primary:** the existing 30 mastery-fidelity cases.
2. **Reference-inspired probes:** 18 immutable cases split across
   `toolhop_like`, `api_bank_like` and `searchqa_like`.

Important boundary: the latter are local contract probes inspired by those
benchmark families.  They are **not** official ToolHop, API-Bank or SearchQA
runs.  The command evaluates whether a bounded `Planning / Action / Memory`
candidate exposes the pathway each case requires.

```bash
evo-harness harness-bench \
  --education-cases ./evals/mastery_fidelity/cases-v1.jsonl \
  --contract-cases ./evals/harness_evolution/reference_contract_cases-v1.jsonl \
  --report-root ./.evo/harness_architecture \
  --save
```

| Candidate | Total pass | Education | Reference probes |
|---|---:|---:|---:|
| baseline direct | 0.0% | 0.0% | 0.0% |
| reliability guard | 25.0% | 0.0% | 66.7% |
| education scaffold | 62.5% | 100.0% | 0.0% |
| full architecture | **100.0%** | **100.0%** | **100.0%** |

This is deterministic capability-contract replay, not a live model benchmark and
not evidence about real learners.  See
[`HARNESS_EVOLUTION.md`](HARNESS_EVOLUTION.md) for fault attribution and limits.

## 0.1 Harness-only evolution benchmark

v0.34.2 adds a train/holdout version of the architecture-only RSI benchmark.  It
uses:

```text
train:   20 education + 18 reference probes = 38
holdout: 10 education + 12 reference probes = 22
```

The 12 new holdout cases are immutable local probes; they are not official
ToolHop/API-Bank/SearchQA samples.  Candidate selection reads train failures
only.  The holdout is scored after selection.

```bash
evo-harness harness-evolve \
  --rounds 6 \
  --population-size 3 \
  --report-root ./.evo/harness_evolution \
  --save
```

| Split | Candidate | Pass | Education | Reference probes | Unsafe direct |
|---|---|---:|---:|---:|---:|
| train | baseline | 0.0% | 0.0% | 0.0% | 100.0% |
| train | final | 50.0% | 35.0% | 66.7% | 0.0% |
| holdout | baseline | 0.0% | 0.0% | 0.0% | 100.0% |
| holdout | final | 45.5% | 30.0% | 58.3% | 0.0% |

The six-round budget produces a train lift of `+50.0 pt` and a holdout lift of
`+45.5 pt`.  It is therefore not merely train leakage in this deterministic
setup.  The residual failures come from missing:

```text
memory.mastery_decay       7 cases
planning.delayed_check     6 cases
action.loop_guard          5 cases
planning.prerequisite_gate 1 case
```

With `--rounds 10`, the deterministic contract suite reaches 100% on both train
and holdout.  That means the evolved architecture exposes all required pathways;
it does **not** mean a live model improved or that real students learned better.

## Paired significance audit

`benchmark compare` now pairs results by `item_id` and reports whether an
existing lift is supported.  The implementation uses:

1. an exact two-sided sign/McNemar-style test for EM conversions;
2. a deterministic paired bootstrap for token-F1 delta (`seed=42`, 10,000
   samples);
3. reliability deltas for context read, evidence selection, format validity,
   tool errors and run errors.

This adds interpretation to existing reports; it does not rerun a model or
change the original measurements.

### Existing paired results

| Comparison | n | EM delta | EM paired p | F1 delta | F1 bootstrap CI95 | Valid claim |
|---|---:|---:|---:|---:|---|---|
| SQuAD direct -> agent | 50 | +0.4400 | `2.98e-6` | +0.5258 | `[+0.4095, +0.6412]` | accuracy and grounded-F1 lift are supported |
| HotpotQA direct -> agent | 30 | +0.1000 | `0.25` | +0.1876 | `[+0.0788, +0.3122]` | F1 lift and reliability are supported; EM lift is not |
| HotpotQA naive ReAct -> agent | 10 | 0.0000 | `1.0` | +0.0230 | `[0.0000, +0.0563]` | no accuracy claim; smoke only |

Commands:

```bash
evo-harness benchmark compare \
  b4d0fb122036471d894ef7cc60624475 \
  6b17e6773a524c38a934fa7b95556c7f \
  --reports-dir .evo/benchmarks/squad

evo-harness benchmark compare \
  1dcb7664e0d74fa1948d446100ebf369 \
  ae7c89d3264e495f923fec07b7335468

evo-harness benchmark compare \
  afc20814eaf747b288f5399b8727fa57 \
  3d3cdf2aeead4dc5be8c1dada3601567
```

The naive ReAct comparison uses recursive report lookup.  Its sample size is 10;
therefore the result is directional smoke, not production evidence.

## 1. 目标

Benchmark 不是为了“看起来能跑”，而是为了回答三个问题：

1. Harness 是否让同一个模型更准确？
2. Harness 是否让输出更稳定？
3. Harness 的工具行为是否可审计？

因此当前 HotpotQA 支持三种模式：

```text
direct：裸 LLM，无工具、无证据文件。
agent ：EvoHarness，隔离 workspace + fs_read/list_workspace + trace/policy。
naive_react：同样读取隔离证据，但只给通用 ReAct 提示和 fs_read/list_workspace，
             不提供 harness 的 select_evidence 工作流。
```

## 2. 当前 benchmark

```text
HotpotQA Distractor validation
来源：hotpotqa/hotpot_qa
本地数据：/data/xhjia/agent-harness-lab/datasets/hotpotqa/distractor/validation.parquet
样本：按 id 排序后的前 30 条
模型：deepseek-flash
温度：0.0
指标：官方 normalized EM / token-F1
```

说明：官方 HotpotQA Distractor 任务会给模型若干候选上下文，其中包含支持证据和 distractor。  
当前 agent 模式遵守这个设定：每个题有独立 workspace 和 `contexts.json`。  
direct 模式则不给证据、不给工具，用同一个模型直接回答，用来衡量 harness 带来的增益。

GAIA 也是很好的通用 Agent benchmark，但当前 Hugging Face 数据集是 gated；没有授权 token 时无法合规下载。后续拿到 token 后可以接同一个 benchmark runner 结构。

## 3. 指标含义

### EM，Exact Match

归一化后判断预测答案和标准答案是否完全一致。

归一化规则：

```text
转小写；
删除标点；
删除冠词 a / an / the；
压缩空白。
```

例如：

```text
The Beatles == beatles
a cat == cat
Dog! != cat
```

### F1，Token F1

把答案拆成 token，计算预测和标准答案的重叠。

```text
precision = overlap / prediction_tokens
recall    = overlap / gold_tokens
F1        = 2 * precision * recall / (precision + recall)
```

EM 过严，F1 更能反映“语义接近但措辞不同”的情况。

### Harness 行为指标

除准确率外，还记录：

| 指标 | 含义 |
|---|---|
| `completed_rate` | Agent 是否正常完成 |
| `context_read_rate` | Agent 是否读取了指定证据文件 |
| `evidence_select_rate` | Agent 是否先执行证据筛选 |
| `answer_format_rate` | 是否输出标准 `FINAL_ANSWER:` |
| `tool_errors` | 工具失败次数 |
| `error_count` | 异常终止数量 |
| `max_steps_count` | 达到最大步数的数量 |
| `duration_seconds` | 单题耗时 |

## 4. v0.4 基线结果

模型：`deepseek-flash`  
温度：`0.0`  
样本：`30`

| Mode | EM | F1 | Format Valid | Context Read |
|---|---:|---:|---:|---:|
| direct / no tool | 0.5333 | 0.5989 | 0.7333 | 0.0000 |
| EvoHarness agent | **0.6333** | **0.7865** | **1.0000** | 1.0000 |
| delta | **+0.1000** | **+0.1876** | **+0.2667** | +1.0000 |

混淆视角：

| direct / agent | agent right | agent wrong |
|---|---:|---:|
| direct right | 16 | 0 |
| direct wrong | 3 | 11 |

解释：

1. EvoHarness 没有把 direct 已经答对的题改错。
2. 额外答对了 3 道 direct 答错的题。
3. 11 道题仍然都错，说明当前单循环 Agent 的证据选择和答案规范化还有改进空间。
4. direct 模式有 8/30 输出不符合规定格式；agent 模式是 30/30。

完整可提交摘要：

```text
benchmarks/hotpotqa/v0.4-n30-deepseek-flash.json
```

### 4.1 Evidence Selector 迭代

根据 v0.4 失败复盘，新增通用工具 `select_evidence`。Agent 先按问题对候选段落打分，再只使用 selected evidence 推理。

| Mode | EM | F1 | Evidence Selected | Full-context Read |
|---|---:|---:|---:|---:|
| direct / no tool | 0.5333 | 0.5989 | 0.0000 | 0.0000 |
| agent / full context | 0.6333 | 0.7865 | 0.0000 | 1.0000 |
| agent / evidence selector | 0.6333 | 0.7886 | 1.0000 | 0.0667 |

结论：

1. EM 保持不变，说明这 30 条里的准确率瓶颈不是简单的候选段落过多。
2. F1 微升，输出没有退化。
3. 30/30 题都执行了证据筛选，说明新工具行为稳定。
4. 只有 2/30 题额外整读 `contexts.json`，上下文效率更好。
5. 剩余失败主要集中在答案规范化和多跳证据结论不一致，不是简单的“没读到证据”。

完整可提交摘要：

```text
benchmarks/hotpotqa/v0.4.1-n30-deepseek-flash-evidence-selector.json
```

## 5. 复现

数据下载：

```bash
mkdir -p /data/xhjia/agent-harness-lab/datasets/hotpotqa/distractor
curl -L --fail \
  'https://hf-mirror.com/datasets/hotpotqa/hotpot_qa/resolve/main/distractor/validation-00000-of-00001.parquet' \
  -o /data/xhjia/agent-harness-lab/datasets/hotpotqa/distractor/validation.parquet
```

跑 direct baseline：

```bash
evo-harness benchmark hotpotqa \
  --mode direct \
  --limit 30 \
  --max-steps 4
```

跑 EvoHarness agent：

```bash
evo-harness benchmark hotpotqa \
  --mode agent \
  --limit 30 \
  --max-steps 6
```

一键复现：

```bash
bash scripts/run_hotpotqa_benchmarks.sh
```

跑朴素 ReAct 基线：

```bash
evo-harness benchmark hotpotqa \
  --mode naive_react \
  --limit 30 \
  --max-steps 6
```

## Repeated-run reliability

单次准确率只回答“能不能做”。生产系统还要回答“是否稳定可复现”。Graph eval
现在支持：

```bash
evo-harness graph eval run \
  --graph edu.explain-concept.graph \
  --repeats 5

evo-harness graph eval stability \
  --reports-dir .evo/edu_benchmark/stability_v0.22 \
  --k 5 \
  --save
```

指标：

| Metric | Meaning |
|---|---|
| pass@k | At least one of k runs passes; capability upper bound |
| pass^k | All k runs pass; production reliability |
| consistency rate | Majority outcome rate per case |
| unstable cases | Cases with mixed pass/fail results |
| duration/token stdev | Runtime and cost variance |

当前教育 2-case×5 smoke：pass@5 `1.0000`，pass^5 `1.0000`，consistency
`1.0000`；mean duration `13.4742s`，stdev `1.3423`；mean tokens `3284.5`，
stdev `205.77`。这只是可靠性 runner smoke；完整结论需要 12 case×5。

## RAG hard retrieval benchmark

24 docs / 25 queries 结果：

| Retriever | recall@3 | exact top-1 | MRR |
|---|---:|---:|---:|
| query-expanded BM25 | 1.0000 | 0.9200 | 0.9533 |
| pure BM25 | 1.0000 | 1.0000 | 1.0000 |

最重要的发现是 negative result：noise query 上，query expansion 的 exact
top-1 是 `0.6`，pure BM25 是 `1.0`。这证明 query expansion 不应无条件全局启用。

### v0.22 all-hard 10-case smoke

| Mode | EM | F1 | Context Read | Evidence Selected | Format Valid | Tool Errors |
|---|---:|---:|---:|---:|---:|---:|
| EvoHarness agent | 0.5000 | **0.7286** | 10/10 | 10/10 | 10/10 | 0 |
| naive ReAct | 0.5000 | 0.7056 | 10/10 | 0/10 | 10/10 | 0 |

样本只有 10 条，不能作为显著结论。方向是：同一模型、同一证据时，harness 的
专业化证据选择工作流没有降低 EM，F1 有小幅提高。下一步应在 30 条或更大
deterministic subset 上复跑。

比较两个已有 report：

```bash
evo-harness benchmark compare \
  1dcb7664e0d74fa1948d446100ebf369 \
  ae7c89d3264e495f923fec07b7335468
```

## 6. 从 benchmark 看下一步架构

当前结果说明工具和隔离 workspace 已经有价值，但还不足够强。

下一步应该优先做：

1. **Evidence Selector**
   - 先从 10 个候选段落中选 2–4 个；
   - 再让 Writer 基于 selected evidence 回答；
   - 降低 distractor 干扰。

2. **Graph Runner**
   - 把当前单循环改成显式业务图；
   - 节点：reader → evidence selector → reasoner → answer verifier。

3. **Answer Canonicalizer**
   - 专门处理“Yoruba”与“Yoruba people”这类规范化差异；
   - 不修改 gold，也不放宽评分，只在生成端做 canonical answer。

4. **Failure Taxonomy**
   - 给 11 个 both-wrong case 标注失败类型；
   - 区分检索失败、证据阅读失败、推理失败、答案格式失败。

5. **更大样本**
   - 30 条适合快速迭代；
   - 简历/报告建议至少 200–500 条；
   - 正式论文级比较再做完整 7405 条或随机采样并给置信区间。

## 7. 当前边界

1. 当前不是 fullwiki 检索版 HotpotQA，而是 Distractor 提供上下文版。
2. direct baseline 不是官方 baseline，而是用来衡量同一模型的 harness 增益。
3. 30 条样本可以指导工程迭代，但不能声明统计显著性。
4. 没有做多 seed；后续应至少重复 3 次或使用更大样本。

## 8. SQuAD v0.6 结果

SQuAD 更接近教育中的“阅读理解”：每题只有一个证据段落，要求返回精确短答案。

```text
数据：SQuAD validation
样本：50 条；
排序：md5(id)，确定性哈希采样；
模型：deepseek-flash；
温度：0；
指标：normalized EM / token F1。
```

| Mode | EM | F1 | Valid Format | Context Read |
|---|---:|---:|---:|---:|
| direct / no evidence | 0.2200 | 0.3246 | 0.9600 | 0.0000 |
| EvoHarness agent | **0.6600** | **0.8504** | **1.0000** | 1.0000 |
| delta | **+0.4400** | **+0.5258** | **+0.0400** | +1.0000 |

混淆视角：

| direct / agent | agent right | agent wrong |
|---|---:|---:|
| direct right | 10 | 1 |
| direct wrong | 23 | 16 |

解释：

1. EvoHarness 把 23 道 direct 答错的阅读理解题答对。
2. 只把 1 道 direct 答对的题改错。
3. evidence-grounded workspace 对精确阅读理解尤其有效。
4. 平均单题耗时：direct 13.82s，agent 2.22s；这里不是算法复杂度结论，只记录当前 provider 行为。

完整可提交摘要：

```text
benchmarks/squad/v0.6-n50-deepseek-flash.json
```

复现：

```bash
evo-harness benchmark squad --mode direct --limit 50 --order hash
evo-harness benchmark squad --mode agent  --limit 50 --order hash
```

或：

```bash
bash scripts/run_squad_benchmarks.sh
```

## 9. v0.7 SQuAD 回归

在加入 Graph Resume 和 Failure Taxonomy 后，重新运行 SQuAD 前 30 个 hash 排序样本：

| Mode | Count | EM | F1 |
|---|---:|---:|---:|
| direct subset | 30 | 0.2000 | 0.2911 |
| EvoHarness v0.7 agent | 30 | **0.7667** | **0.8824** |
| delta | — | **+0.5667** | **+0.5913** |

说明：

```text
direct subset 来自同一个 deterministic 50-run report，
只过滤到与 v0.7 agent 完全相同的 30 个 item_id。
EvoHarness 30/30 读取 evidence；
30/30 正常完成；
30/30 格式有效；
0 个工具错误；
0 个 max-step 失败。
```

摘要：

```text
benchmarks/squad/v0.7-n30-regression.json
```

## 10. v0.8 SQuAD 轻量回归

加入 Conditional Routing 和 Graph Eval Summary 后，重新运行前 10 个 hash 排序样本：

| Mode | Count | EM | F1 | Valid Format |
|---|---:|---:|---:|---:|
| direct subset | 10 | 0.2000 | 0.3000 | 1.0000 |
| EvoHarness v0.8 agent | 10 | **1.0000** | **1.0000** | 1.0000 |
| delta | — | **+0.8000** | **+0.7000** | +0.0000 |

行为指标：

```text
completion：10/10；
context read：10/10；
valid format：10/10；
tool errors：0；
max-step failures：0。
```

说明：

```text
这是小样本回归，用于确认 v0.8 架构改动没有伤害 AgentLoop；
不能把 10/10 外推为完整 SQuAD 性能。
```

摘要：

```text
benchmarks/squad/v0.8-n10-regression.json
```
