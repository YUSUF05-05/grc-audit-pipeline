"""Export tests: the PDF and Excel exporters render the canonical mock assessment.

Owner: Mohamed Amine Ait Ssi (Pair C). These guard the Day-2 deliverable
("PDF and Excel templates filled with mock data") and prove the exporters
consume the frozen AssessmentResponse schema without clipping or error.
"""

from __future__ import annotations

from openpyxl import load_workbook

from backend.exporters import (
    export_pdf,
    export_pdf_bytes,
    export_xlsx,
    export_xlsx_bytes,
)
from backend.models.mock_data import load_mock_assessment


def test_pdf_bytes_are_a_valid_pdf():
    data = export_pdf_bytes(load_mock_assessment())
    assert data[:5] == b"%PDF-"
    assert len(data) > 2000  # a real multi-section report, not an empty page


def test_pdf_written_to_disk(tmp_path):
    out = export_pdf(load_mock_assessment(), tmp_path / "report.pdf")
    assert out.exists() and out.stat().st_size > 2000


def test_xlsx_has_required_tabs(tmp_path):
    out = export_xlsx(load_mock_assessment(), tmp_path / "register.xlsx")
    wb = load_workbook(out)
    for tab in ("Summary", "Risk_Eval", "RTP", "Control_Cards"):
        assert tab in wb.sheetnames


def test_xlsx_risk_rows_match_assessment(tmp_path):
    resp = load_mock_assessment()
    out = export_xlsx(resp, tmp_path / "register.xlsx")
    ws = load_workbook(out)["Risk_Eval"]
    # header row + one row per evaluated risk, no clipping/duplication
    assert ws.max_row == len(resp.risk_evaluation) + 1
    assert ws["A1"].value == "Risk ID"
    assert ws["A2"].value == resp.risk_evaluation[0].risk_id


def test_xlsx_bytes_nonempty():
    assert len(export_xlsx_bytes(load_mock_assessment())) > 2000
