from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import UnmatchedSyncRecord


@dataclass(frozen=True)
class UnmatchedGroupSummary:
    source_name: str
    entity_type: str
    normalized_home_key: str | None
    normalized_away_key: str | None
    resolution_status: str
    total_records: int
    total_seen_count: int
    first_seen_at: datetime
    last_seen_at: datetime
    sample_record_id: int
    sample_external_key: str
    sample_payload: dict[str, Any]


class SyncIssueService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def record_unmatched(
        self,
        *,
        source_name: str,
        entity_type: str,
        external_key: str,
        payload: dict[str, Any],
        event_time: datetime | None = None,
        normalized_home_key: str | None = None,
        normalized_away_key: str | None = None,
        note_text: str | None = None,
        resolution_status: str = "open",
    ) -> UnmatchedSyncRecord:
        row = self.db.scalars(
            select(UnmatchedSyncRecord).where(
                UnmatchedSyncRecord.source_name == source_name,
                UnmatchedSyncRecord.entity_type == entity_type,
                UnmatchedSyncRecord.external_key == external_key,
            )
        ).first()
        now = datetime.now(timezone.utc)
        if row is None:
            row = UnmatchedSyncRecord(
                source_name=source_name,
                entity_type=entity_type,
                external_key=external_key,
                payload_json=payload,
                event_time=event_time,
                normalized_home_key=normalized_home_key,
                normalized_away_key=normalized_away_key,
                note_text=note_text,
                first_seen_at=now,
                last_seen_at=now,
                seen_count=1,
                resolution_status=resolution_status,
            )
        else:
            row.payload_json = payload
            row.event_time = event_time or row.event_time
            row.normalized_home_key = normalized_home_key or row.normalized_home_key
            row.normalized_away_key = normalized_away_key or row.normalized_away_key
            row.note_text = note_text or row.note_text
            row.last_seen_at = now
            row.seen_count += 1
            if resolution_status == "resolved":
                row.resolution_status = "resolved"
            elif row.resolution_status in {"resolved", "ignored"}:
                row.resolution_status = row.resolution_status
            else:
                row.resolution_status = resolution_status
        self.db.add(row)
        self.db.flush()
        return row

    def resolve_for_source_key(self, *, source_name: str, entity_type: str, external_key: str) -> None:
        row = self.db.scalars(
            select(UnmatchedSyncRecord).where(
                UnmatchedSyncRecord.source_name == source_name,
                UnmatchedSyncRecord.entity_type == entity_type,
                UnmatchedSyncRecord.external_key == external_key,
            )
        ).first()
        if row is None:
            return
        row.resolution_status = "resolved"
        row.last_seen_at = datetime.now(timezone.utc)
        self.db.add(row)
        self.db.flush()

    def list_groups(
        self,
        *,
        source_name: str | None = None,
        entity_type: str | None = None,
        status: str = "open",
        limit: int = 20,
    ) -> list[UnmatchedGroupSummary]:
        stmt = select(UnmatchedSyncRecord).order_by(UnmatchedSyncRecord.last_seen_at.desc())
        if source_name:
            stmt = stmt.where(UnmatchedSyncRecord.source_name == source_name)
        if entity_type:
            stmt = stmt.where(UnmatchedSyncRecord.entity_type == entity_type)
        if status != "all":
            stmt = stmt.where(UnmatchedSyncRecord.resolution_status == status)

        rows = self.db.scalars(stmt).all()
        buckets: dict[tuple[str, str, str | None, str | None], list[UnmatchedSyncRecord]] = defaultdict(list)
        for row in rows:
            buckets[
                (
                    row.source_name,
                    row.entity_type,
                    row.normalized_home_key or None,
                    row.normalized_away_key or None,
                )
            ].append(row)

        groups: list[UnmatchedGroupSummary] = []
        for bucket_rows in buckets.values():
            ordered_rows = sorted(bucket_rows, key=lambda item: item.last_seen_at, reverse=True)
            sample = ordered_rows[0]
            groups.append(
                UnmatchedGroupSummary(
                    source_name=sample.source_name,
                    entity_type=sample.entity_type,
                    normalized_home_key=sample.normalized_home_key,
                    normalized_away_key=sample.normalized_away_key,
                    resolution_status=sample.resolution_status,
                    total_records=len(bucket_rows),
                    total_seen_count=sum(item.seen_count for item in bucket_rows),
                    first_seen_at=min(item.first_seen_at for item in bucket_rows),
                    last_seen_at=max(item.last_seen_at for item in bucket_rows),
                    sample_record_id=sample.id,
                    sample_external_key=sample.external_key,
                    sample_payload=sample.payload_json or {},
                )
            )
        groups.sort(key=lambda item: (item.last_seen_at, item.total_seen_count), reverse=True)
        return groups[:limit]
