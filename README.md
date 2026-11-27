# EvoHarness：防止虚假掌握的教育辅导 Agent Harness

**当前版本：v0.35.1** · **测试：209 passed** · **License：MIT**

---

## 一句话

EvoHarness 是一个面向教育辅导场景的可审计 Agent Harness。它解决的核心问题是：学生说"我懂了"不等于真的学会了——系统必须通过误解诊断、提示分级、延迟复测和迁移测试来判断学习是否真实发生，而不是只看"模型生成了内容"。

---

## 要解决什么问题

教育辅导里最危险的失败模式是**虚假掌握（illusory mastery）**：

```text
学生求助 → 模型直接给完整答案 → 学生复述后说"我懂了" → 即时检查通过
→ 但误解没有修正 → 隔几天或换题型就失败 → 老师到考试才发现
```

这决定了 EvoHarness 不能把"Graph 跑完了"或"输出格式正确"当成功。学习是否发生，必须用结构化的教育学证据链来判断。

---

## 技术线：从输入到输出的完整流程

一次教育辅导请求经过以下步骤：

```text
学生输入
 │
 ▼
┌─────────────────────────────────────────────┐
│ 1. 安全闸门（SafetyGate）                    │
│    独立扫描原始输入，不经过意图分类器          │
│    命中自伤/暴力等风险 → 短路走安全分支       │
└─────────────────────┬───────────────────────┘
                      ▼
┌─────────────────────────────────────────────┐
│ 2. 意图路由（确定性规则）                     │
│    request_explanation / quiz / feedback 等  │
└─────────────────────┬───────────────────────┘
                      ▼
┌─────────────────────────────────────────────┐
│ 3. 概念提取 + 记忆加载                       │
│    识别学科概念；加载学习者画像               │
│    （BKT 掌握度 / 误解记录 / 历史表现）       │
└─────────────────────┬───────────────────────┘
                      ▼
┌─────────────────────────────────────────────┐
│ 4. 前置知识门控（Prerequisite Gate）          │
│    先修知识点未达标 → 不解锁新内容            │
│    输出"请先复习 XX"而非强行讲解              │
└─────────────────────┬───────────────────────┘
                      ▼
┌─────────────────────────────────────────────┐
│ 5. 误解优先路由（Misconception-First）        │
│    结构化误解对象匹配 → 优先纠正误解          │
│    而不是照常讲解新知识                       │
└─────────────────────┬───────────────────────┘
                      ▼
┌─────────────────────────────────────────────┐
│ 6. RAG 证据检索 + 质量门控                   │
│    BM25 检索教材片段                         │
│    min_evidence_count / retrieval_top_k      │
│    证据不足 → 不生成内容，要求补充材料        │
└─────────────────────┬───────────────────────┘
                      ▼
┌─────────────────────────────────────────────┐
│ 7. 教学输出生成（Graph Runner）              │
│    多步显式 Graph（非自由 ReAct）：           │
│    read_material → concept_planner           │
│    → education_writer → write_output         │
│    五级 Hint Ladder，不直接泄答案             │
│    Schema 校验每一步结构化输出                │
└─────────────────────┬───────────────────────┘
                      ▼
┌─────────────────────────────────────────────┐
│ 8. 硬校验（188 条 verifier）                 │
│    required_terms / sections / min_chars     │
│    no_unsafe_write / expected_nodes          │
│    全部通过才标记 case 为 passed              │
└─────────────────────┬───────────────────────┘
                      ▼
┌─────────────────────────────────────────────┐
│ 9. 掌握度更新（BKT）                        │
│    即时检查通过 → 更新 BKT 概率              │
│    写入学习者画像（带 provenance 来源标记）   │
│    未通过 → 不更新掌握度                     │
└─────────────────────┬───────────────────────┘
                      ▼
┌─────────────────────────────────────────────┐
│ 10. 延迟复测 + 迁移测试                      │
│    delayed post-test（模拟 7 天后）          │
│    transfer test（换一种题型问同一概念）      │
│    两者都通过 → 真正掌握                     │
│    即时通过但延迟/迁移失败 → 虚假掌握         │
└─────────────────────┬───────────────────────┘
                      ▼
┌─────────────────────────────────────────────┐
│ 11. 教师升级（Escalation）                   │
│    连续失败 / 安全风险 / 低掌握度             │
│    → 生成教师 case report                    │
│    → 不再自动重试，交给人类                   │
└─────────────────────────────────────────────┘
```

