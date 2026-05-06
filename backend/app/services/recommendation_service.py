from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.config import get_settings
from app.db.models import (
    BacktestRun,
    BankrollLedger,
    BetRecommendation,
    FeatureSnapshot,
    OddsSnapshot,
    PayoutSnapshot,
    Prediction,
    PredictionMarket,
    RecommendationRun,
)
from app.services.recommendation_runtime_service import RecommendationRuntimeService


@dataclass
class RecommendationSummary:
    runs_created: int = 0
    recommendations_created: int = 0
    matches_skipped: int = 0


class RecommendationService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.settings = get_settings()
        self.runtime = RecommendationRuntimeService(self.settings)

    def refresh(self, min_edge: Decimal | None = None) -> RecommendationSummary:
        summary = RecommendationSummary()
        bankroll = self._current_bankroll()
        now = datetime.now(timezone.utc)
        strategy = self._pricing_strategy(min_edge)
        prediction_rows = self.db.scalars(
            select(Prediction)
            .options(
                joinedload(Prediction.match),
                joinedload(Prediction.model_version),
                selectinload(Prediction.markets),
            )
            .where(Prediction.is_current.is_(True))
            .order_by(Prediction.predicted_at.desc())
        ).all()
        predictions = list(self.runtime.latest_prediction_by_match(prediction_rows).values())

        for prediction in predictions:
            if self._aware(prediction.match.kickoff_at) < now - timedelta(hours=6):
                summary.matches_skipped += 1
                continue
            recommendations = self._build_recommendations(prediction=prediction, bankroll=bankroll, strategy=strategy)
            if not recommendations:
                summary.matches_skipped += 1
                continue
            run = RecommendationRun(
                run_label=f"auto-{prediction.match_id}-{datetime.now(timezone.utc).isoformat()}",
                prediction_id=prediction.id,
                bankroll_snapshot=bankroll,
                config_json={key: str(value) for key, value in strategy.items()},
            )
            self.db.add(run)
            self.db.flush()
            summary.runs_created += 1

            for recommendation in recommendations:
                recommendation.run_id = run.id
                self.db.add(recommendation)
                summary.recommendations_created += 1

        self.db.commit()
        return summary

    def _current_bankroll(self) -> Decimal:
        latest = self.db.scalars(select(BankrollLedger).order_by(BankrollLedger.txn_time.desc())).first()
        return latest.balance_after if latest else Decimal("1000.00")

    def _build_recommendations(self, prediction: Prediction, bankroll: Decimal, strategy: dict[str, Decimal]) -> list[BetRecommendation]:
        odds = self.db.scalars(
            select(OddsSnapshot)
            .where(OddsSnapshot.match_id == prediction.match_id)
            .order_by(OddsSnapshot.captured_at.desc())
        ).all()
        payouts = self.db.scalars(
            select(PayoutSnapshot)
            .where(PayoutSnapshot.match_id == prediction.match_id)
            .order_by(PayoutSnapshot.captured_at.desc())
        ).all()
        latest_odds_by_key: dict[tuple[str, str], OddsSnapshot] = {}
        latest_payouts_by_key: dict[tuple[str, str], PayoutSnapshot] = {}
        for snapshot in odds:
            key = (snapshot.market_type, snapshot.selection)
            if key not in latest_odds_by_key:
                latest_odds_by_key[key] = snapshot
        for snapshot in payouts:
            key = (snapshot.play_type, snapshot.selection)
            if key not in latest_payouts_by_key:
                latest_payouts_by_key[key] = snapshot

        latest_feature = self.db.scalars(
            select(FeatureSnapshot)
            .where(FeatureSnapshot.match_id == prediction.match_id)
            .order_by(FeatureSnapshot.generated_at.desc())
        ).first()
        data_quality_score = Decimal(str((latest_feature.metadata_json or {}).get("data_quality_score", 0.6))) if latest_feature else Decimal("0.60")
        match_cap = Decimal(str(self.settings.recommendation_max_same_match_exposure))
        scoreline_cap = Decimal(str(self.settings.recommendation_max_scoreline_stake_ratio))
        allocated_ratio = Decimal("0")
        items: list[BetRecommendation] = []
        priced_candidates: list[tuple[PredictionMarket, PayoutSnapshot | None, OddsSnapshot | None, Decimal, Decimal, Decimal]] = []
        min_expected_value = strategy["min_expected_value"]
        allowed_play_types = self.runtime.allowed_play_types()
        for market in prediction.markets:
            if market.play_type not in allowed_play_types:
                continue
            payout_snapshot, odds_snapshot, price = self._resolve_pricing(
                market=market,
                latest_payouts_by_key=latest_payouts_by_key,
                latest_odds_by_key=latest_odds_by_key,
            )
            if price is None:
                continue
            implied_probability = Decimal("1") / price
            edge = market.model_probability - implied_probability
            expected_value = self._expected_value(probability=market.model_probability, odds=price)
            priced_candidates.append((market, payout_snapshot, odds_snapshot, implied_probability, edge, expected_value))

        priced_candidates.sort(key=lambda item: (item[4], item[5]), reverse=True)
        for market, payout_snapshot, odds_snapshot, implied_probability, edge, expected_value in priced_candidates:
            market_min_edge = self._market_min_edge(market.play_type, strategy["min_edge"])
            if edge < market_min_edge or expected_value < min_expected_value:
                continue
            stake_ratio = self._fractional_kelly(
                probability=market.model_probability,
                odds=(payout_snapshot.payout_value if payout_snapshot else odds_snapshot.odds_decimal),
                fraction=strategy["kelly_fraction"],
                max_stake_ratio=strategy["max_stake_ratio"],
            )
            captured_at = payout_snapshot.captured_at if payout_snapshot else odds_snapshot.captured_at
            block_reason = self._block_reason(
                prediction=prediction,
                market=market,
                captured_at=captured_at,
                data_quality_score=data_quality_score,
                expected_value=expected_value,
                allocated_ratio=allocated_ratio,
                min_expected_value=min_expected_value,
            )
            max_ratio = self._market_max_ratio(market.play_type, scoreline_cap)
            remaining_ratio = max(match_cap - allocated_ratio, Decimal("0"))
            effective_ratio = min(stake_ratio, max_ratio, remaining_ratio)
            if block_reason is None and effective_ratio <= 0:
                block_reason = "match exposure cap reached"
            suggested_stake = None
            if block_reason is None:
                suggested_stake = (bankroll * effective_ratio).quantize(Decimal("0.01"))
                allocated_ratio += effective_ratio
            source_name = payout_snapshot.operator_name if payout_snapshot else odds_snapshot.provider
            decision_tier = self._decision_tier(
                market=market,
                edge=edge,
                quality=data_quality_score,
                block_reason=block_reason,
            )
            items.append(
                BetRecommendation(
                    run_id=0,
                    match_id=prediction.match_id,
                    prediction_market_id=market.id,
                    payout_snapshot_id=payout_snapshot.id if payout_snapshot else None,
                    odds_snapshot_id=odds_snapshot.id if odds_snapshot else None,
                    model_probability=market.model_probability,
                    implied_probability=implied_probability,
                    edge=edge,
                    expected_value=expected_value,
                    stake_ratio=effective_ratio if block_reason is None else Decimal("0"),
                    suggested_stake=suggested_stake,
                    confidence_band=self._confidence_band(edge=edge, quality=data_quality_score),
                    risk_level=self._risk_level(market.play_type),
                    rationale_json=[
                        {"detail": f"Model probability {market.model_probability:.4f} exceeds implied {implied_probability:.4f}."},
                        {"detail": f"Based on price source {source_name} at {captured_at.isoformat()}."},
                        {"detail": f"Data quality score {data_quality_score:.2f}."},
                        {"detail": f"Decision tier {decision_tier}."},
                    ],
                    is_blocked=block_reason is not None,
                    block_reason=block_reason,
                )
            )
        return items

    def _resolve_pricing(
        self,
        market: PredictionMarket,
        latest_payouts_by_key: dict[tuple[str, str], PayoutSnapshot],
        latest_odds_by_key: dict[tuple[str, str], OddsSnapshot],
    ) -> tuple[PayoutSnapshot | None, OddsSnapshot | None, Decimal | None]:
        payout_snapshot = self._resolve_payout_snapshot(market=market, latest_by_key=latest_payouts_by_key)
        if payout_snapshot is not None:
            return payout_snapshot, None, payout_snapshot.payout_value
        odds_snapshot = self._resolve_odds_snapshot(market=market, latest_by_key=latest_odds_by_key)
        if odds_snapshot is not None:
            return None, odds_snapshot, odds_snapshot.odds_decimal
        return None, None, None

    def _resolve_payout_snapshot(self, market: PredictionMarket, latest_by_key: dict[tuple[str, str], PayoutSnapshot]) -> PayoutSnapshot | None:
        candidate_keys: list[tuple[str, str]] = [(market.play_type, market.selection)]
        for key in candidate_keys:
            if key in latest_by_key:
                return latest_by_key[key]
        return None

    def _resolve_odds_snapshot(self, market: PredictionMarket, latest_by_key: dict[tuple[str, str], OddsSnapshot]) -> OddsSnapshot | None:
        candidate_keys: list[tuple[str, str]]
        if market.play_type == "win_draw_loss":
            candidate_keys = [("h2h", market.selection), ("win_draw_loss", market.selection)]
        elif market.play_type == "total_goals":
            candidate_keys = [("totals", market.selection), ("total_goals", market.selection)]
        else:
            candidate_keys = [(market.play_type, market.selection)]

        for key in candidate_keys:
            if key in latest_by_key:
                return latest_by_key[key]
        return None

    def _expected_value(self, probability: Decimal, odds: Decimal) -> Decimal:
        return probability * (odds - Decimal("1")) - (Decimal("1") - probability)

    def _fractional_kelly(
        self,
        probability: Decimal,
        odds: Decimal,
        *,
        fraction: Decimal | None = None,
        max_stake_ratio: Decimal | None = None,
    ) -> Decimal:
        fraction = fraction if fraction is not None else Decimal(str(self.settings.recommendation_kelly_fraction))
        max_stake_ratio = max_stake_ratio if max_stake_ratio is not None else Decimal("0.02")
        b = odds - Decimal("1")
        q = Decimal("1") - probability
        if b <= 0:
            return Decimal("0")
        kelly = ((b * probability) - q) / b
        if kelly <= 0:
            return Decimal("0")
        return min((kelly * fraction).quantize(Decimal("0.000001")), max_stake_ratio)

    def _block_reason(
        self,
        *,
        prediction: Prediction,
        market: PredictionMarket,
        captured_at: datetime,
        data_quality_score: Decimal,
        expected_value: Decimal,
        allocated_ratio: Decimal,
        min_expected_value: Decimal,
    ) -> str | None:
        now = datetime.now(timezone.utc)
        price_age = now - self._aware(captured_at)
        max_age = timedelta(
            minutes=self.runtime.max_price_age_for_kickoff(prediction.match.kickoff_at, now=now)
        )
        if price_age > max_age:
            return f"price snapshot stale ({int(price_age.total_seconds() // 60)}m)"
        if data_quality_score < Decimal(str(self.settings.recommendation_min_data_quality_score)):
            return f"data quality below threshold ({data_quality_score:.2f})"
        if expected_value < min_expected_value:
            return "expected value below threshold"
        if market.play_type == "scoreline" and allocated_ratio >= Decimal(str(self.settings.recommendation_max_same_match_exposure)):
            return "match exposure exhausted before scoreline market"
        if self._aware(prediction.predicted_at) < self._aware(captured_at) - timedelta(hours=24):
            return "prediction older than latest market snapshot"
        return None

    def _pricing_strategy(self, min_edge: Decimal | None) -> dict[str, Decimal]:
        strategy = {
            "min_edge": min_edge if min_edge is not None else Decimal(str(self.settings.recommendation_min_edge)),
            "min_expected_value": Decimal(str(self.settings.recommendation_min_expected_value)),
            "kelly_fraction": Decimal(str(self.settings.recommendation_kelly_fraction)),
            "max_stake_ratio": Decimal(str(self.settings.recommendation_max_same_match_exposure)),
        }
        if not self.settings.recommendation_use_backtest_best_config or min_edge is not None:
            return strategy

        candidate = self.db.scalars(
            select(BacktestRun)
            .where(BacktestRun.run_label.like("grid-search-best-%"))
            .order_by(desc(BacktestRun.id))
        ).first()
        if candidate is None:
            return strategy

        metrics = candidate.metrics_json or {}
        config = candidate.config_json or {}
        if int(metrics.get("bets_placed", 0) or 0) < self.settings.recommendation_backtest_min_bets:
            return strategy

        if config.get("min_edge") is not None:
            strategy["min_edge"] = Decimal(str(config["min_edge"]))
        if config.get("kelly_fraction") is not None:
            strategy["kelly_fraction"] = Decimal(str(config["kelly_fraction"]))
        if config.get("max_stake_ratio") is not None:
            strategy["max_stake_ratio"] = Decimal(str(config["max_stake_ratio"]))
        return strategy

    def _confidence_band(self, *, edge: Decimal, quality: Decimal) -> str:
        if quality >= Decimal("0.75") and edge >= Decimal("0.06"):
            return "high"
        if quality >= Decimal("0.60") and edge >= Decimal("0.03"):
            return "medium"
        return "low"

    def _market_min_edge(self, play_type: str, base: Decimal) -> Decimal:
        if play_type == "scoreline":
            return base + Decimal("0.05")
        if play_type == "total_goals_exact":
            return base + Decimal("0.04")
        if play_type == "handicap_1x2":
            return base + Decimal("0.01")
        return base

    def _market_max_ratio(self, play_type: str, scoreline_cap: Decimal) -> Decimal:
        if play_type == "scoreline":
            return scoreline_cap
        if play_type == "total_goals_exact":
            return Decimal("0.0075")
        if play_type == "handicap_1x2":
            return Decimal("0.015")
        return Decimal("0.02")

    def _risk_level(self, play_type: str) -> str:
        if play_type == "scoreline":
            return "high"
        if play_type in {"total_goals_exact", "half_full_time"}:
            return "medium_high"
        return "medium"

    def _decision_tier(
        self,
        *,
        market: PredictionMarket,
        edge: Decimal,
        quality: Decimal,
        block_reason: str | None,
    ) -> str:
        if block_reason is not None:
            return "C"
        if market.play_type == "win_draw_loss" and quality >= Decimal("0.75") and edge >= Decimal("0.06"):
            return "A"
        if market.play_type in {"total_goals", "handicap_1x2"} and quality >= Decimal("0.70") and edge >= Decimal("0.05"):
            return "A"
        if quality >= Decimal("0.60") and edge >= Decimal("0.03"):
            return "B"
        return "C"

    def _aware(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
