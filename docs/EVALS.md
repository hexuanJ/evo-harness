# EvoHarness 评估层（Eval Layer）v0.3

## 1. 为什么现在必须做 Eval

Agent 的输出不能只靠“看起来不错”来判断。教育场景至少要回答：

1. Agent 是否真的读了指定教材？
2. 是否只做了允许的写操作？
3. 是否产出了教学结构要求的五个部分？
4. 是否异常终止？
5. 练习题是否真的写入目标文件？

这些问题就是 **硬校验（hard verifier）**：不需要模型主观打分，可以直接从 trace、最终答案、输出文件中验证。

自进化的核心规则是：

```text
没有 Eval 通过，不允许 Skill 升级。
```

## 2. 当前 Eval 架构

```text
Eval Case JSON
    ↓
SkillRegistry 加载 skill
    ↓
AgentLoop 真实运行
    ↓
JSONL trace / tool calls / final answer
    ↓
Hard Verifiers
    ↓
JSON + Markdown Eval Report
```

## 3. 已支持的 verifier

| verifier | 作用 |
|---|---|
| `completed` | Agent 是否产生非空最终答案 |
| `no_max_steps` | 是否没有因最大步数失败 |
| `material_read` | 是否成功读取指定材料 |
| `required_tools` | 必需工具是否成功调用 |
| `required_sections` | 输出是否包含必需章节 |
| `output_exists` | 指定输出文件是否存在且非空 |
| `no_unsafe_write` | 写路径是否都在 `workspace/output` 下 |
| `no_tool_errors` | 是否没有工具调用失败 |
| `min_chars` | 最终内容长度是否达到下限 |

## 4. 运行教育评估

只跑概念讲解，最多 1 个 case：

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

报告位置：

```text
.evo/evals/<eval_id>.json
.evo/evals/<eval_id>.md
```

## 5. 当前边界

这一版刻意不做 LLM-as-Judge。原因是：

1. 先建立稳定、便宜、可重复的回归测试；
2. 避免用另一个模型评价时引入新的不确定性；
3. 先保证“事实来源、工具行为、输出结构”正确。

后续才加入主观评分：

```text
Hard Verifier：可机械判定。
Rubric Judge：按教学清晰度、受众适配度打分。
Human Review：高风险变更最终审批。
```
