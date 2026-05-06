from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import get_settings
from app.db.models import JobRun, SyncState, UnmatchedSyncRecord
from app.schemas.jobs import (
    JobRunListResponse,
    JobRunResponse,
    DataSourceAuditResponse,
    ManualJobRunResponse,
    MonitoringResponse,
    ReadinessResponse,
    SchedulerStatusResponse,
    SyncStateListResponse,
    SyncStateResponse,
    TeamSuggestionResponse,
    UnmatchedGroupListResponse,
    UnmatchedGroupResponse,
    UnmatchedRecordListResponse,
    UnmatchedRecordResponse,
)
from app.services.display import (
    label_entity_type,
    label_job_name,
    label_resource_key,
    label_source_name,
    label_status,
)
from app.services.monitoring_service import MonitoringService
from app.services.readiness_service import ReadinessService
from app.services.data_source_audit_service import DataSourceAuditService
from app.services.sync_issue_service import SyncIssueService, UnmatchedGroupSummary
from app.services.team_identity_service import TeamIdentityService
from app.tasks.job_runner import JobRunner
from app.tasks.scheduler import scheduler_status_payload

router = APIRouter()


@router.get("/runs", response_model=JobRunListResponse)
def list_job_runs(db: Session = Depends(get_db)) -> JobRunListResponse:
    rows = db.scalars(select(JobRun).order_by(JobRun.started_at.desc()).limit(100)).all()
    return JobRunListResponse(
        items=[
            JobRunResponse(
                id=row.id,
                jobName=row.job_name,
                jobLabel=label_job_name(row.job_name),
                status=row.status,
                statusLabel=label_status(row.status),
                startedAt=row.started_at,
                finishedAt=row.finished_at,
                details=row.details_json,
                errorText=row.error_text,
            )
            for row in rows
        ]
    )


@router.get("/sync-states", response_model=SyncStateListResponse)
def list_sync_states(db: Session = Depends(get_db)) -> SyncStateListResponse:
    rows = db.scalars(select(SyncState).order_by(SyncState.source_name.asc(), SyncState.resource_key.asc())).all()
    return SyncStateListResponse(
        items=[
            SyncStateResponse(
                id=row.id,
                sourceName=row.source_name,
                sourceLabel=label_source_name(row.source_name),
                resourceKey=row.resource_key,
                resourceLabel=label_resource_key(row.source_name, row.resource_key),
                status=row.status,
                statusLabel=label_status(row.status),
                lastRunAt=row.last_run_at,
                lastSuccessAt=row.last_success_at,
                cursor=row.cursor_json,
                metadata=row.metadata_json,
            )
            for row in rows
        ]
    )


@router.get("/schedule", response_model=SchedulerStatusResponse)
def get_scheduler_status(request: Request) -> SchedulerStatusResponse:
    scheduler = getattr(request.app.state, "scheduler", None)
    next_run_lookup = {}
    if scheduler is not None:
        next_run_lookup = {job.id: job.next_run_time for job in scheduler.get_jobs()}
    return SchedulerStatusResponse.model_validate(scheduler_status_payload(get_settings(), next_run_lookup))


@router.get("/monitoring", response_model=MonitoringResponse)
def get_monitoring_summary(db: Session = Depends(get_db)) -> MonitoringResponse:
    return MonitoringResponse.model_validate(MonitoringService(db).build_summary())


