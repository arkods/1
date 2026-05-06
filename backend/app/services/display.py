from __future__ import annotations

from decimal import Decimal


PLAY_TYPE_LABELS = {
    "win_draw_loss": "胜平负",
    "handicap_1x2": "让球胜平负",
    "total_goals": "大小球",
    "total_goals_exact": "总进球",
    "scoreline": "比分",
    "half_full_time": "半全场",
    "h2h": "胜平负",
    "totals": "大小球",
}

STATUS_LABELS = {
    "idle": "空闲",
    "open": "待处理",
    "resolved": "已解决",
    "ignored": "已忽略",
    "running": "运行中",
    "success": "成功",
    "failed": "失败",
    "skipped": "跳过",
    "ready": "就绪",
    "warning": "预警",
    "blocked": "阻塞",
    "pass": "通过",
    "warn": "预警",
    "fail": "失败",
    "active": "可执行",
    "expired": "已过期",
    "superseded": "已被覆盖",
    "stale": "价格过旧",
    "filtered": "暂不投放",
}

SOURCE_LABELS = {
    "football-data": "football-data.org",
    "espn-public": "ESPN 公开赛程",
    "espn-history": "ESPN 历史赛果",
    "odds-api": "The Odds API",
    "sporttery-public": "中国竞彩公开源",
    "open-meteo": "Open-Meteo",
    "api-football": "API-Football",
    "sportmonks": "Sportmonks",
    "footio": "foot.io",
    "statsbomb-open-data": "StatsBomb Open Data",
    "rsssf": "RSSSF 世界杯档案",
    "openfootball-github": "OpenFootball 历史仓",
    "fjelstul-github": "Fjelstul 世界杯仓",
    "elo-ratings-public": "World Football Elo Ratings",
    "fifa-rankings-file": "FIFA 排名文件",
    "payout-file": "本地奖金文件",
    "internal": "内部模型流水线",
}

READINESS_CHECK_LABELS = {
    "freshness": "数据新鲜度",
    "prediction_coverage": "预测覆盖率",
    "price_coverage": "价格覆盖率",
    "unmatched_queue": "未匹配队列",
    "backtest": "回测状态",
    "score_eval": "比分评估",
    "recommendation_flow": "推荐流转",
    "source_coverage": "来源覆盖",
    "alerting": "自动告警",
}

JOB_LABELS = {
    "sync_matches": "同步赛程赛果",
    "sync_rankings": "同步排名",
    "sync_odds": "同步赔率",
    "sync_payouts": "同步奖金",
    "sync_weather": "同步天气",
    "sync_team_context": "同步阵容伤停",
    "maintain_unmatched": "清理未匹配队列",
    "refresh_pipeline": "刷新预测流水线",
    "run_backtest": "执行回测",
    "run_backtest_search": "执行参数搜索回测",
    "run_score_evaluation": "执行比分评估",
    "compare_score_models": "对比比分模型",
    "run_readiness_snapshot": "生成就绪快照",
    "bootstrap_history": "历史数据回补",
    "import_openfootball_history": "导入 OpenFootball 历史",
    "import_fjelstul_history": "导入 Fjelstul 历史",
    "full_cycle": "执行全链路",
}

TRIGGER_TYPE_LABELS = {
    "interval": "间隔任务",
    "cron": "定时任务",
}

ENTITY_TYPE_LABELS = {
    "team": "球队",
    "match": "比赛",
    "competition": "赛事",
    "payout_event": "奖金事件",
    "odds_event": "赔率事件",
    "team_alias": "球队别名",
    "weather_venue": "天气场地",
    "team_context_fixture": "阵容伤停比赛",
    "history_match": "历史比赛",
    "ranking_team": "排名球队",
}

CONFIDENCE_BAND_LABELS = {
    "high": "高置信",
    "medium": "中置信",
    "low": "低置信",
}

RISK_LEVEL_LABELS = {
    "low": "低风险",
    "medium": "中风险",
    "medium_high": "中高风险",
    "high": "高风险",
}

