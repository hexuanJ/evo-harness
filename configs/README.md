# Configs

`*.example.json` are schemas and examples, not active configuration.

## Model routing

`model_routing.example.json` is versioned as schema `version: 1`.

Graph LLM nodes declare only a logical role:

```python
GraphNode(model_role="planner")
GraphNode(model_role="writer")
```

The runtime resolves that role through a routing file:

```json
{
  "version": 1,
  "default": {"model": "deepseek-flash", "temperature": 0.2},
  "roles": {
    "planner": {"model": "deepseek-v4-pro", "temperature": 0.1},
    "writer": {"model": "deepseek-flash", "temperature": 0.2}
  }
}
```

Unknown roles fail before graph execution.

## Cost

`cost.example.json` is also schema `version: 1`.  Prices shown as zero are
placeholders and will make `pricing_known=true`; replace them with a sourced,
dated price snapshot before using cost numbers externally.

```json
{
  "version": 1,
  "prices": {
    "deepseek-flash": {
      "input_per_million": 0,
      "output_per_million": 0,
      "currency": "CNY"
    }
  }
}
```
