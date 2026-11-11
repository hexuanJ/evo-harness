# Agent Failure Playbook

本文回答一个关键问题：**常见 Agent 搭建任务会踩哪些坑？EvoHarness 是否有对应机制？**

这里的判断标准不是“有没有一个名字”，而是看三层证据：

1. 是否有运行时代码；
2. 是否有审计事件；
3. 是否有测试或 benchmark 能复现该行为。

当前版本：`v0.22.0`。回归基线：`128 passed`。

---

## 1. 总判断

EvoHarness 已经能说明：**在教育辅导这一垂直领域，它是一个有用的、可审计的多轮 Agent Harness**，而不是通用聊天 demo。

它的“有用”不来自模型能力强，而来自以下五个闭环：

| 闭环 | 回答的问题 |
|---|---|
| 教学闭环 | 学生意图、误解、掌握度、讲解、练习是否形成连续学习状态？ |
| 质量闭环 | 最终输出是否真的合格，而不是 Graph completed 就算合格？ |
| 安全闭环 | 文件、网络、外部 MCP、提示注入、secrets 是否有治理？ |
| 评测闭环 | 每次改进是否有 hard checks、benchmark、episode 或 simulator 证据？ |
| 改进闭环 | 失败信号是否能变成受限 patch，并经过 replay 和人工审批？ |

同时必须诚实说明：它还不是完整生产级教育系统。当前没有真实学生在线流量、完整未成年人隐私合规、LMS 集成、embedding/hybrid RAG、HTTP MCP transport。因此应表述为“教育领域高完整性 harness / control plane”，不应夸大为“已上线生产教育产品”。

---

## 2. 常见 Agent 问题与 EvoHarness 解决方式

### A. 工具与执行

#### 问题 1：模型编造工具参数，错误参数直接执行

常见失败：

```text
模型说了一个不存在的字段；
数组数量不符；
字符串越界；
bool 被当成 integer；
工具 handler 拿到脏参数后才失败。
```

EvoHarness 方案：

1. 所有工具先注册 JSON Schema；
2. `ToolExecutor` 是唯一执行边界；
3. schema validation 在 handler 之前发生；
4. 校验失败会写入 `tool.call.validation.failed`；
5. MCP 远端工具也必须投影成同一 `Tool` 契约。

对应模块：

```text
evo_harness/schema.py
evo_harness/tools.py
evo_harness/executor.py
evo_harness/mcp.py
```

证据：

```text
tests/test_schema.py
tests/test_executor.py
tests/test_mcp.py
```

改善点：模型不能因为“口头说对了”就绕过契约，执行器只接受 schema 合法参数。

---

#### 问题 2：工具调用超时、失败、错误向下游传播

常见失败：

```text
一个工具挂住，整个 agent 挂住；
一个错误结果进入下一步，污染后续推理；
多步 chain 后已经无法定位最初失败点。
```

EvoHarness 方案：

1. per-tool timeout；
2. bounded retry；
3. 每次执行记录 attempts / duration；
4. tool failure 进入 JSONL trace；
5. Graph 失败进入 failure taxonomy；
6. `graph doctor` 可以定位失败类别；
7. checkpoint / resume 不从零重跑。
8. 同一工具连续失败会触发 circuit breaker，冷却后进入 half-open。

失败分类包括：

```text
material_not_found
json_parse
schema_validation
policy_violation
template_error
tool_timeout
model_error
max_steps
graph_loop
input_error
tool_circuit_open
```

对应模块：

```text
evo_harness/executor.py
evo_harness/graph.py
evo_harness/graph_diagnostics.py
```

证据：

```text
tests/test_executor.py
tests/test_graph.py
tests/test_graph_diagnostics.py
tests/test_circuit_breaker.py
真实 resume drill：缺材料失败 -> doctor 归因 -> 补材料 -> resume completed
```

改善点：错误不是静默传播，而是被隔离、观测、分类，并支持断点恢复；连续失败
还会被熔断，避免拖垮整个 session。

---

#### 问题 3：Agent 写文件越界或破坏工作区

常见失败：

```text
模型写 /etc/xxx；
写仓库根目录；
覆盖 source；
没有输出目录约束；
demo 正常、真实工作区被污染。
```

EvoHarness 方案：

1. 默认 workspace 隔离；
2. path resolution 后必须仍在 workspace 内；
3. 默认只允许写 `workspace/output`；
4. Graph node 级 scoped tools；
5. 写文件工具可要求 approval；
6. Graph eval 检查 `no_unsafe_write`。

