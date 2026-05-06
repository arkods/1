from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.simple_dashboard import (
    SimpleMatchListResponse,
    SimpleMatchReasonResponse,
    SimpleRefreshResponse,
    SimpleRefreshStatusResponse,
    SimpleStatsResponse,
)
from app.services.simple_dashboard_service import SimpleDashboardService

router = APIRouter()


@router.get("/stats", response_model=SimpleStatsResponse)
def get_simple_stats(db: Session = Depends(get_db)) -> SimpleStatsResponse:
    return SimpleStatsResponse.model_validate(SimpleDashboardService(db).get_stats())


@router.get("/matches", response_model=SimpleMatchListResponse)
def get_simple_matches(
    limit: int = Query(default=128, ge=1, le=256),
    db: Session = Depends(get_db),
) -> SimpleMatchListResponse:
    service = SimpleDashboardService(db)
    return SimpleMatchListResponse(
        generatedAt=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
        items=service.list_future_matches(limit=limit),
    )


@router.get("/matches/{match_id}/reason", response_model=SimpleMatchReasonResponse)
def get_simple_match_reason(match_id: int, db: Session = Depends(get_db)) -> SimpleMatchReasonResponse:
    return SimpleMatchReasonResponse.model_validate(SimpleDashboardService(db).get_match_reason(match_id))


@router.post("/refresh", response_model=SimpleRefreshResponse)
def start_simple_refresh(db: Session = Depends(get_db)) -> SimpleRefreshResponse:
    return SimpleRefreshResponse.model_validate(SimpleDashboardService(db).start_refresh())


@router.get("/refresh/{refresh_job_id}", response_model=SimpleRefreshStatusResponse)
def get_simple_refresh_status(refresh_job_id: int, db: Session = Depends(get_db)) -> SimpleRefreshStatusResponse:
    return SimpleRefreshStatusResponse.model_validate(SimpleDashboardService(db).get_refresh_status(refresh_job_id))
