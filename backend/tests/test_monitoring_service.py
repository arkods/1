from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.bootstrap.demo_seed import seed_demo_data
from app.core.config import Settings
from app.db.models import Match, OddsSnapshot, PayoutSnapshot
from app.services.monitoring_service import MonitoringService
from app.services.pipeline_service import PipelineService
from app.services.recommendation_runtime_service import RecommendationRuntimeService


def test_runtime_price_age_windows() -> None:
    runtime = RecommendationRuntimeService()
    now = datetime(2026, 4, 29, 12, 0, tzinfo=timezone.utc)

    assert runtime.max_price_age_for_kickoff(now + timedelta(hours=2), now=now) == 120
    assert runtime.max_price_age_for_kickoff(now + timedelta(hours=24), now=now) == 240
    assert runtime.max_price_age_for_kickoff(now + timedelta(days=5), now=now) == 720
    assert runtime.max_price_age_for_kickoff(now + timedelta(days=20), now=now) == 2880


def test_monitoring_surfaces_stale_price_alerts(db_session) -> None:
    seed_demo_data(db_session)
    stale_captured_at = datetime.now(timezone.utc) - timedelta(days=10)
    for row in db_session.query(OddsSnapshot).all():
        row.captured_at = stale_captured_at
    for row in db_session.query(PayoutSnapshot).all():
        row.captured_at = stale_captured_at
    db_session.commit()

    PipelineService(db_session).refresh_market_pipeline()
    summary = MonitoringService(db_session).build_summary()

    assert summary["recommendation"]["activeCount"] == 0
    assert summary["recommendation"]["staleCount"] > 0
    assert summary["coverage"]["matchesWithStalePrice"] > 0
    assert len(summary["coverageGaps"]) > 0
    assert any(item["key"] == "no_actionable_recommendations" for item in summary["alerts"])


def test_monitoring_price_coverage_focuses_on_near_window(db_session) -> None:
    seed_demo_data(db_session)
    now = datetime.now(timezone.utc)
    matches = db_session.scalars(select(Match).order_by(Match.kickoff_at.asc())).all()

    for index, match in enumerate(matches):
        if index == 0:
            match.kickoff_at = now + timedelta(hours=12)
        else:
            match.kickoff_at = now + timedelta(days=20 + index)
    db_session.flush()

    recent_match = matches[0]
    db_session.add(
        OddsSnapshot(
            match_id=recent_match.id,
            captured_at=now,
            provider="sporttery",
            market_type="h2h",
            selection="home_win",
            line_value=None,
            odds_decimal=1.85,
            payload_json={"source": "test"},
        )
    )
    db_session.add(
        OddsSnapshot(
            match_id=recent_match.id,
            captured_at=now,
            provider="sporttery",
            market_type="h2h",
            selection="draw",
            line_value=None,
            odds_decimal=3.2,
            payload_json={"source": "test"},
        )
    )
    db_session.add(
        OddsSnapshot(
            match_id=recent_match.id,
            captured_at=now,
            provider="sporttery",
            market_type="h2h",
            selection="away_win",
            line_value=None,
            odds_decimal=4.3,
            payload_json={"source": "test"},
        )
    )
    db_session.commit()

    summary = MonitoringService(
        db_session,
        Settings(monitoring_price_coverage_window_hours=72),
    ).build_summary()

    assert summary["coverage"]["priceCoverageWindowMatches"] == 1
    assert summary["coverage"]["priceCoverageRate"] == 1.0
