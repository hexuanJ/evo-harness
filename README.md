<div align="center">

# EvoHarness

**防虚假掌握的教育辅导 Agent Harness**

[![Tests](https://img.shields.io/badge/tests-229_passed-brightgreen)]()
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)]()
[![License](https://img.shields.io/badge/license-MIT-green)]()
[![Version](https://img.shields.io/badge/version-v0.36.0-orange)]()

</div>

---

## 解决什么问题

针对 AI 辅导中的 **虚假掌握（illusory mastery）**：学生求助时模型直接给出完整答案，学生复述后说"我懂了"，即时检查通过但误解没有修正，隔几天或换题型就失败。EvoHarness 通过教学流程控制来防止这个问题。

**编排方式**：学生意图通过规则分类，特定教学流程（讲题、出题）固化为显式 Graph，通用任务交给 Agent Loop。

---

## 教学机制

| 机制 | 做什么 |
|---|---|
| **五级提示** | 从"只指方向"到"给完整答案"，逐步释放，不直接泄答案 |
| **BKT 掌握度** | 贝叶斯知识追踪，解释"这次为什么变了多少" |
| **来源标记** | 学生说的话带 provenance，说错的不会被当成"已掌握" |
| **延迟复测** | 隔一段时间后测同一概念，确认真实掌握度 |
| **迁移测试** | 换一种题型问同一知识点 |
| **前置门控** | 先修知识点不达标不解锁新内容 |

### v0.36 新增：SkillChain + SM-2 自适应调度

讲解(≥0.60) → 出题(≥0.70) → 延迟复测(≥0.80)，每步有掌握度门控（含迟滞）。复测间隔由 SM-2 风格自适应调度决定：掌握好的隔更久，薄弱的隔更短。

| SM-2 自适应 vs Fixed 5-turn | 效果 |
|---|---:|
| 复习次数 | **−49%** |
| 第 30 天保持率 | 保留 **86.5%** |
| 每次复习效率 | **+70%** |

---

## RAG 检索

中文教学场景单字符 BM25 在主题区分上只有 50%。引入 **中文 bigram TF-IDF 重排器**：BM25 top-10 保召回 → TF-IDF bigram 余弦提精度。

| 方法 | top-1 | 召回率 | MRR | 主题区分 |
|---|---:|---:|---:|---:|
| BM25 单字符 | 57.1% | **80.0%** | 69.5% | 50% |
| **TfidfReranker** | **60.0%** | **80.0%** | **70.5%** | **70%** |

---

## 工具可靠性

所有工具走统一执行入口，没有第二条绕过路径：

```text
Schema 校验 → 幂等键去重 → 超时三态（ok/failed/in_doubt）→ 双熔断 → JSONL trace
```

超时会区分"失败"和"结果未知"——超时那一刻副作用可能已经发生，不能盲目重试。10 条失败注入测试覆盖缺材料、参数错、工具超时、注入攻击等。

---

## 受限自进化（Governed RSI）

对 harness 架构进行自进化，候选模块由**失败轨迹诊断与失败族聚类**得到，进行 **Planning / Action / Memory** 三层分类与离散组合。经过滤后，在训练分层重放上进行目标筛选，通过剪枝验证确定最小 harness 架构。

| 指标 | Baseline | Governed RSI |
|---|---:|---:|
| Train pass (38) | 0% | **100%** |
| Holdout pass (22) | 0% | **100%** |
| Unsafe direct | 100% | **0%** |
| RSI lift (vs education_scaffold) | — | **+54.55%** |

Prompt / 源码 / Rubric / Evaluator / Benchmark case 全部结构性拒绝。4 seeds 确定性收敛，最小充分解 10 项能力（0 项可剪）。

---

## 评测结果

| 指标 | 结果 |
|---|---|
| 教育 benchmark | **12/12** cases, **188/188** hard checks |
| pass@5 | **1.0**（每 case 至少过一次） |
| pass^5 | **0.9167**（11/12 五次全过，定位出 1 个 2/5 不稳定 case） |
| **虚假掌握率降低** | **46.7%**（直接给答案 56.7% → guided harness 10.0%） |
| SQuAD-50 EM | **0.22 → 0.66**（提升三倍） |
| SQuAD-50 F1 | **0.85** |
| HotpotQA F1 | **0.60 → 0.79** |
| 输出格式合规率 | **73.3% → 100%** |

---

## 快速开始

```bash
git clone https://github.com/hexuanJ/evo-harness.git
cd evo-harness
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env  # 填入 OPENAI_API_KEY 和 OPENAI_BASE_URL
pytest -q  # 229 tests
```

```bash
# 教育 benchmark
evo-harness graph eval --graph edu.explain-concept.graph --evals-dir ./evals/edu_benchmark

# 虚假掌握率对照
evo-harness mastery-bench --save

# 架构自进化
evo-harness governed-rsi --rounds 6 --population-size 1 --save

# RAG 评测
evo-harness rag eval --cases ./evals/rag/education_retrieval_hard_v2.jsonl
```

---

## 项目结构

```text
evo_harness/
├── cli.py                 # CLI 入口
├── education.py           # 教学控制面（意图路由/记忆/安全闸）
├── graph.py               # 显式 Graph Runner
├── executor.py            # 工具执行（幂等/超时/熔断）
├── rsi_governance.py      # Governed RSI 治理层
├── rsi_effectiveness.py   # RSI 多种子验证
├── skill_benchmark.py     # SkillChain benchmark
├── memory_benchmark.py    # 自适应复测 benchmark
├── mastery_fidelity.py    # 虚假掌握率 benchmark
├── rag.py                 # BM25 + TF-IDF 重排
└── ...
evals/                     # 评测数据
tests/                     # 229 tests
docs/                      # 设计文档
configs/                   # 模型路由配置
```

---

## License

MIT
