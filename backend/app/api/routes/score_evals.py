from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_db
from app.db.models import ScoreEvaluationRun
from app.schemas.score_evals import (
    ScoreEvalABRequest,
    ScoreEvalABResponse,
    ScoreEvalComparisonResponse,
    ScoreEvalRequest,
    ScoreEvalRunDetailResponse,
    ScoreEvalRunListResponse,
    ScoreEvalRunResponse,
)
from app.services.score_evaluation_service import ScoreEvaluationConfig, ScoreEvaluationService

router = APIRouter()


@router.get("/runs", response_model=ScoreEvalRunListResponse)
def list_score_eval_runs(db: Session = Depends(get_db)) -> ScoreEvalRunListResponse:
    rows = db.scalars(select(ScoreEvaluationRun).order_by(ScoreEvaluationRun.started_at.desc()).limit(50)).all()
    return ScoreEvalRunListResponse(
        items=[
            ScoreEvalRunResponse(
                id=row.id,
                runLabel=row.run_label,
                modelName=row.model_name,
                variantName=row.variant_name,
                datasetScope=row.dataset_scope,
                targetMode=row.target_mode,
                startedAt=row.started_at,
                endedAt=row.ended_at,
                metrics=row.metrics_json,
                config=row.config_json,
            )
            for row in rows
        ]
    )


@router.get("/runs/{run_id}", response_model=ScoreEvalRunDetailResponse)
def get_score_eval_run(run_id: int, db: Session = Depends(get_db)) -> ScoreEvalRunDetailResponse:
    row = db.scalars(
        select(ScoreEvaluationRun)
        .options(selectinload(ScoreEvaluationRun.match_results))
        .where(ScoreEvaluationRun.id == run_id)
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Score evaluation run not found")
    return ScoreEvalRunDetailResponse(
        id=row.id,
        runLabel=row.run_label,
        modelName=row.model_name,
        variantName=row.variant_name,
        datasetScope=row.dataset_scope,
        targetMode=row.target_mode,
        startedAt=row.started_at,
        endedAt=row.ended_at,
        metrics=row.metrics_json,
        config=row.config_json,
        matchResults=[
            {
                "matchId": item.match_id,
                "competitionCode": item.competition_code,
                "seasonLabel": item.season_label,
                "stage": item.stage,
                "actualScore": f"{item.actual_home_goals}:{item.actual_away_goals}",
                "predictedScore": item.predicted_top1_score,
                "predictedTop1Probability": float(item.predicted_top1_probability or 0),
                "predictedTop3Scores": item.predicted_top3_scores_json,
                "exactHit": item.exact_hit,
                "top3Hit": item.top3_hit,
                "outcomeHit": item.outcome_hit,
                "totalGoalsAbsError": float(item.total_goals_abs_error or 0) if item.total_goals_abs_error is not None else None,
                "homeGoalsAbsError": float(item.home_goals_abs_error or 0) if item.home_goals_abs_error is not None else None,
                "awayGoalsAbsError": float(item.away_goals_abs_error or 0) if item.away_goals_abs_error is not None else None,
                "rankIndex": item.rank_index,
                "metadata": item.metadata_json,
            }
            for item in sorted(row.match_results, key=lambda value: value.rank_index)
        ],
    )


@router.post("/run", response_model=ScoreEvalRunResponse)
def run_score_eval(
    payload: ScoreEvalRequest,
    db: Session = Depends(get_db),
) -> ScoreEvalRunResponse:
    summary = ScoreEvaluationService(db).run_and_write_report(
        ScoreEvaluationConfig(
            model_name=payload.modelName,
            variant_name=payload.variantName,
            dataset_scope=payload.datasetScope,
            target_mode=payload.targetMode,
            limit_matches=payload.limitMatches,
            season_labels=payload.seasonLabels,
            include_stages=payload.includeStages,
            lookback_matches=payload.lookbackMatches,
            use_existing_predictions=payload.useExistingPredictions,
        )
    )
    row = db.get(ScoreEvaluationRun, summary.run_id)
    assert row is not None
    return ScoreEvalRunResponse(
        id=row.id,
        runLabel=row.run_label,
        modelName=row.model_name,
        variantName=row.variant_name,
        datasetScope=row.dataset_scope,
        targetMode=row.target_mode,
        startedAt=row.started_at,
        endedAt=row.ended_at,
        metrics=row.metrics_json,
        config=row.config_json,
    )


@router.post("/compare", response_model=ScoreEvalComparisonResponse)
def compare_score_evals(
    runIds: list[int] | None = None,
    db: Session = Depends(get_db),
) -> ScoreEvalComparisonResponse:
    return ScoreEvalComparisonResponse.model_validate(ScoreEvaluationService(db).compare_runs(runIds or []))


@router.post("/ab", response_model=ScoreEvalABResponse)
def run_score_eval_ab_test(
    payload: ScoreEvalABRequest,
    db: Session = Depends(get_db),
) -> ScoreEvalABResponse:
    result = ScoreEvaluationService(db).run_ab_test(
        champion_model_name=payload.championModelName,
        challenger_model_name=payload.challengerModelName,
        dataset_scope=payload.datasetScope,
        target_mode=payload.targetMode,
        limit_matches=payload.limitMatches,
        season_labels=payload.seasonLabels,
        include_stages=payload.includeStages,
        lookback_matches=payload.lookbackMatches,
        use_existing_predictions=payload.useExistingPredictions,
    )
    return ScoreEvalABResponse.model_validate(result)
