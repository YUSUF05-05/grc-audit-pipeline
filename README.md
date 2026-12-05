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
