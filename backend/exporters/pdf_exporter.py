"""Executive PDF audit report exporter for AuditFlow GRC.

Owner: Mohamed Amine Ait Ssi (Pair C - Reports & Delivery).

Renders a validated :class:`AssessmentResponse` into a polished, auditor-ready
PDF: cover + org context, executive summary, 4x4 risk heatmap, risk register,
Risk Treatment Plan, and control implementation audit cards.

Built on ReportLab (pure Python) so it installs with pip and runs identically on
Windows, macOS, and Linux - no native system libraries required. This module is
pure presentation: it never computes or alters a score, it only lays out the
deterministic results produced by the pipeline.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Union
from xml.sax.saxutils import escape as _escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from backend.contracts.domain.assessment.models.response import AssessmentResponse
from backend.contracts.common.models.rating import RiskRating
from backend.contracts.common.rating import score_to_rating

PathLike = Union[str, Path]


def e(value: object) -> str:
    """Escape dynamic text so '&', '<', '>' in data never break ReportLab markup."""
    return _escape(str(value))


# Brand palette ------------------------------------------------------------
NAVY = colors.HexColor("#0F2A53")
SLATE = colors.HexColor("#33415C")
GRID = colors.HexColor("#D9DEE8")
ZEBRA = colors.HexColor("#F7F9FC")
MUTED = colors.HexColor("#5B667A")

RATING_COLOR = {
    RiskRating.CRITICAL: colors.HexColor("#B4232A"),
    RiskRating.HIGH: colors.HexColor("#E06C1F"),
    RiskRating.MEDIUM: colors.HexColor("#F3C53D"),
    RiskRating.LOW: colors.HexColor("#2F8F4E"),
}
RATING_TEXT = {
    RiskRating.CRITICAL: colors.white,
    RiskRating.HIGH: colors.white,
    RiskRating.MEDIUM: colors.HexColor("#1F2733"),
    RiskRating.LOW: colors.white,
}
# ReportLab ignores TableStyle TEXTCOLOR for cells that contain a Paragraph, so
# the readable text colour for a dark/coloured cell must be set *inside* the
# Paragraph markup via <font color=...>. These are the hex equivalents.
WHITE_HEX = "#FFFFFF"
DARK_HEX = "#1F2733"
RATING_TEXT_HEX = {
    RiskRating.CRITICAL: WHITE_HEX,
    RiskRating.HIGH: WHITE_HEX,
    RiskRating.MEDIUM: DARK_HEX,
    RiskRating.LOW: WHITE_HEX,
}


# --------------------------------------------------------------------------
# Styles
# --------------------------------------------------------------------------
def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("afTitle", parent=base["Title"], fontSize=22,
                                textColor=NAVY, spaceAfter=2, alignment=TA_LEFT),
        "subtitle": ParagraphStyle("afSub", parent=base["Normal"], fontSize=10,
                                   textColor=MUTED, spaceAfter=2),
        "h2": ParagraphStyle("afH2", parent=base["Heading2"], fontSize=13,
                             textColor=NAVY, spaceBefore=12, spaceAfter=4),
        "h3": ParagraphStyle("afH3", parent=base["Heading3"], fontSize=10.5,
                             textColor=NAVY, spaceBefore=2, spaceAfter=2),
        "body": ParagraphStyle("afBody", parent=base["Normal"], fontSize=9,
                              leading=12.5, textColor=colors.HexColor("#1F2733")),
        "small": ParagraphStyle("afSmall", parent=base["Normal"], fontSize=7.5,
                               leading=10, textColor=MUTED),
        "cell": ParagraphStyle("afCell", parent=base["Normal"], fontSize=8, leading=10),
        "cellw": ParagraphStyle("afCellW", parent=base["Normal"], fontSize=8,
                               leading=10, textColor=colors.white),
        "cellb": ParagraphStyle("afCellB", parent=base["Normal"], fontSize=8,
                               leading=10, textColor=NAVY),
        "meta": ParagraphStyle("afMeta", parent=base["Normal"], fontSize=7.5,
                              leading=10, textColor=MUTED, spaceAfter=3),
    }


def _footer(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawCentredString(
        A4[0] / 2.0, 10 * mm,
        f"AuditFlow GRC - Confidential  .  page {doc.page}",
    )
    canvas.restoreState()


# --------------------------------------------------------------------------
# Sections
# --------------------------------------------------------------------------
def _cover(resp: AssessmentResponse, st) -> list:
    org = resp.organization_context
    created = resp.created_at.strftime("%Y-%m-%d")
    tags = "ISO/IEC 27001:2022  .  ISO 27005  .  CIS v8  .  MITRE ATT&amp;CK  .  OWASP"
    return [
        Paragraph(tags, st["small"]),
        Spacer(1, 3),
        Paragraph("Information Security Risk Audit", st["title"]),
        Paragraph(
            f"<b>{e(org.name)}</b> &nbsp;.&nbsp; {e(org.sector)}<br/>"
            f"Assessment {e(resp.assessment_id)} &nbsp;.&nbsp; generated {created} "
            f"&nbsp;.&nbsp; schema v{e(resp.schema_version)}",
            st["subtitle"],
        ),
        Spacer(1, 4),
    ]


def _summary(resp: AssessmentResponse, st) -> list:
    s = resp.summary
    appetite = resp.organization_context.risk_appetite_threshold
    intro = Paragraph(
        "Deterministic risk evaluation, prioritised Risk Treatment Plan (RTP) and "
        "control audit cards. Ratings follow ISO/IEC 27005 (Likelihood x Impact, "
        f"1-16); risk appetite treats scores &ge; {appetite} and accepts scores "
        f"&lt; {appetite}.",
        st["body"],
    )

    def tile(num, label, fill=None, txt=DARK_HEX):
        n = Paragraph(f'<font color="{txt}" size=16><b>{e(num)}</b></font>', st["body"])
        l = Paragraph(e(label).upper(), st["small"])
        inner = Table([[n], [l]], rowHeights=[12 * mm, 6 * mm])
        style = [("ALIGN", (0, 0), (-1, -1), "CENTER"),
                 ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                 ("BOX", (0, 0), (-1, -1), 0.5, GRID)]
        if fill is not None:
            style.append(("BACKGROUND", (0, 0), (0, 0), fill))
        inner.setStyle(TableStyle(style))
        return inner

    tiles = [[
        tile(s.total_risks, "Risks"),
        tile(s.critical_count, "Critical", RATING_COLOR[RiskRating.CRITICAL], WHITE_HEX),
        tile(s.high_count, "High", RATING_COLOR[RiskRating.HIGH], WHITE_HEX),
        tile(s.medium_count, "Medium", RATING_COLOR[RiskRating.MEDIUM], DARK_HEX),
        tile(s.post_treatment_above_appetite_count, "Above appetite after RTP"),
    ]]
    grid = Table(tiles, colWidths=[36 * mm] * 5)
    grid.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 2),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 2)]))
    return [Paragraph("1 . Executive summary", st["h2"]), intro, Spacer(1, 4), grid]


def _heatmap(resp: AssessmentResponse, st) -> list:
    counts = {(c.likelihood, c.impact): c.count for c in resp.heatmap.cells}
    header = ["L \\ I", "1 . Low", "2 . Moderate", "3 . High", "4 . Severe"]
    data = [header]
    for li in (4, 3, 2, 1):
        row = [str(li)]
        for im in (1, 2, 3, 4):
            c = counts.get((li, im), 0)
            row.append(str(c) if c else "")
        data.append(row)

    t = Table(data, colWidths=[18 * mm] + [40 * mm] * 4,
              rowHeights=[8 * mm] + [11 * mm] * 4)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), SLATE),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("BACKGROUND", (0, 1), (0, -1), SLATE),
        ("TEXTCOLOR", (0, 1), (0, -1), colors.white),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"),
        ("INNERGRID", (0, 0), (-1, -1), 2, colors.white),
    ]
    for r_idx, li in enumerate((4, 3, 2, 1), start=1):
        for c_idx, im in enumerate((1, 2, 3, 4), start=1):
            rating = score_to_rating(li * im)
            style.append(("BACKGROUND", (c_idx, r_idx), (c_idx, r_idx), RATING_COLOR[rating]))
            style.append(("TEXTCOLOR", (c_idx, r_idx), (c_idx, r_idx), RATING_TEXT[rating]))
    t.setStyle(TableStyle(style))
    return [
        Paragraph("2 . Risk heatmap (Likelihood x Impact)", st["h2"]),
        t,
        Paragraph("Cell colour = risk band for that Likelihood x Impact; number = "
                  "count of scenarios in the cell.", st["small"]),
    ]


def _risk_register(resp: AssessmentResponse, st) -> list:
    head = [Paragraph(f"<b>{h}</b>", st["cellw"]) for h in
            ("ID", "Asset", "Threat", "Taxonomy", "I", "L", "Score", "Rating")]
    data = [head]
    band_rows = []
    for i, r in enumerate(resp.risk_evaluation, start=1):
        data.append([
            Paragraph(e(r.risk_id), st["cell"]),
            Paragraph(e(r.target_asset_label), st["cell"]),
            Paragraph(e(r.threat_title), st["cell"]),
            Paragraph(e(", ".join(r.taxonomy_refs)), st["cell"]),
            Paragraph(str(r.impact), st["cell"]),
            Paragraph(str(r.likelihood), st["cell"]),
            Paragraph(f"<b>{r.score}</b>", st["cell"]),
            Paragraph(f'<font color="{RATING_TEXT_HEX[r.rating]}"><b>{e(r.rating.value)}</b></font>', st["cell"]),
        ])
        band_rows.append((i, r.rating))

    t = Table(data, repeatRows=1,
              colWidths=[13 * mm, 30 * mm, 42 * mm, 36 * mm, 7 * mm, 7 * mm, 12 * mm, 20 * mm])
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, GRID),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (4, 0), (6, -1), "CENTER"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, ZEBRA]),
    ]
    for row_idx, rating in band_rows:
        style.append(("BACKGROUND", (7, row_idx), (7, row_idx), RATING_COLOR[rating]))
    t.setStyle(TableStyle(style))
    return [Paragraph("3 . Risk register", st["h2"]), t]


def _rtp(resp: AssessmentResponse, st) -> list:
    head = [Paragraph(f"<b>{h}</b>", st["cellw"]) for h in
            ("Risk", "Decision", "Priority", "Owner", "Horizon", "Residual")]
    data = [head]
    band_rows = []
    for i, item in enumerate(resp.rtp, start=1):
        data.append([
            Paragraph(e(item.risk_id), st["cell"]),
            Paragraph(e(item.decision.value), st["cell"]),
            Paragraph(e(item.priority.value), st["cell"]),
            Paragraph(e(item.owner_role), st["cell"]),
            Paragraph(e(item.horizon), st["cell"]),
            Paragraph(f'<font color="{RATING_TEXT_HEX[item.residual_rating]}"><b>'
                      f'{item.residual_score} . {e(item.residual_rating.value)}</b></font>', st["cell"]),
        ])
        band_rows.append((i, item.residual_rating))

    t = Table(data, repeatRows=1,
              colWidths=[16 * mm, 26 * mm, 16 * mm, 40 * mm, 26 * mm, 30 * mm])
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, GRID),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, ZEBRA]),
    ]
    for row_idx, rating in band_rows:
        style.append(("BACKGROUND", (5, row_idx), (5, row_idx), RATING_COLOR[rating]))
    t.setStyle(TableStyle(style))
    return [Paragraph("4 . Risk Treatment Plan (RTP)", st["h2"]), t]


def _cards(resp: AssessmentResponse, st) -> list:
    flow: list = [Paragraph("5 . Control implementation audit cards", st["h2"])]
    for c in resp.audit_cards:
        tag = "MANDATORY" if c.mandatory else "ADVISORY"
        block = [
            Paragraph(f"{e(c.card_id)} &mdash; {e(c.title)}  "
                      f"<font color='#5B667A' size=8>[{e(c.priority.value)} . {tag}]</font>", st["h3"]),
            Paragraph(f"ISO 27001: {e(', '.join(c.iso_27001_controls))} &nbsp;.&nbsp; "
                      f"CIS v8: {e(', '.join(c.cis_v8_controls))} &nbsp;.&nbsp; "
                      f"Assets: {e(', '.join(c.target_assets))}", st["meta"]),
            Paragraph("<b>Engineering steps</b>", st["cellb"]),
        ]
        block += [Paragraph(f"&bull; {e(s)}", st["cell"]) for s in c.engineering_steps]
        block.append(Paragraph("<b>Auditor verification evidence</b>", st["cellb"]))
        block += [Paragraph(f"&bull; {e(v)}", st["cell"]) for v in c.verification_checklist]
        block.append(Paragraph(f"<b>KPIs / KRIs:</b> {e('; '.join(c.kpis_kris))}", st["cell"]))
        block.append(Spacer(1, 6))
        flow.append(KeepTogether(block))
    return flow


def _methodology(st) -> list:
    return [
        Paragraph("6 . Methodology note", st["h2"]),
        Paragraph(
            "Scores are produced deterministically from a versioned YAML knowledge "
            "base and Python rules, never from the AI layer: Impact = highest affected "
            "CIA requirement (1-4); Likelihood = exposure + threat propagation, dampened "
            "by control maturity; Score = Likelihood x Impact (1-16). Residual risk "
            "reflects reaching the target control maturity. The same input always yields "
            "the same scores.",
            st["small"],
        ),
    ]


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------
def build_story(resp: AssessmentResponse) -> list:
    st = _styles()
    story: list = []
    story += _cover(resp, st)
    story += _summary(resp, st)
    story += _heatmap(resp, st)
    story += _risk_register(resp, st)
    story += _rtp(resp, st)
    story += _cards(resp, st)
    story += _methodology(st)
    return story


def export_pdf_bytes(resp: AssessmentResponse) -> bytes:
    """Render the assessment to PDF and return the raw bytes."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=15 * mm, rightMargin=15 * mm,
        topMargin=16 * mm, bottomMargin=16 * mm,
        title=f"AuditFlow GRC - {resp.assessment_id}",
        author="AuditFlow GRC",
    )
    doc.build(build_story(resp), onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()


def export_pdf(resp: AssessmentResponse, out_path: PathLike) -> Path:
    """Render the assessment to a PDF file at ``out_path`` and return the path."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(export_pdf_bytes(resp))
    return out_path
