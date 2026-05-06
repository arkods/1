from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.repos.bet_repo import create_bet_ticket, list_bet_history, list_recommendations
from app.schemas.bets import BetRecommendationListResponse, BetTicketListResponse, BetTicketResponse, CreateBetTicketRequest

router = APIRouter()


@router.get("/recommendations", response_model=BetRecommendationListResponse)
def list_recommendations_endpoint(
    matchId: int | None = None,
    playType: str | None = None,
    minEdge: float = Query(0.02, ge=0),
    includeBlocked: bool = False,
    state: str | None = None,
    db: Session = Depends(get_db),
) -> BetRecommendationListResponse:
    items = list_recommendations(
        db=db,
        match_id=matchId,
        play_type=playType,
        min_edge=minEdge,
        include_blocked=includeBlocked,
        state=state,
    )
    return BetRecommendationListResponse(items=items)


@router.post("/tickets", response_model=BetTicketResponse, status_code=201)
def create_bet_ticket_endpoint(payload: CreateBetTicketRequest, db: Session = Depends(get_db)) -> BetTicketResponse:
    return create_bet_ticket(db=db, payload=payload)


@router.get("/history", response_model=BetTicketListResponse)
def list_bet_history_endpoint(status: str | None = None, db: Session = Depends(get_db)) -> BetTicketListResponse:
    items = list_bet_history(db=db, status=status)
    return BetTicketListResponse(items=items)
