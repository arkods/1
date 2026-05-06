from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import SyncState


class SyncStateService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_or_create(self, source_name: str, resource_key: str) -> SyncState:
        stmt = select(SyncState).where(SyncState.source_name == source_name, SyncState.resource_key == resource_key)
        state = self.db.scalars(stmt).first()
        if state is None:
            state = SyncState(
                source_name=source_name,
                resource_key=resource_key,
                status="idle",
                cursor_json={},
                metadata_json={},
            )
            self.db.add(state)
            self.db.commit()
            self.db.refresh(state)
        return state

    def mark_running(self, source_name: str, resource_key: str, metadata: dict[str, Any] | None = None) -> SyncState:
        state = self.get_or_create(source_name=source_name, resource_key=resource_key)
        state.status = "running"
        state.last_run_at = datetime.now(timezone.utc)
        if metadata is not None:
            state.metadata_json = metadata
        self.db.add(state)
        self.db.commit()
        self.db.refresh(state)
        return state

    def mark_success(
        self,
        source_name: str,
        resource_key: str,
        cursor: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> SyncState:
        state = self.get_or_create(source_name=source_name, resource_key=resource_key)
        state.status = "success"
        state.last_success_at = datetime.now(timezone.utc)
        state.last_run_at = state.last_success_at
        if cursor is not None:
            state.cursor_json = cursor
        if metadata is not None:
            state.metadata_json = metadata
        self.db.add(state)
        self.db.commit()
        self.db.refresh(state)
        return state

    def mark_failure(self, source_name: str, resource_key: str, error_text: str) -> SyncState:
        state = self.get_or_create(source_name=source_name, resource_key=resource_key)
        state.status = "failed"
        state.last_run_at = datetime.now(timezone.utc)
        state.metadata_json = {"error": error_text}
        self.db.add(state)
        self.db.commit()
        self.db.refresh(state)
        return state
