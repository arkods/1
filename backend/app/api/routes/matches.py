from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.repos.match_repo import get_match_detail, list_matches
from app.schemas.matches import MatchDetail, MatchListResponse

router = APIRouter()


@router.get("", response_model=MatchListResponse)
def list_match_endpoint(
    from_date: date = Query(..., alias="from"),
    to_date: date = Query(..., alias="to"),
    edition: str | None = None,
    stage: str | None = None,
    db: Session = Depends(get_db),
) -> MatchListResponse:
    items = list_matches(
        db=db,
        from_date=from_date,
        to_date=to_date,
        edition_slug=edition,
        stage=stage,
    )
    return MatchListResponse(items=items)


@router.get("/{match_id}", response_model=MatchDetail)
def get_match_endpoint(match_id: int, db: Session = Depends(get_db)) -> MatchDetail:
    return get_match_detail(db=db, match_id=match_id)
