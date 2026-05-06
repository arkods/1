from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from app.bootstrap.demo_seed import seed_demo_data
from app.db.models import BacktestRun
from app.services.backtest_service import BacktestService


def test_walk_forward_backtest_writes_extended_metrics(db_session) -> None:
    seed_demo_data(db_session)

    summary = BacktestService(db_session).run_simple_backtest()
    latest_run = db_session.scalars(select(BacktestRun).order_by(BacktestRun.id.desc())).first()

    assert summary.matches_evaluated > 0
    assert latest_run is not None
    assert latest_run.config_json["evaluation_mode"] == "walk_forward"
    assert "monthly_summary" in latest_run.metrics_json
    assert "bets_placed" in latest_run.metrics_json
    assert "price_coverage_rate" in latest_run.metrics_json


def test_backtest_parameter_search_writes_report(db_session, tmp_path) -> None:
    seed_demo_data(db_session)

    service = BacktestService(db_session)
    original_reports_dir = service.settings.reports_dir
    original_min_edges = service.settings.backtest_search_min_edges
    original_kelly = service.settings.backtest_search_kelly_fractions
    original_caps = service.settings.backtest_search_max_stake_caps
    service.settings.reports_dir = str(tmp_path)
    service.settings.backtest_search_min_edges = "0.01,0.02"
    service.settings.backtest_search_kelly_fractions = "0.10,0.25"
    service.settings.backtest_search_max_stake_caps = "0.01,0.02"

    try:
        summary = service.run_parameter_search()
    finally:
        service.settings.reports_dir = original_reports_dir
        service.settings.backtest_search_min_edges = original_min_edges
        service.settings.backtest_search_kelly_fractions = original_kelly
        service.settings.backtest_search_max_stake_caps = original_caps

    latest_run = db_session.scalars(select(BacktestRun).order_by(BacktestRun.id.desc())).first()

    assert summary.evaluated_configs == 8
    assert summary.best_run_id is not None
    assert latest_run is not None
    assert latest_run.config_json["evaluation_mode"] == "grid_search_best"
    assert tmp_path.joinpath("backtests").exists()
    assert Path(summary.report_markdown_path).exists()
    assert Path(summary.report_json_path).exists()
