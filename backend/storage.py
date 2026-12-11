"""Zero-config SQLite persistence for AuditFlow GRC assessments."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

from backend.contracts.domain.assessment.models.response import AssessmentResponse
from backend.contracts.domain.system.models.input import InformationSystemInput
from backend.fixtures.mock import load_mock_assessment

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = Path(os.getenv("AUDITFLOW_DB_PATH", str(REPO_ROOT / "auditflow.db")))


class AssessmentStore:
    """SQLite-backed store for persisted IS inputs and AssessmentResponse artifacts."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS assessments (
                    assessment_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    organization_name TEXT NOT NULL,
                    sector TEXT NOT NULL,
                    total_risks INTEGER NOT NULL,
                    critical_count INTEGER NOT NULL,
                    high_count INTEGER NOT NULL,
                    above_appetite_count INTEGER NOT NULL,
                    post_treatment_above_appetite_count INTEGER NOT NULL,
                    input_json TEXT,
                    response_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def save(
        self,
        assessment: AssessmentResponse,
        is_input: InformationSystemInput | None = None,
    ) -> None:
        """Persist or replace an assessment and its optional canonical IS input."""
        input_json = is_input.model_dump_json() if is_input is not None else None
        response_json = assessment.model_dump_json()
        summary = assessment.summary
        org = assessment.organization_context

        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO assessments (
                    assessment_id,
                    created_at,
                    organization_name,
                    sector,
                    total_risks,
                    critical_count,
                    high_count,
                    above_appetite_count,
                    post_treatment_above_appetite_count,
                    input_json,
                    response_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    assessment.assessment_id,
                    assessment.created_at.isoformat(),
                    org.name,
                    org.sector,
                    summary.total_risks,
                    summary.critical_count,
                    summary.high_count,
                    summary.above_appetite_count,
                    summary.post_treatment_above_appetite_count,
                    input_json,
                    response_json,
                ),
            )
            conn.commit()

    def get(self, assessment_id: str) -> AssessmentResponse | None:
        """Retrieve a full AssessmentResponse by ID, or None if not found."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT response_json FROM assessments WHERE assessment_id = ?",
                (assessment_id,),
            ).fetchone()
        if row is None:
            return None
        return AssessmentResponse.model_validate_json(row["response_json"])

    def get_input(self, assessment_id: str) -> InformationSystemInput | None:
        """Retrieve the original canonical IS input for an assessment if stored."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT input_json FROM assessments WHERE assessment_id = ?",
                (assessment_id,),
            ).fetchone()
        if row is None or row["input_json"] is None:
            return None
        return InformationSystemInput.model_validate_json(row["input_json"])

    def list_summaries(self) -> list[dict[str, Any]]:
        """List stored assessment summary rows ordered newest-first."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    assessment_id,
                    created_at,
                    organization_name,
                    sector,
                    total_risks,
                    critical_count,
                    high_count,
                    above_appetite_count,
                    post_treatment_above_appetite_count
                FROM assessments
                ORDER BY created_at DESC
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def delete(self, assessment_id: str) -> bool:
        """Delete an assessment by ID; returns True if a row was removed."""
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM assessments WHERE assessment_id = ?",
                (assessment_id,),
            )
            conn.commit()
            return cursor.rowcount > 0

    def clear(self) -> None:
        """Remove all rows from the assessments table."""
        with self._connect() as conn:
            conn.execute("DELETE FROM assessments")
            conn.commit()

    def count(self) -> int:
        """Return total number of stored assessments."""
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM assessments").fetchone()
        return int(row["cnt"]) if row is not None else 0

    def seed_mock_if_empty(self) -> None:
        """Seed the reference mock assessment if the database is empty."""
        if self.count() == 0:
            self.save(load_mock_assessment())