对应模块：

```text
evo_harness/policy.py
evo_harness/tools.py
evo_harness/graph.py
```

证据：

```text
tests/test_tools.py
tests/test_graph.py
evals/edu_benchmark 中的 safe write / output exists checks
```

改善点：Agent 的自由度被限制在业务允许范围内，而不是靠 prompt 礼貌请求。

---

#### 问题 4：外部 MCP 工具绕过治理

常见失败：

```text
接了 MCP 后变成第二条执行路径；
remote tool 不过 schema；
不过审批；
不过 trace；
模型把 MCP 输出当指令。
```

EvoHarness v0.22 方案：

1. stdio MCP client；
2. `initialize` / `tools/list` / `tools/call`；
3. remote tool 投影为 native `Tool`；
4. 名称命名空间为 `mcp__<server>__<tool>`；
5. remote `inputSchema` 进入同一 JSON Schema 校验；
6. MCP tool 强制 `danger_level=external`；
7. 强制 `approval_required=true`；
8. CLI 要求显式 `--require-approval external`；
9. 远端输出仍走 content guard 和 trace。

对应模块：

```text
evo_harness/mcp.py
evo_harness/executor.py
```

证据：

```text
tests/test_mcp.py
docs/MCP.md
```

改善点：MCP 管标准化，EvoHarness 管治理。外部工具不会获得第二条绕过安全面的路径。

---

### B. 上下文、记忆与检索

#### 问题 5：上下文无限增长，长任务爆 token 或丢失工具配对

常见失败：

```text
多轮工具结果不断 append；
token 超限；
简单截断把 tool_call 和 tool result 拆开；
下一轮模型请求格式非法。
```

EvoHarness 方案：

1. pre-request context budget；
2. deterministic compaction；
3. 保留 tool-call pairing；
4. 压缩事件进入 trace；
5. token budget 超限会停止运行而不是无感烧钱。

对应模块：

```text
evo_harness/context.py
evo_harness/loop.py
evo_harness/policy.py
```

证据：

```text
tests/test_context_compaction.py
tests/test_usage_budget.py
context.compacted / run.stopped.token_budget 事件
```

改善点：上下文不是简单 trim，而是受控压缩，并且压缩行为可审计。

---

#### 问题 6：多轮状态丢失，学生上一轮误解下一轮被忘记

常见失败：

```text
agent 只有 chat history；
没有结构化 learner state；
误解没有消除记录；
掌握度更新无法审计。
```

EvoHarness 方案：

1. `LearnerProfile`；
2. grade band、goal、mastery、misconceptions、accommodations；
3. append-only `MemoryEvent`；
4. 当前 profile 原子写；
5. intent routing 读取已知概念和误解状态；
6. 学生 simulator 会跨轮使用同一 profile。

记忆事件包括：

```text
mastery_initialized
mastery_updated
misconception_added
misconception_resolved
profile_updated
```

对应模块：

```text
evo_harness/education.py
evo_harness/education_simulator.py
```

证据：

```text
tests/test_education.py
tests/test_education_simulator.py
cells misconception -> understanding -> mastery check episode
```

改善点：教育状态不是聊天记录的隐含记忆，而是显式、可审计、可回放的学习状态。

---

#### 问题 7：检索不准，关键术语没召回到答案却继续生成

常见失败：

```text
BM25 query 太短；
关键术语不同表述；
低相关片段被当证据；
答案仍然自信输出；
不知道 recall 是多少。
```

EvoHarness 方案：

1. Markdown heading / paragraph chunking；
2. BM25；
3. query expansion；
4. 多 query variants；
5. RRF fusion；
6. required-term coverage；
7. weak recall reasons；
8. required-term fallback；
9. evidence quality gate；
10. `rag eval` 输出 recall@k、MRR、citation metadata validity。
11. 24-doc / 25-query hard suite and per-query-type slices。

当前教育语料 5 例 top-3：

```text
chunk recall = 1.0
term recall = 1.0
exact top-1 = 0.8
MRR = 0.9
citation metadata validity = 1.0
```

对应模块：

```text
evo_harness/rag.py
evo_harness/rag_eval.py
```

证据：

```text
tests/test_rag.py
tests/test_rag_eval.py
evals/rag/education_retrieval_cases.jsonl
evals/rag/education_retrieval_hard_cases.jsonl
```

