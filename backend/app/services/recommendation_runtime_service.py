from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable

from app.core.config import Settings, get_settings


@dataclass(frozen=True)
class RecommendationRuntimeState:
    state: str
    state_label: str
    detail: str
    is_current: bool
    is_actionable: bool
    price_age_minutes: int | None
    max_price_age_minutes: int | None
    prediction_model_name: str | None


class RecommendationRuntimeService:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def preferred_model_names(self) -> list[str]:
        raw = self.settings.recommendation_preferred_model_names
        return [item.strip() for item in raw.split(",") if item.strip()]

    def allowed_play_types(self) -> set[str]:
        raw = self.settings.recommendation_allowed_play_types
        return {item.strip() for item in raw.split(",") if item.strip()}

    def max_price_age_for_kickoff(
        self,
        kickoff_at: datetime | None,
        now: datetime | None = None,
    ) -> int:
        if kickoff_at is None:
            return self.settings.recommendation_price_age_mid_horizon_minutes

        now = self._aware(now or datetime.now(timezone.utc))
        kickoff = self._aware(kickoff_at)
        hours_to_kickoff = (kickoff - now).total_seconds() / 3600

        if hours_to_kickoff <= 0:
            return self.settings.recommendation_price_age_critical_horizon_minutes
        if hours_to_kickoff <= self.settings.recommendation_price_age_critical_window_hours:
            return self.settings.recommendation_price_age_critical_horizon_minutes
        if hours_to_kickoff <= self.settings.recommendation_price_age_near_window_hours:
            return self.settings.recommendation_price_age_near_horizon_minutes
        if hours_to_kickoff <= self.settings.recommendation_price_age_mid_window_hours:
            return self.settings.recommendation_price_age_mid_horizon_minutes
        return self.settings.recommendation_price_age_long_horizon_minutes

    def latest_prediction_by_match(self, predictions: Iterable[object]) -> dict[int, object]:
        rows = list(predictions)
        preferred_models = self.preferred_model_names()
        preferred_index = {name: index for index, name in enumerate(preferred_models)}
        latest: dict[int, object] = {}
        for row in rows:
            match_id = row.match_id
            existing = latest.get(match_id)
            if existing is None:
                latest[match_id] = row
                continue
            if self._prediction_sort_key(row, preferred_index) > self._prediction_sort_key(existing, preferred_index):
                latest[match_id] = row
        return latest

    def latest_run_by_prediction(self, runs: Iterable[object]) -> dict[int, object]:
        latest: dict[int, object] = {}
        for run in runs:
            existing = latest.get(run.prediction_id)
            if existing is None or self._run_sort_key(run) > self._run_sort_key(existing):
                latest[run.prediction_id] = run
        return latest

    def recommendation_state(
        self,
        recommendation,
        *,
        current_prediction_by_match: dict[int, object],
        latest_run_by_prediction: dict[int, object],
        now: datetime | None = None,
    ) -> RecommendationRuntimeState:
        now = self._aware(now or datetime.now(timezone.utc))
        prediction = recommendation.prediction_market.prediction
        match = recommendation.match
        prediction_model_name = prediction.model_version.model_name if prediction.model_version else None
        latest_prediction = current_prediction_by_match.get(recommendation.match_id)
        latest_run = latest_run_by_prediction.get(prediction.id)
        price_captured_at = (
            recommendation.payout_snapshot.captured_at
            if recommendation.payout_snapshot is not None
            else recommendation.odds_snapshot.captured_at
            if recommendation.odds_snapshot is not None
            else None
        )
        max_price_age_minutes = self.max_price_age_for_kickoff(match.kickoff_at if match is not None else None, now=now)
        price_age_minutes = None
        if price_captured_at is not None:
            price_age_minutes = max(int((now - self._aware(price_captured_at)).total_seconds() // 60), 0)

        if match is not None and self._aware(match.kickoff_at) <= now - timedelta(minutes=15):
            return RecommendationRuntimeState(
                state="expired",
                state_label="已过期",
                detail="比赛已开赛或已过赛前决策窗口。",
                is_current=False,
                is_actionable=False,
                price_age_minutes=price_age_minutes,
                max_price_age_minutes=max_price_age_minutes,
                prediction_model_name=prediction_model_name,
            )

        if latest_prediction is None or latest_prediction.id != prediction.id:
            return RecommendationRuntimeState(
                state="superseded",
                state_label="已被覆盖",
                detail="该推荐不再属于当前优先模型的最新预测。",
                is_current=False,
                is_actionable=False,
                price_age_minutes=price_age_minutes,
                max_price_age_minutes=max_price_age_minutes,
                prediction_model_name=prediction_model_name,
            )

        if latest_run is not None and latest_run.id != recommendation.run_id:
            return RecommendationRuntimeState(
                state="superseded",
                state_label="旧版本",
                detail="该推荐已经被同一预测下的新一轮推荐结果覆盖。",
                is_current=False,
                is_actionable=False,
                price_age_minutes=price_age_minutes,
                max_price_age_minutes=max_price_age_minutes,
                prediction_model_name=prediction_model_name,
            )

        if recommendation.prediction_market.play_type not in self.allowed_play_types():
            return RecommendationRuntimeState(
                state="filtered",
                state_label="暂不投放",
                detail="当前阶段只投放主玩法推荐。",
                is_current=True,
                is_actionable=False,
                price_age_minutes=price_age_minutes,
                max_price_age_minutes=max_price_age_minutes,
                prediction_model_name=prediction_model_name,
            )

        if price_age_minutes is not None and price_age_minutes > max_price_age_minutes:
            return RecommendationRuntimeState(
                state="stale",
                state_label="价格过旧",
                detail=f"价格年龄 {price_age_minutes} 分钟，超过当前窗口允许的 {max_price_age_minutes} 分钟。",
                is_current=True,
                is_actionable=False,
                price_age_minutes=price_age_minutes,
                max_price_age_minutes=max_price_age_minutes,
                prediction_model_name=prediction_model_name,
            )

        if recommendation.is_blocked:
            detail = recommendation.block_reason or "当前推荐被规则拦截。"
            return RecommendationRuntimeState(
                state="blocked",
                state_label="已阻塞",
                detail=detail,
                is_current=True,
                is_actionable=False,
                price_age_minutes=price_age_minutes,
                max_price_age_minutes=max_price_age_minutes,
                prediction_model_name=prediction_model_name,
            )

        return RecommendationRuntimeState(
            state="active",
            state_label="可执行",
            detail="属于当前模型与最新推荐版本，且价格仍在有效窗口内。",
            is_current=True,
            is_actionable=True,
            price_age_minutes=price_age_minutes,
            max_price_age_minutes=max_price_age_minutes,
            prediction_model_name=prediction_model_name,
        )

    def _prediction_sort_key(self, prediction, preferred_index: dict[str, int]) -> tuple[int, datetime, int]:
        model_name = prediction.model_version.model_name if prediction.model_version else ""
        return (
            -preferred_index.get(model_name, len(preferred_index) + 1),
            self._aware(prediction.predicted_at),
            prediction.id,
        )

    def _run_sort_key(self, run) -> tuple[datetime, int]:
        return (self._aware(run.created_at), run.id)

    def _aware(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
