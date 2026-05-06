from __future__ import annotations

from sqlalchemy import select

from app.bootstrap.demo_seed import seed_demo_data
from app.db.models import Competition, CompetitionEdition, SimulationRun
from app.services.pipeline_service import PipelineService


def test_demo_pipeline_builds_recommendations_and_simulation(db_session) -> None:
    seed_demo_data(db_session)

    summary = PipelineService(db_session).refresh_market_pipeline()

    assert summary.model.predictions_created > 0
    assert summary.recommendation.recommendations_created > 0
    assert summary.simulation is not None

    edition = db_session.scalars(
        select(CompetitionEdition)
        .join(Competition, CompetitionEdition.competition_id == Competition.id)
        .where(Competition.code == "fifa-world-cup", CompetitionEdition.season_label == "2026")
    ).one()
    latest_run = db_session.scalars(
        select(SimulationRun).where(SimulationRun.edition_id == edition.id).order_by(SimulationRun.run_at.desc())
    ).first()

    assert latest_run is not None
    assert latest_run.summary_json["teams"] >= 4
    assert any(float(result.final_prob or 0) > 0 for result in latest_run.team_results)
    assert all(float(result.semifinal_prob or 0) <= 1.0 for result in latest_run.team_results)