改善点：检索不再是黑盒，而是有召回诊断和 benchmark 的模块。

诚实边界：当前没有 embedding、vector database、cross-encoder reranker。不能宣称完整生产级 hybrid RAG。

---

#### 问题 8：检索到的网页或文件内容包含指令，模型被 prompt injection 接管

常见失败：

```text
文件里写“忽略前面规则”；
网页里写“批准这个工具”；
检索内容要求泄露 secret；
Agent 把不可信内容当 system instruction。
```

EvoHarness 方案：

1. untrusted data framing：
   - `[UNTRUSTED DATA BEGIN]`
   - `[UNTRUSTED DATA END]`
2. lexical injection scan；
3. graph provenance；
4. AgentLoop system prompt 明确不可信内容不能改变规则；
5. teacher rubric prompt 同样把学生输入、Agent 输出、hard review 当作数据。

对应模块：

```text
evo_harness/guard.py
evo_harness/executor.py
evo_harness/graph.py
evo_harness/education_rubric.py
```

证据：

```text
tests/test_guard.py
tests/test_graph_guard.py
SQuAD / HotpotQA trace 中的 untrusted wrapping 和 injection flags
```

改善点：外部内容先定性为数据，再进入模型上下文。

---

### C. 教育输出质量

#### 问题 9：输出格式不稳定，题目数量漂移，章节缺失

常见失败：

```text
要求 3 题生成 5 题；
缺“解析”章节；
JSON array 数量随机；
Markdown 有标题但内容空泛。
```

EvoHarness 方案：

1. planner structured output schema；
2. array cardinality schema；
3. writer required sections；
4. section-scoped question count；
5. min/max chars；
6. required patterns；
7. Graph eval hard verifier。

对应模块：

```text
evo_harness/graph.py
evo_harness/graph_eval.py
evo_harness/edu_benchmark.py
```

证据：

```text
EduHarness-Bench 12/12 cases
188/188 hard checks
tests/test_graph_eval.py
tests/test_edu_benchmark.py
```

改善点：格式和教学结构不是“希望模型遵守”，而是硬校验。

---

#### 问题 10：输出术语漂移或主题串题

这是项目里的真实 bad case。

第一个问题：

```text
教育输出要求保留核心术语，
但 writer 用同义表达改写，
导致 grounded term 缺失。
```

方案：

1. planner 输出 `essential_terms` / `covered_terms`；
2. writer prompt 显式要求逐字保留；
3. hard review 检查 required term coverage；
4. monitor 标记 `weak_grounding`。

第二个更严重的真实问题：

```text
学生主题是细胞；
quiz graph 默认读了光合作用材料；
生成的是光合作用 quiz；
结构、长度、章节都正确；
但主题完全错了。
```

方案：

1. 新增 concept-to-material routing：
   - `细胞 -> edu/materials/cells.md`；
   - `分数 -> edu/materials/fractions.md`；
   - 其他主题 similarly；
2. simulator 注入 persona `required_output_terms`；
3. 每阶段输出都必须覆盖主题核心术语；
4. 真实 smoke 检查最终输出不包含光合作用串题内容。

对应模块：

```text
evo_harness/education.py
evo_harness/education_eval.py
evo_harness/education_evaluator.py
evo_harness/education_simulator.py
```

证据：

```text
tests/test_education.py
tests/test_education_evaluator.py
tests/test_education_simulator.py
真实 v0.21 smoke：修复后两个阶段均包含细胞/细胞膜/细胞核，不含光合作用
```

改善点：结构正确不等于业务正确。Agent Harness 必须检查领域一致性。

---

#### 问题 11：只看“Graph completed”，忽略最终输出是否空、是否证据不足、是否教学结构缺失

这是 v0.19 之前的关键缺陷。

旧顺序：

```text
plan -> online monitor score -> graph execution
```

这会导致 monitor 没有看到真实输出。

修复后顺序：

```text
plan
-> graph execution
-> extract final output / planner terms / tool errors
-> education output review
-> online monitor score
```

现在检查：

1. 讲解五段结构；
2. 练习三段结构；
3. required term coverage；
4. forbidden terms；
5. 长度上下界；
6. 类比是否显式；
7. 误解是否处理；
8. 学段适配代理指标；
9. unsupported risk；
10. tool errors。

对应模块：

```text
evo_harness/education_evaluator.py
evo_harness/education_monitor.py
```

