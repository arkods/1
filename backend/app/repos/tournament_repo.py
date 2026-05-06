from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.db.models import Competition, CompetitionEdition, ModelVersion, SimulationRun, SimulationTeamResult
from app.repos.common import build_tournament_slug, decimal_to_float
from app.schemas.matches import TeamRef
from app.schemas.tournaments import SimulationAcceptedResponse, SimulationRequest, TournamentSummary, TournamentTeamSummary


def _find_edition_by_slug(db: Session, tournament_slug: str) -> CompetitionEdition:
    stmt = select(CompetitionEdition).options(joinedload(CompetitionEdition.competition))
    editions = db.scalars(stmt).all()
    for edition in editions:
        if build_tournament_slug(edition.competition.code, edition.season_label) == tournament_slug.lower():
            return edition
    raise HTTPException(status_code=404, detail="Tournament not found")


def _latest_simulation_run(db: Session, edition_id: int) -> SimulationRun:
    stmt = (
        select(SimulationRun)
        .options(selectinload(SimulationRun.team_results).selectinload(SimulationTeamResult.team))
        .where(SimulationRun.edition_id == edition_id)
        .order_by(SimulationRun.run_at.desc())
    )
    run = db.scalars(stmt).first()
    if run is None:
        raise HTTPException(status_code=404, detail="Tournament simulation not found")
    return run


def _build_team_summary(result: SimulationTeamResult) -> TournamentTeamSummary:
    return TournamentTeamSummary(
        team=TeamRef(id=result.team.id, name=result.team.name, fifaCode=result.team.fifa_code),
        groupFinishProbabilities={key: float(value) for key, value in result.group_finish_probs_json.items()},
        advanceGroup=decimal_to_float(result.advance_group_prob),
        roundOf32=decimal_to_float(result.round_of_32_prob),
        roundOf16=decimal_to_float(result.round_of_16_prob),
        quarterfinal=decimal_to_float(result.quarterfinal_prob),
        semifinal=decimal_to_float(result.semifinal_prob),
        final=decimal_to_float(result.final_prob),
        champion=decimal_to_float(result.champion_prob),
    )


def get_tournament_summary(db: Session, tournament_slug: str) -> TournamentSummary:
    edition = _find_edition_by_slug(db=db, tournament_slug=tournament_slug)
    run = _latest_simulation_run(db=db, edition_id=edition.id)
    team_summaries = [_build_team_summary(item) for item in run.team_results]
    team_summaries.sort(key=lambda item: item.champion or 0, reverse=True)
    return TournamentSummary(
        tournamentSlug=tournament_slug,
        simulationRunId=run.id,
        iterations=run.iterations,
        generatedAt=run.run_at,
        topChampionProbabilities=team_summaries,
    )


def get_tournament_team_summary(db: Session, tournament_slug: str, team_id: int) -> TournamentTeamSummary:
    edition = _find_edition_by_slug(db=db, tournament_slug=tournament_slug)
    run = _latest_simulation_run(db=db, edition_id=edition.id)
    for item in run.team_results:
        if item.team_id == team_id:
            return _build_team_summary(item)
    raise HTTPException(status_code=404, detail="Tournament team result not found")


def queue_simulation(db: Session, tournament_slug: str, payload: SimulationRequest) -> SimulationAcceptedResponse:
    edition = _find_edition_by_slug(db=db, tournament_slug=tournament_slug)
    model_version = db.get(ModelVersion, payload.modelVersionId)
    if model_version is None:
        raise HTTPException(status_code=404, detail="Model version not found")

    run = SimulationRun(
        edition_id=edition.id,
        model_version_id=model_version.id,
        run_at=datetime.now(timezone.utc),
        iterations=payload.iterations,
        config_json={"include_third_place_logic": payload.includeThirdPlaceLogic},
        summary_json={"status": "queued"},
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return SimulationAcceptedResponse(simulationRunId=run.id, status="accepted")
