from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import engine
from sqlalchemy import select
from app.db.session import SessionLocal
from app.db.models import ScoreEvaluationRun
from app.services.backtest_service import BacktestService
from app.services.data_source_audit_service import DataSourceAuditService
from app.services.historical_world_cup_dataset_service import HistoricalWorldCupDatasetService
from app.services.score_evaluation_service import ScoreEvaluationConfig, ScoreEvaluationService
from app.services.job_tracking_service import JobTrackingService
from app.services.pipeline_service import PipelineService
from app.services.readiness_service import ReadinessService
from app.services.sync.fifa_ranking_sync_service import FifaRankingSyncService
from app.services.sync.football_data_sync_service import FootballDataSyncService
from app.services.sync.history_bootstrap_service import HistoryBootstrapService
from app.services.sync.odds_sync_service import OddsSyncService
from app.services.sync.open_data_history_import_service import OpenDataHistoryImportService
from app.services.sync.payout_sync_service import PayoutSyncService
from app.services.sync.team_context_sync_service import TeamContextSyncService
from app.services.sync.weather_sync_service import WeatherSyncService
from app.services.sync_state_service import SyncStateService
from app.services.unmatched_maintenance_service import UnmatchedMaintenanceService
from app.services.scoreline_tuning_service import ScorelineTuningService


