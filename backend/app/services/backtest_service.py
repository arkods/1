from __future__ import annotations

import json
import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.db.models import BacktestDailyResult, CompetitionEdition, BacktestRun, Match


@dataclass
class BacktestSummary:
    matches_evaluated: int
    priced_matches: int
    bettable_matches: int
    bets_placed: int
    price_coverage_rate: float
    log_loss: float
    brier_score: float
    roi: float
    max_drawdown: float


@dataclass(frozen=True)
class BacktestConfig:
    min_edge: Decimal
    kelly_fraction: Decimal
    max_stake_ratio: Decimal
    price_source: str = "payout_then_odds"
    evaluation_mode: str = "walk_forward"
    run_label: str | None = None


@dataclass(frozen=True)
class BacktestSearchSummary:
    evaluated_configs: int
    best_run_id: int | None
    best_run_label: str | None
    best_roi: dict[str, Any]
    best_log_loss: dict[str, Any]
    report_markdown_path: str
    report_json_path: str


@dataclass
class BacktestEvaluation:
    summary: BacktestSummary
    started_at: datetime
    ended_at: datetime
    daily: dict[date, dict[str, Decimal | int]]
    monthly_summary: dict[str, dict[str, Decimal | int]]
    hit_rate: float
    average_edge: float
    config: BacktestConfig


