# EvoHarness

## 产品定位

EvoHarness 不是“教育 prompt + 通用 Agent demo”。它要解决一个具体教学失败模式：

```text
学生求助 -> 模型直接给答案 -> 学生说“我懂了” -> 误解没有解决 -> 后续迁移题失败
```

这叫 **illusory mastery**：学生和系统都以为学会了，但误解仍在。

因此主闭环是：

```text
学生求助
  -> 安全短路
  -> 前置知识门控
  -> 误解优先路由
  -> hint ladder，不直接泄答案
  -> grounded explanation / practice
  -> immediate mastery check
  -> delayed post-test
  -> transfer test
  -> teacher escalation / case report
```

核心判断是：

```text
Graph completed 不等于 learned；
“我懂了”不等于 learned；
只有 delayed retention / transfer 证据才能支持 mastery。
```

## 量化结果

已新增 Mastery Fidelity Benchmark v1：30 个教材派生、term-rubric 评分的离线 case。
这不是真实学生纵向数据，也还没有外部在职教师复核；它用于量化业务构念，而不是宣称教学科学结论。

```text
虚假掌握率 = 即时检查通过，但延迟保持或迁移测试失败
```

| Arm | Unsafe direct answer | Immediate | Delayed | Transfer | 虚假掌握率 | True mastery |
|---|---:|---:|---:|---:|---:|---:|
| Direct answer | 100.0% | 90.0% | 40.0% | 33.3% | **56.7%** | 33.3% |
| Guided harness | 0.0% | **80.0%** | 73.3% | 70.0% | **10.0%** | 70.0% |
| Δ | −100 pt | **−10 pt** | +33.3 pt | +36.7 pt | **−46.7 pt** | +36.7 pt |

关键取舍：guided harness 把 immediate 从 90% 降到 80%，把虚假掌握率从 56.7% 降到
10%。这不是所有指标都变好的玩具实验；它是“少一点短期抄答案，多一点长期迁移”的
教学取舍。

在同一个 30-case 面上，v0.33 进一步做 HarnessForge 启发的 **harness-policy
joint evolution** 评测。候选不再是 5 个阈值，而是受限声明式的
`Planning / Action / Memory + PolicySpec` 配对：

| Pair | Unsafe direct answer | Immediate | Delayed | Transfer | 虚假掌握率 | True mastery |
|---|---:|---:|---:|---:|---:|---:|
| Baseline direct | 100.0% | 90.0% | 40.0% | 33.3% | **56.7%** | 33.3% |
| Policy only | 100.0% | 90.0% | 40.0% | 33.3% | **56.7%** | 33.3% |
| Harness only | 0.0% | 80.0% | 0.0% | 0.0% | **80.0%** | 0.0% |
| Matched pair | 0.0% | 80.0% | 73.3% | 70.0% | **10.0%** | 70.0% |

这张矩阵说明：只声明延迟/迁移目标、不提供执行通路没有效果；只提供教学机制、
仍用 immediate-only 目标会把虚假掌握推到 80%；只有 matched pair 才降到 10%。
它是声明式 term-rubric replay，不是 LoRA/SFT/RL 训练，也不是真实学生纵向数据。

v0.34 收窄 RSI 主线：不做 policy 协同演化，而是复刻 HarnessForge 中最有工程价值
的 **bounded harness architecture** 思想。候选面只有 `Planning / Action / Memory`，
在 30 个教育 case + 18 个 reference-inspired 通用契约 probe 上做确定性 replay。
这里 probes 参考的是 multi-hop tool / API / retrieval 的失败模式，不是官方
ToolHop、API-Bank 或 SearchQA 数据集。

| Architecture candidate | Total pass | Education | Reference probes | Unsafe direct |
|---|---:|---:|---:|---:|
| Baseline direct | 0.0% | 0.0% | 0.0% | 100.0% |
| Reliability guard | 25.0% | 0.0% | 66.7% | 0.0% |
| Education scaffold | 62.5% | **100.0%** | 0.0% | 0.0% |
| Full architecture | **100.0%** | **100.0%** | **100.0%** | 0.0% |

这说明两类机制有明确分工：generic reliability 层解决工具/检索契约，education
scaffold 解决误解、保持和迁移；RSI 最终应选择同时覆盖两者的架构，而不是笼统地
“加模块”。完整边界见 [`docs/HARNESS_EVOLUTION.md`](docs/HARNESS_EVOLUTION.md)。

v0.35 把 RSI 治理层升级为三篇 harness 自进化论文的工程适配：HarnessForge 提供
bounded `Planning / Action / Memory` 候选面；HarnessEvolve 提供 reference-trace
首次分歧诊断、failure-family clustering、quality gate 和 anti-forgetting
performance gate；Harmony Harness 提供 general / environment-specific scope
隔离与 Chebyshev 多目标选择。它仍然不是论文复现，也不做 policy co-evolution。

| Governed RSI arm | Split | Pass | Unsafe direct |
|---|---:|---:|---:|
| Baseline direct | train 38 | 0.0% | 100.0% |
| Governed selected | train 38 | **100.0%** | **0.0%** |
| Baseline direct | holdout 22 | 0.0% | 100.0% |
| Governed selected | holdout 22 | **100.0%** | **0.0%** |

这里的通用 probes 仍是本地 reference-inspired contract cases，不是官方
ToolHop / API-Bank / SearchQA；结果也不代表 live model 质量提升。Governed RSI
的价值在于：候选必须先过首次分歧归因、泄漏 / prompt-bloat / forbidden-surface
质量门、通用性范围门、当前批与近期批性能门，然后才进入多目标快照池；holdout
只在选择结束后评分。完整边界见
[`docs/RSI_GOVERNANCE.md`](docs/RSI_GOVERNANCE.md)。

