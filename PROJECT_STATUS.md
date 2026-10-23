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