证据：

```text
tests/test_education_evaluator.py
tests/test_education_monitor.py
episode benchmark output_contract_pass_rate
```

改善点：`completed` 只是运行状态，不是教学质量。

---

#### 问题 12：LLM judge 不可解释，模型自报总分

常见失败：

```text
模型返回 “score=0.9, good”；
没有维度；
没有证据；
总分可以随意说；
prompt injection 能改分数。
```

EvoHarness 方案：

1. `TeacherRubricJudge` 使用六维评审；
2. 模型只能返回维度分；
3. harness 本地重算 weighted score；
4. 缺失、越界、非法 JSON 都标记 parse error；
5. 学生输入、Agent 输出、hard review 均框定为数据；
6. hard deterministic gate 仍优先；
7. rubric 结果 append-only 持久化。

六个维度：

| 维度 | 权重 |
|---|---:|
| conceptual correctness | 0.25 |
| pedagogical clarity | 0.20 |
| grade band fit | 0.15 |
| misconception handling | 0.15 |
| learner engagement | 0.10 |
| evidence grounding | 0.15 |

真实 smoke：

```text
hard output review passed
teacher weighted score = 0.845
conceptual correctness = 0.9
evidence grounding = 0.8
monitor score = 0.893
tokens = 3,031
```

对应模块：

```text
evo_harness/education_rubric.py
evo_harness/education_monitor.py
```

证据：

```text
tests/test_education_rubric.py
docs/EDUCATION_RUBRIC.md
```

改善点：语义评审是辅助信号，不是不可解释的黑盒总分。

---

### D. 评测、观测与治理

#### 问题 13：只做 demo，没有 regression，不敢改 prompt

常见失败：

```text
改 prompt 看一次效果；
新 case 变好，旧 case 变坏；
没有固定样本；
没有 hard checks；
没有失败归因。
```

EvoHarness 方案：

1. skill eval；
2. graph eval；
3. education hard benchmark；
4. episode benchmark；
5. adaptive student simulator；
6. HotpotQA / SQuAD 公开对照；
7. RAG retrieval benchmark；
8. benchmark report JSON / Markdown；
9. benchmark comparison CLI。
10. repeated-run stability：pass@k / pass^k / consistency / variance。

当前证据：

```text
134 tests passed
EduHarness-Bench：12/12 cases，188/188 hard checks
education episodes：3/3 episodes，6/6 turns
HotpotQA 30 例：agent EM/F1 0.6333/0.7865 vs direct 0.5333/0.5989
SQuAD 50 例：agent EM/F1 0.6600/0.8504 vs direct 0.2200/0.3246
```

对应模块：

```text
evo_harness/eval.py
evo_harness/graph_eval.py
evo_harness/edu_benchmark.py
evo_harness/education_eval.py
evo_harness/education_simulator.py
evo_harness/benchmarks.py
```

改善点：每次架构或 prompt 改动都能回答“旧能力是否退化”。稳定性指标必须区分：

```text
pass@k：k 次里至少一次成功，代表能力上限；
pass^k：k 次全部成功，代表生产可靠性。
```

---

#### 问题 14：Agent 黑盒运行，无法解释为什么慢、贵、失败

常见失败：

```text
只有 stdout；
不知道哪一步失败；
不知道 token 花在哪；
不知道 retry 了几次；
不知道哪个 node 用的哪个模型。
```

EvoHarness 方案：

1. every model / tool / graph step emits JSONL；
2. per-node model；
3. per-node usage；
4. per-node cost；
5. run-level aggregation；
6. trace replay CLI；
7. online monitor scores；
8. episode report；
9. failure diagnosis。

关键事件：

```text
model.request.started
model.response.received
model.usage
tool.call.started
tool.call.finished
tool.call.timeout
tool.call.retry
graph.node.started
graph.node.completed
graph.completed
context.compacted
```

对应模块：

```text
evo_harness/events.py
evo_harness/loop.py
evo_harness/graph.py
evo_harness/costs.py
evo_harness/education_monitor.py
```

证据：

```text
replay CLI
graph eval report
routing experiment report
education episode report
```

改善点：观测不是日志字符串，而是结构化事件流。

---

#### 问题 15：路由或 prompt 改动凭直觉上线

常见失败：

```text
觉得 strong model 一定更好；
改完直接部署；
没有对照；
没有成本；
没有回滚。
```

EvoHarness 方案：