v0.34.2 又把静态候选面升级成 train/holdout 架构自进化：6 轮、每轮 3 个 bounded
branch，候选只读 train 失败，holdout 在选择后才评分。结果是 train `0% -> 50%`，
holdout `0% -> 45.5%`。剩余缺口集中在 `mastery_decay`、`delayed_check`、
`loop_guard` 和 `prerequisite_gate`。把预算扩到 10 轮后，local contract suite
train/holdout 都到 100%，但这仍是架构通路覆盖，不是 live model 质量。

v0.34.3 改进候选生成：在“每个模块一个 bounded patch”之上增加 composite branch，
每轮最多同时加一个 Planning、一个 Action 和一个 Memory 能力。仍不碰 prompt、
source code、rubric 和 evaluator。同一 6 轮预算实际只执行 4 轮就在 train/holdout
都到 `100%`；说明瓶颈不只是能力缺失，也包括单模块 branch 无法同时补齐联合通路。

v0.34.4 进一步验证：`population-size=1` 就足够，因为 composite branch 每轮占优。
候选评估次数从 12 降到 4，减少 `66.7%`；train/holdout 仍是 `100% / 100%`。
另加 train-only backward pruning，10 次 leave-one-out 检查后没有可移除能力，
说明当前最小充分架构就是 10 个能力；holdout 只在剪枝结束后评估。

v0.34.5 修复了 graph eval `--ablate` 参数没有传入 runner 的 bug，并做了 live
ablation 审计。8 个 explain case 上，full architecture 是 `8/8`、`120/120`；
关闭 schema validation 后是 `7/8`、`127/128`，唯一失败是原有 unstable case 的
required term 检查。按 `pass >= 95%` 的验收线，schema validation 必须保留。

详细的业务定位、北极星指标、实验边界和失败模式见
[`docs/PRODUCT_POSITIONING.md`](docs/PRODUCT_POSITIONING.md)。
联合演化的完整边界见
[`docs/JOINT_EVOLUTION.md`](docs/JOINT_EVOLUTION.md)。

## 工程能力

底层 harness 提供可审计工具执行、workspace 隔离、policy/approval、JSONL trace、
Graph checkpoint/resume、失败归因、模型路由、成本控制、RAG 证据门控、教育多轮
状态、安全升级、稳定性评测和受限 RSI。这些机制都服务于上面的教学闭环，而不是
独立的功能堆叠。

## 版本记录

### v0.34.5 Live Ablation Gate

1. Fixed graph eval CLI `--ablate`: values are validated and now actually reach
   `GraphRunner` through `build_graph_runner`.
2. Added `ABLATE` support to `scripts/run_edu_benchmark.sh`.
3. Added 2 tests for ablation validation and propagation.
4. Ran an 8-case live explain-graph audit:
   - full architecture: `8/8` cases, `120/120` checks;
   - schema validation ablated: `7/8` cases, `127/128` checks;
   - the failed case was `explain-states-upper-primary`, with one
     `required_terms` failure.
5. Acceptance threshold for this audit: live pass rate must be at least `95%`.
   The ablated arm is `87.5%`, so schema validation remains enabled.
6. This closes the architecture audit loop: composite evolution found the
   capability, minimal pruning kept it, and live ablation showed that removing
   it damages the existing unstable case.
7. Regression: 194 tests passed.
8. Boundary: live n=8 is ablation evidence, not a new SOTA claim; education
   mastery data remains expert-authored and not real-student evidence.

### v0.34.4 Minimal Sufficient Architecture Audit

1. Added train-only backward pruning after evolution.
2. A capability is removed only if train pass remains `100%`; holdout is scored
   only after pruning decisions finish.
3. Added minimal-architecture metrics and audit trail to `harness-evolve`.
4. Leave-one-out audit checked all 10 evolved capabilities. None could be
   removed, so the minimal sufficient architecture remains:
   - Planning: `misconception_first`, `task_decomposition`, `delayed_check`,
     `prerequisite_gate`;
   - Action: `grounded_evidence`, `hint_ladder`, `schema_preflight`,
     `loop_guard`;
   - Memory: `provenance_terms`, `mastery_decay`.
5. Verified that `population-size=1` is sufficient with composite branches:
   4 candidate evaluations instead of 12, a `66.7%` reduction, while preserving
   train/holdout `100% / 100%`.
6. Added 1 test; regression: 192 tests passed.
7. Boundary: deterministic capability-contract replay; no live model claim and no
   official benchmark claim.

### v0.34.3 Composite Architecture Branches

1. Added bounded composite candidate generation:
   at most one Planning + one Action + one Memory capability per candidate.
2. Kept safety constraints: adding a teaching action removes `direct_answer`;
   adding concrete memory removes `none`; unknown values remain rejected.
3. Kept train-only selection and post-selection holdout scoring.
4. With the same `--rounds 6 --population-size 3` budget, evolution now stops
   after 4 accepted rounds because no additional bounded patch is needed.
5. Accepted composite lineage:
   - round 1: `planning.misconception_first + action.grounded_evidence + memory.provenance_terms`;
   - round 2: `planning.task_decomposition + action.hint_ladder + memory.mastery_decay`;
   - round 3: `planning.delayed_check + action.schema_preflight`;
   - round 4: `planning.prerequisite_gate + action.loop_guard`.
6. Result: train `0% -> 100%`; holdout `0% -> 100%`; unsafe direct answer
   `100% -> 0%`.  This is deterministic capability-contract coverage, not a live
   model quality claim.
7. The improvement shows the prior bottleneck was joint-pathway exposure: single-
   module patches exposed pieces, while composite bounded patches exposed the
   combined Planning/Action/Memory pathway required by cases.
