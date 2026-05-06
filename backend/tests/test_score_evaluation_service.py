from __future__ import annotations

from datetime import datetime, timezone

from app.db.models import Competition, CompetitionEdition, Match, ModelVersion, Prediction, ScoreEvaluationRun, Team
from app.services.score_evaluation_service import ScoreEvaluationConfig, ScoreEvaluationService


def test_score_evaluation_generates_history_and_metrics(db_session) -> None:
    competition = Competition(
        external_source="internal",
        external_id="fifa-world-cup",
        code="fifa-world-cup",
        name="FIFA World Cup",
        competition_type="world_cup",
        gender="men",
    )
    db_session.add(competition)
    db_session.flush()
    edition = CompetitionEdition(
        competition_id=competition.id,
        season_label="2022",
        format_name="world-cup",
        metadata_json={},
    )
    db_session.add(edition)
    db_session.flush()
    home = Team(external_source="internal", external_id="t1", name="Alpha", fifa_code="ALP")
    away = Team(external_source="internal", external_id="t2", name="Beta", fifa_code="BET")
    db_session.add_all([home, away])
    db_session.flush()
    match = Match(
        edition_id=edition.id,
        external_source="internal",
        external_id="m1",
        stage="group",
        kickoff_at=datetime(2022, 11, 20, 18, 0, tzinfo=timezone.utc),
        home_team_id=home.id,
        away_team_id=away.id,
        status="finished",
        is_neutral_site=True,
        home_score_ft=2,
        away_score_ft=1,
    )
    db_session.add(match)
    db_session.flush()
    model_version = ModelVersion(
        model_name="generated-poisson-v1",
        version="1.0.0",
        task_type="scoreline",
        trained_at=datetime.now(timezone.utc),
        metrics_json={},
        is_active=True,
    )
    db_session.add(model_version)
    db_session.flush()
    prediction = Prediction(
        match_id=match.id,
        model_version_id=model_version.id,
        prediction_scope="pre_match",
        predicted_at=datetime(2022, 11, 20, 12, 0, tzinfo=timezone.utc),
        home_expected_goals=1.8,
        away_expected_goals=0.9,
        home_win_prob=0.55,
        draw_prob=0.25,
        away_win_prob=0.20,
        score_matrix_json={},
        top_scorelines_json=[{"score": "2:1", "probability": 0.21}, {"score": "1:1", "probability": 0.18}],
        explanations_json=[],
        is_current=True,
    )
    db_session.add(prediction)
    db_session.commit()

    summary = ScoreEvaluationService(db_session).run(
        ScoreEvaluationConfig(model_name="generated-poisson-v1", dataset_scope="fifa-world-cup")
    )
    row = db_session.scalars(db_session.query(ScoreEvaluationRun).statement).first()

    assert summary.matches_evaluated == 1
    assert summary.top3_hit_rate == 1.0
    assert row is not None
    assert row.metrics_json["matches_evaluated"] == 1
    assert row.metrics_json["exact_hit_rate"] == 1.0
