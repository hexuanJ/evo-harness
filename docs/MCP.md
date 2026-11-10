# Model Context Protocol Bridge

EvoHarness v0.22 adds a stdio MCP client and governance-preserving bridge.

## What it does

1. Reads a versioned MCP config.
2. Launches one stdio MCP server per entry.
3. Performs JSON-RPC `initialize`, `notifications/initialized`, `tools/list`
   and `tools/call`.
4. Converts remote tools into native `Tool` contracts:
   - `mcp__<server>__<tool>` local names;
   - remote `inputSchema` becomes the harness JSON Schema;
   - MCP content is normalized into `ToolResult`.
5. Projects tools into the existing `ToolRegistry`.

## What it intentionally does not do

The bridge is **not** a second execution path.  MCP calls still pass through:

1. JSON Schema validation;
2. explicit external-tool approval;
3. timeout;
4. secret redaction;
5. content guard;
6. JSONL trace;
7. token / duration observability.

MCP can simplify tool discovery and interoperability, but it does not replace
harness governance.

## Configuration

```json
{
  "version": 1,
  "servers": [
    {
      "name": "education-tools",
      "command": ["/absolute/path/to/mcp-stdio-server"],
      "request_timeout_seconds": 10,
      "startup_timeout_seconds": 10,
      "tool_timeout_seconds": 30,
      "approval_required": true
    }
  ]
}
```

`approval_required` is recorded, but the projected `Tool` always sets
`approval_required=true`.  Config cannot turn off approval for MCP.

## Run with MCP

```bash
evo-harness run \
  --mcp-config configs/mcp.example.json \
  --require-approval external \
  "Use the approved MCP tool to complete this task"
```

`--require-approval external` is mandatory when `--mcp-config` is supplied.
Without it, CLI fails before any MCP server starts.  At runtime, missing or
denying approval falls back to `DenyByDefaultApprovalProvider`.

## Security model

- MCP server launch is explicit configuration, never default.
- Tool names are namespaced to avoid collisions.
- Every remote tool is `danger_level=external`.
- Every remote call requires approval.
- Arguments are redacted before approval prompts.
- The bridge never treats MCP tool descriptions or tool output as instructions.
