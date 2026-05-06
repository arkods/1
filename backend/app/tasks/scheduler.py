from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.core.config import Settings
from app.services.display import cadence_daily_label, cadence_every_minutes_label, label_job_name, label_trigger_type
from app.tasks.job_runner import JobRunner


@dataclass(frozen=True)
class SchedulerJobDefinition:
    job_id: str
    method_name: str
    trigger: IntervalTrigger | CronTrigger
    trigger_type: str
    cadence: str


def scheduler_job_definitions(settings: Settings) -> list[SchedulerJobDefinition]:
    timezone = settings.scheduler_timezone
    definitions = [
        SchedulerJobDefinition(
            job_id="sync_matches",
            method_name="sync_matches",
            trigger=IntervalTrigger(minutes=settings.scheduler_matches_interval_minutes, timezone=timezone),
            trigger_type="interval",
            cadence=cadence_every_minutes_label(settings.scheduler_matches_interval_minutes),
        ),
        SchedulerJobDefinition(
            job_id="sync_rankings",
            method_name="sync_rankings",
            trigger=CronTrigger(
                hour=settings.scheduler_rankings_hour,
                minute=settings.scheduler_rankings_minute,
                timezone=timezone,
            ),
            trigger_type="cron",
            cadence=cadence_daily_label(settings.scheduler_rankings_hour, settings.scheduler_rankings_minute, timezone),
        ),
        SchedulerJobDefinition(
            job_id="sync_odds",
            method_name="sync_odds",
            trigger=IntervalTrigger(minutes=settings.scheduler_odds_interval_minutes, timezone=timezone),
            trigger_type="interval",
            cadence=cadence_every_minutes_label(settings.scheduler_odds_interval_minutes),
        ),
        SchedulerJobDefinition(
            job_id="sync_payouts",
            method_name="sync_payouts",
            trigger=IntervalTrigger(minutes=settings.scheduler_payouts_interval_minutes, timezone=timezone),
            trigger_type="interval",
            cadence=cadence_every_minutes_label(settings.scheduler_payouts_interval_minutes),
        ),
        SchedulerJobDefinition(
            job_id="sync_weather",
            method_name="sync_weather",
            trigger=IntervalTrigger(minutes=settings.scheduler_weather_interval_minutes, timezone=timezone),
            trigger_type="interval",
            cadence=cadence_every_minutes_label(settings.scheduler_weather_interval_minutes),
        ),
        SchedulerJobDefinition(
            job_id="maintain_unmatched",
            method_name="maintain_unmatched",
            trigger=IntervalTrigger(minutes=settings.scheduler_unmatched_maintenance_interval_minutes, timezone=timezone),
            trigger_type="interval",
            cadence=cadence_every_minutes_label(settings.scheduler_unmatched_maintenance_interval_minutes),
        ),
        SchedulerJobDefinition(
            job_id="refresh_pipeline",
            method_name="refresh_pipeline",
            trigger=IntervalTrigger(minutes=settings.scheduler_pipeline_interval_minutes, timezone=timezone),
            trigger_type="interval",
            cadence=cadence_every_minutes_label(settings.scheduler_pipeline_interval_minutes),
        ),
        SchedulerJobDefinition(
            job_id="run_backtest",
            method_name="run_backtest",
            trigger=CronTrigger(
                hour=settings.scheduler_backtest_hour,
                minute=settings.scheduler_backtest_minute,
                timezone=timezone,
            ),
            trigger_type="cron",
            cadence=cadence_daily_label(settings.scheduler_backtest_hour, settings.scheduler_backtest_minute, timezone),
        ),
        SchedulerJobDefinition(
            job_id="run_backtest_search",
            method_name="run_backtest_search",
            trigger=CronTrigger(
                hour=settings.scheduler_backtest_search_hour,
                minute=settings.scheduler_backtest_search_minute,
                timezone=timezone,
            ),
            trigger_type="cron",
            cadence=cadence_daily_label(
                settings.scheduler_backtest_search_hour,
                settings.scheduler_backtest_search_minute,
                timezone,
            ),
        ),
        SchedulerJobDefinition(
            job_id="run_score_evaluation",
            method_name="run_score_evaluation",
            trigger=CronTrigger(
                hour=settings.scheduler_score_evaluation_hour,
                minute=settings.scheduler_score_evaluation_minute,
                timezone=timezone,
            ),
            trigger_type="cron",
            cadence=cadence_daily_label(
                settings.scheduler_score_evaluation_hour,
                settings.scheduler_score_evaluation_minute,
                timezone,
            ),
        ),
        SchedulerJobDefinition(
            job_id="run_readiness_snapshot",
            method_name="run_readiness_snapshot",
            trigger=CronTrigger(
                hour=settings.scheduler_readiness_hour,
                minute=settings.scheduler_readiness_minute,
                timezone=timezone,
            ),
            trigger_type="cron",
            cadence=cadence_daily_label(settings.scheduler_readiness_hour, settings.scheduler_readiness_minute, timezone),
        ),
        SchedulerJobDefinition(
            job_id="run_data_source_audit",
            method_name="run_data_source_audit",
            trigger=CronTrigger(
                hour=settings.scheduler_data_source_audit_hour,
                minute=settings.scheduler_data_source_audit_minute,
                timezone=timezone,
            ),
            trigger_type="cron",
            cadence=cadence_daily_label(
                settings.scheduler_data_source_audit_hour,
                settings.scheduler_data_source_audit_minute,
                timezone,
            ),
        ),
    ]
    if settings.api_football_api_key:
        definitions.insert(
            5,
            SchedulerJobDefinition(
                job_id="sync_team_context",
                method_name="sync_team_context",
                trigger=IntervalTrigger(minutes=settings.scheduler_team_context_interval_minutes, timezone=timezone),
                trigger_type="interval",
                cadence=cadence_every_minutes_label(settings.scheduler_team_context_interval_minutes),
            ),
        )
    return definitions


def scheduler_status_payload(
    settings: Settings,
    next_run_lookup: dict[str, datetime | None] | None = None,
) -> dict[str, object]:
    next_run_lookup = next_run_lookup or {}
    return {
        "timezone": settings.scheduler_timezone,
        "embeddedSchedulerEnabled": settings.run_scheduler_in_api,
        "jobs": [
            {
                "jobName": definition.job_id,
                "jobLabel": label_job_name(definition.job_id),
                "triggerType": definition.trigger_type,
                "triggerTypeLabel": label_trigger_type(definition.trigger_type),
                "cadence": definition.cadence,
                "cadenceLabel": definition.cadence,
                "nextRunAt": next_run_lookup.get(definition.job_id),
            }
            for definition in scheduler_job_definitions(settings)
        ],
    }


def build_scheduler(settings: Settings) -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone=settings.scheduler_timezone)
    runner = JobRunner(settings=settings)

    for definition in scheduler_job_definitions(settings):
        scheduler.add_job(
            getattr(runner, definition.method_name),
            definition.trigger,
            id=definition.job_id,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    return scheduler
