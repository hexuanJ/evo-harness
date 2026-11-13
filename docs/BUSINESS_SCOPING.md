# Business scoping

为了避免“做一个通用 Agent demo”，每个新能力都必须绑定一个业务锚点。

## 选场景标准

| 问题 | 为什么重要 |
|---|---|
| 有真实输入数据吗？ | 没有输入就只是 toy demo |
| 有明确输出物吗？ | 没有输出物就无法验收 |
| 有可衡量 KPI 吗？ | 没有 KPI 就无法评估改进 |
| 高频吗？ | 低频场景不值得先做自动化 |
| 出错代价可控吗？ | 第一阶段要避免高风险写操作 |
| 是否需要敏感数据？ | 第一阶段避免 PII、支付、生产写操作 |
| 当前 harness 能支撑吗？ | 不要在内核不稳时做复杂业务 |

## 当前选择：教育场景

选择教育场景中的一个具体失败模式作为第一个业务锚点：

```text
学生求助 -> AI 直接给答案 -> 学生说“我懂了” -> 误解未解决 -> 延迟/迁移测试失败
```

这叫 **illusory mastery**。它比“生成一段讲解”更危险，因为系统和学生都会误判学习已经发生。

选择这个窄场景的理由：

1. 有明确输入：学生求助、误解陈述、教材证据、前置概念状态。
2. 有明确输出：hint、误解诊断、mastery check、delayed/transfer 结果和 teacher case report。
3. 有可衡量 KPI：unsafe direct-answer leak、bottom-out、misconception recurrence、delayed retention、transfer pass。
4. 高频：课后自学和作业纠错是高频学习场景。
5. 出错代价可控：第一阶段不诊断真实学生、不写入教务系统、不采集未成年人 PII。
6. 现有 harness 能支撑：安全短路、路由、记忆、RAG gate、hard review 和 replay 都已存在。

## 当前业务闭环

```text
student request
  -> safety short-circuit
  -> prerequisite gate
  -> misconception-first routing
  -> hint ladder / grounded teaching
  -> immediate mastery check
  -> delayed post-test
  -> transfer test
  -> teacher escalation / case report
  -> benchmark replay / bounded RSI
```

产品闭环的详细指标见 `docs/PRODUCT_POSITIONING.md`。

## 明确不做

- 不采集学生个人信息。
- 不自动给学生成绩定性。
- 不写入真实教务系统。
- 不用一次生成结果承诺教学效果。
- 不做宠主/学生社区、内容 feed 和社交功能。
- 不做泛化的课程创作平台。

## 电商为什么暂缓

电商不是不合适，而是当前缺少真实业务数据：

- 商品主数据
- 库存数据
- 价格和促销约束
- 点击、转化、退款数据
- 内容合规规则

如果没有这些数据，生成文案只能叫“文本 demo”，不能叫业务落地。

## 后续教育扩展

这些扩展只有在 Mastery Fidelity Benchmark 证明主闭环后才会做：

| Skill | 输入 | 输出 | KPI |
|---|---|---|---|
| 作业反馈 | 学生作答、评分标准、关联误解 | 反馈草稿 + misconception map | teacher adoption / misconception recurrence |
| 备课大纲 | 章节、课时、常见误解、前置图 | 教案草稿 + checkpoint 题 | teacher edit distance / prerequisite coverage |
| 班级学情摘要 | 匿名化 mastery/misconception events | 教师干预清单 | intervention precision / unresolved gap reduction |