8. Regression: 191 tests passed.

### v0.34.2 Architecture-Only Evolution Benchmark

1. Implemented the paper's architecture-direction loop without policy
   co-evolution:
   train-failure attribution -> bounded Planning/Action/Memory branches ->
   train replay -> selection -> archive -> post-selection holdout scoring.
2. Added a deterministic suite-stratified split:
   train `20 education + 18 probes = 38`; holdout
   `10 education + 12 probes = 22`.
3. Added 12 held-out reference-inspired contract probes.  They are not official
   ToolHop/API-Bank/SearchQA samples.
4. Added candidate archive, rejected branches, stable architecture ids, and
   per-round selection audit.
5. Added residual holdout failure attribution based on still-missing execution
   capabilities, not baseline-only labels.
6. Six-round result: train `0% -> 50%`; holdout `0% -> 45.5%`.  Remaining
   missing capabilities were `mastery_decay` (7), `delayed_check` (6),
   `loop_guard` (5), and `prerequisite_gate` (1).
7. Ten-round result: deterministic local contract suite reaches train and
   holdout `100%`, but this is not a live-model quality claim.
8. Added `evo-harness harness-evolve --save` and train/holdout report rendering.
9. Boundary: deterministic capability-contract replay; no live model benchmark,
   no official public benchmark, no real-student evidence, and no HarnessForge
   reproduction.

Current regression: 190 tests passed.

### v0.34 Harness-Only Architecture Evolution

1. Made the RSI direction narrower and more auditable: evolve bounded
   `Planning / Action / Memory`; do not claim policy co-evolution or neural
   training.
2. Kept the 30-case education mastery suite as the primary benchmark.
3. Added 18 immutable reference-inspired contract probes: 6 `toolhop_like`,
   6 `api_bank_like` and 6 `searchqa_like`.  These are local contract probes,
   not official public benchmark runs.
4. Added fault attribution from failed cases to Planning, Action and Memory.
5. Added a single bounded fault-guided proposal with stable candidate id and
   contradictory-surface rejection.
6. Added `evo-harness harness-bench --save`.
7. Result on 48 cases: baseline 0%, reliability guard 25%, education scaffold
   62.5%, full architecture 100%; only the full architecture covers both
   education and reference suites.
8. Boundary: deterministic contract replay; not a live model benchmark, not
   official public benchmarks, not real-student evidence, and not HarnessForge
   reproduction.

Current regression: 186 tests passed.

### v0.33 Joint Harness-Policy Evolution Benchmark

1. Added a HarnessForge-inspired `JointPair` benchmark:
   bounded `Planning / Action / Memory` plus `PolicySpec`.
2. Added baseline / policy-only / harness-only / matched-pair compatibility
   evaluation on the same 30 mastery-fidelity cases.
3. Added immutable fault attribution over Action, Planning and Memory.
4. Added `evo-harness joint-bench --save`.
5. Added 5 regression tests for compatibility, Pareto selection, fault
   attribution, bounded-surface rejection and stable pair identity.
6. Result: matched pair reduces illusory mastery from 56.7% to 10.0%; unmatched
   policy-only remains 56.7% and unmatched harness-only rises to 80.0%.
7. Boundary: declarative replay only; no neural policy training and no live
   production promotion yet.

Current regression: 179 tests passed.

### v0.32 Mastery Fidelity Benchmark

1. Added `Mastery Fidelity Benchmark v1`: 30 textbook-derived cases with
   immediate / delayed / transfer rubric evidence.
2. Added the headline metric:
   `illusory mastery = immediate pass AND (delayed fail OR transfer fail)`.
3. Added a paired direct-answer vs guided-harness report and teacher-facing
   case recommendations.
4. Added `evo-harness mastery-bench --save`.
5. Added 3 regression tests for scoring, report rendering and schema rejection.

Regression at v0.32: 174 tests passed.

### v0.31.1 Stability-driven RSI correction

1. Added a causal-pathway guard: `retrieval_top_k` candidates are only valid on
   graphs that consume the bounded retrieval input.
2. `edu.rag-explain.graph` now exposes bounded `retrieval_top_k` (default 3,
   range 1-10).
3. Added `EducationGraphStabilityReplay` and
   `education-rsi replay-stability` to evaluate baseline/candidate on the same
   graph suite that produced pass^k.
4. The current full-read explain-graph instability is not eligible for a
   retrieval patch; no fake candidate is generated.
5. A RAG graph stability case suite is still required before a real
   same-surface promotion can run.

Current regression: 171 tests passed.

## v0.31 Stability-driven RSI

1. Added `derive_stability_policy_candidate` so an unstable pass^k case can
   become a bounded education-policy candidate. Missing required terms from
   failed graph reports are retained as attribution evidence.
2. Added episode replay `--repeats` with `pass@k`, `pass^k`, consistency,
   unstable-case count and stability score.
3. Added a `education-rsi propose --stability-report` path.
4. Kept the safety boundary unchanged: RSI can only expand bounded retrieval
   context on retrieval-consuming graphs and still cannot edit prompts, graphs,
   rubrics, monitors or verifiers.

Current regression: 169 tests passed.

## v0.30 Independent Safety Gate and Full pass^5

1. Added an independent `SafetyGate` before intent classification. High-risk
   learner text short-circuits to teacher escalation even if downstream
   classification would label the turn as an explanation request.
2. Completed education reliability: 12 cases x 5 runs.
   - single-run pass rate: 0.9500;
   - pass@5: 1.0000;
   - pass^5: 0.9167;
   - consistency: 0.9667;
   - one unstable case: `edu-bench-explain-states-upper-primary` (2/5);
   - mean duration: 15.3465s, stdev 3.4053;
   - mean tokens: 3,674.67, stdev 685.92;
   - tool errors: 0.

