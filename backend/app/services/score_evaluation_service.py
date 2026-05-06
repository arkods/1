from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.config import Settings, get_settings
from app.db.models import Competition, CompetitionEdition, Match, Prediction, ScoreEvaluationMatchResult, ScoreEvaluationRun
from app.services.historical_world_cup_dataset_service import HistoricalWorldCupDatasetService
from app.services.score_model_profile import EXACT_SCORE_TUNED_PARAMS


@dataclass(frozen=True)
class ScoreEvaluationConfig:
    model_name: str = "internal-score-v1"
    variant_name: str | None = None
    dataset_scope: str = "fifa-world-cup"
    target_mode: str = "full_time"
    limit_matches: int | None = None
    season_labels: list[str] | None = None
    include_stages: list[str] | None = None
    lookback_matches: int | None = None
    use_existing_predictions: bool = True
    run_label: str | None = None
    heuristic_params: dict[str, float] | None = None


@dataclass(frozen=True)
class ScoreEvaluationSummary:
    run_id: int
    run_label: str
    model_name: str
    dataset_scope: str
    matches_evaluated: int
    exact_hit_rate: float
    top3_hit_rate: float
    outcome_hit_rate: float
    log_loss: float
    brier_score: float
    mean_total_goals_abs_error: float


@dataclass(frozen=True)
class GeneratedModelVersion:
    version: str


@dataclass(frozen=True)
class GeneratedPrediction:
    predicted_at: datetime
    model_version: GeneratedModelVersion
    home_win_prob: Decimal
    draw_prob: Decimal
    away_win_prob: Decimal
    top_scorelines_json: list[dict[str, Any]]


