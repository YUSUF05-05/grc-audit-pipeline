"""Multi-tab Excel register exporter for AuditFlow GRC.

Owner: Mohamed Amine Ait Ssi (Pair C - Reports & Delivery).

Renders a validated :class:`AssessmentResponse` into a styled workbook with the
tabs required by the blueprint - Summary, Risk_Eval, RTP, Control_Cards - plus a
Heatmap tab. Uses openpyxl (already a project dependency). Pure presentation: no
scores are computed here, only laid out.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import List, Union

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from backend.contracts.domain.assessment.models.response import AssessmentResponse
from backend.contracts.common.models.rating import RiskRating
from backend.contracts.common.rating import score_to_rating

PathLike = Union[str, Path]

NAVY = "0F2A53"
SLATE = "33415C"
RATING_FILL = {
    "CRITICAL": "B4232A",
    "HIGH": "E06C1F",
    "MEDIUM": "F3C53D",
    "LOW": "2F8F4E",
}
_HEAD_FONT = Font(bold=True, color="FFFFFF", size=10)
_HEAD_FILL = PatternFill("solid", fgColor=NAVY)
_WRAP_TOP = Alignment(vertical="top", wrap_text=True)
_CENTER = Alignment(horizontal="center", vertical="center")
_thin = Side(style="thin", color="D9DEE8")
_BORDER = Border(left=_thin, right=_thin, top=_thin, bottom=_thin)


def _header(ws: Worksheet, headers: List[str], row: int = 1) -> None:
    for col, text in enumerate(headers, start=1):
        c = ws.cell(row=row, column=col, value=text)
        c.font = _HEAD_FONT
        c.fill = _HEAD_FILL
        c.alignment = Alignment(vertical="center")
        c.border = _BORDER
    ws.freeze_panes = f"A{row + 1}"


def _widths(ws: Worksheet, widths: List[int]) -> None:
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _rating_cell(cell, rating: str) -> None:
    fill = RATING_FILL.get(rating)
    if fill:
        cell.fill = PatternFill("solid", fgColor=fill)
        cell.font = Font(bold=True, color="1F2733" if rating == "MEDIUM" else "FFFFFF")
    cell.alignment = _CENTER


def _rating_value(r) -> str:
    return r.value if isinstance(r, RiskRating) else str(r)


# --------------------------------------------------------------------------
def _summary_sheet(ws: Worksheet, resp: AssessmentResponse) -> None:
    ws.title = "Summary"
    org, s = resp.organization_context, resp.summary
    ws["A1"] = "AuditFlow GRC - Assessment Summary"
    ws["A1"].font = Font(bold=True, size=14, color=NAVY)
    rows = [
        ("Assessment ID", resp.assessment_id),
        ("Organization", org.name),
        ("Sector", org.sector),
        ("Compliance targets", ", ".join(org.compliance_targets)),
        ("Risk appetite threshold", org.risk_appetite_threshold),
        ("Created at", resp.created_at.strftime("%Y-%m-%d %H:%M UTC")),
        ("Schema version", resp.schema_version),
        ("", ""),
        ("Total risks", s.total_risks),
        ("Critical", s.critical_count),
        ("High", s.high_count),
        ("Medium", s.medium_count),
        ("Low", s.low_count),
        ("Above appetite (current)", s.above_appetite_count),
        ("Above appetite (after RTP)", s.post_treatment_above_appetite_count),
    ]
    for i, (k, v) in enumerate(rows, start=3):
        ws.cell(row=i, column=1, value=k).font = Font(bold=True)
        ws.cell(row=i, column=2, value=v)
    _widths(ws, [30, 52])


def _risk_sheet(ws: Worksheet, resp: AssessmentResponse) -> None:
    _header(ws, ["Risk ID", "Layer", "Asset", "Threat", "Taxonomy",
                 "Control family", "Maturity", "Impact", "Base L", "Likelihood",
                 "Score", "Rating", "Exceeds appetite"])
    for i, r in enumerate(resp.risk_evaluation, start=2):
        ws.cell(row=i, column=1, value=r.risk_id)
        ws.cell(row=i, column=2, value=r.layer)
        ws.cell(row=i, column=3, value=r.target_asset_label)
        ws.cell(row=i, column=4, value=r.threat_title).alignment = _WRAP_TOP
        ws.cell(row=i, column=5, value=", ".join(r.taxonomy_refs)).alignment = _WRAP_TOP
        ws.cell(row=i, column=6, value=r.control_family)
        ws.cell(row=i, column=7, value=r.control_maturity).alignment = _CENTER
        ws.cell(row=i, column=8, value=r.impact).alignment = _CENTER
        ws.cell(row=i, column=9, value=r.base_likelihood).alignment = _CENTER
        ws.cell(row=i, column=10, value=r.likelihood).alignment = _CENTER
        ws.cell(row=i, column=11, value=r.score).alignment = _CENTER
        _rating_cell(ws.cell(row=i, column=12, value=_rating_value(r.rating)), _rating_value(r.rating))
        ws.cell(row=i, column=13, value="Yes" if r.exceeds_appetite else "No").alignment = _CENTER
    _widths(ws, [10, 14, 26, 34, 24, 16, 9, 8, 8, 11, 7, 11, 15])


def _rtp_sheet(ws: Worksheet, resp: AssessmentResponse) -> None:
    _header(ws, ["Risk ID", "Decision", "ISO 27001", "CIS v8", "Implementation actions",
                 "Owner", "Priority", "Horizon", "Target maturity",
                 "Residual score", "Residual rating", "CISO sign-off"])
    for i, t in enumerate(resp.rtp, start=2):
        ws.cell(row=i, column=1, value=t.risk_id)
        ws.cell(row=i, column=2, value=t.decision.value)
        ws.cell(row=i, column=3, value=", ".join(t.iso_27001_controls))
        ws.cell(row=i, column=4, value=", ".join(t.cis_v8_controls))
        ws.cell(row=i, column=5, value=t.implementation_actions).alignment = _WRAP_TOP
        ws.cell(row=i, column=6, value=t.owner_role)
        ws.cell(row=i, column=7, value=t.priority.value).alignment = _CENTER
        ws.cell(row=i, column=8, value=t.horizon)
        ws.cell(row=i, column=9, value=t.target_maturity).alignment = _CENTER
        ws.cell(row=i, column=10, value=t.residual_score).alignment = _CENTER
        _rating_cell(ws.cell(row=i, column=11, value=_rating_value(t.residual_rating)),
                     _rating_value(t.residual_rating))
        ws.cell(row=i, column=12, value="Yes" if t.requires_ciso_signoff else "No").alignment = _CENTER
    _widths(ws, [10, 16, 16, 12, 46, 22, 9, 14, 14, 13, 14, 12])


def _cards_sheet(ws: Worksheet, resp: AssessmentResponse) -> None:
    _header(ws, ["Card ID", "Risk ID", "Title", "Priority", "Mandatory",
                 "ISO 27001", "CIS v8", "Target assets", "Engineering steps",
                 "Verification checklist", "KPIs / KRIs"])
    for i, c in enumerate(resp.audit_cards, start=2):
        ws.cell(row=i, column=1, value=c.card_id)
        ws.cell(row=i, column=2, value=c.risk_id)
        ws.cell(row=i, column=3, value=c.title).alignment = _WRAP_TOP
        ws.cell(row=i, column=4, value=c.priority.value).alignment = _CENTER
        ws.cell(row=i, column=5, value="Yes" if c.mandatory else "No").alignment = _CENTER
        ws.cell(row=i, column=6, value=", ".join(c.iso_27001_controls)).alignment = _WRAP_TOP
        ws.cell(row=i, column=7, value=", ".join(c.cis_v8_controls)).alignment = _WRAP_TOP
        ws.cell(row=i, column=8, value=", ".join(c.target_assets)).alignment = _WRAP_TOP
        ws.cell(row=i, column=9, value="\n".join(f"- {x}" for x in c.engineering_steps)).alignment = _WRAP_TOP
        ws.cell(row=i, column=10, value="\n".join(f"- {x}" for x in c.verification_checklist)).alignment = _WRAP_TOP
        ws.cell(row=i, column=11, value="\n".join(f"- {x}" for x in c.kpis_kris)).alignment = _WRAP_TOP
        ws.row_dimensions[i].height = 78
    _widths(ws, [10, 9, 28, 9, 10, 20, 12, 22, 50, 50, 34])


def _heatmap_sheet(ws: Worksheet, resp: AssessmentResponse) -> None:
    counts = {(c.likelihood, c.impact): c.count for c in resp.heatmap.cells}
    ws["A1"] = "Risk Heatmap (Likelihood x Impact) - cell value = scenario count"
    ws["A1"].font = Font(bold=True, color=NAVY)
    impacts = ["L \\ I", "1 Low", "2 Moderate", "3 High", "4 Severe"]
    for col, text in enumerate(impacts, start=1):
        c = ws.cell(row=3, column=col, value=text)
        c.font = _HEAD_FONT
        c.fill = PatternFill("solid", fgColor=SLATE)
        c.alignment = _CENTER
    for r_off, li in enumerate((4, 3, 2, 1)):
        row = 4 + r_off
        h = ws.cell(row=row, column=1, value=li)
        h.font = _HEAD_FONT
        h.fill = PatternFill("solid", fgColor=SLATE)
        h.alignment = _CENTER
        for c_off, im in enumerate((1, 2, 3, 4)):
            n = counts.get((li, im), 0)
            cell = ws.cell(row=row, column=2 + c_off, value=n if n else None)
            rating = _rating_value(score_to_rating(li * im))
            _rating_cell(cell, rating)
    _widths(ws, [10, 14, 14, 14, 14])


# --------------------------------------------------------------------------
def build_workbook(resp: AssessmentResponse) -> Workbook:
    wb = Workbook()
    _summary_sheet(wb.active, resp)
    _risk_sheet(wb.create_sheet("Risk_Eval"), resp)
    _rtp_sheet(wb.create_sheet("RTP"), resp)
    _cards_sheet(wb.create_sheet("Control_Cards"), resp)
    _heatmap_sheet(wb.create_sheet("Heatmap"), resp)
    return wb


def export_xlsx_bytes(resp: AssessmentResponse) -> bytes:
    """Render the assessment to an XLSX workbook and return the raw bytes."""
    buf = io.BytesIO()
    build_workbook(resp).save(buf)
    return buf.getvalue()


def export_xlsx(resp: AssessmentResponse, out_path: PathLike) -> Path:
    """Render the assessment to an XLSX file at ``out_path`` and return the path."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    build_workbook(resp).save(str(out_path))
    return out_path
