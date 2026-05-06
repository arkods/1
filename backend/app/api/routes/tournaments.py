from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.repos.tournament_repo import get_tournament_summary, get_tournament_team_summary, queue_simulation
from app.schemas.tournaments import SimulationAcceptedResponse, SimulationRequest, TournamentSummary, TournamentTeamSummary

router = APIRouter()


@router.get("/{tournament_slug}/summary", response_model=TournamentSummary)
def get_tournament_summary_endpoint(tournament_slug: str, db: Session = Depends(get_db)) -> TournamentSummary:
    return get_tournament_summary(db=db, tournament_slug=tournament_slug)


@router.get("/{tournament_slug}/teams/{team_id}", response_model=TournamentTeamSummary)
def get_tournament_team_summary_endpoint(
    tournament_slug: str,
    team_id: int,
    db: Session = Depends(get_db),
) -> TournamentTeamSummary:
    return get_tournament_team_summary(db=db, tournament_slug=tournament_slug, team_id=team_id)


@router.post("/{tournament_slug}/simulate", response_model=SimulationAcceptedResponse, status_code=202)
def run_simulation_endpoint(
    tournament_slug: str,
    payload: SimulationRequest,
    db: Session = Depends(get_db),
) -> SimulationAcceptedResponse:
    return queue_simulation(db=db, tournament_slug=tournament_slug, payload=payload)
