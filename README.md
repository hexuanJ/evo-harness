<div align="center">

# EvoHarness

**防虚假掌握的教育辅导 Agent Harness**

[![Tests](https://img.shields.io/badge/tests-229_passed-brightgreen)]()
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)]()
[![License](https://img.shields.io/badge/license-MIT-green)]()
[![Version](https://img.shields.io/badge/version-v0.36.0-orange)]()

</div>

---

## 问题：虚假掌握

学生求助 → 模型直接给完整答案 → 学生说"我懂了" → 即时检查通过 → 但误解没修正 → 换题型就失败。

**核心判断**：Graph 跑完 ≠ 学会。"我懂了" ≠ 学会。只有延迟保持 + 迁移测试的证据才能支持 mastery。

**编排原则**：流程写死（Graph）、内容交模型（Agent Loop）、意图分流交规则、不可逆操作交人。

---

## 教学闭环

```text
学生输入
  → SafetyGate 安全短路（独立于意图分类，命中最优先）
  → 意图路由（规则）
  → Learner Memory 加载（BKT 掌握度 / 结构化误解 / provenance 来源标记）
  → 前置知识门控（先修不达标 → 不解锁）
  → 误解优先路由（有误解 → 先纠错，不照常讲新课）
  → RAG 证据检索（BM25 + bigram TF-IDF 重排，证据不足不生成）
  → Graph 执行（五级 Hint Ladder，Schema 校验每一步）
  → 188 条硬校验（required_terms / sections / no_unsafe_write）
  → BKT 更新（即时通过才更新，说错的不更新）
  → 延迟复测 + 迁移测试（隔几天换题型再问）
  → 校验反馈（Schema 校验失败 → 错误回传模型修正，非盲目重试）
  → 教师升级（连续失败 / 安全风险 → 交给人类）
```

**五级 Hint Ladder**：从"只指方向"到"给完整答案"。学生必须自己推导，宁可即时分低也不能泄答案——这是刻意取舍，不是能力不足。

**BKT 知识追踪**：每次回答后用贝叶斯推断更新 P(known)。学生说错的话标 provenance=learner，不会污染系统对概念的掌握度估计。

**Graph 证据门控**：规划节点根据证据充分性决定是否开放检索工具。证据够→不带工具（省 token）；不够→开放 rag_search 让模型补检索（最多 2 次）。概念不在教材→降级为开放模式，输出标记 [不在教材范围]。

**校验反馈循环**：Schema 校验失败时，错误清单作为消息追加给模型修正，而非盲目重试。最多修正 2 次。

**SkillChain 流水线**：讲解(≥0.60) → 出题(≥0.70) → 延迟复测(≥0.80)。含迟滞（进入 gate + 退出 gate 防止振荡），掌握度不够自动回退。

**SM-2 风格自适应复测**：ease 由当前 BKT mastery 推导（非独立存储，无双计数）。掌握好的概念 interval 增长（隔更久再测），薄弱的 interval 重置（持续巩固）。200 学习者模拟验证：复习次数 −49%，第 30 天保持率保留 86.5%。

---

## RAG 混合检索

单字符 BM25 召回好（80%）但中文多字概念区分差（50%）——"植物怎么呼吸"同时匹配光合和呼吸。

**做法**：BM25 top-10 候选池保召回 → TF-IDF bigram 余弦相似度重排提精度（score-level fusion，非 RRF 排名融合）。

| 方法 | top-1 | 召回 | MRR | 主题区分 |
|---|---:|---:|---:|---:|
| BM25 单字符 | 57.1% | **80.0%** | 69.5% | 50% |
| TF-IDF bigram | 60.0% | 68.6% | 65.2% | **70%** |
| **TfidfReranker** | **60.0%** | **80.0%** | **70.5%** | **70%** |

初版用 RRF 排名融合，召回从 80% 掉到 68.6%（候选池截断丢正确块），是负收益。改为 score-level 重排后同时保留两个方法的优势。35-case 8 类对抗 benchmark（含否定句、主题混淆、概念片段、跨文档推理）。

---

## 工具可靠性

```text
调用请求
  → JSON Schema 校验（参数格式错误拦截在执行前）
  → 幂等键去重（重试不会导致同一操作执行两次）
  → 审批检查（dangerous / network 需人工确认）
  → 执行（workspace 隔离）
  → 超时判定（ok / failed / in_doubt 三态）
  → 失败熔断（同签名重复失败 2 次 → 自动断路）
  → JSONL Trace 记录
```

**超时三态**是关键设计：超时 ≠ 失败。`in_doubt` 表示副作用可能已发生，不能盲目重试——这防止已写入的数据被重复写入。

---

## 受限自进化（Governed RSI）

只改 `Planning / Action / Memory` 三个架构面的声明式能力开关。Prompt、源代码、Rubric、Evaluator、Benchmark case 全部结构性拒绝——候选在进入回放之前就被代码拦截。

**流程**：
1. 训练集上跑失败 case → 生成 reference/failed 对比轨迹
2. 找首次分歧点（第一个走错的步骤，不是下游连锁错误）
3. 失败聚类（同类错误归为一族，罕见错误保留 singleton）
4. 生成 bounded composite branch（最多同时加一个 P/A/M 能力）
5. 质量门（拒绝泄漏/膨胀/forbidden surface）→ 范围门（general scope 不含 benchmark 特定事实）→ 性能门（当前批提升 + 近期批不退化）
6. Chebyshev 多目标选择 → 快照池 → holdout 在选择结束后才评分

**结果**：train 0% → 100%，holdout 0% → 100%，unsafe direct 100% → 0%。RSI lift 相对 education_scaffold 基线 **+54.55%**。4 seeds 确定性收敛，最小充分解 10 项能力（0 项可剪）。

---

## 评测

### 虚假掌握率（30-case 离线对照）

| 指标 | 直接给答案 | Guided Harness | 变化 |
|---|---:|---:|---|
| 即时检查通过 | 90.0% | 80.0% | 刻意取舍 |
| 延迟保持通过 | 40.0% | **73.3%** | +33.3 pt |
| 迁移测试通过 | 33.3% | **70.0%** | +36.7 pt |
| **虚假掌握率** | **56.7%** | **10.0%** | **−46.7 pt** |

### 稳定性

| 指标 | 值 | 含义 |
|---|---:|---|
| 教育 benchmark | 12/12, 188/188 | 单次全绿 |
| pass@5 | 1.0 | 每个至少过一次 |
| pass^5 | **0.9167** | 11/12 五次全过 |
| 不稳定 case | 1 个（2/5） | 已定位：缺术语「三态」 |

单次 12/12 是幸运运行。pass^5 = 0.9167 才是真实可靠性。

### 公开集

| Benchmark | 直答基线 | EvoHarness |
|---|---:|---:|
| SQuAD-50 EM | 0.2200 | **0.6600** |
| SQuAD-50 F1 | 0.3246 | **0.8504** |
| HotpotQA-30 F1 | 0.5989 | **0.7865** |
| 输出格式合规率 | 73.3% | **100%** |

---

## 快速开始

```bash
git clone https://github.com/hexuanJ/evo-harness.git
cd evo-harness
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
pytest -q  # 229 tests
```

---

## License

MIT
