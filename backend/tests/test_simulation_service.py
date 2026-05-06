from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.db.models import Competition, CompetitionEdition, Match, ModelVersion, Prediction, SimulationRun, Team, TeamRatingInternal
from app.services.simulation_service import FIFA_2026_GROUPS, SimulationService


def test_fifa_2026_simulation_reaches_late_rounds(db_session) -> None:
    competition = Competition(code="fifa-world-cup", name="FIFA World Cup", competition_type="world_cup", gender="men")
    db_session.add(competition)
    db_session.flush()

    edition = CompetitionEdition(
        competition_id=competition.id,
        season_label="2026",
        start_date=date(2026, 6, 11),
        end_date=date(2026, 7, 19),
        host_country="United States, Canada, Mexico",
        format_name="48 teams 104 matches",
    )
    db_session.add(edition)
    db_session.flush()

    model_version = ModelVersion(
        model_name="internal-score-v1",
        version="0.1.0",
        task_type="scoreline",
        trained_at=datetime(2026, 4, 1, tzinfo=timezone.utc),
        metrics_json={"mode": "test"},
        is_active=True,
    )
    db_session.add(model_version)
    db_session.flush()

    kickoff_at = datetime(2026, 6, 11, 18, 0, tzinfo=timezone.utc)
    team_rank = 0
    for group_name in FIFA_2026_GROUPS:
        group_team_ids: list[int] = []
        for seed in range(1, 5):
            team = Team(
                name=f"{group_name} Team {seed}",
                short_name=f"{group_name}{seed}",
                fifa_code=f"{group_name}{seed:02d}",
                confederation="UEFA",
            )
            db_session.add(team)
            db_session.flush()
            db_session.add(
                TeamRatingInternal(
                    team_id=team.id,
                    rating_date=date(2026, 4, 1),
                    model_name="elo_v1",
                    overall_rating=Decimal(str(1800 - (team_rank * 5))),
                    attack_rating=Decimal("1.5"),
                    defense_rating=Decimal("1.2"),
                    form_rating=Decimal("0.1"),
                    rating_deviation=Decimal("30.0"),
                    metadata_json={},
                )
            )
            team_rank += 1
            group_team_ids.append(team.id)

        fixtures = ((0, 1), (2, 3), (0, 2), (1, 3), (0, 3), (1, 2))
        for matchday, (home_index, away_index) in enumerate(fixtures, start=1):
            match = Match(
                edition_id=edition.id,
                external_source="test",
                external_id=f"{group_name}-{matchday}",
                stage="group",
                group_name=group_name,
                matchday=matchday,
                kickoff_at=kickoff_at,
                venue_name="Test Venue",
                home_team_id=group_team_ids[home_index],
                away_team_id=group_team_ids[away_index],
                status="scheduled",
                is_neutral_site=True,
            )
            db_session.add(match)
            db_session.flush()

            stronger_home = home_index < away_index
            score_matrix = _score_matrix_template(stronger_home)
            db_session.add(
                Prediction(
                    match_id=match.id,
                    model_version_id=model_version.id,
                    prediction_scope="pre_match",
                    predicted_at=kickoff_at - timedelta(days=3),
                    home_expected_goals=Decimal("1.60" if stronger_home else "1.10"),
                    away_expected_goals=Decimal("0.95" if stronger_home else "1.35"),
                    home_win_prob=Decimal("0.56" if stronger_home else "0.28"),
                    draw_prob=Decimal("0.24"),
                    away_win_prob=Decimal("0.20" if stronger_home else "0.48"),
                    score_matrix_json=score_matrix,
                    top_scorelines_json=[],
                    explanations_json=[],
                    is_current=True,
                )
            )
            kickoff_at += timedelta(hours=4)

    db_session.commit()

    summary = SimulationService(db_session).run_for_edition(edition.id, iterations=200)
    latest_run = db_session.scalars(
        select(SimulationRun).where(SimulationRun.id == summary.simulation_run_id)
    ).one()
    champion_prob_sum = sum(float(item.champion_prob or 0) for item in latest_run.team_results)

    assert summary.teams_written == 48
    assert latest_run.summary_json["format"] == "fifa_2026"
    assert any(float(item.semifinal_prob or 0) > 0 for item in latest_run.team_results)
    assert any(float(item.final_prob or 0) > 0 for item in latest_run.team_results)
    assert any(float(item.champion_prob or 0) > 0 for item in latest_run.team_results)
    assert all(float(item.semifinal_prob or 0) <= 1.0 for item in latest_run.team_results)
    assert all(float(item.final_prob or 0) <= 1.0 for item in latest_run.team_results)
    assert champion_prob_sum == pytest.approx(1.0, abs=0.02)


def _score_matrix_template(stronger_home: bool) -> dict[str, dict[str, float]]:
    if stronger_home:
        return {
            "0": {"0": 0.08, "1": 0.03, "2": 0.01},
            "1": {"0": 0.27, "1": 0.12, "2": 0.04},
            "2": {"0": 0.22, "1": 0.12, "2": 0.05},
            "3": {"0": 0.04, "1": 0.02},
        }
    return {
        "0": {"0": 0.10, "1": 0.16, "2": 0.07},
        "1": {"0": 0.14, "1": 0.15, "2": 0.07},
        "2": {"0": 0.08, "1": 0.10, "2": 0.05},
        "3": {"1": 0.04, "2": 0.04},
    }
