# edu.generate-quiz

根据教学材料生成练习题。

## 输入

- `topic`：主题。
- `audience`：受众。
- `question_count`：题目数量，默认 3。
- `material_path`：材料路径。
- `output_path`：输出路径，必须位于 `workspace/output` 下。

## 输出

练习题文件，每题包含题目、答案、解析。

## 边界

- 不采集学生个人信息。
- 不生成成绩评价。
- 不把练习结果写入学生档案。
