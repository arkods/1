from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.config import Settings, get_settings
from app.db.models import BacktestRun, BetRecommendation, Match, Prediction, PredictionMarket, ScoreEvaluationRun, SyncState, UnmatchedSyncRecord
from app.services.display import (
    label_block_reason,
    label_decision_tier,
    label_entity_type,
    label_resource_key,
    label_source_name,
    label_status,
)
from app.services.recommendation_runtime_service import RecommendationRuntimeService
from app.services.source_registry import decorate_source_mode, source_catalog


class MonitoringService:
    def __init__(self, db: Session, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.runtime = RecommendationRuntimeService(self.settings)

    def build_summary(self, unmatched_preview_limit: int = 5) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        state_rows = self.db.scalars(select(SyncState).order_by(SyncState.source_name.asc(), SyncState.resource_key.asc())).all()
        states = self._latest_states_by_group(state_rows)
        freshness = self._freshness_rows(states, now)
        unmatched = self._unmatched_counts()
        unmatched_preview = self._unmatched_preview(unmatched_preview_limit)

        recommendation_payload = self._recommendation_summary(now)
        coverage_payload, coverage_gaps, source_coverage = self._coverage_summary(now, unmatched)
        latest_backtest = self._serialize_backtest(self.db.scalars(select(BacktestRun).order_by(BacktestRun.id.desc())).first())
        latest_score_eval = self._serialize_score_eval(
            self.db.scalars(select(ScoreEvaluationRun).order_by(ScoreEvaluationRun.id.desc())).first()
        )
        alerts = self._alerts(
            freshness=freshness,
            recommendation=recommendation_payload,
            coverage=coverage_payload,
            latest_backtest=latest_backtest,
            latest_score_eval=latest_score_eval,
            unmatched=unmatched,
        )

        return {
            "generatedAt": now,
            "unmatched": unmatched,
            "unmatchedPreview": unmatched_preview,
            "freshness": freshness,
            "recommendation": recommendation_payload,
            "coverage": coverage_payload,
            "latestBacktest": latest_backtest,
            "latestScoreEval": latest_score_eval,
            "sources": self._build_source_catalog(freshness, states),
            "alerts": alerts,
            "coverageGaps": coverage_gaps,
            "sourceCoverage": source_coverage,
        }

    def freshness_threshold_minutes(self, source_name: str, resource_key: str) -> int:
        if source_name == "espn-public":
            return self.settings.scheduler_matches_interval_minutes * 3
        if source_name == "elo-ratings-public":
            return 36 * 60
        if source_name in {"odds-api", "sporttery-public", "payout-file"}:
            return max(self.settings.scheduler_odds_interval_minutes, self.settings.scheduler_payouts_interval_minutes) * 4
        if source_name == "open-meteo":
            return self.settings.scheduler_weather_interval_minutes * 4
        if source_name == "api-football":
            return self.settings.scheduler_team_context_interval_minutes * 4
        if source_name == "espn-history":
            return max(self.settings.espn_history_lookback_days * 24 * 60, 7 * 24 * 60)
        if source_name == "internal":
            return max(self.settings.scheduler_pipeline_interval_minutes, 60) * 3
        if source_name in {"openfootball-github", "fjelstul-github"}:
            return 365 * 24 * 60
        return 24 * 60

    def should_expose_state(self, source_name: str) -> bool:
        if source_name == "payouts":
            return False
        if source_name == "fifa-rankings":
            return False
        if source_name == "football-data" and not self.settings.football_data_api_key:
            return False
        if source_name == "odds-api" and not self.settings.odds_api_key:
            return False
        if source_name == "fifa-rankings-file" and not self.settings.fifa_rankings_source_file:
            return False
        if source_name == "api-football" and not self.settings.api_football_api_key:
            return False
        if source_name in {"openfootball-github", "fjelstul-github"}:
            return False
        return True

    def _latest_states_by_group(self, state_rows: list[SyncState]) -> list[SyncState]:
        latest_states: dict[tuple[str, str], SyncState] = {}
        for state in state_rows:
            group = (state.source_name, self._state_group_key(state.source_name, state.resource_key))
            existing = latest_states.get(group)
            if existing is None or self._state_timestamp(state) >= self._state_timestamp(existing):
                latest_states[group] = state
        return sorted(latest_states.values(), key=lambda item: (item.source_name, item.resource_key))

    def _freshness_rows(self, states: list[SyncState], now: datetime) -> list[dict[str, Any]]:
        rows = []
        for state in states:
            if not self.should_expose_state(state.source_name):
                continue
            last_success = state.last_success_at
            age_minutes = None
            if last_success is not None:
                age_minutes = max(int((now - self._aware(last_success)).total_seconds() // 60), 0)
            rows.append(
                {
                    "sourceName": state.source_name,
                    "sourceLabel": label_source_name(state.source_name),
                    "resourceKey": state.resource_key,
                    "resourceLabel": label_resource_key(state.source_name, state.resource_key),
                    "status": state.status,
                    "statusLabel": label_status(state.status),
                    "lastSuccessAt": last_success,
                    "ageMinutes": age_minutes,
                    "isStale": age_minutes is None
                    or age_minutes > self.freshness_threshold_minutes(state.source_name, state.resource_key),
                    "metadata": state.metadata_json,
                }
            )
        return rows

    def _unmatched_counts(self) -> list[dict[str, Any]]:
        rows = self.db.execute(
            select(
                UnmatchedSyncRecord.source_name,
                UnmatchedSyncRecord.resolution_status,
                func.count(UnmatchedSyncRecord.id),
            )
            .where(UnmatchedSyncRecord.resolution_status.in_(("open", "ignored")))
            .group_by(UnmatchedSyncRecord.source_name, UnmatchedSyncRecord.resolution_status)
        ).all()

        grouped: dict[str, dict[str, int]] = {}
        for source_name, resolution_status, count in rows:
            bucket = grouped.setdefault(source_name, {"open": 0, "ignored": 0})
            bucket[resolution_status] = int(count)

        payload = [
            {
                "sourceName": source_name,
                "sourceLabel": label_source_name(source_name),
                "openCount": counts.get("open", 0),
                "ignoredCount": counts.get("ignored", 0),
                "totalCount": counts.get("open", 0) + counts.get("ignored", 0),
            }
            for source_name, counts in grouped.items()
        ]
        payload.sort(key=lambda item: (-item["openCount"], -item["ignoredCount"], item["sourceName"]))
        return payload

    def _unmatched_preview(self, limit: int) -> list[dict[str, Any]]:
        rows = self.db.scalars(
            select(UnmatchedSyncRecord)
            .where(UnmatchedSyncRecord.resolution_status == "open")
            .order_by(UnmatchedSyncRecord.last_seen_at.desc())
            .limit(limit)
        ).all()
        return [
            {
                "id": row.id,
                "sourceName": row.source_name,
                "sourceLabel": label_source_name(row.source_name),
                "entityType": row.entity_type,
                "entityTypeLabel": label_entity_type(row.entity_type),
                "externalKey": row.external_key,
                "seenCount": row.seen_count,
                "lastSeenAt": row.last_seen_at,
                "noteText": row.note_text,
            }
            for row in rows
        ]

    def _recommendation_summary(self, now: datetime) -> dict[str, Any]:
        recommendation_rows = self.db.scalars(
            select(BetRecommendation)
            .options(
                joinedload(BetRecommendation.prediction_market)
                .joinedload(PredictionMarket.prediction)
                .joinedload(Prediction.model_version),
                joinedload(BetRecommendation.payout_snapshot),
                joinedload(BetRecommendation.odds_snapshot),
                joinedload(BetRecommendation.run),
                joinedload(BetRecommendation.match),
            )
            .order_by(BetRecommendation.created_at.desc())
        ).all()
        prediction_rows = [row.prediction_market.prediction for row in recommendation_rows]
        run_rows = [row.run for row in recommendation_rows]
        current_prediction_by_match = self.runtime.latest_prediction_by_match(prediction_rows)
        latest_run_by_prediction = self.runtime.latest_run_by_prediction(run_rows)

        latest_rows: list[BetRecommendation] = []
        runtime_lookup: dict[int, Any] = {}
        seen_keys: set[tuple[int, str, str]] = set()
        for row in recommendation_rows:
            key = (row.match_id, row.prediction_market.play_type, row.prediction_market.selection)
            if key in seen_keys:
                continue
            runtime_state = self.runtime.recommendation_state(
                row,
                current_prediction_by_match=current_prediction_by_match,
                latest_run_by_prediction=latest_run_by_prediction,
                now=now,
            )
            latest_rows.append(row)
            runtime_lookup[row.id] = runtime_state
            seen_keys.add(key)

        state_counts = Counter(runtime_lookup[row.id].state for row in latest_rows)
        active_rows = [row for row in latest_rows if runtime_lookup[row.id].state == "active"]
        blocked_rows = [row for row in latest_rows if runtime_lookup[row.id].state == "blocked"]
        payout_backed = sum(1 for row in active_rows if row.payout_snapshot_id is not None)
        odds_backed = sum(1 for row in active_rows if row.payout_snapshot_id is None and row.odds_snapshot_id is not None)
        block_reason_counts = Counter((row.block_reason or "unknown") for row in blocked_rows)
        decision_tier_counts = Counter(self._decision_tier(row) for row in latest_rows if runtime_lookup[row.id].is_current)

        return {
            "activeCount": len(active_rows),
            "blockedCount": len(blocked_rows),
            "staleCount": state_counts.get("stale", 0),
            "supersededCount": state_counts.get("superseded", 0),
            "filteredCount": state_counts.get("filtered", 0),
            "expiredCount": state_counts.get("expired", 0),
            "payoutBackedCount": payout_backed,
            "oddsBackedCount": odds_backed,
            "blockReasons": [
                {"key": key, "label": label_block_reason(key), "count": count}
                for key, count in block_reason_counts.most_common()
            ],
            "decisionTiers": [
                {"key": key, "label": label_decision_tier(key), "count": count}
                for key, count in sorted(decision_tier_counts.items())
            ],
            "states": [
                {"key": key, "label": label_status(key), "count": count}
                for key, count in sorted(state_counts.items())
            ],
        }

    def _coverage_summary(
        self,
        now: datetime,
        unmatched: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        upcoming_match_rows = self.db.scalars(
            select(Match)
            .options(
                selectinload(Match.odds_snapshots),
                selectinload(Match.payout_snapshots),
                selectinload(Match.predictions).joinedload(Prediction.model_version),
                selectinload(Match.home_team),
                selectinload(Match.away_team),
            )
            .where(Match.kickoff_at >= now - timedelta(days=1), Match.kickoff_at <= now + timedelta(days=60))
        ).all()
        upcoming_matches = len(upcoming_match_rows)
        match_rollups = [self._match_rollup(match, now) for match in upcoming_match_rows]
        price_window_match_rollups = [
            row
            for row in match_rollups
            if self._aware(row["match"].kickoff_at)
            <= now + timedelta(hours=self.settings.monitoring_price_coverage_window_hours)
        ]
        matches_with_any_price = sum(1 for row in match_rollups if row["hasAnyPrice"])
        matches_with_h2h_price = sum(1 for row in match_rollups if row["hasH2HPrice"])
        matches_with_stale_price = sum(1 for row in match_rollups if row["hasH2HPrice"] and not row["hasFreshPrice"])
        price_window_matches = len(price_window_match_rollups)
        price_window_matches_with_h2h = sum(1 for row in price_window_match_rollups if row["hasH2HPrice"])
        price_window_matches_with_stale = sum(
            1 for row in price_window_match_rollups if row["hasH2HPrice"] and not row["hasFreshPrice"]
        )

        preferred_predictions = self.runtime.latest_prediction_by_match(
            prediction
            for match in upcoming_match_rows
            for prediction in match.predictions
            if prediction.is_current
        )
        current_predictions = len(preferred_predictions)

        finished_matches = self.db.scalar(select(func.count(Match.id)).where(Match.status == "finished")) or 0
        coverage_gaps = [
            {
                "matchId": row["match"].id,
                "kickoffAt": row["match"].kickoff_at,
                "homeTeam": row["match"].home_team.name,
                "awayTeam": row["match"].away_team.name,
                "stage": row["match"].stage,
                "groupName": row["match"].group_name,
                "hasPrediction": row["hasPrediction"],
                "hasAnyPrice": row["hasAnyPrice"],
                "hasH2HPrice": row["hasH2HPrice"],
                "hasFreshPrice": row["hasFreshPrice"],
                "issue": row["issue"],
                "sourcesTried": row["sourcesTried"],
            }
            for row in sorted(
                (item for item in match_rollups if item["issue"] != "ok"),
                key=lambda item: (item["match"].kickoff_at, item["issue"]),
            )[:30]
        ]

        source_coverage = self._source_coverage(match_rollups)
        coverage = {
            "finishedMatches": finished_matches,
            "upcomingMatches": upcoming_matches,
            "currentPredictions": current_predictions,
            "matchesMissingPrediction": max(upcoming_matches - current_predictions, 0),
            "predictionCoverageRate": (current_predictions / upcoming_matches) if upcoming_matches else 1.0,
            "upcomingMatchesWithAnyPrice": matches_with_any_price,
            "upcomingMatchesWithH2HPrice": matches_with_h2h_price,
            "priceCoverageRate": (
                price_window_matches_with_h2h / price_window_matches if price_window_matches else 1.0
            ),
            "priceCoverageWindowMatches": price_window_matches,
            "matchesWithStalePrice": matches_with_stale_price,
            "stalePriceRate": (
                price_window_matches_with_stale / price_window_matches if price_window_matches else 0.0
            ),
            "ignoredNoiseCount": sum(item["ignoredCount"] for item in unmatched),
            "scopedUnmatchedCount": sum(item["openCount"] for item in unmatched),
        }
        return coverage, coverage_gaps, source_coverage

    def _match_rollup(self, match: Match, now: datetime) -> dict[str, Any]:
        predictions = [row for row in match.predictions if row.is_current]
        has_prediction = match.id in self.runtime.latest_prediction_by_match(predictions)

        sources_touched: set[str] = set()
        has_any_price = bool(match.odds_snapshots or match.payout_snapshots)
        has_h2h_price = False
        has_fresh_price = False

        for row in match.odds_snapshots:
            sources_touched.add(self._odds_source_name(row))
            if row.market_type in {"h2h", "win_draw_loss"} and row.selection in {"home_win", "draw", "away_win"}:
                has_h2h_price = True
                if self._is_fresh_price(match.kickoff_at, row.captured_at, now):
                    has_fresh_price = True

        for row in match.payout_snapshots:
            sources_touched.add(self._payout_source_name(row))
            if row.play_type == "win_draw_loss" and row.selection in {"home_win", "draw", "away_win"}:
                has_h2h_price = True
                if self._is_fresh_price(match.kickoff_at, row.captured_at, now):
                    has_fresh_price = True

        issue = "ok"
        if not has_prediction and not has_h2h_price:
            issue = "缺预测且缺价格"
        elif not has_prediction:
            issue = "缺预测"
        elif not has_h2h_price:
            issue = "缺 h2h 价格"
        elif not has_fresh_price:
            issue = "价格过旧"

        return {
            "match": match,
            "hasPrediction": has_prediction,
            "hasAnyPrice": has_any_price,
            "hasH2HPrice": has_h2h_price,
            "hasFreshPrice": has_fresh_price,
            "issue": issue,
            "sourcesTried": sorted(label_source_name(item) for item in sources_touched if item),
            "sourceNames": sorted(item for item in sources_touched if item),
        }

    def _source_coverage(self, match_rollups: list[dict[str, Any]]) -> list[dict[str, Any]]:
        catalog_entries = {item["key"]: item for item in source_catalog(self.settings)}
        rows = []
        for key, entry in catalog_entries.items():
            relevant = [row for row in match_rollups if key in row["sourceNames"]]
            rows.append(
                {
                    "sourceName": key,
                    "sourceLabel": label_source_name(key),
                    "category": entry["category"],
                    "upcomingMatches": len(match_rollups),
                    "matchesWithAnyPrice": len(relevant),
                    "matchesWithH2HPrice": sum(1 for row in relevant if row["hasH2HPrice"]),
                    "matchesWithFreshPrice": sum(1 for row in relevant if row["hasFreshPrice"]),
                    "staleMatches": sum(1 for row in relevant if row["hasH2HPrice"] and not row["hasFreshPrice"]),
                    "activeProviders": [label_source_name(key)] if relevant else [],
                }
            )
        rows.sort(key=lambda item: (-item["matchesWithH2HPrice"], item["sourceName"]))
        return rows

    def _alerts(
        self,
        *,
        freshness: list[dict[str, Any]],
        recommendation: dict[str, Any],
        coverage: dict[str, Any],
        latest_backtest: dict[str, Any],
        latest_score_eval: dict[str, Any],
        unmatched: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        alerts: list[dict[str, Any]] = []
        critical_stale = [
            item
            for item in freshness
            if item["isStale"] and self.is_critical_freshness_state(item["sourceName"], item["resourceKey"])
        ]
        if critical_stale:
            names = ", ".join(sorted({label_source_name(item["sourceName"]) for item in critical_stale}))
            alerts.append(
                self._alert(
                    key="critical_stale_sources",
                    severity="blocked",
                    title="关键来源已过旧",
                    detail=f"以下关键来源超出新鲜度阈值：{names}。",
                )
            )

        price_coverage = float(coverage["priceCoverageRate"])
        if price_coverage < self.settings.monitoring_alert_price_coverage_fail:
            alerts.append(
                self._alert(
                    key="price_coverage_fail",
                    severity="blocked",
                    title="价格覆盖率过低",
                    detail=f"h2h 价格覆盖率仅有 {price_coverage:.1%}，当前不足以稳定产出推荐。",
                )
            )
        elif price_coverage < self.settings.monitoring_alert_price_coverage_warn:
            alerts.append(
                self._alert(
                    key="price_coverage_warn",
                    severity="warning",
                    title="价格覆盖率偏低",
                    detail=f"h2h 价格覆盖率为 {price_coverage:.1%}，建议优先补齐赔率来源。",
                )
            )

        prediction_coverage = float(coverage["predictionCoverageRate"])
        if prediction_coverage < self.settings.monitoring_alert_prediction_coverage_fail:
            alerts.append(
                self._alert(
                    key="prediction_coverage_fail",
                    severity="blocked",
                    title="预测覆盖率不足",
                    detail=f"当前预测覆盖率仅有 {prediction_coverage:.1%}，仍有大量比赛没有当前预测。",
                )
            )
        elif prediction_coverage < self.settings.monitoring_alert_prediction_coverage_warn:
            alerts.append(
                self._alert(
                    key="prediction_coverage_warn",
                    severity="warning",
                    title="预测覆盖率偏低",
                    detail=f"当前预测覆盖率为 {prediction_coverage:.1%}，仍有缺口需要回填。",
                )
            )

        open_unmatched = sum(item["openCount"] for item in unmatched)
        if open_unmatched > self.settings.monitoring_alert_unmatched_fail:
            alerts.append(
                self._alert(
                    key="unmatched_fail",
                    severity="blocked",
                    title="范围内未匹配记录堆积",
                    detail=f"当前范围内未匹配记录 {open_unmatched} 条，已超过阻塞阈值。",
                )
            )
        elif open_unmatched > self.settings.monitoring_alert_unmatched_warn:
            alerts.append(
                self._alert(
                    key="unmatched_warn",
                    severity="warning",
                    title="范围内未匹配记录偏多",
                    detail=f"当前范围内未匹配记录 {open_unmatched} 条，建议排查队名或赛事映射漂移。",
                )
            )

        if recommendation["activeCount"] == 0:
            alerts.append(
                self._alert(
                    key="no_actionable_recommendations",
                    severity="warning",
                    title="当前没有可执行推荐",
                    detail=f"阻塞 {recommendation['blockedCount']} 条，价格过旧 {recommendation['staleCount']} 条。",
                )
            )

        if latest_backtest["runId"] is None:
            alerts.append(
                self._alert(
                    key="backtest_missing",
                    severity="warning",
                    title="缺少回测基线",
                    detail="当前没有可用回测记录，无法确认阈值与当前覆盖条件的效果。",
                )
            )
        elif int(latest_backtest["betsPlaced"] or 0) == 0:
            alerts.append(
                self._alert(
                    key="backtest_no_bets",
                    severity="warning",
                    title="最新回测没有出单",
                    detail="最新回测没有形成下注记录，通常意味着价格覆盖或阈值约束仍然过紧。",
                )
            )

        if latest_score_eval["runId"] is None:
            alerts.append(
                self._alert(
                    key="score_eval_missing",
                    severity="warning",
                    title="缺少比分评估记录",
                    detail="当前没有可用比分评估记录，无法确认比分预测效果。",
                )
            )
        elif int(latest_score_eval["matchesEvaluated"] or 0) == 0:
            alerts.append(
                self._alert(
                    key="score_eval_empty",
                    severity="warning",
                    title="最新比分评估没有样本",
                    detail="最新比分评估没有形成有效样本，通常意味着历史预测留档或筛选条件仍需调整。",
                )
            )

        return alerts

    def _alert(self, *, key: str, severity: str, title: str, detail: str) -> dict[str, str]:
        return {
            "key": key,
            "severity": severity,
            "severityLabel": label_status(severity),
            "title": title,
            "detail": detail,
        }

    def _state_group_key(self, source_name: str, resource_key: str) -> str:
        if source_name in {"espn-public", "football-data"}:
            return "matches"
        if source_name == "espn-history":
            return "history"
        if source_name in {"elo-ratings-public", "fifa-rankings-file"}:
            return "rankings"
        if source_name == "sporttery-public":
            return "odds" if ":" in resource_key else "payouts"
        if source_name == "odds-api":
            return "odds"
        if source_name == "payout-file":
            return "payouts"
        if source_name == "open-meteo":
            return "weather"
        if source_name == "api-football":
            return "team_context"
        return resource_key

    def is_critical_freshness_state(self, source_name: str, resource_key: str) -> bool:
        if source_name in {"espn-public", "football-data", "odds-api", "sporttery-public"}:
            return True
        if source_name in {"elo-ratings-public", "fifa-rankings-file"}:
            return True
        if source_name != "internal":
            return False
        return resource_key in {"market-bootstrap", "readiness_snapshot", "unmatched_maintenance"}

    def _state_timestamp(self, state: SyncState) -> datetime:
        if state.last_success_at is not None:
            return self._aware(state.last_success_at)
        if state.last_run_at is not None:
            return self._aware(state.last_run_at)
        return datetime.min.replace(tzinfo=timezone.utc)

    def _serialize_backtest(self, row: BacktestRun | None) -> dict[str, Any]:
        if row is None:
            return {
                "runId": None,
                "runLabel": None,
                "startedAt": None,
                "endedAt": None,
                "evaluationMode": None,
                "matchesEvaluated": 0,
                "pricedMatches": 0,
                "bettableMatches": 0,
                "betsPlaced": 0,
                "priceCoverageRate": None,
                "hitRate": None,
                "averageEdge": None,
                "logLoss": None,
                "brierScore": None,
                "roi": None,
                "maxDrawdown": None,
            }
        metrics = row.metrics_json or {}
        config = row.config_json or {}
        return {
            "runId": row.id,
            "runLabel": row.run_label,
            "startedAt": row.started_at,
            "endedAt": row.ended_at,
            "evaluationMode": config.get("evaluation_mode"),
            "matchesEvaluated": int(metrics.get("matches_evaluated", 0) or 0),
            "pricedMatches": int(metrics.get("priced_matches", 0) or 0),
            "bettableMatches": int(metrics.get("bettable_matches", 0) or 0),
            "betsPlaced": int(metrics.get("bets_placed", 0) or 0),
            "priceCoverageRate": metrics.get("price_coverage_rate"),
            "hitRate": metrics.get("hit_rate"),
            "averageEdge": metrics.get("average_edge"),
            "logLoss": metrics.get("log_loss"),
            "brierScore": metrics.get("brier_score"),
            "roi": metrics.get("roi"),
            "maxDrawdown": metrics.get("max_drawdown"),
        }

    def _serialize_score_eval(self, row: ScoreEvaluationRun | None) -> dict[str, Any]:
        if row is None:
            return {
                "runId": None,
                "runLabel": None,
                "startedAt": None,
                "endedAt": None,
                "matchesEvaluated": 0,
                "exactHitRate": None,
                "top3HitRate": None,
                "outcomeHitRate": None,
                "logLoss": None,
                "brierScore": None,
                "meanTotalGoalsAbsError": None,
            }
        metrics = row.metrics_json or {}
        return {
            "runId": row.id,
            "runLabel": row.run_label,
            "startedAt": row.started_at,
            "endedAt": row.ended_at,
            "matchesEvaluated": int(metrics.get("matches_evaluated", 0) or 0),
            "exactHitRate": metrics.get("exact_hit_rate"),
            "top3HitRate": metrics.get("top3_hit_rate"),
            "outcomeHitRate": metrics.get("outcome_hit_rate"),
            "logLoss": metrics.get("log_loss"),
            "brierScore": metrics.get("brier_score"),
            "meanTotalGoalsAbsError": metrics.get("mean_total_goals_abs_error"),
        }

    def _decision_tier(self, row: BetRecommendation) -> str:
        if row.is_blocked:
            return "C"
        if row.confidence_band == "high" and row.risk_level == "medium":
            return "A"
        if row.confidence_band in {"high", "medium"}:
            return "B"
        return "C"

    def _build_source_catalog(self, freshness: list[dict[str, Any]], states: list[SyncState]) -> list[dict[str, Any]]:
        freshness_lookup = {item["sourceName"]: item for item in freshness}
        latest_state_lookup: dict[str, SyncState] = {}
        for state in states:
            existing = latest_state_lookup.get(state.source_name)
            if existing is None or self._state_timestamp(state) >= self._state_timestamp(existing):
                latest_state_lookup[state.source_name] = state

        catalog = []
        for entry in source_catalog(self.settings):
            freshness_item = freshness_lookup.get(entry["key"])
            raw_state = latest_state_lookup.get(entry["key"])
            if not entry["configured"]:
                status = "idle"
                status_label = "未配置"
            elif freshness_item is None:
                if raw_state is not None:
                    status = raw_state.status
                    status_label = label_status(raw_state.status)
                elif entry["enabled"]:
                    status = "warning"
                    status_label = "待首次运行"
                else:
                    status = "idle"
                    status_label = "已配置未启用"
            else:
                status = "warning" if freshness_item["isStale"] else freshness_item["status"]
                status_label = "已过旧" if freshness_item["isStale"] else freshness_item["statusLabel"]

            catalog.append(
                {
                    **decorate_source_mode(entry),
                    "status": status,
                    "statusLabel": status_label if status_label else label_status(status),
                }
            )
        return catalog

    def _is_fresh_price(self, kickoff_at: datetime, captured_at: datetime, now: datetime) -> bool:
        max_age = self.runtime.max_price_age_for_kickoff(kickoff_at, now=now)
        return (now - self._aware(captured_at)) <= timedelta(minutes=max_age)

    def _odds_source_name(self, row) -> str:
        payload = row.payload_json or {}
        if payload.get("source") == "sporttery_public" or row.provider == "sporttery":
            return "sporttery-public"
        if payload.get("sport_key") or payload.get("bookmaker_title"):
            return "odds-api"
        return "internal"

    def _payout_source_name(self, row) -> str:
        payload = row.payload_json or {}
        if payload.get("source") == "sporttery_public" or row.operator_name == "sporttery":
            return "sporttery-public"
        if payload.get("source") == "odds_fallback":
            return "internal"
        if row.operator_name == self.settings.payout_provider_name and self.settings.payout_source_file:
            return "payout-file"
        return "internal"

    def _aware(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
