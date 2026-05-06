from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.repos.admin_repo import create_manual_override, queue_recompute, upsert_injury_note, upsert_lineup_snapshot
from app.schemas.admin import (
    CreateOverrideRequest,
    InjuryNoteResponse,
    LineupSnapshotResponse,
    ManualOverrideResponse,
    QueueRecomputeResponse,
    UpsertInjuryRequest,
    UpsertLineupRequest,
)

router = APIRouter()


@router.post("/overrides", response_model=ManualOverrideResponse, status_code=201)
def create_override_endpoint(payload: CreateOverrideRequest, db: Session = Depends(get_db)) -> ManualOverrideResponse:
    return create_manual_override(db=db, payload=payload)


@router.post("/injuries", response_model=InjuryNoteResponse, status_code=201)
def upsert_injury_endpoint(payload: UpsertInjuryRequest, db: Session = Depends(get_db)) -> InjuryNoteResponse:
    return upsert_injury_note(db=db, payload=payload)


@router.post("/lineups", response_model=LineupSnapshotResponse, status_code=201)
def upsert_lineup_endpoint(payload: UpsertLineupRequest, db: Session = Depends(get_db)) -> LineupSnapshotResponse:
    return upsert_lineup_snapshot(db=db, payload=payload)


@router.post("/recompute/{match_id}", response_model=QueueRecomputeResponse, status_code=202)
def recompute_match_endpoint(match_id: int, db: Session = Depends(get_db)) -> QueueRecomputeResponse:
    return queue_recompute(db=db, match_id=match_id)