class JobRunner:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        if self.settings.create_tables_on_startup:
            Base.metadata.create_all(bind=engine)

    def run_job(self, job_name: str) -> dict[str, Any]:
        if job_name == "sync_matches":
            return self.sync_matches()
        if job_name == "sync_odds":
            return self.sync_odds()
        if job_name == "sync_rankings":
            return self.sync_rankings()
        if job_name == "sync_payouts":
            return self.sync_payouts()
        if job_name == "sync_weather":
            return self.sync_weather()
        if job_name == "sync_team_context":
            return self.sync_team_context()
        if job_name == "refresh_pipeline":
            return self.refresh_pipeline()
        if job_name == "run_backtest":
            return self.run_backtest()
        if job_name == "run_backtest_search":
            return self.run_backtest_search()
        if job_name == "run_score_evaluation":
            return self.run_score_evaluation()
        if job_name == "run_score_ab_test":
            return self.run_score_ab_test()
        if job_name == "run_score_exact_tuning":
            return self.run_score_exact_tuning()
        if job_name == "run_data_source_audit":
            return self.run_data_source_audit()
        if job_name == "run_score_data_pipeline":
            return self.run_score_data_pipeline()
        if job_name == "compare_score_models":
            return self.compare_score_models()
        if job_name == "run_readiness_snapshot":
            return self.run_readiness_snapshot()
        if job_name == "maintain_unmatched":
            return self.maintain_unmatched()
        if job_name == "bootstrap_history":
            return self.bootstrap_history()
        if job_name == "import_openfootball_history":
            return self.import_openfootball_history()
        if job_name == "import_fjelstul_history":
            return self.import_fjelstul_history()
        if job_name == "audit_clean_world_cup_history":
            return self.audit_clean_world_cup_history()
        if job_name == "full_cycle":
            return self.full_cycle()
        raise ValueError(f"Unknown job name: {job_name}")

    def sync_matches(self) -> dict[str, Any]:
        lookback = self.settings.sync_matches_lookback_days
        lookahead = self.settings.sync_matches_lookahead_days
        date_from = date.today() - timedelta(days=lookback)
        date_to = date.today() + timedelta(days=lookahead)
        resource_key = f"{self.settings.football_data_competition_code}:{date_from}:{date_to}"
        source_name = "football-data" if self.settings.football_data_api_key else "espn-public"
        return self._run_tracked_job(
            job_name="sync_matches",
            source_name=source_name,
            resource_key=resource_key,
            callback=lambda db: asdict(FootballDataSyncService(db, self.settings).sync_world_cup_matches(date_from, date_to)),
            cursor={"date_from": date_from.isoformat(), "date_to": date_to.isoformat()},
        )

    def sync_odds(self) -> dict[str, Any]:
        start_at = datetime.combine(date.today() - timedelta(days=1), time.min, tzinfo=timezone.utc)
        end_at = datetime.combine(date.today() + timedelta(days=self.settings.sync_matches_lookahead_days), time.max, tzinfo=timezone.utc)
        sport_keys = self.settings.odds_api_sport_keys or self.settings.odds_api_sport_key
        resource_key = f"{sport_keys}:{start_at.date().isoformat()}:{end_at.date().isoformat()}"
        source_name = "odds-api" if self.settings.odds_api_key else "sporttery-public"
        return self._run_tracked_job(
            job_name="sync_odds",
            source_name=source_name,
            resource_key=resource_key,
            callback=lambda db: asdict(OddsSyncService(db, self.settings).sync_world_cup_odds(start_at, end_at)),
            cursor={"commence_time_from": start_at.isoformat(), "commence_time_to": end_at.isoformat()},
        )

    def sync_rankings(self) -> dict[str, Any]:
        source_name = "fifa-rankings-file" if self.settings.fifa_rankings_source_file else "elo-ratings-public"
        return self._run_tracked_job(
            job_name="sync_rankings",
            source_name=source_name,
            resource_key="men",
            callback=lambda db: asdict(
                FifaRankingSyncService(db, self.settings.fifa_rankings_source_file).sync()
            ),
            cursor={"source_file": self.settings.fifa_rankings_source_file},
        )

    def sync_payouts(self) -> dict[str, Any]:
        source_name = "payout-file" if self.settings.payout_source_file else "sporttery-public"
        return self._run_tracked_job(
            job_name="sync_payouts",
            source_name=source_name,
            resource_key=self.settings.payout_provider_name,
            callback=lambda db: asdict(
                PayoutSyncService(
                    db,
                    source_file=self.settings.payout_source_file,
                    provider_name=self.settings.payout_provider_name,
                    fallback_to_odds=self.settings.payout_fallback_to_odds,
                ).sync()
            ),
            cursor={"source_file": self.settings.payout_source_file, "provider": self.settings.payout_provider_name},
        )

    def sync_weather(self) -> dict[str, Any]:
        start_at = datetime.now(timezone.utc)
        end_at = start_at + timedelta(days=self.settings.weather_sync_lookahead_days)
        return self._run_tracked_job(
            job_name="sync_weather",
            source_name="open-meteo",
            resource_key=f"{start_at.date().isoformat()}:{end_at.date().isoformat()}",
            callback=lambda db: asdict(WeatherSyncService(db, self.settings).sync_upcoming_weather()),
            cursor={"date_from": start_at.date().isoformat(), "date_to": end_at.date().isoformat()},
        )

    def sync_team_context(self) -> dict[str, Any]:
        start_date = date.today()
        end_date = start_date + timedelta(days=self.settings.api_football_context_lookahead_days)
        return self._run_tracked_job(
            job_name="sync_team_context",
            source_name="api-football",
            resource_key=f"{start_date.isoformat()}:{end_date.isoformat()}",
            callback=lambda db: asdict(TeamContextSyncService(db, self.settings).sync_upcoming_context()),
            cursor={"date_from": start_date.isoformat(), "date_to": end_date.isoformat()},
        )

    def refresh_pipeline(self) -> dict[str, Any]:
        return self._run_tracked_job(
            job_name="refresh_pipeline",
            source_name="internal",
            resource_key="market-bootstrap",
            callback=lambda db: PipelineService(db).refresh_market_pipeline().to_dict(),
            cursor={"refreshed_at": datetime.now(timezone.utc).isoformat()},
        )

    def run_backtest(self) -> dict[str, Any]:
        return self._run_tracked_job(
            job_name="run_backtest",
            source_name="internal",
            resource_key="simple_backtest",
            callback=lambda db: asdict(BacktestService(db).run_simple_backtest()),
            cursor={"ran_at": datetime.now(timezone.utc).isoformat()},
        )

    def run_backtest_search(self) -> dict[str, Any]:
        return self._run_tracked_job(
            job_name="run_backtest_search",
            source_name="internal",
            resource_key="backtest_parameter_search",
            callback=lambda db: asdict(BacktestService(db).run_parameter_search()),
            cursor={"ran_at": datetime.now(timezone.utc).isoformat()},
        )

    def run_score_evaluation(self) -> dict[str, Any]:
        return self._run_tracked_job(
            job_name="run_score_evaluation",
            source_name="internal",
            resource_key="score_evaluation",
            callback=lambda db: asdict(
                ScoreEvaluationService(db, self.settings).run_and_write_report(
                    ScoreEvaluationConfig(
                        model_name=self.settings.score_eval_default_model_name,
                        dataset_scope=self.settings.score_eval_default_dataset_scope,
                        target_mode=self.settings.score_eval_default_target_mode,
                        limit_matches=self.settings.score_eval_default_limit_matches,
                    )
                )
            ),
            cursor={"ran_at": datetime.now(timezone.utc).isoformat()},
        )

    def run_score_ab_test(self) -> dict[str, Any]:
        return self._run_tracked_job(
            job_name="run_score_ab_test",
            source_name="internal",
            resource_key="score_ab_test",
            callback=lambda db: ScoreEvaluationService(db, self.settings).run_ab_test(
                champion_model_name=self.settings.score_eval_default_model_name,
                challenger_model_name="elo-baseline-v1",
                dataset_scope=self.settings.score_eval_default_dataset_scope,
                target_mode=self.settings.score_eval_default_target_mode,
                limit_matches=self.settings.score_eval_default_limit_matches,
                use_existing_predictions=True,
            ),
            cursor={"ran_at": datetime.now(timezone.utc).isoformat()},
        )

    def run_score_exact_tuning(self) -> dict[str, Any]:
        return self._run_tracked_job(
            job_name="run_score_exact_tuning",
            source_name="internal",
            resource_key="score_exact_tuning",
            callback=lambda db: asdict(
                ScorelineTuningService(db).tune_for_exact_score(
                    dataset_scope=self.settings.score_eval_default_dataset_scope,
                    limit_matches=self.settings.score_eval_default_limit_matches,
                )
            ),
            cursor={"ran_at": datetime.now(timezone.utc).isoformat()},
        )

    def compare_score_models(self) -> dict[str, Any]:
        return self._run_tracked_job(
            job_name="compare_score_models",
            source_name="internal",
            resource_key="score_model_comparison",
            callback=lambda db: ScoreEvaluationService(db, self.settings).compare_runs(
                run_ids=[
                    row.id
                    for row in db.scalars(
                        select(ScoreEvaluationRun).order_by(ScoreEvaluationRun.id.desc()).limit(3)
                    ).all()
                ]
            ),
            cursor={"ran_at": datetime.now(timezone.utc).isoformat()},
        )

    def run_data_source_audit(self) -> dict[str, Any]:
        return self._run_tracked_job(
            job_name="run_data_source_audit",
            source_name="internal",
            resource_key="data_source_audit",
            callback=lambda db: asdict(DataSourceAuditService(db, self.settings).generate_report()),
            cursor={"ran_at": datetime.now(timezone.utc).isoformat()},
        )

    def run_score_data_pipeline(self) -> dict[str, Any]:
        return {
            "data_source_audit_before": self.run_data_source_audit(),
            "import_fjelstul_history": self.import_fjelstul_history(),
            "import_openfootball_history": self.import_openfootball_history(),
            "audit_clean_world_cup_history": self.audit_clean_world_cup_history(),
            "sync_matches": self.sync_matches(),
            "sync_rankings": self.sync_rankings(),
            "sync_weather": self.sync_weather(),
            "sync_team_context": self.sync_team_context() if self.settings.api_football_api_key else {"status": "skipped", "error": "API_FOOTBALL_API_KEY is not configured"},
            "refresh_pipeline": self.refresh_pipeline(),
            "run_score_ab_test": self.run_score_ab_test(),
            "run_readiness_snapshot": self.run_readiness_snapshot(),
            "data_source_audit_after": self.run_data_source_audit(),
        }

    def bootstrap_history(self) -> dict[str, Any]:
        end_date = date.today()
        start_date = end_date - timedelta(days=self.settings.espn_history_lookback_days)
        return self._run_tracked_job(
            job_name="bootstrap_history",
            source_name="espn-history",
            resource_key=f"{start_date.isoformat()}:{end_date.isoformat()}",
            callback=lambda db: asdict(
                HistoryBootstrapService(db, self.settings).bootstrap(date_from=start_date, date_to=end_date)
            ),
            cursor={"date_from": start_date.isoformat(), "date_to": end_date.isoformat()},
        )

    def maintain_unmatched(self) -> dict[str, Any]:
        return self._run_tracked_job(
            job_name="maintain_unmatched",
            source_name="internal",
            resource_key="unmatched_maintenance",
            callback=lambda db: asdict(UnmatchedMaintenanceService(db, self.settings).maintain()),
            cursor={"ran_at": datetime.now(timezone.utc).isoformat()},
        )

    def import_openfootball_history(self) -> dict[str, Any]:
        return self._run_tracked_job(
            job_name="import_openfootball_history",
            source_name="openfootball-github",
            resource_key="worldcup-history",
            callback=lambda db: asdict(OpenDataHistoryImportService(db, self.settings).import_openfootball_history()),
            cursor={"ran_at": datetime.now(timezone.utc).isoformat()},
        )

    def import_fjelstul_history(self) -> dict[str, Any]:
        return self._run_tracked_job(
            job_name="import_fjelstul_history",
            source_name="fjelstul-github",
            resource_key="matches-csv",
            callback=lambda db: asdict(OpenDataHistoryImportService(db, self.settings).import_fjelstul_history()),
            cursor={"ran_at": datetime.now(timezone.utc).isoformat()},
        )

    def audit_clean_world_cup_history(self) -> dict[str, Any]:
        return self._run_tracked_job(
            job_name="audit_clean_world_cup_history",
            source_name="internal",
            resource_key="fifa-world-cup-men-clean",
            callback=lambda db: asdict(HistoricalWorldCupDatasetService(db).summarize()),
            cursor={"ran_at": datetime.now(timezone.utc).isoformat()},
        )

    def full_cycle(self) -> dict[str, Any]:
        return {
            "sync_matches": self.sync_matches(),
            "sync_rankings": self.sync_rankings(),
            "sync_odds": self.sync_odds(),
            "sync_payouts": self.sync_payouts(),
            "sync_weather": self.sync_weather(),
            "sync_team_context": self.sync_team_context(),
            "maintain_unmatched": self.maintain_unmatched(),
            "refresh_pipeline": self.refresh_pipeline(),
            "run_backtest": self.run_backtest(),
            "run_score_evaluation": self.run_score_evaluation(),
            "run_data_source_audit": self.run_data_source_audit(),
            "run_readiness_snapshot": self.run_readiness_snapshot(),
        }

    def run_readiness_snapshot(self) -> dict[str, Any]:
        return self._run_tracked_job(
            job_name="run_readiness_snapshot",
            source_name="internal",
            resource_key="readiness_snapshot",
            callback=lambda db: ReadinessService(db, self.settings).generate_report(),
            cursor={"ran_at": datetime.now(timezone.utc).isoformat()},
        )

    def _run_tracked_job(
        self,
        job_name: str,
        source_name: str,
        resource_key: str,
        callback,
        cursor: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with SessionLocal() as db:
            tracker = JobTrackingService(db)
            sync_state = SyncStateService(db)
            job_run = tracker.start(job_name)
            sync_state.mark_running(source_name=source_name, resource_key=resource_key, metadata={"job_run_id": job_run.id})
            try:
                details = callback(db)
                tracker.finish(job_run, status="success", details=details)
                sync_state.mark_success(source_name=source_name, resource_key=resource_key, cursor=cursor, metadata=details)
                return {"status": "success", "details": details}
            except ValueError as exc:
                db.rollback()
                tracker.finish(job_run, status="skipped", details={}, error_text=str(exc))
                sync_state.mark_failure(source_name=source_name, resource_key=resource_key, error_text=str(exc))
                return {"status": "skipped", "error": str(exc)}
            except Exception as exc:
                db.rollback()
                tracker.finish(job_run, status="failed", details={}, error_text=str(exc))
                sync_state.mark_failure(source_name=source_name, resource_key=resource_key, error_text=str(exc))
                raise