class ScoreEvaluationService:
    def __init__(self, db: Session, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()

    def run(self, config: ScoreEvaluationConfig | None = None) -> ScoreEvaluationSummary:
        config = config or ScoreEvaluationConfig()
        matches = self._load_matches(config)
        history_state = self._new_history_state()
        run = ScoreEvaluationRun(
            run_label=config.run_label or self._default_run_label(config),
            model_name=config.model_name,
            variant_name=config.variant_name,
            dataset_scope=config.dataset_scope,
            target_mode=config.target_mode,
            started_at=datetime.now(timezone.utc),
            config_json=self._config_json(config),
            metrics_json={},
        )
        self.db.add(run)
        self.db.flush()

        self.db.execute(delete(ScoreEvaluationMatchResult).where(ScoreEvaluationMatchResult.run_id == run.id))

        aggregates = {
            "exact_hits": 0,
            "top3_hits": 0,
            "outcome_hits": 0,
            "log_loss_sum": 0.0,
            "brier_sum": 0.0,
            "total_goals_abs_error_sum": 0.0,
            "home_goals_abs_error_sum": 0.0,
            "away_goals_abs_error_sum": 0.0,
            "stage_breakdown": {},
        }

        results_written = 0
        for index, match in enumerate(matches, start=1):
            prediction = self._select_prediction(match, config, history_state)
            if prediction is None:
                continue
            item = self._build_match_result(run_id=run.id, rank_index=index, match=match, prediction=prediction)
            self.db.add(item)
            results_written += 1
            self._accumulate(aggregates, item)
            self._update_history_state(history_state, match)

        run.ended_at = datetime.now(timezone.utc)
        run.metrics_json = self._metrics_json(aggregates, results_written)
        self.db.add(run)
        self.db.commit()

        return ScoreEvaluationSummary(
            run_id=run.id,
            run_label=run.run_label,
            model_name=run.model_name,
            dataset_scope=run.dataset_scope,
            matches_evaluated=results_written,
            exact_hit_rate=float(run.metrics_json.get("exact_hit_rate", 0.0)),
            top3_hit_rate=float(run.metrics_json.get("top3_hit_rate", 0.0)),
            outcome_hit_rate=float(run.metrics_json.get("outcome_hit_rate", 0.0)),
            log_loss=float(run.metrics_json.get("log_loss", 0.0)),
            brier_score=float(run.metrics_json.get("brier_score", 0.0)),
            mean_total_goals_abs_error=float(run.metrics_json.get("mean_total_goals_abs_error", 0.0)),
        )

    def run_and_write_report(self, config: ScoreEvaluationConfig | None = None) -> ScoreEvaluationSummary:
        summary = self.run(config)
        self._write_report(summary.run_id)
        return summary

    def compare_runs(self, run_ids: list[int]) -> dict[str, Any]:
        rows = self.db.scalars(
            select(ScoreEvaluationRun).where(ScoreEvaluationRun.id.in_(run_ids)).order_by(ScoreEvaluationRun.id.desc())
        ).all()
        items = [
            {
                "runId": row.id,
                "runLabel": row.run_label,
                "modelName": row.model_name,
                "variantName": row.variant_name,
                "metrics": row.metrics_json,
            }
            for row in rows
        ]
        return {
            "items": items,
            "leaderByExactHit": self._leader(rows, "exact_hit_rate", reverse=True),
            "leaderByTop3Hit": self._leader(rows, "top3_hit_rate", reverse=True),
            "leaderByOutcomeHit": self._leader(rows, "outcome_hit_rate", reverse=True),
            "leaderByLogLoss": self._leader(rows, "log_loss", reverse=False),
        }

    def run_ab_test(
        self,
        *,
        champion_model_name: str,
        challenger_model_name: str,
        dataset_scope: str,
        target_mode: str,
        limit_matches: int | None = None,
        season_labels: list[str] | None = None,
        include_stages: list[str] | None = None,
        lookback_matches: int | None = None,
        use_existing_predictions: bool = True,
    ) -> dict[str, Any]:
        common_kwargs = {
            "dataset_scope": dataset_scope,
            "target_mode": target_mode,
            "limit_matches": limit_matches,
            "season_labels": season_labels,
            "include_stages": include_stages,
            "lookback_matches": lookback_matches,
            "use_existing_predictions": use_existing_predictions,
        }
        champion = self.run_and_write_report(
            ScoreEvaluationConfig(
                model_name=champion_model_name,
                run_label=f"ab-{champion_model_name}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}",
                **common_kwargs,
            )
        )
        challenger = self.run_and_write_report(
            ScoreEvaluationConfig(
                model_name=challenger_model_name,
                run_label=f"ab-{challenger_model_name}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}",
                **common_kwargs,
            )
        )
        comparison = self.compare_runs([champion.run_id, challenger.run_id])
        return {
            "datasetScope": dataset_scope,
            "championRunId": champion.run_id,
            "challengerRunId": challenger.run_id,
            "comparison": comparison,
        }

    def _load_matches(self, config: ScoreEvaluationConfig) -> list[Match]:
        if config.dataset_scope == HistoricalWorldCupDatasetService.DATASET_SCOPE:
            matches = HistoricalWorldCupDatasetService(self.db).load_clean_matches()
            filtered: list[Match] = []
            for match in matches:
                season_label = match.edition.season_label if match.edition else None
                if config.season_labels and season_label not in config.season_labels:
                    continue
                if config.include_stages and match.stage not in config.include_stages:
                    continue
                filtered.append(match)
            if config.lookback_matches:
                filtered = filtered[-config.lookback_matches :]
            if config.limit_matches:
                filtered = filtered[: config.limit_matches]
            return filtered

        stmt = (
            select(Match)
            .options(
                selectinload(Match.home_team),
                selectinload(Match.away_team),
                selectinload(Match.predictions).joinedload(Prediction.model_version),
                selectinload(Match.edition).joinedload(CompetitionEdition.competition),
            )
            .where(Match.status == "finished", Match.home_score_ft.is_not(None), Match.away_score_ft.is_not(None))
            .order_by(Match.kickoff_at.asc())
        )
        matches = self.db.scalars(stmt).all()
        filtered: list[Match] = []
        for match in matches:
            competition = match.edition.competition if match.edition else None
            competition_code = competition.code if competition else None
            season_label = match.edition.season_label if match.edition else None
            if config.dataset_scope and config.dataset_scope != "all":
                if competition_code != config.dataset_scope:
                    continue
            if config.season_labels and season_label not in config.season_labels:
                continue
            if config.include_stages and match.stage not in config.include_stages:
                continue
            filtered.append(match)
        if config.lookback_matches:
            filtered = filtered[-config.lookback_matches :]
        if config.limit_matches:
            filtered = filtered[: config.limit_matches]
        return filtered

    def _select_prediction(
        self,
        match: Match,
        config: ScoreEvaluationConfig,
        history_state: dict[str, Any],
    ) -> Prediction | GeneratedPrediction | None:
        candidates = [
            item
            for item in match.predictions
            if item.model_version
            and item.model_version.model_name == config.model_name
            and (not config.variant_name or item.model_version.version == config.variant_name)
        ]
        if config.use_existing_predictions and candidates:
            pre_match = [
                item
                for item in candidates
                if self._aware(item.predicted_at) <= self._aware(match.kickoff_at)
            ]
            if pre_match:
                pre_match.sort(key=lambda item: (self._aware(item.predicted_at), item.id), reverse=True)
                return pre_match[0]
        if config.use_existing_predictions and candidates:
            return self._generate_prediction(match, config, history_state)
        return self._generate_prediction(match, config, history_state)

    def _build_match_result(
        self,
        *,
        run_id: int,
        rank_index: int,
        match: Match,
        prediction: Prediction | GeneratedPrediction,
    ) -> ScoreEvaluationMatchResult:
        actual_home = int(match.home_score_ft or 0)
        actual_away = int(match.away_score_ft or 0)
        actual_score = f"{actual_home}:{actual_away}"
        top_scores = list(prediction.top_scorelines_json or [])
        predicted_top1_score = None
        predicted_top1_probability = None
        predicted_home_goals = None
        predicted_away_goals = None
        if top_scores:
            predicted_top1_score = top_scores[0].get("score")
            predicted_top1_probability = Decimal(str(top_scores[0].get("probability", 0.0)))
            parsed_score = self._parse_score(predicted_top1_score)
            if parsed_score is not None:
                predicted_home_goals, predicted_away_goals = parsed_score

        exact_hit = predicted_top1_score == actual_score if predicted_top1_score else False
        top3_scores = top_scores[:3]
        top3_hit = actual_score in {item.get("score") for item in top3_scores if item.get("score")}
        outcome_hit = self._predicted_outcome(prediction) == self._actual_outcome(actual_home, actual_away)

        total_goals_abs_error = None
        home_goals_abs_error = None
        away_goals_abs_error = None
        if predicted_home_goals is not None and predicted_away_goals is not None:
            total_goals_abs_error = Decimal(str(abs((actual_home + actual_away) - (predicted_home_goals + predicted_away_goals))))
            home_goals_abs_error = Decimal(str(abs(actual_home - predicted_home_goals)))
            away_goals_abs_error = Decimal(str(abs(actual_away - predicted_away_goals)))

        metadata = {
            "kickoffAt": match.kickoff_at.isoformat(),
            "predictedAt": prediction.predicted_at.isoformat(),
            "homeTeam": match.home_team.name if match.home_team else None,
            "awayTeam": match.away_team.name if match.away_team else None,
            "modelVersion": getattr(getattr(prediction, "model_version", None), "version", None),
            "predictionSource": "archive" if isinstance(prediction, Prediction) else "walk_forward",
        }

        return ScoreEvaluationMatchResult(
            run_id=run_id,
            match_id=match.id,
            competition_code=match.edition.competition.code if match.edition and match.edition.competition else None,
            season_label=match.edition.season_label if match.edition else None,
            stage=match.stage,
            actual_home_goals=actual_home,
            actual_away_goals=actual_away,
            predicted_home_goals=predicted_home_goals,
            predicted_away_goals=predicted_away_goals,
            predicted_home_win_prob=prediction.home_win_prob,
            predicted_draw_prob=prediction.draw_prob,
            predicted_away_win_prob=prediction.away_win_prob,
            predicted_top1_score=predicted_top1_score,
            predicted_top1_probability=predicted_top1_probability,
            predicted_top3_scores_json=top3_scores,
            exact_hit=exact_hit,
            top3_hit=top3_hit,
            outcome_hit=outcome_hit,
            total_goals_abs_error=total_goals_abs_error,
            home_goals_abs_error=home_goals_abs_error,
            away_goals_abs_error=away_goals_abs_error,
            rank_index=rank_index,
            metadata_json=metadata,
        )

    def _accumulate(self, aggregates: dict[str, Any], item: ScoreEvaluationMatchResult) -> None:
        aggregates["exact_hits"] += int(item.exact_hit)
        aggregates["top3_hits"] += int(item.top3_hit)
        aggregates["outcome_hits"] += int(item.outcome_hit)
        actual_outcome = self._actual_outcome(item.actual_home_goals, item.actual_away_goals)
        probs = {
            "home_win": float(item.predicted_home_win_prob or 0),
            "draw": float(item.predicted_draw_prob or 0),
            "away_win": float(item.predicted_away_win_prob or 0),
        }
        p = min(max(probs.get(actual_outcome, 0.0), 1e-12), 1 - 1e-12)
        aggregates["log_loss_sum"] += -math.log(p)
        aggregates["brier_sum"] += sum(
            (probs[key] - (1.0 if key == actual_outcome else 0.0)) ** 2
            for key in ("home_win", "draw", "away_win")
        )
        aggregates["total_goals_abs_error_sum"] += float(item.total_goals_abs_error or 0)
        aggregates["home_goals_abs_error_sum"] += float(item.home_goals_abs_error or 0)
        aggregates["away_goals_abs_error_sum"] += float(item.away_goals_abs_error or 0)

        stage_key = item.stage or "unknown"
        stage_bucket = aggregates["stage_breakdown"].setdefault(
            stage_key,
            {"matches": 0, "exact_hits": 0, "top3_hits": 0, "outcome_hits": 0},
        )
        stage_bucket["matches"] += 1
        stage_bucket["exact_hits"] += int(item.exact_hit)
        stage_bucket["top3_hits"] += int(item.top3_hit)
        stage_bucket["outcome_hits"] += int(item.outcome_hit)

    def _metrics_json(self, aggregates: dict[str, Any], count: int) -> dict[str, Any]:
        if count <= 0:
            return {
                "matches_evaluated": 0,
                "exact_hit_rate": 0.0,
                "top3_hit_rate": 0.0,
                "outcome_hit_rate": 0.0,
                "log_loss": 0.0,
                "brier_score": 0.0,
                "mean_total_goals_abs_error": 0.0,
                "mean_home_goals_abs_error": 0.0,
                "mean_away_goals_abs_error": 0.0,
                "stage_breakdown": {},
            }
        stage_breakdown = {}
        for key, item in aggregates["stage_breakdown"].items():
            matches = item["matches"] or 1
            stage_breakdown[key] = {
                "matches": item["matches"],
                "exact_hit_rate": item["exact_hits"] / matches,
                "top3_hit_rate": item["top3_hits"] / matches,
                "outcome_hit_rate": item["outcome_hits"] / matches,
            }
        return {
            "matches_evaluated": count,
            "exact_hit_rate": aggregates["exact_hits"] / count,
            "top3_hit_rate": aggregates["top3_hits"] / count,
            "outcome_hit_rate": aggregates["outcome_hits"] / count,
            "log_loss": aggregates["log_loss_sum"] / count,
            "brier_score": aggregates["brier_sum"] / count,
            "mean_total_goals_abs_error": aggregates["total_goals_abs_error_sum"] / count,
            "mean_home_goals_abs_error": aggregates["home_goals_abs_error_sum"] / count,
            "mean_away_goals_abs_error": aggregates["away_goals_abs_error_sum"] / count,
            "stage_breakdown": stage_breakdown,
        }

    def _write_report(self, run_id: int) -> None:
        run = self.db.scalars(
            select(ScoreEvaluationRun)
            .options(selectinload(ScoreEvaluationRun.match_results))
            .where(ScoreEvaluationRun.id == run_id)
        ).first()
        if run is None:
            return
        report_dir = Path(self.settings.reports_dir).resolve() / "score-evals"
        report_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        json_path = report_dir / f"score-eval-{timestamp}.json"
        markdown_path = report_dir / f"score-eval-{timestamp}.md"

        payload = {
            "runId": run.id,
            "runLabel": run.run_label,
            "modelName": run.model_name,
            "variantName": run.variant_name,
            "datasetScope": run.dataset_scope,
            "targetMode": run.target_mode,
            "startedAt": run.started_at.isoformat(),
            "endedAt": run.ended_at.isoformat() if run.ended_at else None,
            "metrics": run.metrics_json,
            "matches": [
                {
                    "matchId": item.match_id,
                    "competitionCode": item.competition_code,
                    "seasonLabel": item.season_label,
                    "stage": item.stage,
                    "actualScore": f"{item.actual_home_goals}:{item.actual_away_goals}",
                    "predictedScore": item.predicted_top1_score,
                    "predictedTop1Probability": float(item.predicted_top1_probability or 0),
                    "exactHit": item.exact_hit,
                    "top3Hit": item.top3_hit,
                    "outcomeHit": item.outcome_hit,
                    "metadata": item.metadata_json,
                }
                for item in sorted(run.match_results, key=lambda value: value.rank_index)
            ],
        }
        json_path.write_text(__import__("json").dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        lines = [
            "# Score Evaluation Report",
            "",
            f"- Run: {run.run_label}",
            f"- Model: {run.model_name}",
            f"- Scope: {run.dataset_scope}",
            f"- Matches: {run.metrics_json.get('matches_evaluated', 0)}",
            f"- Exact hit rate: {float(run.metrics_json.get('exact_hit_rate', 0.0)):.4f}",
            f"- Top3 hit rate: {float(run.metrics_json.get('top3_hit_rate', 0.0)):.4f}",
            f"- Outcome hit rate: {float(run.metrics_json.get('outcome_hit_rate', 0.0)):.4f}",
            f"- Log loss: {float(run.metrics_json.get('log_loss', 0.0)):.4f}",
            f"- Brier score: {float(run.metrics_json.get('brier_score', 0.0)):.4f}",
            f"- Mean total goals abs error: {float(run.metrics_json.get('mean_total_goals_abs_error', 0.0)):.4f}",
            "",
        ]
        markdown_path.write_text("\n".join(lines), encoding="utf-8")

    def _leader(self, rows: list[ScoreEvaluationRun], key: str, *, reverse: bool) -> int | None:
        if not rows:
            return None
        ordered = sorted(
            rows,
            key=lambda item: float((item.metrics_json or {}).get(key, 0.0)),
            reverse=reverse,
        )
        return ordered[0].id if ordered else None

    def _default_run_label(self, config: ScoreEvaluationConfig) -> str:
        return f"score-eval-{config.model_name}-{datetime.now(timezone.utc).strftime('%Y%m%d')}"

    def _config_json(self, config: ScoreEvaluationConfig) -> dict[str, Any]:
        return {
            "model_name": config.model_name,
            "variant_name": config.variant_name,
            "dataset_scope": config.dataset_scope,
            "target_mode": config.target_mode,
            "limit_matches": config.limit_matches,
            "season_labels": config.season_labels,
            "include_stages": config.include_stages,
            "lookback_matches": config.lookback_matches,
            "use_existing_predictions": config.use_existing_predictions,
            "heuristic_params": config.heuristic_params,
        }

    def _actual_outcome(self, home_goals: int, away_goals: int) -> str:
        if home_goals > away_goals:
            return "home_win"
        if home_goals < away_goals:
            return "away_win"
        return "draw"

    def _predicted_outcome(self, prediction: Prediction) -> str:
        probs = {
            "home_win": float(prediction.home_win_prob or 0),
            "draw": float(prediction.draw_prob or 0),
            "away_win": float(prediction.away_win_prob or 0),
        }
        return max(probs, key=probs.get)

    def _expected_score(self, rating_a: Decimal, rating_b: Decimal) -> Decimal:
        exponent = (rating_b - rating_a) / Decimal("400")
        return Decimal("1") / (Decimal("1") + (Decimal("10") ** exponent))

    def _k_factor(self, match: Match) -> Decimal:
        competition_type = ""
        if match.edition and match.edition.competition:
            competition_type = (match.edition.competition.competition_type or "").lower()
        stage = (match.stage or "").lower()
        if competition_type == "world_cup":
            return Decimal("40") if stage != "group" else Decimal("36")
        if competition_type == "qualifier":
            return Decimal("30")
        if competition_type == "nations_league":
            return Decimal("26")
        if "final" in stage or "semi" in stage or "quarter" in stage:
            return Decimal("28")
        return Decimal("20")

    def _new_history_state(self) -> dict[str, Any]:
        return {
            "ratings": defaultdict(lambda: Decimal("1500")),
            "last_match_at": {},
            "goals_for": defaultdict(list),
            "goals_against": defaultdict(list),
        }

    def _update_history_state(self, history_state: dict[str, Any], match: Match) -> None:
        home_id = match.home_team_id
        away_id = match.away_team_id
        home_goals = int(match.home_score_ft or 0)
        away_goals = int(match.away_score_ft or 0)
        ratings = history_state["ratings"]
        home_expected = self._expected_score(ratings[home_id], ratings[away_id])
        away_expected = Decimal("1") - home_expected
        home_actual = Decimal("1") if home_goals > away_goals else Decimal("0.5") if home_goals == away_goals else Decimal("0")
        away_actual = Decimal("1") - home_actual if home_actual in (Decimal("0"), Decimal("1")) else Decimal("0.5")
        k_value = self._k_factor(match) * (Decimal("1") + Decimal(str(min(abs(home_goals - away_goals), 3))) * Decimal("0.08"))
        ratings[home_id] = ratings[home_id] + k_value * (home_actual - home_expected)
        ratings[away_id] = ratings[away_id] + k_value * (away_actual - away_expected)
        history_state["last_match_at"][home_id] = match.kickoff_at
        history_state["last_match_at"][away_id] = match.kickoff_at
        history_state["goals_for"][home_id].append((home_goals, away_goals))
        history_state["goals_against"][home_id].append((away_goals, home_goals))
        history_state["goals_for"][away_id].append((away_goals, home_goals))
        history_state["goals_against"][away_id].append((home_goals, away_goals))

    def _generate_prediction(
        self,
        match: Match,
        config: ScoreEvaluationConfig,
        history_state: dict[str, Any],
    ) -> GeneratedPrediction:
        ratings = history_state["ratings"]
        home_rating = ratings[match.home_team_id]
        away_rating = ratings[match.away_team_id]
        rating_diff = float(home_rating - away_rating)
        home_form = self._recent_form(history_state["goals_for"][match.home_team_id], history_state["goals_against"][match.home_team_id])
        away_form = self._recent_form(history_state["goals_for"][match.away_team_id], history_state["goals_against"][match.away_team_id])
        home_rest = self._rest_days(match.home_team_id, match.kickoff_at, history_state["last_match_at"])
        away_rest = self._rest_days(match.away_team_id, match.kickoff_at, history_state["last_match_at"])
        params = self._heuristic_params(config)

        if config.model_name == "elo-baseline-v1":
            home_lambda = params["elo_home_base"] + self._clamp(rating_diff / params["elo_home_div"], params["elo_home_cap"])
            away_lambda = params["elo_away_base"] + self._clamp((-rating_diff) / params["elo_away_div"], params["elo_away_cap"])
        else:
            home_lambda = (
                params["home_base"]
                + self._clamp(rating_diff / params["home_rating_div"], params["home_rating_cap"])
                + self._clamp(home_form["gdpm"] * params["home_gd_weight"], params["home_gd_cap"])
                + self._clamp(home_form["ppm"] * params["home_ppm_weight"], params["home_ppm_cap"])
                + self._clamp((home_rest - away_rest) * params["rest_weight"], params["rest_cap"])
            )
            away_lambda = (
                params["away_base"]
                + self._clamp((-rating_diff) / params["away_rating_div"], params["away_rating_cap"])
                + self._clamp(away_form["gdpm"] * params["away_gd_weight"], params["away_gd_cap"])
                + self._clamp(away_form["ppm"] * params["away_ppm_weight"], params["away_ppm_cap"])
                + self._clamp((away_rest - home_rest) * params["rest_weight"], params["rest_cap"])
            )
        if match.stage and match.stage != "group":
            home_lambda -= params["knockout_penalty"]
            away_lambda -= params["knockout_penalty"]
        if match.home_team.is_host:
            home_lambda += params["host_bonus"]
        draw_boost = params["draw_balance_weight"]
        if draw_boost > 0:
            avg_lambda = (home_lambda + away_lambda) / 2
            home_lambda = (home_lambda * (1 - draw_boost)) + (avg_lambda * draw_boost)
            away_lambda = (away_lambda * (1 - draw_boost)) + (avg_lambda * draw_boost)

        home_lambda = max(home_lambda, params["min_lambda"])
        away_lambda = max(away_lambda, params["min_lambda"])
        score_matrix = self._score_matrix(home_lambda, away_lambda, max_goals=7)
        home_win, draw, away_win = self._outcome_probs(score_matrix)
        top_scores = sorted(
            [{"score": f"{hg}:{ag}", "probability": prob} for hg, ag, prob in score_matrix],
            key=lambda item: item["probability"],
            reverse=True,
        )[:5]
        return GeneratedPrediction(
            predicted_at=match.kickoff_at - timedelta(hours=6),
            model_version=GeneratedModelVersion(version=config.variant_name or config.model_name),
            home_win_prob=Decimal(str(round(home_win, 5))),
            draw_prob=Decimal(str(round(draw, 5))),
            away_win_prob=Decimal(str(round(away_win, 5))),
            top_scorelines_json=top_scores,
        )

    def _heuristic_params(self, config: ScoreEvaluationConfig) -> dict[str, float]:
        defaults = dict(EXACT_SCORE_TUNED_PARAMS)
        if not config.heuristic_params:
            return defaults
        return {
            key: float(config.heuristic_params.get(key, value))
            for key, value in defaults.items()
        }

    def _score_matrix(self, home_lambda: float, away_lambda: float, max_goals: int) -> list[tuple[int, int, float]]:
        result: list[tuple[int, int, float]] = []
        for home_goals in range(max_goals + 1):
            for away_goals in range(max_goals + 1):
                prob = self._poisson(home_lambda, home_goals) * self._poisson(away_lambda, away_goals)
                result.append((home_goals, away_goals, prob))
        total = sum(item[2] for item in result) or 1.0
        return [(hg, ag, prob / total) for hg, ag, prob in result]

    def _outcome_probs(self, score_matrix: list[tuple[int, int, float]]) -> tuple[float, float, float]:
        home_win = sum(prob for hg, ag, prob in score_matrix if hg > ag)
        draw = sum(prob for hg, ag, prob in score_matrix if hg == ag)
        away_win = sum(prob for hg, ag, prob in score_matrix if hg < ag)
        return home_win, draw, away_win

    def _poisson(self, lam: float, goals: int) -> float:
        return math.exp(-lam) * (lam ** goals) / math.factorial(goals)

    def _recent_form(self, for_rows: list[tuple[int, int]], against_rows: list[tuple[int, int]]) -> dict[str, float]:
        sample = list(zip(for_rows[-5:], against_rows[-5:], strict=False))
        if not sample:
            return {"ppm": 0.0, "gdpm": 0.0}
        points = 0.0
        gd_total = 0.0
        for (gf, ga), _ in sample:
            points += 3.0 if gf > ga else 1.0 if gf == ga else 0.0
            gd_total += float(gf - ga)
        return {"ppm": points / len(sample), "gdpm": gd_total / len(sample)}

    def _rest_days(self, team_id: int, kickoff_at: datetime, last_match_at: dict[int, datetime]) -> float:
        previous = last_match_at.get(team_id)
        if previous is None:
            return 14.0
        return max((kickoff_at.date() - previous.date()).days, 0)

    def _clamp(self, value: float, limit: float) -> float:
        return max(min(value, limit), -limit)

    def _parse_score(self, value: str | None) -> tuple[int, int] | None:
        if not value or ":" not in value:
            return None
        left, right = value.split(":", 1)
        if not left.isdigit() or not right.isdigit():
            return None
        return int(left), int(right)

    def _aware(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
