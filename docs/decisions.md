# AuditFlow GRC — Day 1 Architecture & GRC Decisions

**Date:** Day 1 Kickoff
**Owner:** Youssef Boukhris (Coordinator, Controls & Risk Engine Lead)
**Aligned with:** Pair A (Loukili), Pair B (Ouail, Walid), Pair C (Marouane, Ait Ssi)

---

## 1. Blueprint Conflict Resolutions

### Conflict 1 — Risk Appetite Threshold
- **Conflict:** Blueprint §3 states `Score >= 6` requires treatment; §4 states `Score <= 6` is acceptable.
- **Decision:**
  - `Score >= 6` → **Exceeds appetite** (`exceeds_appetite: true`, mandatory treatment in Stage 4).
  - `Score <= 5` → **Acceptable** (`exceeds_appetite: false`, decision `Accept`).

### Conflict 2 — Residual Risk Formula (Current vs. Post-Treatment)
- **Conflict:** Current-risk formula `L = clamp(L_base - floor(Maturity / 2), 1, 4)` only lowers `L` by 1 at `Maturity = 3` (e.g., `RSK-01` drops from `L=4` to `L=3`, score `12`), whereas Blueprint §4 shows `L=1`, score `4`.
- **Decision:**
  - **Stage 3 (Current Risk — Youssef):** Keep `L = clamp(L_base - floor(Maturity / 2), 1, 4)` strictly for Inherent/Current Risk.
  - **Stage 4 (Post-Treatment Residual Risk — Walid):** Apply a separate explicit residual-risk rule once mapped controls reach `target_maturity >= 3` (reduces residual likelihood by `target_maturity`, clamped to `[1, 4]`, bringing `L=4` down to `L=1`). Any residual risk remaining at `Score == 4` (Medium) sets `requires_ciso_signoff: true`.

### Conflict 3 — RSK-02 Likelihood (`Internal` vs. `L = 4`)
- **Conflict:** Blueprint §3 labels `RSK-02` as *Internal Admin Console & IdP* (`L_base = 2`), yet scores `L = 4`.
- **Decision:** Classify the Cloud IdP component (`AST-02`) as **`internet`** exposure (`L_base = 4`), keeping `L = 4` consistent with the deterministic formula.

---

## 2. Cross-Stage Schema Alignments (Frozen on Day 1)

1. **`ExposureLevel` enum (4 values):** `internet` (`4`), `partner_vpn` (`3`), `internal` (`2`), `air_gapped` (`1`). Legacy `"restricted"` is normalized to `"air_gapped"` in `schemas.py`.
2. **Multi-control maturity aggregation:** If multiple `existing_controls` match the same `(asset, control_family)`:
   - Asset-scoped controls (`asset_id` in `control.asset_ids`) take priority over organization-wide controls (`asset_ids == []`).
   - If multiple matching controls remain, take `min(maturity)` (conservative audit rule: weakest link governs).
   - If no matching control exists, default `maturity = 0`.
3. **CIA Impact (`RiskItem.cia_impact`):** Stage 3 computes `impact` from the asset's compromised CIA dimensions (`max` of compromised dimensions, `1..4`) and ensures `RiskItem.impact == max(cia_impact.C, cia_impact.I, cia_impact.A)`.
4. **Determinism Rule:** All threat matches, risk scores, priorities, and ISO/CIS mappings are computed strictly from YAML + Python rules — never from the optional LLM layer (`stage5_llm.py`).
