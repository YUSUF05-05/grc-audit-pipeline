# AuditFlow GRC — Automated IS Architecture-to-GRC Audit & Risk Pipeline

## Branching & Team Rules
- `main`: Protected, demo-ready only. No direct pushes.
- `dev`: Daily integration branch. All work enters via Pull Request with 1 pair-partner review + passing `pytest`.
- Feature branches: `feat/<name>-<topic>` (e.g., `feat/youssef-risk-engine`).
- Daily cadence: 09:30 standup (15 min) | 19:00 sync & pipeline smoke test.
- Escalation rule: Stuck > 2 hours -> ask pair partner -> then Youssef.
- Determinism rule: All risk scores come strictly from YAML + Python rules, never from the LLM layer.

## Quick Setup (Git Bash on Windows)
```bash
python -m venv .venv
source .venv/Scripts/activate
pip install -r requirements.txt
pytest
```

## Architecture migration status

See [docs/migration.md](docs/migration.md) for the original/new architecture
differences, migration reasons, completed components, known gaps and a fixed
milestone checklist. **Migration is in progress:** `backend/main.py` still runs
the existing application; `arch/` is the independent target runtime.

The target design is documented in [arch/README.md](arch/README.md). It keeps
field-only data in one categorized `arch/models/` tree, interfaces outside the
backend and behavior under `arch/backend/`.

## Earlier backend shared-contract refactor

See [docs/contracts.md](docs/contracts.md) for the earlier `backend/contracts/`
extraction used by the existing app. Its per-area model layout is distinct from
the central target `arch/models/` structure; it is not the completed runtime migration.

## Dataset access

See [docs/datasets.md](docs/datasets.md) for validated rule loading, the knowledge-base
manifest, pinned snapshots and how module owners register their policy resources.
