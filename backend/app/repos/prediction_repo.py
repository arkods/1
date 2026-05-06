from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import Match, Prediction, PredictionMarket
from app.repos.common import decimal_to_float
from app.schemas.predictions import ExplanationFactor, MatchMarket, PredictionDetail, QualifyProbabilities, Result90m, ScoreMatrixCell, ScoreMatrixResponse, ScorelineProbability


def _get_current_prediction(db: Session, match_id: int) -> Prediction:
    stmt = (
        select(Prediction)
        .options(
            selectinload(Prediction.model_version),
            selectinload(Prediction.markets).selectinload(PredictionMarket.recommendations),
        )
        .where(Prediction.match_id == match_id, Prediction.is_current.is_(True))
        .order_by(Prediction.predicted_at.desc())
    )
    prediction = db.scalars(stmt).first()
    if prediction is None:
        raise HTTPException(status_code=404, detail="Prediction not found")
    return prediction


def _flatten_score_matrix(score_matrix: dict) -> tuple[int, list[ScoreMatrixCell]]:
    max_goals = 0
    cells: list[ScoreMatrixCell] = []
    for home_goals, away_map in score_matrix.items():
        home_int = int(home_goals)
        max_goals = max(max_goals, home_int)
        if isinstance(away_map, dict):
            for away_goals, probability in away_map.items():
                away_int = int(away_goals)
                max_goals = max(max_goals, away_int)
                cells.append(
                    ScoreMatrixCell(
                        homeGoals=home_int,
                        awayGoals=away_int,
                        probability=float(probability),
                    )
                )
    cells.sort(key=lambda item: (item.homeGoals, item.awayGoals))
    return max_goals, cells


def _build_market(market: PredictionMarket, include_recommendations: bool) -> MatchMarket:
    latest_recommendation = None
    if include_recommendations and market.recommendations:
        ordered = sorted(market.recommendations, key=lambda item: item.created_at, reverse=True)
        latest_recommendation = ordered[0]

    return MatchMarket(
        playType=market.play_type,
        selection=market.selection,
        modelProbability=float(market.model_probability),
        fairOdds=decimal_to_float(market.fair_odds),
        marketOdds=float(latest_recommendation.odds_snapshot.odds_decimal)
        if latest_recommendation and latest_recommendation.odds_snapshot
        else None,
        payoutValue=float(latest_recommendation.payout_snapshot.payout_value)
        if latest_recommendation and latest_recommendation.payout_snapshot
        else None,
        impliedProbability=decimal_to_float(latest_recommendation.implied_probability) if latest_recommendation else None,
        edge=decimal_to_float(latest_recommendation.edge) if latest_recommendation else None,
        expectedValue=decimal_to_float(latest_recommendation.expected_value) if latest_recommendation else None,
        stakeRatio=decimal_to_float(latest_recommendation.stake_ratio) if latest_recommendation else None,
        riskLevel=latest_recommendation.risk_level if latest_recommendation else None,
    )


def get_prediction_detail(db: Session, match_id: int, include_recommendations: bool = True) -> PredictionDetail:
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="Match not found")

    prediction = _get_current_prediction(db=db, match_id=match_id)
    return PredictionDetail(
        matchId=prediction.match_id,
        predictionId=prediction.id,
        predictedAt=prediction.predicted_at,
        modelVersion=f"{prediction.model_version.model_name}:{prediction.model_version.version}",
        expectedGoals={
            "home": float(prediction.home_expected_goals or 0),
            "away": float(prediction.away_expected_goals or 0),
        },
        result90m=Result90m(
            homeWin=float(prediction.home_win_prob),
            draw=float(prediction.draw_prob),
            awayWin=float(prediction.away_win_prob),
        ),
        qualifyProbabilities=QualifyProbabilities(
            home=decimal_to_float(prediction.home_qualify_prob),
            away=decimal_to_float(prediction.away_qualify_prob),
        )
        if prediction.home_qualify_prob is not None or prediction.away_qualify_prob is not None
        else None,
        topScorelines=[ScorelineProbability.model_validate(item) for item in prediction.top_scorelines_json],
        markets=[_build_market(market, include_recommendations=include_recommendations) for market in prediction.markets],
        explanations=[ExplanationFactor.model_validate(item) for item in prediction.explanations_json],
    )


def get_score_matrix(db: Session, match_id: int) -> ScoreMatrixResponse:
    prediction = _get_current_prediction(db=db, match_id=match_id)
    max_goals, cells = _flatten_score_matrix(prediction.score_matrix_json)
    return ScoreMatrixResponse(matchId=match_id, maxGoals=max_goals, cells=cells)