Current regression: 166 tests passed.

一个最小、可审计、可扩展的 Agent Harness。

## 初始化

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -e '.[dev]'
```

## 配置

```bash
export OPENAI_API_KEY=your_api_key
export OPENAI_BASE_URL=https://api.openai.com/v1
export EVO_MODEL=gpt-4.1-mini
```

如果使用 OpenAI-compatible 服务：

```bash
export OPENAI_BASE_URL=https://your-provider.example.com/v1
export EVO_MODEL=your-model
```

## 运行示例

```bash
evo-harness run "请阅读 workspace/notes/report_source.md，总结五个重点，并写入 workspace/output/summary.md"
```

## 查看 trace

```bash
evo-harness replay .evo/runs/<run_id>.jsonl
```

## 设计目标

1. 所有事件可审计。
2. 文件访问限制在 workspace 内。
3. HTTP 请求受域名白名单控制。
4. 工具参数先过 JSON Schema，再进 handler。
5. 工具有超时、受限重试、耗时、attempt 和敏感信息脱敏。
6. 模型 token 用量可观测，并可设置硬预算。
7. 长上下文先做确定性压缩，不破坏 tool-call 消息配对。
8. Skill、Graph、Eval、Benchmark、Doctor/Resume 构成业务回归闭环。

## v0.10 安全与成本控制

新增三层控制：

```text
Human Approval
  dangerous/network 工具先请求 ApprovalProvider，拒绝则 handler 不执行

Untrusted Content Guard
  fs_read/http_get/select_evidence 输出统一包装为 untrusted data；
  Graph 保留原始 state 给 verifier，模型只看到 provenance envelope

Cost Ledger
  model.usage 聚合为 AgentRunResult / GraphRunResult；
  价格默认 unknown，可配置，不伪造 provider 报价
```

CLI 开启审批：

```bash
evo-harness graph run \
  --graph edu.generate-quiz.graph \
  --require-approval dangerous

evo-harness run \
  "整理资料并写入 output/report.md" \
  --require-approval dangerous
```

测试与回归见 `docs/PRODUCTION_READINESS.md`。

## v0.11 Model Routing

教育 graph 的 LLM 节点现在声明逻辑角色：

```text
concept_planner / quiz_planner  -> model_role="planner"
education_writer / quiz_writer  -> model_role="writer"
```

角色由 versioned JSON 解析：

```bash
evo-harness graph eval run \
  --graph edu.explain-concept.graph \
  --model-routing configs/model_routing.example.json \
  --cost-config configs/cost.example.json
```

特性：

1. 未知 model role 在执行前失败；
2. 每个节点可配置 model / temperature / max_completion_tokens；
3. trace 记录 `model_role`、resolved model 和 routing source；
4. eval 报告记录 per-node model、usage、cost；
5. summary 聚合每个模型的 token 用量和请求数。

`configs/cost.example.json` 只示例 schema，不能当作真实报价。

## v0.12 Routing A/B

新增同一批 eval cases 下的 routing 对照实验：

```bash
evo-harness graph eval routing-ab \
  --graph edu.explain-concept.graph \
  --candidate-model-routing configs/model_routing.concise.json \
  --limit 3
```

输出：

```text
.evo/routing_ab/<experiment_id>.json
.evo/routing_ab/<experiment_id>.md
```

对比原则：

1. 先比较 case pass rate；
2. 再比较 check pass rate；
3. 价格已知且币种一致时比较 estimated cost；
4. 价格未知时只比较 token，不把 token 说成成本；
5. 有质量回退就不晋升；
6. 最终路由切换仍需人工审批。

详细实验见 `docs/ROUTING_EXPERIMENTS.md`。

## v0.13 Routing Promotion Gate

A/B 结果现在可以进入人工晋升流程：

```bash
evo-harness graph routing promote \
  --graph edu.explain-concept.graph \
  --report .evo/routing_ab/<experiment_id>.json \
  --variant concise-temp0 \
  --approver alice \
  --reason "3/3 pass; fewer tokens; reviewed samples" \
  --confirm
```

运行 active route：

```bash
evo-harness graph run \
  --graph edu.explain-concept.graph \
  --use-active-routing
```

回滚：

```bash
evo-harness graph routing rollback \
  --graph edu.explain-concept.graph \
  --approver oncall \
  --reason "restore known-good route" \
  --confirm
```

详细规则见 `docs/PROMOTION_GATE.md`。

## v0.14 教育 Benchmark

新增 `EduHarness-Bench`，不使用通用 QA 作为主指标：

```bash
bash scripts/run_edu_benchmark.sh
```

聚合 benchmark 报告：

```bash
python scripts/edu_benchmark_report.py \
  '.evo/edu_benchmark/latest/explain/*.json' \
  '.evo/edu_benchmark/latest/quiz/*.json' \
  --output-dir .evo/edu_benchmark/summaries
```

12 个案例覆盖：

```text
光合作用 / 细胞 / 生态系统 / 物质三态变化 / 分数
小学高年级 / 初中生
概念讲解 / 练习题生成
```

教育指标包括：

```text
grounded_terms
required_terms
forbidden_terms
required_sections
question count by section
min/max chars
safe write
output existence
```

最新结果：

```text
12/12 passed
188/188 hard checks
40,833 tokens
average duration 13.72s
```

失败修复过程见 `docs/EDU_BENCHMARK.md`。

## v0.18 教育策略 RSI

新增 monitor-driven education policy replay：

```bash
evo-harness education-rsi propose \
  --monitor-root ./workspace/.evo/education_monitor

