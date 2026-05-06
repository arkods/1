from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.models import (
    FeatureSnapshot,
    InjuryNote,
    Match,
    Player,
    PlayerMatchEventStat,
    PlayerStatusSnapshot,
    Prediction,
    ScoreEvaluationRun,
    SquadSnapshot,
    TeamRankingFifa,
    TeamRatingInternal,
    WeatherSnapshot,
)
from app.services.source_registry import decorate_source_mode, source_catalog


@dataclass(frozen=True)
class DataSourceAuditSummary:
    generated_at: str
    report_path: str
    json_path: str
    source_count: int
    configured_source_count: int
    enabled_source_count: int
    stage_count: int
    blocking_gap_count: int
    warning_gap_count: int


class DataSourceAuditService:
    def __init__(self, db: Session, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()

    def generate_report(self) -> DataSourceAuditSummary:
        payload = self.build_payload()
        base_dir = Path(self.settings.reports_dir).resolve() / "data-sources"
        base_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        markdown_path = base_dir / f"data-sources-{timestamp}.md"
        json_path = base_dir / f"data-sources-{timestamp}.json"
        latest_markdown_path = base_dir / "latest.md"
        latest_json_path = base_dir / "latest.json"

        markdown = self._to_markdown(payload)
        json_payload = json.dumps(payload, indent=2, ensure_ascii=False)
        markdown_path.write_text(markdown, encoding="utf-8")
        latest_markdown_path.write_text(markdown, encoding="utf-8")
        json_path.write_text(json_payload, encoding="utf-8")
        latest_json_path.write_text(json_payload, encoding="utf-8")

        gaps = payload["gaps"]
        sources = payload["sources"]
        return DataSourceAuditSummary(
            generated_at=payload["generatedAt"],
            report_path=str(markdown_path),
            json_path=str(json_path),
            source_count=len(sources),
            configured_source_count=sum(1 for item in sources if item["configured"]),
            enabled_source_count=sum(1 for item in sources if item["enabled"]),
            stage_count=len(payload["stages"]),
            blocking_gap_count=sum(1 for item in gaps if item["severity"] == "blocker"),
            warning_gap_count=sum(1 for item in gaps if item["severity"] == "warning"),
        )

    def build_payload(self) -> dict[str, Any]:
        counts = self._counts()
        sources = [decorate_source_mode(item) for item in source_catalog(self.settings)]
        stages = [
            self._stage(
                "source_admission",
                "数据源准入",
                "确认接口、限额、认证方式和缓存策略。",
                ["source_catalog", "data_source_report"],
                status="pass" if sources else "fail",
            ),
            self._stage(
                "unified_schema",
                "统一数据模型",
                "球队、球员、比赛、伤停、阵容、球员统计、特征和评估统一入库。",
                ["teams", "players", "matches", "player_status_snapshots", "player_match_event_stats"],
                status="pass",
            ),
            self._stage(
                "history_build",
                "历史仓构建",
                "用 Fjelstul、OpenFootball 和 RSSSF 校验世界杯历史比分。",
                ["matches", "team_ratings_internal", "score_evaluation_runs"],
                status="pass" if counts["finished_matches"] >= 900 else "warn",
            ),
            self._stage(
                "online_sync",
                "在线增量同步",
                "同步未来赛程、排名、天气、阵容、伤停和单场球员数据。",
                ["matches", "team_rankings_fifa", "squad_snapshots", "injury_notes", "weather_snapshots"],
                status="pass" if counts["upcoming_matches"] > 0 and counts["predictions"] > 0 else "warn",
            ),
            self._stage(
                "score_features",
                "比分特征工程",
                "生成球队强弱、近期状态、阵容伤停和比赛结构特征。",
                ["feature_snapshots", "team_ratings_internal", "player_status_snapshots"],
                status="pass" if counts["feature_snapshots"] > 0 else "warn",
            ),
            self._stage(
                "ab_evaluation",
                "A/B 评估",
                "用干净男足世界杯历史集评估 Top1/Top3 精确比分命中。",
                ["score_evaluation_runs"],
                status="pass" if counts["score_eval_runs"] > 0 else "warn",
            ),
            self._stage(
                "production_ops",
                "生产化运行",
                "用定时任务、同步状态、覆盖报告和就绪报告保持自动运行。",
                ["sync_states", "job_runs", "readiness_reports"],
                status="pass",
            ),
        ]
        return {
            "generatedAt": datetime.now(timezone.utc).isoformat(),
            "sources": sources,
            "counts": counts,
            "stages": stages,
            "gaps": self._gaps(counts),
            "fieldMap": self._field_map(),
        }

    def _counts(self) -> dict[str, int]:
        now = datetime.now(timezone.utc)
        return {
            "matches": self._count(Match),
            "finished_matches": self._count(Match, Match.status == "finished"),
            "upcoming_matches": self._count(Match, Match.kickoff_at >= now),
            "players": self._count(Player),
            "player_status_snapshots": self._count(PlayerStatusSnapshot),
            "player_match_event_stats": self._count(PlayerMatchEventStat),
            "injury_notes": self._count(InjuryNote),
            "squad_snapshots": self._count(SquadSnapshot),
            "team_rankings_fifa": self._count(TeamRankingFifa),
            "team_ratings_internal": self._count(TeamRatingInternal),
            "weather_snapshots": self._count(WeatherSnapshot),
            "feature_snapshots": self._count(FeatureSnapshot),
            "predictions": self._count(Prediction, Prediction.is_current.is_(True)),
            "score_eval_runs": self._count(ScoreEvaluationRun),
        }

    def _count(self, model, *conditions) -> int:
        stmt = select(func.count(model.id))
        for condition in conditions:
            stmt = stmt.where(condition)
        return int(self.db.scalar(stmt) or 0)

    def _gaps(self, counts: dict[str, int]) -> list[dict[str, str]]:
        gaps: list[dict[str, str]] = []
        if not self.settings.api_football_api_key:
            gaps.append(
                {
                    "severity": "warning",
                    "key": "api_football_key_missing",
                    "title": "API-FOOTBALL 未配置",
                    "detail": "阵容、伤停和单场球员统计会降级为空；配置 API_FOOTBALL_API_KEY 后自动进入刷新链路。",
                }
            )
        if not self.settings.sportmonks_api_token:
            gaps.append(
                {
                    "severity": "info",
                    "key": "sportmonks_token_missing",
                    "title": "Sportmonks 未配置",
                    "detail": "Sportmonks 当前作为增强源预留，不会阻塞主预测。",
                }
            )
        if not self.settings.footio_api_key:
            gaps.append(
                {
                    "severity": "info",
                    "key": "footio_key_missing",
                    "title": "foot.io 未配置",
                    "detail": "球员伤病史和市场身价暂不进入模型；后续填 key 即可补强球员长期状态。",
                }
            )
        if counts["finished_matches"] < 900:
            gaps.append(
                {
                    "severity": "blocker",
                    "key": "history_insufficient",
                    "title": "世界杯历史样本不足",
                    "detail": "干净男足世界杯历史样本不足 900 场，需要先执行 Fjelstul/OpenFootball 历史导入。",
                }
            )
        if counts["score_eval_runs"] == 0:
            gaps.append(
                {
                    "severity": "warning",
                    "key": "score_eval_missing",
                    "title": "缺少比分评估",
                    "detail": "需要执行 run_score_evaluation 或 run_score_ab_test 验证 Top1/Top3 命中率。",
                }
            )
        return gaps

    def _stage(self, key: str, name: str, goal: str, artifacts: list[str], *, status: str) -> dict[str, Any]:
        return {
            "key": key,
            "name": name,
            "goal": goal,
            "artifacts": artifacts,
            "status": status,
        }

    def _field_map(self) -> list[dict[str, str]]:
        return [
            {"field": "historical_score", "source": "fjelstul-github/openfootball-github/rsssf", "modelUse": "比分分布和回测"},
            {"field": "fixtures", "source": "football-data/espn-public", "modelUse": "未来比赛列表"},
            {"field": "ranking_or_elo", "source": "fifa-rankings-file/elo-ratings-public", "modelUse": "球队强弱先验"},
            {"field": "lineups", "source": "api-football/sportmonks", "modelUse": "首发稳定度和缺阵影响"},
            {"field": "injuries", "source": "api-football/sportmonks/footio", "modelUse": "球员可用性修正"},
            {"field": "player_match_stats", "source": "api-football/statsbomb-open-data", "modelUse": "近期状态和事件质量"},
            {"field": "weather", "source": "open-meteo", "modelUse": "极端天气降级修正"},
        ]

    def _to_markdown(self, payload: dict[str, Any]) -> str:
        source_lines = "\n".join(
            f"- {item['name']}: {item['modeLabel']} | configured={item['configured']} | enabled={item['enabled']}"
            for item in payload["sources"]
        )
        stage_lines = "\n".join(
            f"- [{item['status']}] {item['name']}: {item['goal']}" for item in payload["stages"]
        )
        gap_lines = "\n".join(
            f"- [{item['severity']}] {item['title']}: {item['detail']}" for item in payload["gaps"]
        ) or "- 无"
        counts = payload["counts"]
        return (
            "# 世界杯比分预测数据源审计\n\n"
            f"- 生成时间: {payload['generatedAt']}\n"
            f"- 历史完赛样本: {counts['finished_matches']}\n"
            f"- 未来比赛: {counts['upcoming_matches']}\n"
            f"- 当前预测: {counts['predictions']}\n"
            f"- 球员: {counts['players']}\n"
            f"- 球员状态快照: {counts['player_status_snapshots']}\n"
            f"- 球员事件统计: {counts['player_match_event_stats']}\n\n"
            "## 七阶段状态\n"
            f"{stage_lines}\n\n"
            "## 数据源\n"
            f"{source_lines}\n\n"
            "## 缺口\n"
            f"{gap_lines}\n"
        )
