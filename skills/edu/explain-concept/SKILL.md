# edu.explain-concept

用于把一个教学材料中的概念解释给指定受众。

## 输入

- `concept`：概念名。
- `audience`：受众，必须从枚举中选择。
- `material_path`：材料路径，默认为 `edu/materials/photosynthesis.md`。

## 输出

- 核心定义
- 生活化类比
- 三个关键点
- 两个常见误解
- 三个自测问题

## 边界

- 只能基于材料事实。
- 类比必须标注为类比。
- 不做评分，不采集学生个人信息。