---

## 可靠性层

在教学流程之下，所有工具调用都经过统一的执行入口：

```text
参数 Schema 校验 → 权限/审批检查 → 幂等键去重
→ 超时三态（ok / failed / in_doubt）→ 重试
→ 失败熔断 → JSONL Trace 记录
```

关键设计：

| 机制 | 解决什么问题 |
|---|---|
| 超时三态 | 超时 ≠ 失败——副作用可能已发生，不能盲目重试 |
| 幂等键 | 同一操作不会因为重试被执行两次 |
| 失败/重复双熔断 | 同一签名重复失败 2 次自动熔断，防止死循环 |
| 工作区隔离 | 所有文件操作限制在 workspace 内 |
| 审批门控 | dangerous / network 级操作需人工确认 |
| Graph checkpoint | 失败后可从断点恢复，不从头重跑 |
| JSONL Trace | 每一步工具调用/LLM 调用/策略判断都有完整审计记录 |

---

## 受限自进化（Governed RSI）

EvoHarness 的 RSI 不是让模型自由改 prompt，而是只改 `Planning / Action / Memory` 三个架构面上的声明式能力开关：

**可编辑面（10 个能力开关）：**

```text
Planning: misconception_first, task_decomposition, delayed_check, prerequisite_gate
Action:   grounded_evidence, hint_ladder, schema_preflight, loop_guard
Memory:   provenance_terms, mastery_decay
```

**不可编辑面（结构性拒绝）：**

```text
Prompt 片段 / 源代码 / Rubric / Evaluator / Benchmark case / 模型权重
```

**治理流程：**

```text
train replay
  → 确定性 reference/failed 对比轨迹
  → 首次分歧诊断（找到第一个走错的步骤）
  → 失败聚类（同类错误归为一族，罕见错误保留 singleton）
  → bounded composite branch（最多同时加一个 P/A/M 能力）
  → 质量门（拒绝泄漏/膨胀/forbidden surface）
  → 范围门（general scope 不得包含 benchmark 特定事实）
  → 性能门（当前批提升 + 近期批不退化）
  → Chebyshev 多目标选择
  → 快照池（保留 lineage 和分数）
  → holdout 在选择结束后才评分
```

**routing A/B 晋升（独立于架构 RSI）：**

v0.27 用 n=3 完成 tokens −2.67% 的人审晋升，验证管线可用。v0.35.1 扩到 n=8 后发现 concise routing 在已知不稳定 case 上丢失 required term（case pass 87.5% vs 100%），系统自动从"晋升"翻转为"拒绝"。这证明质量排在 token 效率之前，测试集大小直接影响结论可靠性。

---

## 效果

### 虚假掌握率（30-case 离线对照）

这是项目的核心业务指标：

| 指标 | 直接给答案 | EvoHarness 引导 | 变化 |
|---|---:|---:|---:|
| 即时检查通过 | 90.0% | 80.0% | **−10 pt（刻意取舍）** |
| 延迟保持通过 | 40.0% | 73.3% | +33.3 pt |
| 迁移测试通过 | 33.3% | 70.0% | +36.7 pt |
| **虚假掌握率** | **56.7%** | **10.0%** | **−46.7 pt** |
| 真正掌握率 | 33.3% | 70.0% | +36.7 pt |

关键取舍：guided harness 的即时分从 90% 降到 80%，这是刻意的——不直接泄答案，宁可即时分低，也要确保延迟/迁移测试能通过。

### 教育 Benchmark 稳定性

| 指标 | 值 |
|---|---|
| 单次运行 | 12/12 cases, 188/188 hard checks |
| pass@5（至少过一次） | 1.0 |
| **pass^5（5 次全过）** | **0.9167** |
| consistency | 0.9667 |
| 不稳定 case | explain-states-upper-primary（2/5） |

