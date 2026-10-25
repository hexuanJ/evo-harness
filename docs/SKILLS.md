# Skills

Skill 是一个可版本化的业务能力包。它不是普通 prompt，而是包含：

```text
业务身份
输入契约
任务模板
额外指令
所需工具
版本号
来源文件
```

## 当前目录约定

```text
skills/<scenario>/<skill-name>/
  skill.json
  SKILL.md
```

## skill.json 核心字段

| 字段 | 含义 |
|---|---|
| `id` | 全局唯一 ID，例如 `edu.explain-concept` |
| `version` | 版本号 |
| `scenario` | 业务域，例如 `education` |
| `description` | 给人和调试者看的说明 |
| `instructions` | 激活 Skill 后追加给模型的指令 |
| `task_template` | 根据输入渲染成具体任务 |
| `input_schema` | 输入契约，校验必填、类型、枚举 |
| `required_tools` | Skill 需要的工具 |

## 当前命令

```bash
evo-harness skills list
evo-harness skills show edu.explain-concept
evo-harness run \
  --skill edu.explain-concept \
  --input 'concept=光合作用' \
  --input 'audience=初中生'
```

## 原则

1. Skill 必须绑定业务场景。
2. 输入必须可校验。
3. 工具依赖必须显式声明。
4. 版本必须可追溯。
5. 没有评估集之前不自动进化。
