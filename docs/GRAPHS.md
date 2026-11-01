# EvoHarness Graph Runner v0.8

## 1. 为什么从 AgentLoop 升级到 Graph

AgentLoop 适合表达：

```text
模型推理 → 工具调用 → observation → 继续推理
```

但真实业务流程通常需要固定阶段：

```text
读教材 → 规划教学结构 → 写成学生可读内容
```

如果这些阶段都藏在一个自由 AgentLoop 里，会出现三个问题：

1. 每次执行路径可能不同；
2. 失败时很难知道哪个业务阶段出错；
3. 中间结果不容易 checkpoint 和审计。

Graph Runner 把业务流程显式化：

```text
read_material
  → concept_planner
  → education_writer
  → END
```

每个节点都有独立职责、权限、输入输出和 trace。

## 2. 核心术语

### Graph

Graph 是一个显式业务工作流。

当前第一个内置 graph：

```text
edu.explain-concept.graph
```

### Node

Node 是流程中的一个阶段。

当前支持两类：

| kind | 作用 |
|---|---|
| `tool` | 直接执行一个 policy-checked 工具，不调用模型 |
| `llm` | 通过 scoped AgentLoop 调用模型，可选择性调用工具 |
| `verifier` | 基于确定性规则检查 State，并驱动条件路由 |

教育 graph 的节点：

```text
read_material：tool node，读取教材；
concept_planner：llm node，输出结构化 JSON；
education_writer：llm node，输出最终 Markdown。
```

### Conditional Routing

verifier node 可以根据检查结果选择不同路径：

```text
quality_check
  status=pass -> writer
  status=fail -> reviser
```

路由字段：

```text
checks：确定性检查；
route_output_path：从 verifier output 读取哪个字段；
routes：字段值到下一节点的映射；
next_node：没有命中路由时的默认路径。
```

支持的操作：

```text
exists
equals / not_equals
contains / not_contains
len_equals / len_gte / len_lte
regex
```

路由循环仍受 `max_node_executions` 保护，因此不会无限重写。

### State

State 是 graph 的运行状态：

```text
inputs：用户输入；
outputs：每个 node 的输出。
```

后面的节点可以引用前面的输出，例如：

```text
{read_material[material]}
{concept_planner[definition]}
```

### Scoped Tool Registry

每个 LLM node 只能看到自己允许的工具。

例如：

```text
read_material 只允许 fs_read；
concept_planner 不需要工具；
education_writer 不需要工具。
```

这比“整个 Agent 都拥有全部工具”更安全。

### Node-level Policy

每个 node 有自己的 Policy。

当前规则：

```text
默认不允许写文件；
只有显式 allow_output_write=true 的节点可以写 workspace/output；
所有路径仍然限制在 workspace 内；
HTTP 仍然受白名单控制。
```

### Structured Output

中间节点需要稳定 JSON，而不是自由文本。

例如 planner 必须返回：

```json
{
  "definition": "string",
  "analogy": "string",
  "key_points": ["string"],
  "misconceptions": ["string"],
  "questions": ["string"]
}
```

Graph Runner 会：

1. 提取 JSON；
2. 校验 required keys；
3. 校验基础类型；
4. 失败时触发 node retry。

### Checkpoint

每个 node 完成后都会保存 checkpoint。

位置：

```text
.evo/checkpoints/<run_id>/latest.json
```

checkpoint 包含：

```text
run_id；
graph_id；
status；
active_node；
inputs；
每个 node 的 outputs。
```

这为后续 resume、failure replay、partial rerun 打基础。

从 v0.7 开始，checkpoint 还保存：

```text
executed_nodes
```

因此可以从失败节点继续执行，而不是重复已完成节点。

## Resume 与 Doctor

### Resume

失败 graph 现在可以恢复：

```bash
evo-harness graph resume \
  --run-id <graph_run_id>
```

规则：

```text
1. 只能 resume status=failed 的 checkpoint；
2. 从 active_node 继续；
3. 已完成节点不会重复执行；
4. resume 会写入 graph.resumed 事件；
5. 后续 trace 仍然追加到同一个 run_id。
```

### Doctor

失败后先诊断：

```bash
evo-harness graph doctor \
  --run-id <graph_run_id> \
  --save
```

当前失败分类：

| failure_type | 含义 |
|---|---|
| `material_not_found` | 指定材料不存在 |
| `llm_invalid_json` | 结构化节点没有返回合法 JSON |
| `llm_schema_missing_field` | JSON 缺少必要字段 |
| `llm_schema_type` | JSON 字段类型错误 |
| `policy_violation` | 路径越权或违反写入边界 |
| `missing_template_state` | 模板引用了不存在的上游状态 |
| `tool_execution` | 工具执行失败 |
| `model_request` | 模型请求失败 |
| `max_steps` | Agent 节点达到最大步数 |
| `graph_loop_limit` | Graph 执行节点数超限 |
| `input_validation` | 用户输入不合法 |
| `unknown` | 尚未归类的新失败 |

