# Stage 3 — Deterministic ISO 27005 / EBIOS RM Scoring Rules

**Module:** `backend/pipeline/stage3_risk.py`
**Owner:** Youssef Boukhris (Pair A)

---

## 1. Inputs per Matched Threat Scenario
From Stage 1 (`InformationSystemInput` / `CanonicalSystemGraph`) and Stage 2 (matched threat scenario):
- Target asset(s): `exposure`, `cia_req` (`C`, `I`, `A` in `1..4`)
- Threat scenario: `threat_id`, `affected_cia` (subset of `["C", "I", "A"]`), `control_family`
- Organization context: `risk_appetite_threshold` (default `6`)
- Existing controls matching `control_family` (and asset scope)

---

## 2. Step-by-Step Deterministic Formulas

### A. Impact (`I`, range `1..4`)
- For each dimension `d` in `{"C", "I", "A"}`:
  - If `d` is compromised by the threat, take the maximum `asset.cia_req[d]` across target assets.
  - Otherwise, set the unaffected dimension to `1` (baseline) so `RiskItem.cia_impact.max_impact == I`.
- Overall Impact:
  `I = max(compromised CIA values)` (clamped to `1..4`).

### B. Base Likelihood (`L_base`, range `1..4`)
Lookup from target asset `exposure` (if multiple target assets, take `max` exposure):

| `ExposureLevel` | `L_base` |
| :--- | :---: |
| `internet` | `4` |
| `partner_vpn` | `3` |
| `internal` | `2` |
| `air_gapped` | `1` |

### C. Control Maturity Dampening (`L`, range `1..4`)
Find `maturity` (`0..4`) for the threat's `control_family`:
- Prefer asset-scoped `ExistingControl` entries; fall back to org-wide (`asset_ids == []`).
- If multiple apply, use `min(maturities)`; if none exist, `maturity = 0`.
- Dampened Likelihood:
  `L = max(1, min(4, L_base - (maturity // 2)))`

| Maturity | Label | Likelihood Reduction |
| :---: | :--- | :---: |
| `0` | None | `0` |
| `1` | Ad-hoc | `0` |
| `2` | Defined | `-1` |
| `3` | Managed | `-1` |
| `4` | Automated / Optimized | `-2` |

### D. Risk Score, Rating & Appetite (`Score`, range `1..16`)
- `Score = L * I`
- Severity bands (matches `schemas.score_to_rating`):
  - `1..3` → `LOW`
  - `4..6` → `MEDIUM`
  - `8..9` → `HIGH`
  - `12..16` → `CRITICAL`
- Appetite check:
  - `exceeds_appetite = (Score >= risk_appetite_threshold)` (default `6`).

---

## 3. 4x4 Heatmap Matrix
Stage 3 builds all **16** `(likelihood, impact)` cells (`L in 1..4`, `I in 1..4`) with:
- `score = L * I`
- `rating = score_to_rating(score)`
- `risk_ids`: sorted list of matching `risk_id`s
- `count = len(risk_ids)`

---

## 4. Determinism Guarantee
- Same input always produces byte-identical scores, ratings, and heatmap cell counts.
- Risks are ordered deterministically by `(-score, -impact, -likelihood, threat_id, target_asset_ids)`.
