from __future__ import annotations

from .graph import END, GraphDefinition, GraphNode


def education_explain_graph() -> GraphDefinition:
    """First business graph: grounded explanation for education materials."""

    reader = GraphNode(
        name="read_material",
        kind="tool",
        description="Read the requested teaching material inside the workspace.",
        next_node="concept_planner",
        tool_name="fs_read",
        args_template={"path": "{material_path}"},
        output_map={
            "material_path": "data.path",
            "material": "data.content",
        },
    )

    planner = GraphNode(
        name="concept_planner",
        kind="llm",
        description="Extract a grounded education explanation plan.",
        next_node="education_writer",
        system_prompt="""You are an education content planner.

Rules:
1. Use only the supplied material for facts.
2. Mark analogies as analogies.
3. Adapt terminology to the requested audience.
4. Return only a JSON object.
5. Do not add markdown fences or explanations.
""",
        task_template="""材料：
{read_material[material]}

受众：{audience}
概念：{concept}

请返回 JSON，字段如下：
{{
  "definition": "一句话核心定义",
  "analogy": "一个生活化类比，并说明这是类比",
  "key_points": ["三个关键点"],
  "misconceptions": ["两个常见误解"],
  "questions": ["三个自测问题"]
}}
""",
        structured_output=True,
        output_schema={
            "type": "object",
            "required": [
                "definition",
                "analogy",
                "key_points",
                "misconceptions",
                "questions",
            ],
            "properties": {
                "definition": {"type": "string"},
                "analogy": {"type": "string"},
                "key_points": {"type": "array"},
                "misconceptions": {"type": "array"},
                "questions": {"type": "array"},
            },
        },
    )

    writer = GraphNode(
        name="education_writer",
        kind="llm",
        description="Render the final audience-friendly education explanation.",
        system_prompt="""You are a Chinese education content writer.

Rules:
1. Use only facts from the planner.
2. Preserve the required section order.
3. Keep language appropriate for the requested audience.
4. Do not add unsupported facts.
""",
        task_template="""请把以下教学计划写成 Markdown。

受众：{audience}
概念：{concept}

教学计划：
{concept_planner[definition]}
{concept_planner[analogy]}
{concept_planner[key_points]}
{concept_planner[misconceptions]}
{concept_planner[questions]}

必须使用这些章节标题：
## 核心定义
## 类比
## 关键点
## 常见误解
## 自测问题
""",
        structured_output=False,
    )

    return GraphDefinition(
        id="edu.explain-concept.graph",
        name="教育概念讲解 Graph",
        description=(
            "Read teaching material, plan a grounded explanation, then render it "
            "for the requested audience."
        ),
        scenario="education",
        skill_id="edu.explain-concept",
        input_schema={
            "type": "object",
            "properties": {
                "concept": {"type": "string"},
                "audience": {
                    "type": "string",
                    "enum": [
                        "小学高年级",
                        "初中生",
                        "高中生",
                        "大学生",
                        "成人初学者",
                    ],
                },
                "material_path": {
                    "type": "string",
                    "default": "edu/materials/photosynthesis.md",
                },
            },
            "required": ["concept", "audience"],
        },
        start="read_material",
        nodes={
            "read_material": reader,
            "concept_planner": planner,
            "education_writer": writer,
        },
    )


BUILTIN_GRAPHS = {
    "edu.explain-concept.graph": education_explain_graph,
}


def list_builtin_graphs() -> list[str]:
    return sorted(BUILTIN_GRAPHS)


def get_builtin_graph(graph_id: str) -> GraphDefinition:
    try:
        return BUILTIN_GRAPHS[graph_id]()
    except KeyError as exc:
        raise KeyError(
            f"graph not found: {graph_id}; available: {', '.join(list_builtin_graphs())}"
        ) from exc
