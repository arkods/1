from __future__ import annotations

from app.services.display import (
    cadence_daily_label,
    cadence_every_minutes_label,
    label_block_reason,
    label_job_name,
    label_play_type,
    label_readiness_check,
    label_selection,
    label_status,
)


def test_selection_labels_cover_sporttery_markets() -> None:
    assert label_play_type("win_draw_loss") == "胜平负"
    assert label_selection("win_draw_loss", "home_win") == "主胜"
    assert label_selection("handicap_1x2", "away_win_m1_0") == "客胜(-1.0)"
    assert label_selection("total_goals_exact", "goals_7_plus") == "7+球"
    assert label_selection("scoreline", "home_other") == "主胜其他"
    assert label_selection("half_full_time", "draw_away") == "平/负"


def test_common_labels_are_chinese() -> None:
    assert label_status("warning") == "预警"
    assert label_job_name("run_backtest") == "执行回测"
    assert label_readiness_check("price_coverage") == "价格覆盖率"
    assert label_block_reason("price snapshot stale (90m)") == "价格快照过旧"
    assert cadence_every_minutes_label(30) == "每 30 分钟"
    assert cadence_daily_label(7, 35, "Asia/Shanghai") == "每日 07:35 (Asia/Shanghai)"