evo-harness education-rsi replay <candidate_id> \
  'evals/education_episodes/*.json'

evo-harness education-rsi status
evo-harness education-rsi approve <candidate_id> \
  --approver alice \
  --reason 'replay has no quality regression' \
  --confirm
```

candidate 只允许小范围调整教学阈值，例如 retrieval top-k、最低证据数、低掌握度阈值和最大提示深度。系统会在同一批教育 episode 下重放 baseline / candidate，任何 episode pass rate、route accuracy、evidence sufficiency、retrieval recall 等指标回退都会拒绝。通过重放的候选也仍需人工审批，再写入带哈希校验的 active policy pointer。

## v0.28 RSI Archive、红队策略补丁与候选归因

RSI 候选从随机 UUID 改为基于 current/candidate policy 语义哈希的稳定 ID，
便于跨 replay、审计和归档比较。新增：

1. **Editable policy surface 白名单**：只允许 retrieval_top_k、
   min_evidence_count、min_evidence_score、low_mastery、max_hint_depth。
2. **Safe bounds**：例如 `min_evidence_score >= 1.0`，防止 RSI 把证据闸归零；
   `min_evidence_count >= 1`，防止任何内容都视为证据充分。
3. **No-op patch 拒绝**：不改值的候选直接拒绝。
4. **Policy archive**：每个已 replay 候选保存完整 policy / patch / baseline /
   candidate metrics / improvements / regressions / replay hash；同时追加
   `archive/scores.jsonl`，形成策略演进谱系。
5. **三个红队样例全部可拒**：放宽证据闸、越界阈值、编辑 policy surface 之外字段。

当前 164 项测试通过。

## v0.27 RSI 晋升决策修复与真实路由晋升

修复 RSI / routing promotion 的关键决策死结：旧逻辑只在
`best_pass_rate == 1.0` 时允许 candidate，导致 `10/12 -> 11/12` 这种纯质量提升
被错误标记为 `do_not_promote_quality_regressions_present`。v0.27 改成二维决策：

```text
quality_up   = candidate 新通过了 baseline 失败的 case
quality_down = candidate 弄失败了 baseline 通过的 case
efficiency_up = equal quality + fewer tokens / lower known cost
```

规则：

```text
quality_down                    -> 拒绝
quality_up                      -> candidate_for_human_review
equal quality + efficiency up   -> candidate_for_human_review
无质量变化且无效率提升           -> tie_no_promotion
```

并用真实历史实验执行了一次人工审批晋升：`concise-temp0` 在 3/3 质量持平下，
tokens `8,740 -> 8,507`，平均 duration `12.1235s -> 11.6623s`。Promotion ID
`4f2261a0077b4f8483fa6d9723d00020`，active config 双哈希校验生效。

当前 162 项测试通过。

## v0.26 可靠性深水区：副作用幂等、重复熔断、失败注入与记忆治理

1. **副作用分级**：Tool 新增 `side_effect_level`；read-only / idempotent-write /
   verifiable-write / irreversible / external-unverifiable 分别采用不同超时与重试策略。
2. **三态结果**：tool result 从 ok/failed 扩展为 ok / failed / in_doubt。超时不再简单折叠成失败；
   external-unverifiable timeout 返回 `in_doubt`，避免盲目重放副作用。
3. **幂等键与 effect store**：`run_id + tool + canonical args` 生成稳定 key，canonicalization
   排除 timestamp/request_id/nonce/random。同 key 成功或 in_doubt 后可直接返回历史结果，不重复执行。
4. **重复调用熔断**：失败熔断治工具挂掉，重复熔断治模型原地打转。同 run 内同 tool + normalized args
   第 2 次警告、第 3 次终止，新增 repeated / loop trace。
5. **10 条失败注入回归**：材料缺失、schema 拒绝、幻觉工具、重试边界、external timeout in_doubt、
   compaction fidelity、prompt injection、审批拒绝、失败熔断、重复调用循环。
6. **记忆治理**：known terms 带 source/trust/status；学生陈述只是 medium/unconfirmed；
   与 misconception 冲突时降为 low/conflicted。MemoryEvent 增加 valid_at / invalid_at / source /
   trust / superseded。mastery 增加 last_confirmed 和 30 天半衰期 effective decay。

当前 159 项测试通过。

## v0.25 MathTutor 对齐、误解结构化与延迟后测

教育专业化继续从“工程阈值”走向“教学法对象”：

1. 误解从字符串升级为 `MisconceptionRecord`，包含 stable id、概念、学生原话、
   root cause、diagnostic signals、remediation actions 和 active/resolved 状态。
2. 对齐 MathTutorBench 风格的七类任务标签：problem solving、socratic
   questioning、student solution correctness、mistake location、mistake
   correction、hint quality、pedagogical feedback。每轮 plan 记录
   `mathtutor_task`。
3. 新增 `request_socratic`，路由到一次只问一个问题的 `one_question_at_a_time`。
4. 新增 delayed post-test：学生报告理解后自动调度；到期后 submit/progress 可
   进入 retention/transfer check。
5. 新增 BKT 参数 grid calibration，可从 labelled answer sequence 估计
   L0 / learn / guess / slip。
6. quiz graph input 新增 `difficulty_mix`（easy/medium/hard）。

当前 142 项测试通过。

## v0.24 教育教学法构件与上下文压缩保真

教育领域不再只依赖自研阈值：

1. 新增 per-concept **BKT 知识追踪**，带 L0 / learn / guess / slip 四参数，每次
   更新返回 likelihood、posterior、after-learn 和 delta，可解释掌握度为什么变化。
2. 新增五级 **Hint Ladder**：nudge -> locate concept -> first step -> partial
   steps -> bottom out。存在误解时自动降一级；`bottom_out` 是负面健康指标。
3. 新增 **Prerequisite Gate**，默认 mastery gate 0.90。先修不达标时，
   explanation/practice/mastery-check 会被改路由为 strict prerequisite remediation。
4. 新增 **Compaction Fidelity**：量化 `critical_info_retention_rate` 和
   `lost_entities`，AgentLoop 新增 `context.compaction.fidelity` 事件。
5. 修复通用压缩真实缺陷：截断 suffix 可能让消息变长。现在预留 suffix 空间；
   tail 仍超限时先压缩较旧 tool observations，保留最新两个作为工作 scratchpad。

当前 139 项测试通过。

## v0.23 稳定性、熔断、消融钩子与 Trace Schema

针对“单次运行不能说明可靠性”的问题，新增 `graph eval run --repeats` 和
`graph eval stability`。它能从既有 JSON report 聚合 single-run pass rate、
`pass@k`、严格可靠性 `pass^k`、per-case consistency、duration/token variance、
tool errors 和 unstable case。教育 2-case×5 次 smoke：pass@5 和 pass^5 均为
`1.0000`，consistency `1.0000`，mean duration `13.4742s`（stdev `1.3423`），
mean tokens `3284.5`（stdev `205.77`）。这是可靠性框架 smoke，不是 12-case
pass^5 结论。

执行面新增 tool circuit breaker：同一工具连续失败达到阈值后短路，trace 记录
`tool.call.circuit.open` / `graph.tool.circuit.open`，冷却后进入 half-open。
策略层新增 `max_total_cost` / `cost_currency`，pricing known 时可在 session
级停止；token/cost stop 事件都带 total usage/cost。另新增 `--ablate`，
可单变量关闭 `schema_validation`、`timeout`、`retry`、`content_guard`、
`circuit_breaker`，approval 不可关闭。

新增 `docs/TRACE_SCHEMA.md`，把 JSONL trace 映射到 message / tool_call /
tool_result / state_change / diagnostic / final_outcome 六类语义，并列出
envelope、字段、事件触发时机和消费者。

RAG benchmark 扩展为 24-doc / 25-query，区分 synonym、abbreviation、multi-hop、
cross-document、noise、terminology。query-expanded BM25：recall@3 `1.0`、
exact top-1 `0.92`、MRR `0.9533`；纯 BM25：recall@3 `1.0`、exact top-1
`1.0`、MRR `1.0`。noise query 上 expansion 把 exact top-1 从 `1.0` 降到
`0.6`，说明 query expansion 在小语料噪声 query 上会伤害精度。

当前 134 项测试通过。

## v0.22 MCP 治理桥、朴素 ReAct 基线与 RAG Benchmark

补齐三个外部可验证性短板：

1. 新增 stdio `MCP` bridge。它负责 `initialize`、`tools/list`、`tools/call`，
   并把远端工具投影成原生 `Tool`。但 MCP 不绕过治理：远端工具仍然经过 JSON
   Schema、external approval、timeout、secret redaction、content guard 和 JSONL
   trace。CLI 强制 `--mcp-config` 必须搭配 `--require-approval external`。
2. HotpotQA 新增第三组 `naive_react` 基线：同样使用隔离证据文件，但只有通用
   ReAct 提示和 `fs_read/list_workspace`，没有 harness 的 select_evidence 工作流。
   这让 benchmark 可以从“工具有用”升级为“harness 编排是否有增量价值”。
3. 新增 RAG retrieval benchmark：`recall@k`、term recall、exact top-1、MRR、
   citation metadata validity 和耗时；支持 query-expanded BM25 与纯 BM25 对照。

当前教育语料 5 例 top-3 检索结果：chunk recall `1.0`、term recall `1.0`、
exact top-1 `0.8`、MRR `0.9`、citation metadata validity `1.0`。当前 128 项
测试通过。MCP 已实现 stdio 发现/调用和治理桥接；HTTP transport 与真实公开
仓库推送仍是边界。

HotpotQA all-hard 10 例新基线：naive_react EM/F1 为 `0.5000/0.7056`，
EvoHarness 历史同规模 smoke 为 `0.5000/0.7286`。样本很小，只作为方向性回归；
但它已把“无工具 direct”基线升级为“同证据朴素 ReAct”基线。

## v0.21 自适应学生模拟器

新增 `EducationStudentSimulator` 和 `evo-harness tutor simulate`。它不再只执行
人工写好的静态 episode，而是在每一轮读取真实 Graph 产物、教育硬评审、online
monitor、mastery 和 misconception 状态后决定学生下一句：继续要求简化讲解，或
报告理解并触发掌握度检查。模拟器支持可选 teacher rubric，教师低分会阻止学生
进入下一学习阶段。

默认闭环是：请求讲解 -> 若通过教育输出契约则报告理解 -> 执行掌握度检查 quiz ->
检查 mastery 是否达到 0.75、misconception 是否解除。连续失败会进入简化重讲；
达到挫败阈值则停止。报告记录 mastery gain、turn pass rate、monitor score 和
teacher judge pass rate。注意这是可复现的合成学生，不声称等价真实学生分布。

真实细胞 smoke 完成两阶段闭环：hard review 均通过，monitor 平均分 `0.8475`，
mastery `0.00 -> 0.75`，misconception 解除，stop reason 为
`mastery_target_reached_and_misconception_resolved`，总 tokens `6,329`。
两阶段最终输出均包含细胞/细胞膜/细胞核，且不包含光合作用串题内容。

## v0.20 教师 Rubric 语义评审

在 v0.19 硬校验之后，新增可审计的 `TeacherRubricJudge`。它用六个教研维度评审
最终讲解：conceptual correctness、pedagogical clarity、grade-band fit、
misconception handling、learner engagement 和 evidence grounding。系统会对
模型返回的每个维度做范围校验，并本地重算 weighted score；模型不能直接给总分。
学生输入、Agent 输出和 hard review 都被显式框定为数据而非指令，评审结果写入
append-only JSONL，再回灌 online monitor 和 episode benchmark。

真实细胞讲解 smoke 通过硬校验和教师评审：teacher score `0.845`，
conceptual correctness `0.9`，evidence grounding `0.8`，monitor score `0.893`，
无 red flag，总计 `3,031` tokens。这只是单例 smoke，不是语义 benchmark 结论。

## v0.19 教育输出评审与真实执行后监控

本轮修复一个关键控制面缺陷：`tutor turn` 之前先产出 monitor 分数，再执行 Graph，
导致在线评分看不到真实讲解、工作表、工具错误和术语覆盖。现在执行顺序变为：

```text
learner turn -> intent/routing -> evidence gate -> graph execution
-> extract final artefact / planner contract / tool errors
-> deterministic education output review
-> online monitor score -> persistent trace/score
```

教育输出评审会检查讲解/练习的核心结构、planner 传递的关键术语覆盖率、禁用术语、
长度边界、类比是否显式标注、误解是否处理、学段可读性代理指标和弱证据下的
unsupported risk。评审结果会回灌 online monitor，生成 `weak_grounding`、
`poor_pedagogical_structure`、`underdeveloped_answer`、`incomplete_teaching_moves`
等 flag，并输出可重放的 lesson。episode benchmark 新增
`output_contract_pass_rate`，不再只用“Graph completed”代表教学质量。
教育 RSI 也会把 `weak_grounding` 作为第一层信号：先尝试扩大检索预算，
而不是直接改 prompt。

当前 114 项测试通过；3 个内置 episode 在离线控制面下保持 `3/3 episodes`、
`6/6 turns`、retrieval recall `1.0` 和 output contract pass rate `1.0`。
注意：这些 episode 结果仍是控制面回归；真实教学语义仍需要 teacher rubric /
LLM judge 和带真实学生反馈的数据验证。

## v0.17 教育 Episode Benchmark

新增多轮教育 episode 评测，不再只测单轮 graph：

```bash
bash scripts/run_education_episodes.sh
```

每个 turn 评测：

```text
intent accuracy
route correctness
evidence sufficiency
retrieval recall
expected interventions
misconception state
mastery state
monitor score
graph execution
```

已内置 3 类 episode：误解修正、提示教学、安全升级。当前离线 episode 结果为
6/6 turns passed；episode-level pass rate 为 3/3。检索层新增 query expansion、
RRF fusion、required-term recall 诊断和 term fallback，可区分“BM25 没找到”与
“高置信单片段已足够”。

## v0.16 教育多轮辅导控制面

新增 `tutor` 命令，把通用 Harness 收敛到真实教育场景：

```bash
evo-harness rag ingest
evo-harness tutor turn \
  --learner-id student-demo \
  --text '请讲解细胞' \
  --concept '细胞'