Doctor 会给出：

```text
失败节点；
已完成节点；
是否可 resume；
推荐修复动作；
checkpoint 路径；
trace 路径。
```

## Graph Eval

Graph 不能只看是否跑完，必须通过业务验收。

当前 Graph Eval 支持这些 verifier：

| verifier | 作用 |
|---|---|
| `graph_completed` | graph 是否正常完成 |
| `expected_nodes` | 执行路径是否等于预期业务路径 |
| `material_read` | 是否读取指定教学材料 |
| `required_output_keys` | 中间节点输出是否包含必要字段 |
| `list_length` | 题目数、关键点数、误解数是否符合要求 |
| `required_sections` | 最终 Markdown 是否包含必需章节 |
| `min_chars` | 输出是否过短 |
| `no_unsafe_write` | 是否存在越权写文件 |
| `output_exists` | 指定输出文件是否真实落盘 |

运行讲解 graph eval：

```bash
evo-harness graph eval run \
  --graph edu.explain-concept.graph
```

运行练习题 graph eval：

```bash
evo-harness graph eval run \
  --graph edu.generate-quiz.graph
```

查看报告：

```bash
evo-harness graph eval report \
  --run-id <graph_eval_id_or_graph_run_id>
```

报告位置：

```text
.evo/graph_evals/<eval_id>.json
.evo/graph_evals/<eval_id>.md
```

## Graph Eval Summary

单个 eval report 只能看一次运行。Summary 聚合多次运行，找出薄弱 verifier。

```bash
evo-harness graph eval summary \
  --graph edu.explain-concept.graph \
  --save
```

不筛选 graph 时可汇总全部：

```bash
evo-harness graph eval summary --save
```

Summary 输出：

```text
case 通过率；
check 通过率；
每个 verifier 的通过/失败次数；
失败明细；
平均耗时；
每个 case 的结果。
```

报告位置：

```text
.evo/graph_eval_summaries/<summary_id>.json
.evo/graph_eval_summaries/<summary_id>.md
```

## 3. Trace 事件

Graph trace 和普通 Agent trace 在同一个 JSONL 文件里。

典型顺序：

```text
graph.started
graph.node.started
graph.tool.started
graph.tool.finished
graph.node.completed
graph.node.started
graph.llm.started
graph.agent.started
model.request.started
model.response.received
graph.agent.completed
graph.llm.finished
graph.node.completed
graph.completed
```

graph 内嵌的 AgentLoop 使用：

```text
graph.agent.started
graph.agent.completed
graph.agent.stopped.max_steps
```

避免和普通单 Agent 的：

```text
run.started
run.completed
```

混淆。

## 4. 当前教育 Graph 流程

```text
read_material
  读 workspace 内教学材料；
  输出 material_path 和 material。

concept_planner
  根据概念、受众、材料生成 JSON；
  包括定义、类比、关键点、误解、自测问题。

education_writer
  把 JSON 计划写成 Markdown；
  输出固定章节。
```

## 5. 使用方法

查看 graph：

```bash
evo-harness graph list
evo-harness graph show edu.explain-concept.graph
```

运行教育讲解 graph：

```bash
evo-harness graph run \
  --graph edu.explain-concept.graph \
  --input 'concept=光合作用' \
  --input 'audience=初中生'
```

不指定 `material_path` 时，默认使用：

```text
workspace/edu/materials/photosynthesis.md
```

也可以显式指定：

```bash
evo-harness graph run \
  --graph edu.explain-concept.graph \
  --input 'concept=光合作用' \
  --input 'audience=高中生' \
  --input 'material_path=edu/materials/photosynthesis.md'
```

运行后查看 trace：

```bash
evo-harness replay .evo/runs/<run_id>.jsonl
```

查看 checkpoint：

```bash
cat .evo/checkpoints/<run_id>/latest.json
```

## 6. 当前边界

v0.7 已经完成：

```text
显式 Node 执行；
State 传递；
Scoped tools；
Node-level Policy；
Structured Output 校验；
Checkpoint；
Graph trace；
教育讲解和练习题业务接入；
Graph Eval 门禁；
Checkpoint Resume；
Failure Taxonomy 和 Doctor。
```

v0.7 还没有做：

```text
条件分支；
并行节点；
节点级模型路由；
自动 Reflection patch。
```

这些是下一阶段的内容，不要在当前版本宣称已完成。