class BacktestService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.settings = get_settings()

    def run_simple_backtest(self) -> BacktestSummary:
        evaluation = self._evaluate_matches(self._load_finished_matches(), self._default_config())
        self._persist_run(evaluation)
        return evaluation.summary

    def run_parameter_search(self) -> BacktestSearchSummary:
        matches = self._load_finished_matches()
        configs = self._grid_search_configs()
        evaluations = [self._evaluate_matches(matches, config) for config in configs]
        if not evaluations:
            raise ValueError("No parameter search configurations available")

        best_roi = max(
            evaluations,
            key=lambda item: (item.summary.roi, item.hit_rate, -item.summary.log_loss, item.summary.bets_placed),
        )
        best_log_loss = min(
            evaluations,
            key=lambda item: (item.summary.log_loss, -item.summary.roi, item.summary.max_drawdown),
        )
        persisted_run = self._persist_run(
            BacktestEvaluation(
                summary=best_roi.summary,
                started_at=best_roi.started_at,
                ended_at=best_roi.ended_at,
                daily=best_roi.daily,
                monthly_summary=best_roi.monthly_summary,
                hit_rate=best_roi.hit_rate,
                average_edge=best_roi.average_edge,
                config=BacktestConfig(
                    min_edge=best_roi.config.min_edge,
                    kelly_fraction=best_roi.config.kelly_fraction,
                    max_stake_ratio=best_roi.config.max_stake_ratio,
                    price_source=best_roi.config.price_source,
                    evaluation_mode="grid_search_best",
                    run_label=f"grid-search-best-{date.today().isoformat()}",
                ),
            )
        )
        report_md_path, report_json_path = self._write_parameter_search_report(
            evaluations=evaluations,
            best_roi_run_id=persisted_run.id,
        )
        return BacktestSearchSummary(
            evaluated_configs=len(evaluations),
            best_run_id=persisted_run.id,
            best_run_label=persisted_run.run_label,
            best_roi=self._evaluation_snapshot(best_roi, rank_metric="roi"),
            best_log_loss=self._evaluation_snapshot(best_log_loss, rank_metric="log_loss"),
            report_markdown_path=str(report_md_path),
            report_json_path=str(report_json_path),
        )

    def _load_finished_matches(self) -> list[Match]:
        matches = self.db.scalars(
            select(Match)
            .options(
                selectinload(Match.odds_snapshots),
                selectinload(Match.payout_snapshots),
                selectinload(Match.edition).selectinload(CompetitionEdition.competition),
            )
            .where(Match.status == "finished", Match.home_score_ft.is_not(None), Match.away_score_ft.is_not(None))
            .order_by(Match.kickoff_at.asc())
        ).all()
        if not matches:
            raise ValueError("No finished matches available for backtest")
        return matches

    def _evaluate_matches(self, matches: list[Match], config: BacktestConfig) -> BacktestEvaluation:
        ratings = defaultdict(lambda: Decimal("1500"))
        bank = Decimal("1000.00")
        peak = bank
        max_drawdown = Decimal("0")
        total_log_loss = 0.0
        total_brier = 0.0
        daily = defaultdict(lambda: {"stake": Decimal("0"), "pnl": Decimal("0"), "bets": 0})
        bets_placed = 0
        wins = 0
        edge_total = Decimal("0")
        priced_matches = 0
        bettable_matches = 0
        monthly_summary = defaultdict(lambda: {"bets": 0, "stake": Decimal("0"), "pnl": Decimal("0")})

        for match in matches:
            probs = self._baseline_probs(match, ratings)
            actual = self._actual_outcome(match)
            p = max(min(probs[actual], 0.999999), 0.000001)
            total_log_loss += -math.log(p)
            total_brier += sum((probs[key] - (1.0 if key == actual else 0.0)) ** 2 for key in ("home_win", "draw", "away_win"))

            price_map = self._latest_price_map(match)
            candidate = self._best_value_bet(price_map=price_map, probabilities=probs, config=config)
            if price_map:
                priced_matches += 1
            if candidate is not None:
                bettable_matches += 1
            if candidate is None:
                self._apply_rating_update(ratings, match)
                continue
            selected, odd_multiplier, edge = candidate
            stake_ratio = self._fractional_kelly(
                Decimal(str(probs[selected])),
                odd_multiplier,
                fraction=config.kelly_fraction,
                max_stake_ratio=config.max_stake_ratio,
            )
            stake = (bank * stake_ratio).quantize(Decimal("0.01"))
            if stake <= 0:
                self._apply_rating_update(ratings, match)
                continue
            pnl = stake * (odd_multiplier - Decimal("1")) if selected == actual else -stake
            bank += pnl
            peak = max(peak, bank)
            if peak > 0:
                max_drawdown = max(max_drawdown, (peak - bank) / peak)
            result_date = match.kickoff_at.date()
            daily[result_date]["stake"] += stake
            daily[result_date]["pnl"] += pnl
            daily[result_date]["bets"] += 1
            month_key = result_date.strftime("%Y-%m")
            monthly_summary[month_key]["bets"] += 1
            monthly_summary[month_key]["stake"] += stake
            monthly_summary[month_key]["pnl"] += pnl
            bets_placed += 1
            edge_total += edge
            if selected == actual:
                wins += 1
            self._apply_rating_update(ratings, match)

        roi = float((bank - Decimal("1000.00")) / Decimal("1000.00"))
        summary = BacktestSummary(
            matches_evaluated=len(matches),
            priced_matches=priced_matches,
            bettable_matches=bettable_matches,
            bets_placed=bets_placed,
            price_coverage_rate=(priced_matches / len(matches)) if matches else 0.0,
            log_loss=total_log_loss / len(matches),
            brier_score=total_brier / len(matches),
            roi=roi,
            max_drawdown=float(max_drawdown),
        )
        return BacktestEvaluation(
            summary=summary,
            started_at=matches[0].kickoff_at,
            ended_at=matches[-1].kickoff_at,
            daily=daily,
            monthly_summary=monthly_summary,
            hit_rate=(wins / bets_placed) if bets_placed else 0.0,
            average_edge=float(edge_total / Decimal(bets_placed)) if bets_placed else 0.0,
            config=config,
        )

    def _baseline_probs(self, match: Match, ratings: dict[int, Decimal]) -> dict[str, float]:
        home_rating = float(ratings[match.home_team_id])
        away_rating = float(ratings[match.away_team_id])
        elo_diff = home_rating - away_rating
        home_raw = 1.0 / (1.0 + (10.0 ** (-elo_diff / 400.0)))
        draw = max(0.18, 0.28 - min(abs(elo_diff) / 2000.0, 0.10))
        home = home_raw * (1.0 - draw)
        away = 1.0 - draw - home
        return {"home_win": home, "draw": draw, "away_win": away}

    def _actual_outcome(self, match: Match) -> str:
        if (match.home_score_ft or 0) > (match.away_score_ft or 0):
            return "home_win"
        if (match.home_score_ft or 0) < (match.away_score_ft or 0):
            return "away_win"
        return "draw"

    def _best_value_bet(
        self,
        price_map: dict[str, Decimal],
        probabilities: dict[str, float],
        config: BacktestConfig,
    ) -> tuple[str, Decimal, Decimal] | None:
        best: tuple[str, Decimal, Decimal] | None = None
        for selection in ("home_win", "draw", "away_win"):
            price = price_map.get(selection)
            if price is None:
                continue
            implied = Decimal("1") / price
            model_probability = Decimal(str(probabilities[selection]))
            edge = model_probability - implied
            if edge < config.min_edge:
                continue
            if best is None or edge > best[2]:
                best = (selection, price, edge)
        return best

    def _latest_price_map(self, match: Match) -> dict[str, Decimal]:
        prices: dict[str, Decimal] = {}
        ordered_payouts = sorted(
            [
                row
                for row in match.payout_snapshots
                if row.play_type == "win_draw_loss"
                and row.selection in {"home_win", "draw", "away_win"}
                and self._aware(row.captured_at) <= self._aware(match.kickoff_at)
            ],
            key=lambda item: item.captured_at,
            reverse=True,
        )
        for row in ordered_payouts:
            prices.setdefault(row.selection, row.payout_value)
        ordered_odds = sorted(
            [
                row
                for row in match.odds_snapshots
                if row.market_type == "h2h"
                and row.selection in {"home_win", "draw", "away_win"}
                and self._aware(row.captured_at) <= self._aware(match.kickoff_at)
            ],
            key=lambda item: item.captured_at,
            reverse=True,
        )
        for row in ordered_odds:
            prices.setdefault(row.selection, row.odds_decimal)
        return prices

    def _fractional_kelly(
        self,
        probability: Decimal,
        odds: Decimal,
        *,
        fraction: Decimal,
        max_stake_ratio: Decimal,
    ) -> Decimal:
        b = odds - Decimal("1")
        q = Decimal("1") - probability
        if b <= 0:
            return Decimal("0")
        kelly = ((b * probability) - q) / b
        if kelly <= 0:
            return Decimal("0")
        return min((kelly * fraction).quantize(Decimal("0.000001")), max_stake_ratio)

    def _aware(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _apply_rating_update(self, ratings: dict[int, Decimal], match: Match) -> None:
        home_id = match.home_team_id
        away_id = match.away_team_id
        home_goals = int(match.home_score_ft or 0)
        away_goals = int(match.away_score_ft or 0)
        home_expected = Decimal(str(1.0 / (1.0 + (10.0 ** (-(float(ratings[home_id] - ratings[away_id]) / 400.0))))))
        away_expected = Decimal("1") - home_expected
        home_actual = Decimal("1") if home_goals > away_goals else Decimal("0.5") if home_goals == away_goals else Decimal("0")
        away_actual = Decimal("1") - home_actual if home_actual in (Decimal("0"), Decimal("1")) else Decimal("0.5")
        margin_factor = Decimal("1") + (Decimal(str(min(abs(home_goals - away_goals), 3))) * Decimal("0.08"))
        k_value = self._k_factor(match) * margin_factor
        ratings[home_id] = ratings[home_id] + k_value * (home_actual - home_expected)
        ratings[away_id] = ratings[away_id] + k_value * (away_actual - away_expected)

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
        return Decimal("20")

    def _persist_run(self, evaluation: BacktestEvaluation) -> BacktestRun:
        run = BacktestRun(
            run_label=evaluation.config.run_label or f"walk-forward-backtest-{date.today().isoformat()}",
            started_at=evaluation.started_at,
            config_json=self._config_json(evaluation.config),
            metrics_json={},
        )
        self.db.add(run)
        self.db.flush()

        running_balance = Decimal("1000.00")
        for result_date in sorted(evaluation.daily.keys()):
            row = evaluation.daily[result_date]
            running_balance += Decimal(str(row["pnl"]))
            self.db.add(
                BacktestDailyResult(
                    backtest_run_id=run.id,
                    result_date=result_date,
                    stake_amount=Decimal(str(row["stake"])),
                    pnl_amount=Decimal(str(row["pnl"])),
                    balance_after=running_balance,
                    bet_count=int(row["bets"]),
                )
            )

        run.ended_at = evaluation.ended_at
        run.metrics_json = {
            "matches_evaluated": evaluation.summary.matches_evaluated,
            "priced_matches": evaluation.summary.priced_matches,
            "bettable_matches": evaluation.summary.bettable_matches,
            "bets_placed": evaluation.summary.bets_placed,
            "price_coverage_rate": evaluation.summary.price_coverage_rate,
            "hit_rate": evaluation.hit_rate,
            "average_edge": evaluation.average_edge,
            "log_loss": evaluation.summary.log_loss,
            "brier_score": evaluation.summary.brier_score,
            "roi": evaluation.summary.roi,
            "max_drawdown": evaluation.summary.max_drawdown,
            "monthly_summary": {
                month: {
                    "bets": int(values["bets"]),
                    "stake": float(values["stake"]),
                    "pnl": float(values["pnl"]),
                    "roi": float(values["pnl"] / values["stake"]) if values["stake"] > 0 else 0.0,
                }
                for month, values in evaluation.monthly_summary.items()
            },
        }
        self.db.add(run)
        self.db.commit()
        return run

    def _default_config(self) -> BacktestConfig:
        return BacktestConfig(
            min_edge=Decimal(str(self.settings.backtest_min_edge)),
            kelly_fraction=Decimal(str(self.settings.backtest_kelly_fraction)),
            max_stake_ratio=Decimal(str(self.settings.backtest_max_stake_ratio)),
            run_label=f"walk-forward-backtest-{date.today().isoformat()}",
        )

    def _grid_search_configs(self) -> list[BacktestConfig]:
        min_edges = self._parse_decimal_list(self.settings.backtest_search_min_edges)
        kelly_fractions = self._parse_decimal_list(self.settings.backtest_search_kelly_fractions)
        max_caps = self._parse_decimal_list(self.settings.backtest_search_max_stake_caps)
        configs: list[BacktestConfig] = []
        for min_edge in min_edges:
            for kelly_fraction in kelly_fractions:
                for max_cap in max_caps:
                    configs.append(
                        BacktestConfig(
                            min_edge=min_edge,
                            kelly_fraction=kelly_fraction,
                            max_stake_ratio=max_cap,
                            run_label=(
                                "grid-search"
                                f"-edge-{float(min_edge):.3f}"
                                f"-kelly-{float(kelly_fraction):.2f}"
                                f"-cap-{float(max_cap):.2f}"
                            ),
                        )
                    )
        return configs

    def _parse_decimal_list(self, raw: str) -> list[Decimal]:
        values = [item.strip() for item in raw.split(",") if item.strip()]
        if not values:
            raise ValueError("Backtest search configuration list is empty")
        return [Decimal(value) for value in values]

    def _config_json(self, config: BacktestConfig) -> dict[str, Any]:
        return {
            "model": "rating_baseline",
            "price_source": config.price_source,
            "evaluation_mode": config.evaluation_mode,
            "min_edge": float(config.min_edge),
            "kelly_fraction": float(config.kelly_fraction),
            "max_stake_ratio": float(config.max_stake_ratio),
        }

    def _evaluation_snapshot(self, evaluation: BacktestEvaluation, *, rank_metric: str) -> dict[str, Any]:
        return {
            "rank_metric": rank_metric,
            "config": self._config_json(evaluation.config),
            "summary": {
                "matches_evaluated": evaluation.summary.matches_evaluated,
                "priced_matches": evaluation.summary.priced_matches,
                "bettable_matches": evaluation.summary.bettable_matches,
                "bets_placed": evaluation.summary.bets_placed,
                "price_coverage_rate": evaluation.summary.price_coverage_rate,
                "log_loss": evaluation.summary.log_loss,
                "brier_score": evaluation.summary.brier_score,
                "roi": evaluation.summary.roi,
                "max_drawdown": evaluation.summary.max_drawdown,
                "hit_rate": evaluation.hit_rate,
                "average_edge": evaluation.average_edge,
            },
        }

    def _write_parameter_search_report(
        self,
        *,
        evaluations: list[BacktestEvaluation],
        best_roi_run_id: int | None,
    ) -> tuple[Path, Path]:
        report_dir = Path(self.settings.reports_dir).resolve() / "backtests"
        report_dir.mkdir(parents=True, exist_ok=True)
        generated_at = datetime.now(timezone.utc)
        timestamp = generated_at.strftime("%Y%m%dT%H%M%SZ")
        json_path = report_dir / f"grid-search-{timestamp}.json"
        markdown_path = report_dir / f"grid-search-{timestamp}.md"

        ordered = sorted(
            evaluations,
            key=lambda item: (item.summary.roi, item.hit_rate, -item.summary.log_loss, -item.summary.max_drawdown),
            reverse=True,
        )
        payload = {
            "generated_at": generated_at.isoformat(),
            "evaluated_configs": len(ordered),
            "best_run_id": best_roi_run_id,
            "results": [self._evaluation_snapshot(item, rank_metric="roi") for item in ordered],
        }
        json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

        lines = [
            "# Backtest Parameter Search",
            "",
            f"- Generated at: {payload['generated_at']}",
            f"- Evaluated configs: {payload['evaluated_configs']}",
            f"- Best persisted run id: {best_roi_run_id or 'n/a'}",
            "",
            "| Rank | Min Edge | Kelly Fraction | Max Stake Cap | Bets | ROI | Log Loss | Max Drawdown | Hit Rate |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for index, item in enumerate(ordered, start=1):
            lines.append(
                "| "
                f"{index} | {float(item.config.min_edge):.3f} | {float(item.config.kelly_fraction):.2f} | "
                f"{float(item.config.max_stake_ratio):.2f} | {item.summary.bets_placed} | "
                f"{item.summary.roi:.4f} | {item.summary.log_loss:.4f} | {item.summary.max_drawdown:.4f} | "
                f"{item.hit_rate:.4f} |"
            )
        markdown_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return markdown_path, json_path