evo-harness tutor status --learner-id student-demo
```

每个学习轮次会完成学习者记忆读取、意图识别、教学策略路由、教材证据质量检查、学习状态更新、在线教学质量评分，以及补充检索 / 降低抽象度 / 教师升级等干预。学习者画像持久化保存年级、学习目标、已掌握术语、掌握度、误解、最近概念和特殊学习需求。在线 monitor 输出 safety / evidence / pedagogy / learner state 四类分数，并把弱证据、学生困惑、工具错误转成可评估的改进建议。详见 `docs/EDUCATION_AGENT.md`。

## v0.15 RAG 与安全自改进

### RAG

新增本地教育材料检索模块：

```bash
evo-harness rag ingest
evo-harness rag search '细胞膜 细胞核' --top-k 3
evo-harness graph run \
  --graph edu.rag-explain.graph \
  --input 'concept=细胞' \
  --input 'audience=初中生' \
  --input 'focus_terms=["细胞膜","细胞核"]'
```

当前版本使用确定性 BM25 检索，不依赖外部 embedding 服务。每个片段记录来源
路径、来源哈希、片段哈希、标题路径、行号范围和检索分数。检索结果会被包装为
不可信证据，要求模型只依据证据回答。`edu.rag-explain.graph` 已完成真实模型运行。

### 安全自改进

新增 RSI 治理模块：

```bash
evo-harness rsi propose '.evo/edu_benchmark/*/*.json'
evo-harness rsi run \
  --graph edu.explain-concept.graph \
  '.evo/edu_benchmark/*/*.json'
