<div align="center">

# EvoHarness

**防虚假掌握的教育辅导 Agent Harness**

[![Tests](https://img.shields.io/badge/tests-257_passed-brightgreen)]()
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)]()
[![License](https://img.shields.io/badge/license-MIT-green)]()
[![Version](https://img.shields.io/badge/version-v0.37.0-orange)]()

</div>

---

## 解决什么问题

学生求助 → 模型直接给完整答案 → 学生说"我懂了" → 即时检查通过 → 但误解没修正 → 换题型就失败。

**编排原则**：流程写死（Graph）、内容交模型（Agent Loop）、意图分流交规则、不可逆操作交人。

---

## 教学闭环

```text
学生输入
  → SafetyGate 安全短路
  → 意图路由（规则）
  → Learner Memory（BKT / 结构化误解 / provenance）
  → 前置知识门控
  → 误解优先路由
  → RAG 证据检索（BM25 召回 + TF-IDF bigram 重排）
  → Graph 执行（五级 Hint Ladder + Schema 校验）
  → 校验反馈循环（Schema 失败 → 错误回传模型修正）
  → 188 条硬校验
  → BKT 更新
  → 延迟复测 + 迁移测试
  → 教师升级
```

---

## RAG：六种方法对比与选型

### 问题

单字符 BM25 召回好（80%）但中文多字概念区分差（50%）。瓶颈在排序不在召回——正确块绝大多数在前 10 条里，只是排不到第一。

### 试了什么

| 方法 | 原理 | 结果 |
|---|---|---|
| BM25 单字符 | 词项匹配 + 词频饱和 + 长度归一化 | 召回好精度差 |
| TF-IDF bigram | 中文二字组合作为整体概念匹配 | 精度好召回差 |
| **TfidfReranker** | BM25 取 10 条保召回 → TF-IDF bigram 余弦重排取 3 条提精度 | **同时达到双最优** |
| BigramBM25 | 直接把 bigram 喂给 BM25 替换单字符 | 不如原 BM25（IDF 稀释） |
| TitleBoostBM25 | 标题匹配加权 | MRR 最高但 disamb 降 |
| Cascade 三阶段 | BM25→标题加权→TF-IDF 重排 | 与 Reranker 持平 |

### 选型结论

**TfidfReranker** 是唯一同时达到 recall=80% 和 disambiguation=70% 的方法。

| 方法 | top-1 | 召回率 | MRR | 主题区分 |
|---|---:|---:|---:|---:|
| BM25 单字符 | 57.1% | **80.0%** | 69.5% | 50% |
| TF-IDF bigram | 60.0% | 68.6% | 65.2% | **70%** |
| **TfidfReranker** | **60.0%** | **80.0%** | **70.5%** | **70%** |
| BigramBM25 | 57.1% | 68.6% | 63.8% | 60% |
| TitleBoostBM25 | 60.0% | 80.0% | **70.9%** | 60% |
| Cascade 三阶段 | 60.0% | 80.0% | 70.5% | **70%** |

### 为什么 RRF 排名融合是负收益

初版用 Reciprocal Rank Fusion 融合 BM25 和 TF-IDF 排名。召回从 80% 掉到 68.6%——因为 RRF 从两个分支各取约 k/2 条，正确块被同分名次挤出候选池。改为 score-level 重排（不截断候选池）后修复。

### 上下文拼接

每个 chunk 索引前自动拼 `[出自《光合作用》> 过程]` 前缀（规则版，零成本）。在 25 块短文档上无显著提升（短文档不丢上下文），保留作为语料增长后的架构升级。

### 对抗性 Benchmark

35 case、8 类查询（主题区分、否定句、概念片段、跨文档推理、缩写、同义改写、噪音、多跳）。原 25-case benchmark 饱和（100%），新 benchmark 暴露 BM25 实际只有 57.1%。

---

## 工具可靠性

```text
Schema 校验 → 幂等键去重 → 审批检查 → 超时三态（ok/failed/in_doubt）→ 双熔断 → JSONL trace
```

超时 ≠ 失败。`in_doubt` 表示副作用可能已发生，不能盲目重试。

---

## 受限自进化（Governed RSI）

只改 `Planning / Action / Memory` 三个声明式能力开关。Prompt / 源码 / Rubric / Evaluator 全部结构性拒绝。

首次分歧诊断 → 失败聚类 → 质量门 → scope 门 → 性能门 → Chebyshev → holdout-last。

RSI lift 相对 education_scaffold 基线 **+54.55%**。4 seeds 确定性收敛，最小充分解 10 项能力（0 项可剪）。

---

## 评测

| 指标 | 结果 |
|---|---|
| 教育 benchmark | **12/12** cases, **188/188** hard checks |
| pass^5 | **0.9167** |
| 虚假掌握率 | **56.7% → 10.0%**（−46.7 pt） |
| SQuAD-50 EM | **0.22 → 0.66** |
| HotpotQA F1 | **0.60 → 0.79** |
| 输出格式合规率 | **73.3% → 100%** |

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
