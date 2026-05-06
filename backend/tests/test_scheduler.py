from __future__ import annotations

from app.core.config import Settings
from app.tasks.scheduler import scheduler_job_definitions, scheduler_status_payload


def test_scheduler_definitions_include_rankings_and_backtest() -> None:
    settings = Settings(
        run_scheduler_in_api=True,
        scheduler_rankings_hour=6,
        scheduler_rankings_minute=10,
        scheduler_backtest_hour=7,
        scheduler_backtest_minute=20,
        scheduler_readiness_hour=7,
        scheduler_readiness_minute=35,
        api_football_api_key="demo-key",
    )

    definitions = scheduler_job_definitions(settings)
    payload = scheduler_status_payload(settings)

    assert [item.job_id for item in definitions] == [
        "sync_matches",
        "sync_rankings",
        "sync_odds",
        "sync_payouts",
        "sync_weather",
        "sync_team_context",
        "maintain_unmatched",
        "refresh_pipeline",
        "run_backtest",
        "run_backtest_search",
        "run_score_evaluation",
        "run_readiness_snapshot",
        "run_data_source_audit",
    ]
    assert payload["embeddedSchedulerEnabled"] is True
    assert any(item["jobName"] == "sync_rankings" and "06:10" in item["cadence"] for item in payload["jobs"])
    assert any(item["jobName"] == "run_backtest" and "07:20" in item["cadence"] for item in payload["jobs"])
    assert any(item["jobName"] == "run_backtest_search" and "06:30" in item["cadence"] for item in payload["jobs"])
    assert any(item["jobName"] == "run_score_evaluation" and "06:45" in item["cadence"] for item in payload["jobs"])
    assert any(item["jobName"] == "run_readiness_snapshot" and "07:35" in item["cadence"] for item in payload["jobs"])
    assert any(item["jobName"] == "run_data_source_audit" and "07:05" in item["cadence"] for item in payload["jobs"])
    assert any(item["jobName"] == "maintain_unmatched" for item in payload["jobs"])
