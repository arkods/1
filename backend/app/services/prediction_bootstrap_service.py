from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.db.models import Match, ModelVersion, OddsSnapshot, Prediction, PredictionMarket


@dataclass
class PredictionBootstrapSummary:
    predictions_created: int = 0
    predictions_updated: int = 0
    skipped_matches: int = 0


class PredictionBootstrapService:
    MODEL_NAME = "market-bootstrap"
    MODEL_VERSION = "0.1.0"

    def __init__(self, db: Session) -> None:
        self.db = db

    def refresh_from_market_odds(self, lookahead_days: int = 60) -> PredictionBootstrapSummary:
        summary = PredictionBootstrapSummary()
        model_version = self._get_or_create_model_version()
        now = datetime.now(timezone.utc)
        matches = self.db.scalars(
            select(Match)
            .options(selectinload(Match.predictions).joinedload(Prediction.model_version), selectinload(Match.odds_snapshots))
            .where(Match.kickoff_at >= now - timedelta(days=1), Match.kickoff_at <= now + timedelta(days=lookahead_days))
            .order_by(Match.kickoff_at.asc())
        ).all()

        for match in matches:
            provider_odds = self._latest_h2h_triplet(match)
            if provider_odds is None:
                summary.skipped_matches += 1
                continue
            prediction, created, should_materialize = self._upsert_prediction(
                match=match,
                model_version=model_version,
                provider_odds=provider_odds,
            )
            if not should_materialize:
                summary.skipped_matches += 1
                continue
            if created:
                summary.predictions_created += 1
            else:
                summary.predictions_updated += 1
            self._upsert_market_rows(prediction=prediction, provider_odds=provider_odds, match=match)

        self.db.commit()
        return summary

    def _get_or_create_model_version(self) -> ModelVersion:
        stmt = select(ModelVersion).where(ModelVersion.model_name == self.MODEL_NAME, ModelVersion.version == self.MODEL_VERSION)
        model_version = self.db.scalars(stmt).first()
        if model_version is None:
            model_version = ModelVersion(
                model_name=self.MODEL_NAME,
                version=self.MODEL_VERSION,
                task_type="market_probability",
                trained_at=datetime.now(timezone.utc),
                metrics_json={"source": "implied market odds"},
                is_active=True,
            )
            self.db.add(model_version)
            self.db.flush()
        return model_version

    def _latest_h2h_triplet(self, match: Match) -> dict[str, OddsSnapshot] | None:
        grouped: dict[str, dict[str, OddsSnapshot]] = defaultdict(dict)
        for snapshot in sorted(match.odds_snapshots, key=lambda item: item.captured_at, reverse=True):
            if snapshot.market_type != "h2h":
                continue
            grouped[snapshot.provider][snapshot.selection] = snapshot

        candidates: list[tuple[datetime, dict[str, OddsSnapshot]]] = []
        for provider, selections in grouped.items():
            if {"home_win", "draw", "away_win"}.issubset(selections.keys()):
                latest_captured = max(item.captured_at for item in selections.values())
                candidates.append((latest_captured, selections))
        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    def _upsert_prediction(
        self,
        match: Match,
        model_version: ModelVersion,
        provider_odds: dict[str, OddsSnapshot],
    ) -> tuple[Prediction, bool, bool]:
        existing_current = sorted(
            [prediction for prediction in match.predictions if prediction.is_current],
            key=lambda item: item.predicted_at,
            reverse=True,
        )
        if existing_current:
            latest = existing_current[0]
            if latest.model_version.model_name != self.MODEL_NAME:
                return latest, False, False
            latest.is_current = False
            self.db.add(latest)
            created = False
        else:
            created = True

        probabilities = self._normalized_probabilities(provider_odds)
        prediction = Prediction(
            match_id=match.id,
            model_version_id=model_version.id,
            prediction_scope="pre_match",
            predicted_at=datetime.now(timezone.utc),
            home_win_prob=probabilities["home_win"],
            draw_prob=probabilities["draw"],
            away_win_prob=probabilities["away_win"],
            score_matrix_json={},
            top_scorelines_json=[],
            explanations_json=[
                {
                    "label": "Market baseline",
                    "direction": "neutral",
                    "impactScore": 1.0,
                    "detail": f"Derived from latest {provider_odds['home_win'].provider} h2h odds.",
                }
            ],
            is_current=True,
        )
        self.db.add(prediction)
        self.db.flush()
        return prediction, created, True

    def _normalized_probabilities(self, provider_odds: dict[str, OddsSnapshot]) -> dict[str, Decimal]:
        implied = {
            selection: Decimal("1") / snapshot.odds_decimal
            for selection, snapshot in provider_odds.items()
        }
        total = sum(implied.values())
        return {selection: value / total for selection, value in implied.items()}

    def _upsert_market_rows(self, prediction: Prediction, provider_odds: dict[str, OddsSnapshot], match: Match) -> None:
        probabilities = self._normalized_probabilities(provider_odds)
        for selection, snapshot in provider_odds.items():
            market = PredictionMarket(
                prediction_id=prediction.id,
                play_type="win_draw_loss",
                selection=selection,
                model_probability=probabilities[selection],
                fair_odds=(Decimal("1") / probabilities[selection]) if probabilities[selection] > 0 else None,
                probability_source="market_bootstrap",
                metadata_json={"provider": snapshot.provider},
            )
            self.db.add(market)

        latest_totals = self._latest_binary_market(match=match, market_type="totals")
        if latest_totals:
            normalized_totals = self._normalized_probabilities(latest_totals)
        else:
            normalized_totals = {}
        for selection, snapshot in latest_totals.items():
            model_probability = normalized_totals[selection]
            market = PredictionMarket(
                prediction_id=prediction.id,
                play_type="total_goals",
                selection=selection,
                model_probability=model_probability,
                fair_odds=(Decimal("1") / model_probability) if model_probability > 0 else None,
                probability_source="market_bootstrap",
                metadata_json={"provider": snapshot.provider},
            )
            self.db.add(market)

    def _latest_binary_market(self, match: Match, market_type: str) -> dict[str, OddsSnapshot]:
        grouped: dict[tuple[str, str], dict[str, OddsSnapshot]] = defaultdict(dict)
        for snapshot in sorted(match.odds_snapshots, key=lambda item: item.captured_at, reverse=True):
            if snapshot.market_type != market_type:
                continue
            line_key = str(snapshot.line_value) if snapshot.line_value is not None else "na"
            grouped[(snapshot.provider, line_key)][snapshot.selection] = snapshot
        for selections in grouped.values():
            keys = set(selections.keys())
            if any(key.startswith("over_") for key in keys) and any(key.startswith("under_") for key in keys):
                return selections
        return {}
