# Project status

## Done

- EvoHarness v0 source initialized on system disk.
- Python environment installed.
- 2/2 smoke tests pass.
- CLI installed and verified.
- Event-sourced agent loop implemented.
- Workspace confinement and HTTP allowlist implemented.
- Reference repositories downloaded or snapshotted.
- Large artifact directories created on data disks.

## Pending

- crewAI source snapshot is postponed because GitHub transfer repeatedly failed.
- First real model run requires `OPENAI_API_KEY`.
- Next implementation increment: skill registry, graph runner, eval runner.

## Commands

```bash
cd /home/xhjia/agent-harness-lab/evo-harness
source .venv/bin/activate
pytest -q
evo-harness --help
bash scripts/verify_repos.sh
python3 scripts/check_env.py
```

## Runtime smoke test

- Provider connectivity: passed with DeepSeek `/v1/models`.
- Plain model call: passed.
- Full tool loop: passed.
  - `fs_read`
  - `list_workspace`
  - `fs_write`
  - post-write verification
- Default model configured as `deepseek-flash`.
- Complex reasoning can switch to `deepseek-v4-pro`.

## v0.2 Skill Layer

- Added education as the first business anchor.
- Added `Skill` and `SkillRegistry`.
- Added versioned skill manifests.
- Added input schema validation for required fields, types, enums, ranges, and lengths.
- Added `evo-harness skills list/show`.
- Added `--skill` and repeatable `--input` to `run`.
- Added education skills:
  - `edu.explain-concept`
  - `edu.generate-quiz`
- Real model runs passed for both skills.
- Quiz output correctly stayed under `workspace/output`.
- Tests increased from 2 to 7.