DECISION_TIER_LABELS = {
    "A": "A 档",
    "B": "B 档",
    "C": "C 档",
}

TXN_TYPE_LABELS = {
    "bet_stake": "下注",
    "bet_settlement": "结算",
    "deposit": "入金",
    "withdrawal": "出金",
}


def label_status(value: str | None) -> str:
    if not value:
        return "未知"
    return STATUS_LABELS.get(value, value)


def label_play_type(play_type: str | None) -> str:
    if not play_type:
        return "未知玩法"
    return PLAY_TYPE_LABELS.get(play_type, play_type)


def label_selection(play_type: str | None, selection: str | None) -> str:
    if not selection:
        return "未知选项"
    if play_type == "win_draw_loss":
        return {
            "home_win": "主胜",
            "draw": "平",
            "away_win": "客胜",
        }.get(selection, selection)
    if play_type == "handicap_1x2":
        return _label_handicap_selection(selection)
    if play_type in {"total_goals", "total_goals_exact"}:
        if selection == "goals_7_plus":
            return "7+球"
        if selection.startswith("goals_"):
            return f"{selection.removeprefix('goals_')}球"
        return {
            "over_2_5": "大 2.5",
            "under_2_5": "小 2.5",
            "over": "大",
            "under": "小",
        }.get(selection, selection)
    if play_type == "scoreline":
        return {
            "home_other": "主胜其他",
            "draw_other": "平其他",
            "away_other": "客胜其他",
        }.get(selection, selection)
    if play_type == "half_full_time":
        return {
            "home_home": "胜/胜",
            "home_draw": "胜/平",
            "home_away": "胜/负",
            "draw_home": "平/胜",
            "draw_draw": "平/平",
            "draw_away": "平/负",
            "away_home": "负/胜",
            "away_draw": "负/平",
            "away_away": "负/负",
        }.get(selection, selection)
    return {
        "home_win": "主胜",
        "draw": "平",
        "away_win": "客胜",
        "over": "大",
        "under": "小",
    }.get(selection, selection)


def label_source_name(source_name: str | None) -> str:
    if not source_name:
        return "未知来源"
    return SOURCE_LABELS.get(source_name, source_name)


def label_resource_key(source_name: str | None, resource_key: str | None) -> str:
    if not resource_key:
        return "默认资源"
    if source_name in {"football-data", "espn-public"} and ":" in resource_key:
        parts = resource_key.split(":")
        if len(parts) == 3:
            return f"比赛窗口 {parts[1]} ~ {parts[2]}"
        return "比赛窗口"
    if source_name == "espn-history" and ":" in resource_key:
        start_at, end_at = resource_key.split(":", 1)
        return f"历史窗口 {start_at} ~ {end_at}"
    if source_name in {"elo-ratings-public", "fifa-rankings-file"} and resource_key == "men":
        return "男子国家队"
    if source_name == "sporttery-public":
        return "竞彩赔率窗口" if ":" in resource_key else f"竞彩奖金源 / {resource_key}"
    if source_name == "odds-api":
        return "国际赔率窗口" if ":" in resource_key else resource_key
    if source_name == "payout-file":
        return f"奖金文件 / {resource_key}"
    if source_name == "open-meteo" and ":" in resource_key:
        start_at, end_at = resource_key.split(":", 1)
        return f"天气窗口 {start_at} ~ {end_at}"
    if source_name == "api-football" and ":" in resource_key:
        start_at, end_at = resource_key.split(":", 1)
        return f"阵容窗口 {start_at} ~ {end_at}"
    if source_name == "sportmonks" and ":" in resource_key:
        start_at, end_at = resource_key.split(":", 1)
        return f"Sportmonks 球员窗口 {start_at} ~ {end_at}"
    if source_name == "footio" and ":" in resource_key:
        start_at, end_at = resource_key.split(":", 1)
        return f"foot.io 球员状态窗口 {start_at} ~ {end_at}"
    if source_name == "statsbomb-open-data":
        return "StatsBomb open-data"
    if source_name == "rsssf":
        return "RSSSF 世界杯档案"
    if source_name == "openfootball-github":
        return "OpenFootball 世界杯历史仓"
    if source_name == "fjelstul-github":
        return "Fjelstul matches.csv"
    if source_name == "internal":
        return {
            "market-bootstrap": "预测流水线",
            "simple_backtest": "基础回测",
            "backtest_parameter_search": "参数搜索回测",
            "score_evaluation": "比分评估",
            "score_model_comparison": "比分模型对比",
            "unmatched_maintenance": "未匹配维护",
            "readiness_snapshot": "就绪快照",
        }.get(resource_key, resource_key)
    return resource_key


