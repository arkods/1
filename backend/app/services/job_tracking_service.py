from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import JobRun


class JobTrackingService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def start(self, job_name: str) -> JobRun:
        job_run = JobRun(
            job_name=job_name,
            status="running",
            started_at=datetime.now(timezone.utc),
            details_json={},
        )
        self.db.add(job_run)
        self.db.commit()
        self.db.refresh(job_run)
        return job_run

    def finish(self, job_run: JobRun, status: str, details: dict[str, Any] | None = None, error_text: str | None = None) -> JobRun:
        job_run.status = status
        job_run.finished_at = datetime.now(timezone.utc)
        job_run.details_json = details or {}
        job_run.error_text = error_text
        self.db.add(job_run)
        self.db.commit()
        self.db.refresh(job_run)
        return job_run
