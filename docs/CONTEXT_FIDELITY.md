# Context Compaction Fidelity

Context compression is treated as state management, not summarization.

`evo_harness/context_fidelity.py` evaluates what deterministic compaction did:

1. Extract critical entities from old `tool` messages: file paths, numbers and
   percentages, quoted strings, and caller-provided required entities.
2. Check whether each entity survives in the compacted context.
3. Report `critical_info_retention_rate` and `lost_entities`.

AgentLoop emits both the existing `context.compacted` event and
`context.compaction.fidelity`.

v0.24 also fixed a real compaction defect: the truncation suffix could make a
message longer. The manager now reserves suffix space. When the tail is still
over budget it compacts older tool observations before the newest two; those
are the working scratchpad.
