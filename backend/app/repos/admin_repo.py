from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db.models import InjuryNote, ManualOverride, Match, SquadSnapshot
from app.schemas.admin import (
    CreateOverrideRequest,
    InjuryNoteResponse,
    LineupSnapshotResponse,
    ManualOverrideResponse,
    QueueRecomputeResponse,
    UpsertInjuryRequest,
    UpsertLineupRequest,
)


def create_manual_override(db: Session, payload: CreateOverrideRequest) -> ManualOverrideResponse:
    override = ManualOverride(
        target_type=payload.targetType,
        target_id=payload.targetId,
        field_name=payload.fieldName,
        old_value_json=payload.oldValue,
        new_value_json=payload.newValue,
        reason=payload.reason,
        operator_name=payload.operatorName,
    )
    db.add(override)
    db.commit()
    db.refresh(override)
    return ManualOverrideResponse(
        id=override.id,
        targetType=override.target_type,
        targetId=override.target_id,
        fieldName=override.field_name,
        reason=override.reason,
        operatorName=override.operator_name,
        createdAt=override.created_at,
    )


def upsert_injury_note(db: Session, payload: UpsertInjuryRequest) -> InjuryNoteResponse:
    note = InjuryNote(
        team_id=payload.teamId,
        player_name=payload.playerName,
        status=payload.status,
        expected_return_at=payload.expectedReturnAt,
        severity=payload.severity,
        source=payload.source,
        note_text=payload.noteText,
        updated_at=datetime.now(timezone.utc),
    )
    db.add(note)
    db.commit()
    db.refresh(note)
    return InjuryNoteResponse(
        id=note.id,
        teamId=note.team_id,
        playerName=note.player_name,
        status=note.status,
        updatedAt=note.updated_at,
    )


def upsert_lineup_snapshot(db: Session, payload: UpsertLineupRequest) -> LineupSnapshotResponse:
    match = db.get(Match, payload.matchId)
    if match is None:
        raise HTTPException(status_code=404, detail="Match not found")

    snapshot = SquadSnapshot(
        match_id=payload.matchId,
        team_id=payload.teamId,
        source=payload.source,
        captured_at=payload.capturedAt,
        formation=payload.formation,
        expected_lineup_json=payload.expectedLineup,
        bench_json=payload.bench,
    )
    db.add(snapshot)
    db.commit()
    db.refresh(snapshot)
    return LineupSnapshotResponse(
        id=snapshot.id,
        matchId=snapshot.match_id,
        teamId=snapshot.team_id,
        capturedAt=snapshot.captured_at,
        source=snapshot.source,
        formation=snapshot.formation,
    )


def queue_recompute(db: Session, match_id: int) -> QueueRecomputeResponse:
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="Match not found")
    return QueueRecomputeResponse(matchId=match_id, status="queued")
