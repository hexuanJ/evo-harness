<div align="center">

# EvoHarness

**防虚假掌握的教育辅导 Agent Harness**

[![Tests](https://img.shields.io/badge/tests-209_passed-brightgreen)]()
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)]()
[![License](https://img.shields.io/badge/license-MIT-green)]()
[![Version](https://img.shields.io/badge/version-v0.35.1-orange)]()

</div>

---

## 为什么做这个项目

> **学生说"我懂了"≠ 学会了。**

AI 辅导最危险的失败不是生成一段错误内容，而是这个链条：

| 步骤 | 发生了什么 | 后果 |
|:---:|---|---|
| ① | 学生求助，模型**直接给出完整答案** | 学生不需要思考 |
| ② | 学生复述答案，说"我懂了" | 系统误判为已掌握 |
| ③ | 即时检查通过（因为刚看了答案） | 掌握度被虚高 |
| ④ | 误解没有被修正 | 根因仍在 |
| ⑤ | 隔几天或换题型 → 失败 | 老师到考试才发现 |

这就是**虚假掌握（illusory mastery）**。EvoHarness 的核心判断是：

```text
Graph completed ≠ learned
"我懂了" ≠ learned
只有 delayed retention + transfer 证据才能支持 mastery
```

---

## 整体架构

```text
                    ┌──────────────────┐
                    │   学生输入        │
                    └────────┬─────────┘
                             │
              ┌──────────────▼──────────────┐
              │    SafetyGate 安全短路       │  ← 独立于意图分类
              │    自伤/暴力 → 安全分支      │
              └──────────────┬──────────────┘
                             │
              ┌──────────────▼──────────────┐
              │    意图路由（确定性规则）     │
              │    讲解 / 练习 / 反馈 / 安全  │
              └──────────────┬──────────────┘
                             │
         ┌───────────────────▼───────────────────┐
         │         记忆层（Learner Memory）        │
         │  BKT 掌握度 · 误解记录 · 来源标记       │
         └───────────────────┬───────────────────┘
                             │
              ┌──────────────▼──────────────┐
              │    前置知识门控               │  ← 先修不达标不解锁
              │    误解优先路由               │  ← 有误解先纠错
              └──────────────┬──────────────┘
                             │
              ┌──────────────▼──────────────┐
              │    RAG 混合检索 + 质量门     │  ← BM25 + bigram TF-IDF
              │    RRF 融合 · top_k · min   │    证据不足不生成
              └──────────────┬──────────────┘
                             │
    ┌────────────────────────▼────────────────────────┐
    │           Graph Runner（显式多步流程）            │
    │                                                  │
    │  read_material → concept_planner                │
    │       → education_writer → write_output         │
    │                                                  │
    │  五级 Hint Ladder（不直接泄答案）                 │
    │  Schema 校验（每一步结构化输出）                  │
    └────────────────────────┬────────────────────────┘
                             │
    ┌────────────────────────▼────────────────────────┐
    │              硬校验（188 条 verifier）            │
    │    required_terms · sections · no_unsafe_write  │
    └────────────────────────┬────────────────────────┘
                             │
         ┌───────────────────▼───────────────────┐
         │           掌握度更新（BKT）             │
         │     即时通过 → 更新概率                 │
         │     延迟/迁移通过 → 真正掌握            │
         │     延迟/迁移失败 → 虚假掌握            │
         └───────────────────┬───────────────────┘
                             │
              ┌──────────────▼──────────────┐
              │    教师升级（Escalation）    │  ← 连续失败交给人类
              └─────────────────────────────┘
```

---

## 模块详解

### 🔒 工具执行层（Executor）

所有工具调用走同一个入口，没有第二条绕过路径：

| 机制 | 解决什么 |
|---|---|
| Schema 校验 | 参数格式错误在执行前拦截 |
| 幂等键去重 | 重试不会导致同一操作执行两次 |
| 超时三态 | `ok` / `failed` / `in_doubt`——超时 ≠ 失败，副作用可能已发生 |
| 失败熔断 | 同签名重复失败 2 次 → 自动熔断 |
| 工作区隔离 | 文件操作限制在 workspace 内 |
| 审批门控 | dangerous / network 级操作需人工确认 |
| JSONL Trace | 每步调用有完整审计记录 |

### 🧠 记忆层（Learner Memory）

| 组件 | 功能 |
|---|---|
| BKT 掌握度 | 贝叶斯知识追踪，解释"这次为什么变了" |
| 误解记录 | 结构化误解对象，不是字符串匹配 |
| 来源标记 | 学生说过的 vs 教材说的，不混淆 |
| 掌握度衰减 | 时间推移自动降低，符合遗忘曲线 |

### 📚 教学层（Pedagogy）

| 机制 | 教学原理 |
|---|---|
| 五级 Hint Ladder | 从"只指方向"到"给完整答案"，逐步释放 |
| 前置知识门控 | 先修不达标 → 不解锁新内容 |
| 误解优先路由 | 有误解 → 先纠错，而不是照常讲新课 |
| Socratic Mode | 一次只问一个引导性问题 |
| 延迟复测 | 模拟 7 天后再测同一概念 |
| 迁移测试 | 换一种题型问同一知识点 |
| Quiz 难度分布 | 按 easy/medium/hard 混合出题 |
| **SkillChain** | 讲解→出题→延迟复测，每步有掌握度门控 |
| **AdaptiveRetention** | SM-2 自适应间隔：掌握好的少测，薄弱的多测 |

### 🛡️ 安全层

| 机制 | 说明 |
|---|---|
| SafetyGate | 独立扫描原始输入，**不经过意图分类器** |
| 短路语义 | 命中风险 → 直接走安全分支，不进入教学流程 |
| 无人审不可逆 | 不可逆操作必须人工审批 |

### 📊 评测层

| Benchmark | 测什么 | 规模 |
|---|---|---|
| Mastery Fidelity | 虚假掌握率（核心业务指标） | 30 cases |
| Graph Eval | 教育输出硬校验 | 12 cases × 188 checks |
| Architecture Replay | 架构能力覆盖 | 38 train + 22 holdout |
| SQuAD / HotpotQA | 通用 QA 回归 | 50 / 30 samples |
| RAG Hard Retrieval | 证据检索质量 | 24 docs |
| pass@5 / pass^5 | 运行稳定性 | 12 × 5 repeats |

---

## 核心创新

### 1. 把"虚假掌握"变成一个可计算的数

```text
虚假掌握率 = 即时检查通过，但延迟保持或迁移测试失败的 case 占比
```

这不是一个模糊的概念，而是一个可以用对照组实验验证的指标。直接给答案的基线是 56.7%，EvoHarness 降到 10%。

### 2. Governed RSI：不是让模型改 prompt，而是只改架构开关

大多数"自进化 agent"的做法是让 LLM 自己改提示词。这有三个风险：答案泄漏、prompt 膨胀、改了评分器自己刷分。

EvoHarness 的 RSI 候选面只有 **10 个声明式架构开关**：

```text
Planning: misconception_first · task_decomposition · delayed_check · prerequisite_gate
Action:   grounded_evidence · hint_ladder · schema_preflight · loop_guard
Memory:   provenance_terms · mastery_decay
```

Prompt、源代码、Rubric、Evaluator、Benchmark case 全部**结构性拒绝**——不是"提示它不要改"，而是候选在进入回放之前就被代码拦截。

### 3. 三层治理闸门（借鉴三篇论文思想的工程适配）

| 闸门 | 来自 | 拒绝什么 |
|---|---|---|
| **质量门** | HarnessEvolve | gold answer 泄漏、few-shot 膨胀、forbidden surface |
| **范围门** | Harmony Harness | `general` scope 包含 benchmark 特定事实 |
| **性能门** | HarnessEvolve | 当前批不提升，或近期批 protected metric 回退 |

### 4. 超时三态：超时 ≠ 失败

```text
ok       → 确定成功
failed   → 确定失败，可以安全重试
in_doubt → 超时，副作用可能已发生，不能盲目重试
```

大多数 agent harness 把超时当作失败来处理，导致已写入的数据被重复写入。EvoHarness 在架构上区分这三种状态。

### 5. 中文 Bigram TF-IDF 重排器

单字符 BM25 在中文教学场景的**主题区分**上只有 50%，瓶颈在排序不在检回（召回已有 80%）。

初版 RRF 融合为**负收益**（召回从 80% 降到 68.6%），已定位为候选池截断丢正确块。改为 **score-level 重排**：BM25 top-10 保召回 → TF-IDF bigram 余弦重排提精度。

| 方法 | top-1 | 召回率 | MRR | 主题区分 |
|---|---:|---:|---:|---:|
| BM25 单字符 | 57.1% | **80.0%** | 69.5% | 50% |
| TF-IDF bigram | 60.0% | 68.6% | 65.2% | 70% |
| **TfidfReranker** | **60.0%** | **80.0%** | **70.5%** | **70%** |

同时构建 **35-case 8 类对抗性 benchmark**，暴露原 25-case benchmark 饱和（100%）下 BM25 实际只有 57%。

### 6. SM-2 风格自适应复测 + SkillChain

固定间隔 5 turns 对所有概念"一视同仁"→ 掌握好的浪费时间，薄弱的不够练。

引入 **SM-2 风格自适应调度**（ease 由当前 BKT mastery 推导，非独立存储，无双计数）。
**200 学习者模拟实验**：

| 指标 | Fixed 5-turn | Adaptive | Delta |
|---|---:|---:|---:|
| 平均复习次数 | 12.0 | **6.1** | **−49%** |
| 第 30 天保持率 | 0.656 | 0.567 | 保留 **86.5%** |
| 每次复习效率 | 0.055 | **0.093** | **+70%** |

配合 **SkillChain**：讲解(gate≥0.60) → 出题(gate≥0.70) → 延迟复测(gate≥0.80)。
10 模拟学习者 benchmark：目标到达率 **90% vs 40%**（chained vs unchained），浪费轮次 **0 vs 7**。

### 7. n=8 A/B 否决了 n=3 的晋升结论

v0.27 用 3 个 case 完成 tokens −2.67% 的人审晋升。v0.35.1 扩到 8 个 case 后发现 concise routing 在已知不稳定 case 上丢失 required term（pass 87.5% vs 100%），系统自动拒绝晋升。

> **结论翻转不是失败——它证明了质量排在 token 效率之前，测试集大小直接影响结论可靠性。**

---

## 效果数据

### 核心指标：虚假掌握率

| 指标 | 直接给答案 | EvoHarness | 变化 |
|---|---:|---:|---|
| 即时检查通过 | 90.0% | 80.0% | <span style="color:red">−10 pt（刻意取舍）</span> |
| 延迟保持通过 | 40.0% | **73.3%** | <span style="color:green">+33.3 pt</span> |
| 迁移测试通过 | 33.3% | **70.0%** | <span style="color:green">+36.7 pt</span> |
| **虚假掌握率** | **56.7%** | **10.0%** | <span style="color:green">**−46.7 pt**</span> |
| 真正掌握率 | 33.3% | **70.0%** | <span style="color:green">+36.7 pt</span> |

<details>
<summary>为什么即时分反而变低了？</summary>

EvoHarness 使用五级 Hint Ladder，不直接给完整答案。学生需要自己推导，所以即时检查可能失败。但这正是教学的意义——即时分低是为了确保延迟/迁移测试能通过，避免虚假掌握。**所有指标都变好的系统更可能是 toy；真实业务的特征是明确取舍。**
</details>

### 运行稳定性（pass@5 / pass^5）

| 指标 | 值 | 含义 |
|---|---:|---|
| 单次通过 | 12/12 (100%) | 一次运行全绿 |
| pass@5 | 1.0 | 每个至少过过一次 |
| **pass^5** | **0.9167** | 11/12 五次全过 |
| 不稳定 case | 1 个（2/5） | 已定位：缺少术语「三态」 |

> 单次 12/12 是一次幸运运行。pass^5 = 0.9167 才是真实可靠性——它给出了一个有名字、可归因的改进目标。

### 公开集回归

| Benchmark | 直接基线 | EvoHarness |
|---|---:|---:|
| SQuAD-50 EM | 0.2200 | **0.6600** |
| SQuAD-50 F1 | 0.3246 | **0.8504** |
| HotpotQA-30 EM | 0.5333 | **0.6333** |
| HotpotQA-30 F1 | 0.5989 | **0.7865** |

### 架构自进化（contract replay）

| Split | Baseline | Governed RSI | Unsafe direct |
|---|---:|---:|---|
| train 38 | 0.0% | **100.0%** | 100% → **0%** |
| holdout 22 | 0.0% | **100.0%** | 100% → **0%** |

---

## 快速开始

```bash
git clone https://github.com/hexuanJ/evo-harness.git
cd evo-harness

python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env
# 编辑 .env → 填入 OPENAI_API_KEY 和 OPENAI_BASE_URL

pytest -q    # 209 tests
```

```bash
# 运行教育 benchmark
evo-harness graph eval \
  --graph edu.explain-concept.graph \
  --evals-dir ./evals/edu_benchmark \
  --workspace ./workspace

# 虚假掌握率对照
evo-harness mastery-bench --save

# 架构自进化
evo-harness governed-rsi --rounds 6 --population-size 1 --save

# Routing A/B
evo-harness graph eval routing-ab \
  --graph edu.explain-concept.graph \
  --evals-dir ./evals/edu_benchmark \
  --candidate-model-routing ./configs/model_routing.concise.json \
  --save
```

---

## 项目结构

```text
evo_harness/
├── cli.py                 # CLI 入口
├── education.py           # 教学控制面（意图/记忆/安全闸）
├── graph.py               # 显式 Graph Runner
├── loop.py                # Agent Loop（function calling）
├── executor.py            # 工具执行入口（幂等/超时/熔断）
├── rsi_governance.py      # Governed RSI 治理层
├── education_rsi.py       # 教育 policy RSI
├── mastery_fidelity.py    # 虚假掌握率 benchmark
├── benchmarks.py          # SQuAD / HotpotQA
├── rag.py                 # RAG 索引/检索
├── safety.py              # SafetyGate
└── ...

evals/                     # 评测数据
├── edu_benchmark/         # 教育 graph eval cases
├── mastery_fidelity/      # 30-case 虚假掌握率集
├── harness_evolution/     # 架构进化 probes
└── rag/                   # RAG retrieval cases

tests/                     # 209 项测试
docs/                      # 设计文档
configs/                   # 模型路由配置
```

---

## License

MIT
