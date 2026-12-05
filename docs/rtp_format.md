# Stage 4 & Stage 5 — RTP, Residual Risk & Control Audit Card Format

**Modules:** `backend/pipeline/stage4_rtp.py`, `backend/pipeline/stage5_llm.py`
**Owner:** Walid El Abbouti (Pair B)
**Aligned with:** `docs/decisions.md`, `knowledge_base/controls.yaml`, `backend/models/schemas.py`

---

## 1. Inputs & Knowledge Base Mapping
Stage 4 receives from Stage 3 and Stage 1:
- `risks: list[RiskItem]`
- `organization_context: OrganizationContext` (provides `risk_appetite_threshold`, default `6`)
- `knowledge_base/controls.yaml` indexed by `control_family` (`WAF_API`, `IAM_MFA`, `BACKUP_IMMUTABLE`, `ENCRYPTION`, `SDLC_CI`, `LOGGING_SIEM`)

---

## 2. Deterministic Treatment Rules (`RTPItem`)

### A. Decision & Appetite Check (Conflict 1 Resolution)
- If `risk.score < risk_appetite_threshold` (default `<= 5`):
  - `decision = "Accept"`
  - `priority = "NONE"`
  - `horizon = "Ongoing (Quarterly Review)"`
- If `risk.score >= risk_appetite_threshold` (default `>= 6`):
  - If `risk.control_family == "BACKUP_IMMUTABLE"` (ransomware / backup encryption):
    `decision = "Mitigate + Transfer"`
  - Else:
    `decision = "Mitigate"`

### B. Priority & Remediation Horizon
| Condition | `priority` | Default `horizon` |
| :--- | :---: | :--- |
| `risk.score < threshold` (`<= 5`) | `NONE` | `"Ongoing (Quarterly Review)"` |
| `risk.rating == "CRITICAL"` (`12..16`) | `P0` | `"0-7 days"` (`IAM_MFA`), `"0-21 days"` (`BACKUP_IMMUTABLE`), `"0-14 days"` (default) |
| `risk.rating == "HIGH"` (`8..9`) | `P1` | `"30 days"` |
| `risk.rating == "MEDIUM"` (`6..7`) | `P2` | `"60 days"` |

### C. Post-Treatment Residual Risk (Conflict 2 Resolution)
- For **`Accept`** risks (`score < threshold`):
  - `target_maturity = risk.control_maturity`
  - `residual_likelihood = risk.likelihood`
  - `residual_impact = risk.impact`
  - `residual_score = risk.score`
  - `residual_rating = risk.rating`
  - `requires_ciso_signoff = False`
- For **treated** risks (`Mitigate` / `Mitigate + Transfer`), using `target_maturity` from `controls.yaml` (`>= 3`, default `3`):
  - `residual_likelihood = max(1, min(4, risk.likelihood - target_maturity))`
  - `residual_impact = risk.impact`
  - `residual_score = residual_likelihood * residual_impact`
  - `residual_rating = score_to_rating(residual_score)`
  - `requires_ciso_signoff = (residual_score >= 4)` *(any residual risk remaining at Score 4 / Medium requires CISO sign-off)*

---

## 3. Control Implementation Audit Cards (`ControlAuditCard`)
Generated 1-to-1 for every **treated** risk (`exceeds_appetite == True`):
- `card_id`: sequential `"CARD-01"`, `"CARD-02"`, ...
- `risk_id`: linked `RiskItem.risk_id`
- `mandatory`: `True`
- `title`, `iso_27001_controls`, `cis_v8_controls`, `engineering_steps`, `verification_checklist`, `kpis_kris`: sourced deterministically from `controls.yaml` by `control_family`
- `target_assets`: derived from the target asset(s) of the `RiskItem`
- `narrative_enriched`: `False` by default

---

## 4. Stage 5 Optional AI Layer (`stage5_llm.py`)
- Strictly optional prose contextualization tailored to `asset.tech_stack` (sets `narrative_enriched = True` when active).
- **Determinism Guarantee:** Never alters `decision`, `priority`, `target_maturity`, `residual_*`, or ISO/CIS mappings.
- **Offline Fallback:** If offline or no API key is configured, returns the exact Stage 4 deterministic output with `narrative_enriched = False`.