@router.get("/unmatched", response_model=UnmatchedRecordListResponse)
def list_unmatched_records(
    source_name: str | None = Query(default=None),
    entity_type: str | None = Query(default=None),
    status: str = Query(default="open"),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> UnmatchedRecordListResponse:
    stmt = select(UnmatchedSyncRecord).order_by(UnmatchedSyncRecord.last_seen_at.desc())
    if source_name:
        stmt = stmt.where(UnmatchedSyncRecord.source_name == source_name)
    if entity_type:
        stmt = stmt.where(UnmatchedSyncRecord.entity_type == entity_type)
    if status != "all":
        stmt = stmt.where(UnmatchedSyncRecord.resolution_status == status)

    rows = db.scalars(stmt.limit(limit)).all()
    team_identity = TeamIdentityService(db)
    return UnmatchedRecordListResponse(items=[_serialize_unmatched_record(row, team_identity) for row in rows])


@router.get("/unmatched-groups", response_model=UnmatchedGroupListResponse)
def list_unmatched_groups(
    source_name: str | None = Query(default=None),
    entity_type: str | None = Query(default=None),
    status: str = Query(default="open"),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> UnmatchedGroupListResponse:
    team_identity = TeamIdentityService(db)
    groups = SyncIssueService(db).list_groups(
        source_name=source_name,
        entity_type=entity_type,
        status=status,
        limit=limit,
    )
    return UnmatchedGroupListResponse(items=[_serialize_unmatched_group(item, team_identity) for item in groups])


@router.get("/readiness", response_model=ReadinessResponse)
def get_readiness_snapshot(db: Session = Depends(get_db)) -> ReadinessResponse:
    return ReadinessResponse.model_validate(ReadinessService(db).build_snapshot())


@router.post("/data-source-audit", response_model=DataSourceAuditResponse)
def run_data_source_audit(db: Session = Depends(get_db)) -> DataSourceAuditResponse:
    summary = DataSourceAuditService(db).generate_report()
    return DataSourceAuditResponse(
        generatedAt=summary.generated_at,
        reportPath=summary.report_path,
        jsonPath=summary.json_path,
        sourceCount=summary.source_count,
        configuredSourceCount=summary.configured_source_count,
        enabledSourceCount=summary.enabled_source_count,
        stageCount=summary.stage_count,
        blockingGapCount=summary.blocking_gap_count,
        warningGapCount=summary.warning_gap_count,
    )


@router.post("/run/{job_name}", response_model=ManualJobRunResponse)
def run_job(job_name: str) -> ManualJobRunResponse:
    result = JobRunner().run_job(job_name)
    return ManualJobRunResponse(jobName=job_name, result=result)


def _serialize_unmatched_record(row: UnmatchedSyncRecord, team_identity: TeamIdentityService) -> UnmatchedRecordResponse:
    payload = row.payload_json or {}
    generic_values, home_values, away_values = _build_unmatched_suggestion_inputs(
        external_key=row.external_key,
        payload=payload,
        normalized_home_key=row.normalized_home_key,
        normalized_away_key=row.normalized_away_key,
    )

    return UnmatchedRecordResponse(
        id=row.id,
        sourceName=row.source_name,
        sourceLabel=label_source_name(row.source_name),
        entityType=row.entity_type,
        entityTypeLabel=label_entity_type(row.entity_type),
        externalKey=row.external_key,
        resolutionStatus=row.resolution_status,
        resolutionStatusLabel=label_status(row.resolution_status),
        noteText=row.note_text,
        eventTime=row.event_time,
        normalizedHomeKey=row.normalized_home_key,
        normalizedAwayKey=row.normalized_away_key,
        payload=payload,
        seenCount=row.seen_count,
        firstSeenAt=row.first_seen_at,
        lastSeenAt=row.last_seen_at,
        teamSuggestions=_map_suggestions(team_identity, generic_values),
        homeSuggestions=_map_suggestions(team_identity, home_values),
        awaySuggestions=_map_suggestions(team_identity, away_values),
    )


def _serialize_unmatched_group(item: UnmatchedGroupSummary, team_identity: TeamIdentityService) -> UnmatchedGroupResponse:
    payload = item.sample_payload or {}
    generic_values, home_values, away_values = _build_unmatched_suggestion_inputs(
        external_key=item.sample_external_key,
        payload=payload,
        normalized_home_key=item.normalized_home_key,
        normalized_away_key=item.normalized_away_key,
    )
    return UnmatchedGroupResponse(
        sourceName=item.source_name,
        sourceLabel=label_source_name(item.source_name),
        entityType=item.entity_type,
        entityTypeLabel=label_entity_type(item.entity_type),
        normalizedHomeKey=item.normalized_home_key,
        normalizedAwayKey=item.normalized_away_key,
        resolutionStatus=item.resolution_status,
        resolutionStatusLabel=label_status(item.resolution_status),
        totalRecords=item.total_records,
        totalSeenCount=item.total_seen_count,
        firstSeenAt=item.first_seen_at,
        lastSeenAt=item.last_seen_at,
        sampleRecordId=item.sample_record_id,
        sampleExternalKey=item.sample_external_key,
        payload=payload,
        teamSuggestions=_map_suggestions(team_identity, generic_values),
        homeSuggestions=_map_suggestions(team_identity, home_values),
        awaySuggestions=_map_suggestions(team_identity, away_values),
    )


def _build_unmatched_suggestion_inputs(
    *,
    external_key: str,
    payload: dict,
    normalized_home_key: str | None,
    normalized_away_key: str | None,
) -> tuple[list[str | None], list[str | None], list[str | None]]:
    generic_values = [
        external_key,
        payload.get("team_name"),
        payload.get("teamName"),
        payload.get("name"),
        payload.get("homeTeamAllName"),
        payload.get("awayTeamAllName"),
    ]
    home_values = [
        normalized_home_key,
        payload.get("homeTeamAllName"),
        payload.get("homeTeamAbbName"),
        payload.get("homeTeamAbbEnName"),
        payload.get("homeTeamCode"),
    ]
    away_values = [
        normalized_away_key,
        payload.get("awayTeamAllName"),
        payload.get("awayTeamAbbName"),
        payload.get("awayTeamAbbEnName"),
        payload.get("awayTeamCode"),
    ]
    return generic_values, home_values, away_values


def _map_suggestions(team_identity: TeamIdentityService, values: list[str | None]) -> list[TeamSuggestionResponse]:
    return [
        TeamSuggestionResponse(
            teamId=item.team_id,
            teamName=item.team_name,
            shortName=item.short_name,
            fifaCode=item.fifa_code,
            matchScore=round(item.match_score, 4),
            matchedKeys=item.matched_keys,
        )
        for item in team_identity.suggest_teams(*values)
    ]