def label_readiness_check(key: str | None) -> str:
    if not key:
        return "未知检查"
    return READINESS_CHECK_LABELS.get(key, key)


def label_job_name(job_name: str | None) -> str:
    if not job_name:
        return "未知任务"
    return JOB_LABELS.get(job_name, job_name)


def label_trigger_type(trigger_type: str | None) -> str:
    if not trigger_type:
        return "未知类型"
    return TRIGGER_TYPE_LABELS.get(trigger_type, trigger_type)


def label_entity_type(entity_type: str | None) -> str:
    if not entity_type:
        return "未知实体"
    return ENTITY_TYPE_LABELS.get(entity_type, entity_type)


def label_confidence_band(value: str | None) -> str:
    if not value:
        return "未知"
    return CONFIDENCE_BAND_LABELS.get(value, value)


def label_risk_level(value: str | None) -> str:
    if not value:
        return "未知"
    return RISK_LEVEL_LABELS.get(value, value)


def label_decision_tier(value: str | None) -> str:
    if not value:
        return "未知"
    return DECISION_TIER_LABELS.get(value, value)


def label_txn_type(value: str | None) -> str:
    if not value:
        return "未知"
    return TXN_TYPE_LABELS.get(value, value)


def label_block_reason(value: str | None) -> str | None:
    if not value:
        return None
    if value.startswith("price snapshot stale"):
        return "价格快照过旧"
    if value.startswith("data quality below threshold"):
        return "数据质量低于阈值"
    if value == "expected value below threshold":
        return "期望收益低于阈值"
    if value == "match exposure exhausted before scoreline market":
        return "比分玩法前已达到单场暴露上限"
    if value == "match exposure cap reached":
        return "已达到单场暴露上限"
    if value == "prediction older than latest market snapshot":
        return "预测版本早于最新市场快照"
    return value


def label_source_mode(mode: str) -> str:
    return {
        "public": "公开源",
        "api": "付费 API",
        "file": "本地文件",
        "internal": "内部计算",
    }.get(mode, mode)


def cadence_every_minutes_label(minutes: int) -> str:
    return f"每 {minutes} 分钟"


def cadence_daily_label(hour: int, minute: int, timezone: str) -> str:
    return f"每日 {hour:02d}:{minute:02d} ({timezone})"


def decimal_line_text(value: Decimal | None) -> str:
    if value is None:
        return ""
    normalized = value.quantize(Decimal("0.1"))
    return f"{normalized:+.1f}"


def _label_handicap_selection(selection: str) -> str:
    prefixes = {
        "home_win": "主胜",
        "draw": "平",
        "away_win": "客胜",
    }
    for prefix, label in prefixes.items():
        if selection == prefix:
            return label
        needle = f"{prefix}_"
        if selection.startswith(needle):
            slug = selection.removeprefix(needle)
            line_text = _parse_line_slug(slug)
            return f"{label}({line_text})" if line_text else label
    return selection


def _parse_line_slug(value: str) -> str | None:
    if value == "na":
        return None
    normalized = value.replace("m", "-").replace("p", "+").replace("_", ".")
    try:
        return decimal_line_text(Decimal(normalized))
    except Exception:
        return normalized