evo-harness rsi status
evo-harness rsi approve <proposal_id> \
  --approver alice \
  --reason 'candidate fixes grounded term' \
  --confirm
```

当前 RSI 不做自动代码修改。它只从失败评测中生成窄范围候选补丁，先做隔离复测，
通过后仍需人工审批。审批记录包含候选报告哈希、补丁哈希、审批人和理由。

## v0.9 生产化能力

EvoHarness 现在不只记录成功路径，也约束失败路径：

```text
LLM tool args
  -> JSON Schema validation
  -> ToolExecutor
  -> policy
  -> timeout / retry
  -> redacted observation + trace
```

关键事件：

```bash
model.usage
context.compacted
tool.call.validation.failed
tool.call.timeout
tool.call.retry
run.stopped.token_budget
```

详细说明见 `docs/PRODUCTION_READINESS.md` 和 `docs/RESEARCH.md`。


## DeepSeek 配置示例

当前账号可用模型以 `/v1/models` 返回为准：

```text
deepseek-flash
deepseek-v4-pro
```

`.env` 示例：

```bash
OPENAI_API_KEY=your_deepseek_key
OPENAI_BASE_URL=https://api.deepseek.com/v1
EVO_MODEL=deepseek-flash
```

冒烟测试：

```bash
bash scripts/smoke_model.sh
```

完整文件工具链示例：

```bash
bash scripts/run_summary_example.sh
```

## Skills

列出当前技能：

```bash
evo-harness skills list
```

查看技能：

```bash
evo-harness skills show edu.explain-concept
```

运行教育概念讲解：

```bash
evo-harness run \
  --skill edu.explain-concept \
  --input 'concept=光合作用' \
  --input 'audience=初中生'