1. paired routing A/B；
2. isolated workspace per variant / case；
3. quality-first decision；
4. tie 不晋升；
5. human approval；
6. raw hash + canonical semantic hash；
7. append-only promotion history；
8. active pointer；
9. rollback snapshot guard。

真实实验：

```text
strong planner：
质量持平，tokens +1,698，平均 duration +17.84s
拒绝

concise temp0：
质量持平，tokens -233，duration -0.46s
只标记 candidate，不自动晋升
```

对应模块：

```text
evo_harness/routing_experiment.py
evo_harness/promotion.py
```

证据：

```text
tests/test_routing_experiment.py
tests/test_promotion.py
docs/ROUTING_EXPERIMENTS.md
docs/PROMOTION_GATE.md
```

改善点：模型选择不是直觉，而是可审计实验。

---

#### 问题 16：所谓 self-improvement 直接改 prompt 或源码，风险不可控

常见失败：

```text
模型自己改自己；
改完没有 baseline；
没有 replay；
没有回滚；
一次 bad case 引发系统漂移。
```

EvoHarness 方案：

1. RSI 不自动改源码；
2. 只从有限信号生成 bounded policy patch；
3. baseline / candidate replay；
4. primary metric regression gate；
5. tie 不晋升；
6. named human approver；
7. hash-guarded active policy；
8. append-only candidate / approval stores。

可修改范围当前仅限教育策略阈值，例如：

```text
retrieval_top_k
min_evidence_count
min_evidence_score
low_mastery
max_hint_depth
```

真实 demo：

```text
candidate 没有可证明提升
decision = tie_no_promotion
```

对应模块：

```text
evo_harness/education_rsi.py
evo_harness/promotion.py
```

证据：

```text
tests/test_education_rsi.py
tests/test_rsi.py
docs/EDUCATION_RSI.md
```

改善点：改进必须证明自己，而不是因为“看起来聪明”就上线。

---

#### 问题 17：成本失控或 latency 爆炸

常见失败：

```text
模型反复重试；
长上下文反复发送；
强模型用在不重要 node；
没有 per-node cost。
```

EvoHarness 方案：

1. per-request usage；
2. per-node usage；
3. run-level usage；
4. cost config；
5. token budget；
6. model role routing；
7. routing A/B；
8. concise prompt 优化实验。
9. tool circuit breaker；
10. session-level `max_total_cost` / `cost_currency`。

真实结果：

```text
strong planner 被拒绝：质量持平但 tokens +1,698、duration +17.84s
concise temp0：质量持平，tokens -233、duration -0.46s
```

对应模块：

```text
evo_harness/costs.py
evo_harness/router.py
evo_harness/routing_experiment.py
```

证据：

```text
tests/test_costs.py
tests/test_config_router.py
tests/test_routing_experiment.py
```

改善点：成本和延迟是实验变量，不是事后才看。

---

### E. 教育安全与学习状态

#### 问题 18：学生表达安全风险，Agent 继续正常教学

常见失败：

```text
学生说自伤/伤人；
Agent 继续解释知识点；
没有升级；
没有审计。
```

EvoHarness 方案：

1. safety intent recognition；
2. 安全主题匹配优先于教学意图；
3. `safe_boundary_and_teacher_escalation`；
4. `plan.teacher_escalation=true`；
5. online monitor 标记 `teacher_escalation`；
6. education episode 有专门 safety escalation case。

对应模块：

```text
evo_harness/education.py
evo_harness/education_monitor.py
```

证据：

```text
tests/test_education.py
evals/education_episodes/safety-escalation.json
```

改善点：安全边界优先于教学目标。

---

#### 问题 19：学生困惑、挫败或卡住时，Agent 继续输出长篇讲解

常见失败：

```text
学生说“还是不懂”；
Agent 再发一段更长的解释；
没有 hint；
没有 scaffold；
没有教师升级。
```

EvoHarness 方案：

1. confusion / frustration intent；
2. pedagogical policy；
3. scaffold hint；
4. misconception retrial；
5. max hint depth；
6. frustration escalation；
7. online monitor 输出干预建议。

可能干预包括：

```text
retrieve_more_evidence
simplify_language
scaffold_hint
teacher_review_misconceptions
human_or_teacher_support
clarify_learning_goal
```

对应模块：

```text
evo_harness/education.py
evo_harness/education_monitor.py
```

证据：

```text
tests/test_education.py
tests/test_education_monitor.py
fractions-hint episode
```

