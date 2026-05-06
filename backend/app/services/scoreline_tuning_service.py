from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.services.score_evaluation_service import ScoreEvaluationConfig, ScoreEvaluationService


@dataclass(frozen=True)
class ScorelineTuningResult:
    best_run_id: int
    best_run_label: str
    exact_hit_rate: float
    top3_hit_rate: float
    outcome_hit_rate: float
    log_loss: float
    params: dict[str, float]
    candidates_evaluated: int
    leaderboard: list[dict[str, Any]]


class ScorelineTuningService:
    COARSE_GRID: dict[str, list[float]] = {
        "home_base": [1.10, 1.14, 1.18],
        "away_base": [0.94, 0.98, 1.02],
        "knockout_penalty": [0.02, 0.04, 0.07],
        "draw_balance_weight": [0.00, 0.05, 0.10],
    }
    REFINE_STEPS: tuple[dict[str, float], ...] = (
        {
            "home_base": 0.02,
            "away_base": 0.02,
            "home_rating_div": 40.0,
            "away_rating_div": 40.0,
            "knockout_penalty": 0.02,
            "draw_balance_weight": 0.04,
        },
        {
            "home_base": 0.01,
            "away_base": 0.01,
            "home_rating_div": 20.0,
            "away_rating_div": 20.0,
            "knockout_penalty": 0.01,
            "draw_balance_weight": 0.02,
        },
    )

    def __init__(self, db: Session) -> None:
        self.db = db
        self.score_eval = ScoreEvaluationService(db)

    def tune_for_exact_score(
        self,
        *,
        dataset_scope: str,
        season_labels: list[str] | None = None,
        include_stages: list[str] | None = None,
        lookback_matches: int | None = None,
        limit_matches: int | None = None,
    ) -> ScorelineTuningResult:
        leaderboard: list[dict[str, Any]] = []
        seen: set[tuple[tuple[str, float], ...]] = set()
        common_kwargs = {
            "dataset_scope": dataset_scope,
            "target_mode": "full_time",
            "season_labels": season_labels,
            "include_stages": include_stages,
            "lookback_matches": lookback_matches,
            "limit_matches": limit_matches,
        }

        coarse_candidates = self._coarse_candidates()
        for params in coarse_candidates:
            record = self._evaluate_candidate(params, common_kwargs)
            leaderboard.append(record)
            seen.add(self._signature(params))

        leaderboard.sort(key=self._sort_key, reverse=True)
        best_params = dict(leaderboard[0]["params"])

        for step_map in self.REFINE_STEPS:
            improved = True
            while improved:
                improved = False
                best_snapshot = self._best_item(leaderboard)
                for param_name, step in step_map.items():
                    variants = self._neighbor_variants(best_params, param_name, step)
                    for params in variants:
                        signature = self._signature(params)
                        if signature in seen:
                            continue
                        record = self._evaluate_candidate(params, common_kwargs)
                        leaderboard.append(record)
                        seen.add(signature)
                        if self._sort_key(record) > self._sort_key(best_snapshot):
                            best_params = dict(params)
                            best_snapshot = record
                            improved = True
            leaderboard.sort(key=self._sort_key, reverse=True)
            best_params = dict(leaderboard[0]["params"])

        leaderboard.sort(key=self._sort_key, reverse=True)
        best = leaderboard[0]
        return ScorelineTuningResult(
            best_run_id=best["runId"],
            best_run_label=best["runLabel"],
            exact_hit_rate=best["exactHitRate"],
            top3_hit_rate=best["top3HitRate"],
            outcome_hit_rate=best["outcomeHitRate"],
            log_loss=best["logLoss"],
            params=best["params"],
            candidates_evaluated=len(leaderboard),
            leaderboard=leaderboard[:12],
        )

    def _coarse_candidates(self) -> list[dict[str, float]]:
        items: list[dict[str, float]] = []
        for home_base in self.COARSE_GRID["home_base"]:
            for away_base in self.COARSE_GRID["away_base"]:
                for knockout_penalty in self.COARSE_GRID["knockout_penalty"]:
                    for draw_balance_weight in self.COARSE_GRID["draw_balance_weight"]:
                        items.append(
                            {
                                "home_base": home_base,
                                "away_base": away_base,
                                "home_rating_div": 460.0,
                                "away_rating_div": 500.0,
                                "knockout_penalty": knockout_penalty,
                                "draw_balance_weight": draw_balance_weight,
                            }
                        )
        return items

    def _evaluate_candidate(
        self,
        params: dict[str, float],
        common_kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        summary = self.score_eval.run_and_write_report(
            ScoreEvaluationConfig(
                model_name="internal-score-v1-tuned-search",
                use_existing_predictions=False,
                heuristic_params=params,
                run_label=self._label_from_params(params),
                **common_kwargs,
            )
        )
        return {
            "runId": summary.run_id,
            "runLabel": summary.run_label,
            "exactHitRate": summary.exact_hit_rate,
            "top3HitRate": summary.top3_hit_rate,
            "outcomeHitRate": summary.outcome_hit_rate,
            "logLoss": summary.log_loss,
            "params": dict(params),
        }

    def _neighbor_variants(
        self,
        base: dict[str, float],
        param_name: str,
        step: float,
    ) -> list[dict[str, float]]:
        values = {
            self._normalized_value(param_name, base[param_name] - step, allow_negative=False),
            self._normalized_value(param_name, base[param_name], allow_negative=False),
            self._normalized_value(param_name, base[param_name] + step, allow_negative=False),
        }
        items: list[dict[str, float]] = []
        for value in sorted(values):
            if value == base[param_name]:
                continue
            candidate = dict(base)
            candidate[param_name] = value
            items.append(candidate)
        return items

    def _normalized_value(self, param_name: str, value: float, *, allow_negative: bool) -> float:
        floor = 0.0 if not allow_negative else -999999.0
        if param_name in {"home_base", "away_base"}:
            return round(max(value, 0.6), 2)
        if param_name in {"knockout_penalty", "draw_balance_weight"}:
            return round(max(value, floor), 2)
        return round(max(value, 120.0), 1)

    def _signature(self, params: dict[str, float]) -> tuple[tuple[str, float], ...]:
        return tuple(sorted((key, float(value)) for key, value in params.items()))

    def _sort_key(self, item: dict[str, Any]) -> tuple[float, float, float, float]:
        return (
            float(item["exactHitRate"]),
            float(item["top3HitRate"]),
            float(item["outcomeHitRate"]),
            -float(item["logLoss"]),
        )

    def _best_item(self, leaderboard: list[dict[str, Any]]) -> dict[str, Any]:
        return max(leaderboard, key=self._sort_key)

    def _label_from_params(self, params: dict[str, float]) -> str:
        return (
            "tune"
            f"-hb{params['home_base']:.2f}"
            f"-ab{params['away_base']:.2f}"
            f"-hd{int(params['home_rating_div'])}"
            f"-ad{int(params['away_rating_div'])}"
            f"-kp{params['knockout_penalty']:.2f}"
            f"-db{params['draw_balance_weight']:.2f}"
        )