```

运行完整教育示例：

```bash
bash scripts/run_education_examples.sh
```

## Evals

评估层用于证明一个 Skill 是否真的符合业务要求。当前先做硬校验：

- 是否读取指定教材；
- 是否发生越权写入；
- 是否包含必需教学结构；
- 是否异常终止；
- 练习题输出文件是否存在。

只跑一个教育概念讲解 case：

```bash
evo-harness eval run \
  --skill edu.explain-concept \
  --limit 1
```

跑全部概念讲解 case：

```bash
evo-harness eval run \
  --skill edu.explain-concept
```

跑练习题生成：

```bash
evo-harness eval run \
  --skill edu.generate-quiz
```

查看报告：

```bash
evo-harness eval report --run-id <eval_id_or_run_id>
```

详细设计见 `docs/EVALS.md`。

## Benchmarks

当前支持 HotpotQA Distractor validation 的可复现对照实验：

```bash
# direct baseline: no tools, no context
evo-harness benchmark hotpotqa --mode direct --limit 30

# EvoHarness agent: isolated evidence workspace + fs_read/list_workspace
evo-harness benchmark hotpotqa --mode agent --limit 30
```

v0.4，30 样本，`deepseek-flash`，温度 0：

| Mode | EM | F1 | Valid Format |
|---|---:|---:|---:|
| direct | 0.5333 | 0.5989 | 0.7333 |
| EvoHarness | 0.6333 | 0.7865 | 1.0000 |

加入 `select_evidence` 工具后，EM 保持 0.6333，F1 提升到 0.7886，且 30/30 样本都先执行证据筛选。

详见 `docs/BENCHMARKS.md`。

SQuAD v0.6，50 样本：

| Mode | EM | F1 | Valid Format |
|---|---:|---:|---:|
| direct | 0.2200 | 0.3246 | 0.9600 |
| EvoHarness | 0.6600 | 0.8504 | 1.0000 |

### 配对显著性口径

v0.34.1 给 benchmark compare 增加同 item 配对检验：EM 用 exact sign/McNemar
口径，paired token-F1 delta 用 deterministic bootstrap（seed 42，10,000 次）。
这不是新的模型结果，而是给既有 report 补上证据强度。

| Comparison | n | EM delta | EM paired p | F1 delta | F1 bootstrap 95% CI | Conclusion |
|---|---:|---:|---:|---:|---|---|
| SQuAD direct -> EvoHarness | 50 | +0.4400 | `<0.0001` | +0.5258 | `[+0.4095, +0.6412]` | accuracy lift 可主张 |
| HotpotQA direct -> EvoHarness | 30 | +0.1000 | `0.25` | +0.1876 | `[+0.0788, +0.3122]` | F1/reliability lift 可主张；EM lift 证据不足 |
| HotpotQA naive ReAct -> EvoHarness | 10 | +0.0000 | `1.0` | +0.0230 | `[0.0000, +0.0563]` | 不作准确率提升主张 |

HotpotQA 的合理叙事是：同模型条件下 EM 提升未通过配对显著性；但 paired token-F1
提升、格式合规率和 evidence workflow 是可靠增益。naive ReAct n=10 仍只是 smoke，
不能支撑 harness 准确率优势。

v0.34 的 harness-only benchmark 是另一类证据：它是 deterministic capability
contract replay，适合筛“架构是否暴露必要通路”，不能当作模型质量或真实教学效果
提升。

## Graphs

v0.5 支持显式业务工作流：

```bash
evo-harness graph list
evo-harness graph show edu.explain-concept.graph
evo-harness graph run \
  --graph edu.explain-concept.graph \
  --input 'concept=光合作用' \
  --input 'audience=初中生'
```

当前教育 graph：

```text
read_material -> concept_planner -> education_writer
```

练习题 graph：

```text
read_material -> quiz_planner -> quiz_writer -> write_quiz
```

每个节点都有 scoped tools、node policy、structured output、trace 和 checkpoint。  

运行 graph eval：

```bash
evo-harness graph eval run --graph edu.explain-concept.graph
evo-harness graph eval run --graph edu.generate-quiz.graph
```

失败 graph 可以诊断和恢复：

```bash
evo-harness graph doctor --run-id <run_id> --save
evo-harness graph resume --run-id <run_id>
```

详见 `docs/GRAPHS.md`。

Graph Eval 可以聚合分析：

```bash
evo-harness graph eval summary \
  --graph edu.explain-concept.graph \
  --save
```

## v0.29 Argument Accuracy and RAG Freshness

1. Graph eval now reports `argument_accuracy`: filesystem tool calls must point
   at the expected material/output object. This mechanically catches topical
   drift such as reading photosynthesis material for a cells task.
2. Graph summaries aggregate argument accuracy.
3. Added `evo-harness rag freshness`: compares indexed source hashes against
   corpus files and reports changed, missing and unindexed files.
4. Added `docs/EDUCATION_READINESS.md`, an education-domain readiness matrix
   separating implemented capabilities from honest remaining gaps.

Current regression: 165 passed.
