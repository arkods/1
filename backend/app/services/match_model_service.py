from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.db.models import FeatureSnapshot, Match, ModelVersion, Prediction, PredictionMarket
from app.services.score_model_profile import EXACT_SCORE_TUNED_PARAMS, LIVE_SCORE_FEATURE_WEIGHTS


@dataclass
class MatchModelSummary:
    predictions_created: int = 0
    predictions_updated: int = 0
    skipped_matches: int = 0


class MatchModelService:
    MODEL_NAME = "internal-score-v1"
    MODEL_VERSION = "0.2.0"
    FEATURE_SET = "pre_match_v1"

    def __init__(self, db: Session) -> None:
        self.db = db

    def refresh_predictions(self, lookahead_days: int = 60) -> MatchModelSummary:
        model_version = self._get_or_create_model_version()
        now = datetime.now(timezone.utc)
        matches = self.db.scalars(
            select(Match)
            .options(
                selectinload(Match.predictions).joinedload(Prediction.model_version),
                selectinload(Match.odds_snapshots),
            )
            .where(Match.kickoff_at >= now - timedelta(days=1), Match.kickoff_at <= now + timedelta(days=lookahead_days))
        ).all()
        summary = MatchModelSummary()
        for match in matches:
            snapshot = self._latest_feature_snapshot(match.id)
            if snapshot is None:
                summary.skipped_matches += 1
                continue
            prediction, created = self._upsert_prediction(match, snapshot, model_version.id)
            if created:
                summary.predictions_created += 1
            else:
                summary.predictions_updated += 1
            self._write_prediction_markets(prediction, match)
        self.db.commit()
        return summary

    def _get_or_create_model_version(self) -> ModelVersion:
        row = self.db.scalars(
            select(ModelVersion).where(ModelVersion.model_name == self.MODEL_NAME, ModelVersion.version == self.MODEL_VERSION)
        ).first()
        if row is None:
            row = ModelVersion(
                model_name=self.MODEL_NAME,
                version=self.MODEL_VERSION,
                task_type="scoreline",
                trained_at=datetime.now(timezone.utc),
                metrics_json={
                    "mode": "heuristic_poisson",
                    "profile": "exact_score_tuned",
                    "exact_score_tuned_params": EXACT_SCORE_TUNED_PARAMS,
                },
                is_active=True,
            )
            self.db.add(row)
            self.db.flush()
        return row

    def _latest_feature_snapshot(self, match_id: int) -> FeatureSnapshot | None:
        return self.db.scalars(
            select(FeatureSnapshot)
            .where(FeatureSnapshot.match_id == match_id, FeatureSnapshot.feature_set_name == self.FEATURE_SET)
            .order_by(FeatureSnapshot.generated_at.desc())
        ).first()

    def _upsert_prediction(self, match: Match, snapshot: FeatureSnapshot, model_version_id: int) -> tuple[Prediction, bool]:
        created = True
        for existing in match.predictions:
            if existing.is_current and existing.model_version.model_name == self.MODEL_NAME:
                existing.is_current = False
                self.db.add(existing)
                created = False

        lambdas = self._compute_lambdas(snapshot)
        score_matrix = self._score_matrix(lambdas["home"], lambdas["away"], max_goals=7)
        home_win, draw, away_win = self._outcome_probs(score_matrix)
        top_scores = sorted(
            [{"score": f"{hg}:{ag}", "probability": prob} for hg, ag, prob in score_matrix],
            key=lambda item: item["probability"],
            reverse=True,
        )[:5]
        prediction = Prediction(
            match_id=match.id,
            model_version_id=model_version_id,
            prediction_scope="pre_match",
            predicted_at=datetime.now(timezone.utc),
            home_expected_goals=Decimal(str(round(lambdas["home"], 3))),
            away_expected_goals=Decimal(str(round(lambdas["away"], 3))),
            home_win_prob=Decimal(str(round(home_win, 5))),
            draw_prob=Decimal(str(round(draw, 5))),
            away_win_prob=Decimal(str(round(away_win, 5))),
            score_matrix_json=self._matrix_to_json(score_matrix),
            top_scorelines_json=top_scores,
            explanations_json=self._build_explanations(snapshot, lambdas),
            is_current=True,
        )
        self.db.add(prediction)
        self.db.flush()
        return prediction, created

    def _compute_lambdas(self, snapshot: FeatureSnapshot) -> dict[str, float]:
        diff = snapshot.diff_features_json
        params = EXACT_SCORE_TUNED_PARAMS
        weights = LIVE_SCORE_FEATURE_WEIGHTS
        elo_diff = float(diff.get("elo_diff", 0))
        attack_diff = float(diff.get("attack_diff", 0))
        defense_diff = float(diff.get("defense_diff", 0))
        form_diff = float(diff.get("form_diff", 0))
        rest_diff = float(diff.get("rest_day_diff", 0))
        ppm_diff = float(diff.get("recent_ppm_diff", 0))
        lineup_confidence_diff = float(diff.get("lineup_confidence_diff", 0))
        injury_diff = float(diff.get("injury_diff", 0))
        competition_weight = float(diff.get("competition_weight", 1.0))
        stage_is_knockout = float(diff.get("stage_is_knockout", 0))
        quality = float(diff.get("data_quality_score", 0.6))
        weather_risk_score = float(diff.get("weather_risk_score", 0) or 0)

        home_lambda = (
            params["home_base"]
            + self._clamp(elo_diff / params["home_rating_div"], params["home_rating_cap"])
            + self._clamp(attack_diff * weights["attack_weight"], weights["attack_cap"])
            + self._clamp(defense_diff * weights["defense_weight"], weights["defense_cap"])
            + self._clamp(form_diff * weights["form_weight"], weights["form_cap"])
            + self._clamp(ppm_diff * params["home_ppm_weight"], params["home_ppm_cap"])
            + self._clamp(rest_diff * params["rest_weight"], params["rest_cap"])
            + self._clamp(lineup_confidence_diff * weights["lineup_weight"], weights["lineup_cap"])
            + self._clamp(injury_diff * weights["injury_weight"], weights["injury_cap"])
        )
        away_lambda = (
            params["away_base"]
            + self._clamp((-elo_diff) / params["away_rating_div"], params["away_rating_cap"])
            + self._clamp((-attack_diff) * weights["attack_weight"], weights["attack_cap"])
            + self._clamp((-defense_diff) * weights["defense_weight"], weights["defense_cap"])
            + self._clamp((-form_diff) * weights["form_weight"], weights["form_cap"])
            + self._clamp((-ppm_diff) * params["away_ppm_weight"], params["away_ppm_cap"])
            + self._clamp((-rest_diff) * params["rest_weight"], params["rest_cap"])
            + self._clamp((-lineup_confidence_diff) * weights["lineup_weight"], weights["lineup_cap"])
            + self._clamp((-injury_diff) * weights["injury_weight"], weights["injury_cap"])
        )
        if stage_is_knockout:
            home_lambda -= params["knockout_penalty"]
            away_lambda -= params["knockout_penalty"]
        if competition_weight >= weights["competition_bonus_threshold"]:
            home_lambda += weights["competition_bonus"]
            away_lambda += weights["competition_bonus"]
        quality_penalty = self._clamp(
            max(weights["quality_penalty_threshold"] - quality, 0.0) * 0.5,
            weights["quality_penalty_max"],
        )
        weather_penalty = self._clamp(
            weather_risk_score * weights["weather_penalty_weight"],
            weights["weather_penalty_cap"],
        )
        home_lambda -= quality_penalty + weather_penalty
        away_lambda -= quality_penalty + weather_penalty
        draw_boost = params["draw_balance_weight"]
        if draw_boost > 0:
            avg_lambda = (home_lambda + away_lambda) / 2
            home_lambda = (home_lambda * (1 - draw_boost)) + (avg_lambda * draw_boost)
            away_lambda = (away_lambda * (1 - draw_boost)) + (avg_lambda * draw_boost)
        home_lambda = max(home_lambda, params["min_lambda"])
        away_lambda = max(away_lambda, params["min_lambda"])
        return {"home": home_lambda, "away": away_lambda}

    def _clamp(self, value: float, cap: float) -> float:
        return max(min(value, cap), -cap)

    def _score_matrix(self, home_lambda: float, away_lambda: float, max_goals: int) -> list[tuple[int, int, float]]:
        result: list[tuple[int, int, float]] = []
        for home_goals in range(max_goals + 1):
            for away_goals in range(max_goals + 1):
                prob = self._poisson(home_lambda, home_goals) * self._poisson(away_lambda, away_goals)
                result.append((home_goals, away_goals, prob))
        total = sum(item[2] for item in result) or 1.0
        return [(hg, ag, prob / total) for hg, ag, prob in result]

    def _poisson(self, lam: float, goals: int) -> float:
        return math.exp(-lam) * (lam ** goals) / math.factorial(goals)

    def _outcome_probs(self, score_matrix: list[tuple[int, int, float]]) -> tuple[float, float, float]:
        home_win = sum(prob for hg, ag, prob in score_matrix if hg > ag)
        draw = sum(prob for hg, ag, prob in score_matrix if hg == ag)
        away_win = sum(prob for hg, ag, prob in score_matrix if hg < ag)
        return home_win, draw, away_win

    def _matrix_to_json(self, score_matrix: list[tuple[int, int, float]]) -> dict[str, dict[str, float]]:
        payload: dict[str, dict[str, float]] = {}
        for hg, ag, prob in score_matrix:
            payload.setdefault(str(hg), {})[str(ag)] = round(prob, 6)
        return payload

    def _build_explanations(self, snapshot: FeatureSnapshot, lambdas: dict[str, float]) -> list[dict[str, object]]:
        diff = snapshot.diff_features_json
        total_goals = lambdas["home"] + lambdas["away"]
        return [
            {
                "label": "整体实力对比",
                "direction": "home" if diff.get("elo_diff", 0) > 0 else "away" if diff.get("elo_diff", 0) < 0 else "neutral",
                "impactScore": min(max(abs(float(diff.get("elo_diff", 0))) / 120, 0.14), 0.95),
                "detail": (
                    "主队 Elo 更高，基础胜率略占优。"
                    if diff.get("elo_diff", 0) > 0
                    else "客队 Elo 更高，基础胜率略占优。"
                    if diff.get("elo_diff", 0) < 0
                    else "两队 Elo 接近，实力层面没有明显倾斜。"
                ),
            },
            {
                "label": "近期状态",
                "direction": "home" if diff.get("recent_ppm_diff", 0) > 0 else "away" if diff.get("recent_ppm_diff", 0) < 0 else "neutral",
                "impactScore": min(max(abs(float(diff.get("recent_ppm_diff", 0))) / 0.8, 0.14), 0.95),
                "detail": (
                    "主队近期拿分效率更好，走势更容易偏向主队。"
                    if diff.get("recent_ppm_diff", 0) > 0
                    else "客队近期拿分效率更好，走势更容易偏向客队。"
                    if diff.get("recent_ppm_diff", 0) < 0
                    else "两队近期状态接近，状态层面的差距有限。"
                ),
            },
            {
                "label": "总进球预期",
                "direction": "neutral",
                "impactScore": min(max(abs(total_goals - 2.4) / 1.2, 0.18), 0.95),
                "detail": (
                    f"两队合计预期进球约 {total_goals:.2f}，整体偏低，低比分更集中。"
                    if total_goals <= 2.45
                    else f"两队合计预期进球约 {total_goals:.2f}，比赛开放度更高。"
                ),
            },
            {
                "label": "数据完整度",
                "direction": "neutral",
                "impactScore": max(min(float(diff.get("data_quality_score", 0)), 1.0), 0.12),
                "detail": (
                    f"当前数据完整度约 {float(diff.get('data_quality_score', 0)):.2f}，结论可参考，但需要结合临场信息。"
                    if float(diff.get("data_quality_score", 0)) < 0.6
                    else f"当前数据完整度约 {float(diff.get('data_quality_score', 0)):.2f}，解释结论相对稳定。"
                ),
            },
        ]

    def _write_prediction_markets(self, prediction: Prediction, match: Match) -> None:
        # Remove old derived markets for this prediction before rewriting.
        self.db.execute(delete(PredictionMarket).where(PredictionMarket.prediction_id == prediction.id))
        self.db.flush()
        score_probabilities = self._score_probability_map(prediction)
        markets = [
            PredictionMarket(
                prediction_id=prediction.id,
                play_type="win_draw_loss",
                selection="home_win",
                model_probability=prediction.home_win_prob,
                fair_odds=(Decimal("1") / prediction.home_win_prob) if prediction.home_win_prob > 0 else None,
                probability_source="internal_score_model",
            ),
            PredictionMarket(
                prediction_id=prediction.id,
                play_type="win_draw_loss",
                selection="draw",
                model_probability=prediction.draw_prob,
                fair_odds=(Decimal("1") / prediction.draw_prob) if prediction.draw_prob > 0 else None,
                probability_source="internal_score_model",
            ),
            PredictionMarket(
                prediction_id=prediction.id,
                play_type="win_draw_loss",
                selection="away_win",
                model_probability=prediction.away_win_prob,
                fair_odds=(Decimal("1") / prediction.away_win_prob) if prediction.away_win_prob > 0 else None,
                probability_source="internal_score_model",
            ),
        ]
        total_over = Decimal(str(sum(prob for (hg, ag), prob in score_probabilities.items() if hg + ag >= 3)))
        total_under = Decimal("1") - total_over
        markets.extend(
            [
                PredictionMarket(
                    prediction_id=prediction.id,
                    play_type="total_goals",
                    selection="over_2_5",
                    model_probability=total_over,
                    fair_odds=(Decimal("1") / total_over) if total_over > 0 else None,
                    probability_source="internal_score_model",
                ),
                PredictionMarket(
                    prediction_id=prediction.id,
                    play_type="total_goals",
                    selection="under_2_5",
                    model_probability=total_under,
                    fair_odds=(Decimal("1") / total_under) if total_under > 0 else None,
                    probability_source="internal_score_model",
                ),
            ]
        )
        for total in range(0, 7):
            prob = Decimal(str(sum(value for (hg, ag), value in score_probabilities.items() if hg + ag == total)))
            markets.append(
                PredictionMarket(
                    prediction_id=prediction.id,
                    play_type="total_goals_exact",
                    selection=f"goals_{total}",
                    model_probability=prob,
                    fair_odds=(Decimal("1") / prob) if prob > 0 else None,
                    probability_source="internal_score_model",
                )
            )
        goals_seven_plus = Decimal(str(sum(value for (hg, ag), value in score_probabilities.items() if hg + ag >= 7)))
        markets.append(
            PredictionMarket(
                prediction_id=prediction.id,
                play_type="total_goals_exact",
                selection="goals_7_plus",
                model_probability=goals_seven_plus,
                fair_odds=(Decimal("1") / goals_seven_plus) if goals_seven_plus > 0 else None,
                probability_source="internal_score_model",
            )
        )

        for selection, probability in self._sporttery_scoreline_probabilities(score_probabilities).items():
            prob = Decimal(str(probability))
            markets.append(
                PredictionMarket(
                    prediction_id=prediction.id,
                    play_type="scoreline",
                    selection=selection,
                    model_probability=prob,
                    fair_odds=(Decimal("1") / prob) if prob > 0 else None,
                    probability_source="internal_score_model",
                )
            )

        for line_value in self._handicap_lines(match):
            probabilities = self._handicap_probabilities(score_probabilities, line_value)
            line_slug = self._line_slug(line_value)
            for selection, probability in probabilities.items():
                prob = Decimal(str(probability))
                markets.append(
                    PredictionMarket(
                        prediction_id=prediction.id,
                        play_type="handicap_1x2",
                        selection=f"{selection}_{line_slug}",
                        model_probability=prob,
                        fair_odds=(Decimal("1") / prob) if prob > 0 else None,
                        probability_source="internal_score_model",
                        metadata_json={"line_value": float(line_value)},
                    )
                )

        for market in markets:
            self.db.add(market)

    def _score_probability_map(self, prediction: Prediction) -> dict[tuple[int, int], float]:
        return {
            (int(home_goals), int(away_goals)): float(probability)
            for home_goals, away_scores in prediction.score_matrix_json.items()
            for away_goals, probability in away_scores.items()
        }

    def _sporttery_scoreline_probabilities(self, score_probabilities: dict[tuple[int, int], float]) -> dict[str, float]:
        exact_pairs = {
            "0:0",
            "0:1",
            "0:2",
            "0:3",
            "0:4",
            "0:5",
            "1:0",
            "1:1",
            "1:2",
            "1:3",
            "1:4",
            "1:5",
            "2:0",
            "2:1",
            "2:2",
            "2:3",
            "2:4",
            "2:5",
            "3:0",
            "3:1",
            "3:2",
            "3:3",
            "4:0",
            "4:1",
            "4:2",
            "5:0",
            "5:1",
            "5:2",
        }
        probabilities: dict[str, float] = {selection: 0.0 for selection in exact_pairs | {"home_other", "draw_other", "away_other"}}
        for (home_goals, away_goals), probability in score_probabilities.items():
            selection = f"{home_goals}:{away_goals}"
            if selection in exact_pairs:
                probabilities[selection] += probability
            elif home_goals > away_goals:
                probabilities["home_other"] += probability
            elif home_goals == away_goals:
                probabilities["draw_other"] += probability
            else:
                probabilities["away_other"] += probability
        return probabilities

    def _handicap_lines(self, match: Match) -> list[Decimal]:
        unique_lines: dict[str, Decimal] = {}
        for snapshot in match.odds_snapshots:
            if snapshot.market_type != "handicap_1x2" or snapshot.line_value is None:
                continue
            line_value = Decimal(str(snapshot.line_value))
            unique_lines.setdefault(self._line_slug(line_value), line_value)
        return list(unique_lines.values())

    def _handicap_probabilities(self, score_probabilities: dict[tuple[int, int], float], line_value: Decimal) -> dict[str, float]:
        probabilities = {"home_win": 0.0, "draw": 0.0, "away_win": 0.0}
        for (home_goals, away_goals), probability in score_probabilities.items():
            adjusted = Decimal(home_goals) + line_value - Decimal(away_goals)
            if adjusted > 0:
                probabilities["home_win"] += probability
            elif adjusted == 0:
                probabilities["draw"] += probability
            else:
                probabilities["away_win"] += probability
        return probabilities

    def _line_slug(self, line_value: Decimal) -> str:
        text = f"{line_value:.1f}"
        return text.replace("-", "m").replace(".", "_").replace("+", "p")