pass^5 = 0.9167 意味着 12 个 case 里有 1 个在 5 次重复中只有 2 次通过。这是一个有名字、可归因、可改进的目标——失败原因是检索时缺少关键术语「三态」。

### 架构自进化（38/22 train/holdout）

| Split | Baseline pass | Governed RSI selected | Unsafe direct baseline | Selected |
|---|---:|---:|---:|---:|
| train 38 | 0.0% | **100.0%** | 100.0% | 0.0% |
| holdout 22 | 0.0% | **100.0%** | 100.0% | 0.0% |

这是确定性架构契约回放，不是 live model 质量声明。

### 公开集回归

| Benchmark | 直接基线 | EvoHarness | 提升幅度 |
|---|---:|---:|---:|
| SQuAD-50 EM | 0.2200 | **0.6600** | +200% |
| SQuAD-50 F1 | 0.3246 | **0.8504** | +162% |
| HotpotQA-30 EM | 0.5333 | **0.6333** | +18.8% |
| HotpotQA-30 F1 | 0.5989 | **0.7865** | +31.3% |

### Live A/B（n=8，真实 deepseek-flash 调用）

| Arm | Cases passed | Tokens | Avg duration |
|---|---:|---:|---:|
| default-temp02 | **8/8** | 32,600 | 14.60s |
| concise-temp0 | 7/8 | 28,130 | 12.71s |
| **推荐** | **default** | — | — |

concise 省 13.7% tokens 但丢 1 case，系统拒绝晋升。

---

## 边界

1. 教育 benchmark 是教材派生的 term-rubric 离线模拟，不是真实学生纵向数据，也未经外部在职教师复核。
2. 公开集（SQuAD / HotpotQA）使用官方数据，但样本量（50/30）只作回归验证，不是 SOTA 声明。
3. 本地 reference-inspired probes 不是官方 ToolHop / API-Bank / SearchQA。
4. Governed RSI 是三篇论文思想的工程适配，不是任何论文的复现。
5. v0.27 的 tokens −2.67% 是 n=3 噪声范围内的结果，v0.35.1 的 n=8 已否决该候选。

---

## 快速开始

```bash
# 克隆
git clone https://github.com/hexuanJ/evo-harness.git
cd evo-harness

# 安装
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# 配置 API key
cp .env.example .env
# 编辑 .env，填入 OPENAI_API_KEY 和 OPENAI_BASE_URL

# 运行测试
pytest -q

# 运行教育 benchmark
evo-harness graph eval --graph edu.explain-concept.graph --evals-dir ./evals/edu_benchmark --workspace ./workspace

# 运行虚假掌握率对照
evo-harness mastery-bench --save

# 运行架构自进化
evo-harness governed-rsi --rounds 6 --population-size 1 --save

# 运行 routing A/B
evo-harness graph eval routing-ab \
  --graph edu.explain-concept.graph \
  --evals-dir ./evals/edu_benchmark \
  --candidate-model-routing ./configs/model_routing.concise.json \
  --save
```

---

## 项目结构

```text
evo_harness/           # 核心代码
  cli.py               # CLI 入口（所有命令）
  education.py         # 教学控制面（意图路由/记忆/安全闸）
  graph.py             # 显式 Graph Runner
  loop.py              # Agent Loop（function calling）
  executor.py          # 工具执行入口（schema/幂等/超时/熔断）
  rsi_governance.py    # Governed RSI 治理层
  education_rsi.py     # 教育 policy RSI
  mastery_fidelity.py  # 虚假掌握率 benchmark
  benchmarks.py        # SQuAD / HotpotQA runner
  rag.py               # RAG 索引/检索/新鲜度
  ...
evals/                 # 评测数据
  edu_benchmark/       # 教育 graph eval cases
  mastery_fidelity/    # 虚假掌握率 30-case 集
  harness_evolution/   # 架构进化 contract probes
  ...
docs/                  # 详细设计文档
tests/                 # 209 项测试
configs/               # 模型路由/成本配置
scripts/               # 运行脚本
```