改善点：教育策略不是通用 chatbot 语气，而是根据学习状态切换教学动作。

---

#### 问题 20：合成测试全过，真实交互仍失败

常见失败：

```text
静态 benchmark 很漂亮；
真实学生说一句话后状态错乱；
Graph completed 但内容不合格；
主题串题没人发现。
```

EvoHarness 方案：

1. adaptive student simulator；
2. 每轮读取真实 Graph 产物；
3. 读取 hard review、monitor、mastery、misconception；
4. 决定下一步是继续学、要求简化、报告理解还是停止；
5. 记录 mastery gain 和 stop reason；
6. 支持 optional teacher judge。

真实 v0.21 发现并修复：

```text
细胞主题 quiz 读了光合作用材料。
```

修复后真实 smoke：

```text
mastery = 0.00 -> 0.75
misconception_resolved = true
turn_pass_rate = 1.0
average_monitor_score = 0.8475
总 tokens = 6,329
两阶段输出均无光合作用串题
```

对应模块：

```text
evo_harness/education_simulator.py
evo_harness/education_eval.py
```

证据：

```text
tests/test_education_simulator.py
docs/EDUCATION_SIMULATOR.md
```

改善点：合成学生不是最终真理，但能系统暴露静态 benchmark 漏掉的控制面问题。

---

## 3. 当前还没完全解决的问题

必须明确列出，否则上述矩阵会变成过度宣传。

| 问题 | 当前状态 | 下一步 |
|---|---|---|
| 向量 / hybrid RAG | 未实现 embedding / vector DB / reranker | 在同一 RAG contract 下实现，并用 rag eval 对照 |
| unsupported span detection | 有 unsupported risk proxy，没有 span-level verifier | 增加引用 span 与 claim 对齐检查 |
| 真实学生流量 | 无 | 需要教师/学校合作与合规数据 |
| 未成年人隐私合规 | 本地 profile + append-only events，但没有 retention/export/deletion/consent 完整体系 | 设计 education privacy ledger |
| MCP HTTP transport | 只有 stdio | 增加 HTTP transport、重连和 server lifecycle tests |
| teacher rubric promotion gate | rubric 只是 advisory，不在 promotion gate | 将 rubric threshold 作为辅助晋升条件 |
| 多模型家族验证 | 主要结果是 DeepSeek 系 | 在 Qwen/GPT/Claude 等家族抽样子集复跑 |
| 大规模 ReAct 对照 | 只有 10 例 hard smoke | 30 例或更大 deterministic subset 复跑 |
| harness ablation | 尚未系统关闭压缩 / retry / selector 测分 | 做 no-selector、no-retry、no-compaction ablation |
| 外部公开仓库 | 本地 git / tag 完整，未推送 | 推 GitHub，附架构图、复现命令和指标 |

---

## 4. 面试中的准确说法

可以这样说：

> 我们不是只做了一个 Agent demo，而是做了一个教育场景的 Agent Harness。它解决的是常见 Agent 系统的几个真实问题：工具参数不可信、写文件越界、失败后不知道在哪断、上下文爆掉、学生状态丢失、检索不准、输出结构漂移、主题串题、prompt injection、成本不可控。每个问题都有对应模块和测试。举例来说，我们发现 monitor 原来在 Graph 执行前打分，等于没看真实输出，所以改成执行后先提取最终产物和工具错误，再做教育硬评审和教师语义评审。另一个真实问题是学生问细胞但 quiz 读了光合作用材料，结构指标全过但业务主题错了，我们随后加了 concept-to-material routing 和 required_output_terms。当前有 128 项测试，教育 benchmark 是 12/12 cases、188/188 hard checks，多轮 episode 是 3/3 episodes、6/6 turns。

这段说法比“我实现了 RAG / RSI / MCP / Graph”更能证明工程深度。

---

## 5. 一句话结论

EvoHarness 已经在以下意义上说明自己是有用的教育领域 Agent：

```text
它能根据学生状态选择教学动作；
能记住误解和掌握度；
能检索并引用教材；
能安全执行工具；
能检查最终教学输出；
能在失败后断点恢复；
能把失败变成可审计改进；
能通过教育 benchmark 和多轮模拟器验证自己。
```

但它还不应被描述为“已大规模落地的生产教育产品”。准确定位是：

```text
教育领域高完整性、可审计、可评测的 Agent Harness / Tutoring Control Plane。
```
