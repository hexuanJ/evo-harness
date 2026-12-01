<div align="center">

# EvoHarness

**防虚假掌握的教育辅导 Agent Harness**

[![Tests](https://img.shields.io/badge/tests-229_passed-brightgreen)]()
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)]()
[![License](https://img.shields.io/badge/license-MIT-green)]()
[![Version](https://img.shields.io/badge/version-v0.36.0-orange)]()

</div>

---

## 为什么做这个项目

> **学生说"我懂了"≠ 学会了。**

| 步骤 | 发生了什么 | 后果 |
|:---:|---|---|
| ① | 模型**直接给出完整答案** | 学生不需要思考 |
| ② | 学生复述后说"我懂了" | 系统误判为已掌握 |
| ③ | 即时检查通过 | 掌握度被虚高 |
| ④ | 误解没有被修正 | 根因仍在 |
| ⑤ | 隔几天或换题型 → 失败 | 老师到考试才发现 |

这就是**虚假掌握（illusory mastery）**。EvoHarness 的核心判断：

```text
Graph completed ≠ learned
"我懂了" ≠ learned
只有 delayed retention + transfer 证据才能支持 mastery
```

---

## 整体架构

```text
                学生输入
                    │
        ┌───────────▼───────────┐
        │  SafetyGate 安全短路   │  ← 独立于意图分类
        └───────────┬───────────┘
                    │
        ┌───────────▼───────────┐
        │  意图路由（确定性规则）  │
        └───────────┬───────────┘
                    │
   ┌────────────────▼────────────────┐
   │       Learner Memory             │
   │  BKT · 误解记录 · 来源标记 · 衰减 │
   └────────────────┬────────────────┘
                    │
        ┌───────────▼───────────┐
        │  前置知识门控           │  ← 先修不达标不解锁
        │  误解优先路由           │  ← 有误解先纠错
        └───────────┬───────────┘
                    │
        ┌───────────▼───────────┐
        │  RAG 混合检索           │  ← BM25 + TF-IDF 重排
        │  TfidfReranker         │     recall 80% + disamb 70%
        └───────────┬───────────┘
                    │
┌───────────────────▼───────────────────┐
│     Graph Runner（显式多步流程）        │
│  read → plan → write → output         │
│  五级 Hint Ladder · Schema 校验        │
└───────────────────┬───────────────────┘
                    │
┌───────────────────▼───────────────────┐
│      硬校验（188 条 verifier）          │
└───────────────────┬───────────────────┘
                    │
   ┌────────────────▼────────────────┐
   │     SkillChain 掌握度门控        │
   │  讲解(≥0.60) → 出题(≥0.70)      │
   │    → 延迟复测(≥0.80)            │
   │  SM-2 自适应间隔调度             │
   └────────────────┬────────────────┘
                    │
        ┌───────────▼───────────┐
        │  教师升级（Escalation） │  ← 连续失败交给人类
        └───────────────────────┘
```

---

## 核心创新

### 1. 把"虚假掌握"变成一个可计算的数

| 指标 | 直接给答案 | EvoHarness | 变化 |
|---|---:|---:|---|
| 即时检查通过 | 90.0% | 80.0% | 刻意取舍 |
| 延迟保持通过 | 40.0% | **73.3%** | +33.3 pt |
| 迁移测试通过 | 33.3% | **70.0%** | +36.7 pt |
| **虚假掌握率** | **56.7%** | **10.0%** | **−46.7 pt** |

### 2. RAG：Bigram TF-IDF 重排器

初版 RRF 融合为**负收益**（召回 80%→68.6%），定位为候选池截断丢正确块。改为 **score-level 重排**：BM25 top-10 保召回 → TF-IDF bigram 余弦提精度。

| 方法 | top-1 | 召回率 | MRR | 主题区分 |
|---|---:|---:|---:|---:|
| BM25 单字符 | 57.1% | **80.0%** | 69.5% | 50% |
| TF-IDF bigram | 60.0% | 68.6% | 65.2% | 70% |
| ~~RRF 融合~~ | 57.1% | 68.6% | 63.8% | 60% |
| **TfidfReranker** | **60.0%** | **80.0%** | **70.5%** | **70%** |

### 3. SM-2 风格自适应复测调度

Ease 由当前 BKT mastery 推导（非独立存储，无双计数），成功回忆 → 间隔增长，失败回忆 → 间隔重置。200 学习者模拟验证：

| 指标 | Fixed 5-turn | Adaptive | Delta |
|---|---:|---:|---|
| 平均复习次数 | 12.0 | **6.1** | **−49%** |
| 第 30 天保持率 | 0.656 | 0.567 | 保留 86.5% |
| 每次复习效率 | 0.055 | **0.093** | **+70%** |

### 4. SkillChain 掌握度门控流水线

讲解(≥0.60) → 出题(≥0.70) → 延迟复测(≥0.80)，含迟滞（进入 gate + 退出 gate）。100 学习者等预算 benchmark：

| 指标 | Chained | Unchained | Delta |
|---|---:|---:|---|
| 目标到达率 | **100%** | 49% | +51 pt |
| 最终掌握度 | **0.88** | 0.62 | +0.26 |
| 浪费轮次 | **0** | 70 | −70 |

### 5. Governed RSI：架构自进化

只改 `Planning / Action / Memory` 三个声明式能力开关。Prompt / 源码 / Rubric / Evaluator / Benchmark case 全部结构性拒绝。

首次分歧诊断 → 失败聚类 → 质量门 → scope 门 → 性能门 → Chebyshev 多目标 → holdout-last 审计。

RSI lift 相对 education_scaffold 基线：**+54.55%**（非虚高 +100%）。4 seeds 确定性收敛，最小充分解 10 项能力（0 项可剪）。

### 6. n=8 A/B 否决了 n=3 的晋升结论

v0.27 用 3 case 完成 tokens −2.67% 人审晋升。v0.35.1 扩到 8 case 发现 concise routing 丢失 required term（pass 87.5% vs 100%），系统自动拒绝。

> 质量排在 token 效率之前。测试集大小直接影响结论可靠性。

---

## 工具可靠性

所有工具走统一执行入口：Schema 校验 → 幂等键去重 → 超时三态（ok / failed / in_doubt）→ 双熔断 → JSONL trace。

---

## 快速开始

```bash
git clone https://github.com/hexuanJ/evo-harness.git
cd evo-harness
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env  # 填入 API key
pytest -q  # 229 tests
```

```bash
# 教育 benchmark
evo-harness graph eval --graph edu.explain-concept.graph --evals-dir ./evals/edu_benchmark

# 虚假掌握率
evo-harness mastery-bench --save

# RSI 架构自进化
evo-harness governed-rsi --rounds 6 --population-size 1 --save

# Routing A/B
evo-harness graph eval routing-ab \
  --graph edu.explain-concept.graph \
  --evals-dir ./evals/edu_benchmark \
  --candidate-model-routing ./configs/model_routing.concise.json --save
```

---

## 项目结构

```text
evo_harness/
├── cli.py                 # CLI 入口
├── education.py           # 教学控制面
├── graph.py               # Graph Runner
├── executor.py            # 工具执行（幂等/超时/熔断）
├── rsi_governance.py      # Governed RSI
├── rsi_effectiveness.py   # RSI 多种子验证
├── skill_benchmark.py     # SkillChain benchmark
├── memory_benchmark.py    # 自适应复测 benchmark
├── mastery_fidelity.py    # 虚假掌握率
├── rag.py                 # BM25 + TF-IDF 重排
└── ...
evals/                     # 评测数据
tests/                     # 229 tests
docs/                      # 设计文档
```

---

## License

MIT
