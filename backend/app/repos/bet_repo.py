from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.db.models import BankrollLedger, BetRecommendation, BetTicket, BetTicketItem, Prediction, PredictionMarket, RecommendationRun
from app.repos.common import decimal_to_float
from app.schemas.bets import BetRecommendationResponse, BetTicketItemResponse, BetTicketResponse, CreateBetTicketRequest
from app.services.display import (
    label_block_reason,
    label_confidence_band,
    label_decision_tier,
    label_play_type,
    label_risk_level,
    label_selection,
)
from app.services.recommendation_runtime_service import RecommendationRuntimeService


def _build_recommendation_response(
    recommendation: BetRecommendation,
    *,
    runtime_state,
) -> BetRecommendationResponse:
    market = recommendation.prediction_market
    rationale = []
    for item in recommendation.rationale_json:
        if isinstance(item, str):
            rationale.append(item)
        elif isinstance(item, dict) and "detail" in item:
            rationale.append(str(item["detail"]))

    price_source = recommendation.payout_snapshot.operator_name if recommendation.payout_snapshot else recommendation.odds_snapshot.provider if recommendation.odds_snapshot else None
    price_captured_at = recommendation.payout_snapshot.captured_at if recommendation.payout_snapshot else recommendation.odds_snapshot.captured_at if recommendation.odds_snapshot else None
    decision_tier = _decision_tier(recommendation)

    return BetRecommendationResponse(
        id=recommendation.id,
        matchId=recommendation.match_id,
        playType=market.play_type,
        playTypeLabel=label_play_type(market.play_type),
        selection=market.selection,
        selectionLabel=label_selection(market.play_type, market.selection),
        modelProbability=float(recommendation.model_probability),
        impliedProbability=decimal_to_float(recommendation.implied_probability),
        edge=float(recommendation.edge),
        expectedValue=float(recommendation.expected_value),
        stakeRatio=float(recommendation.stake_ratio),
        suggestedStake=decimal_to_float(recommendation.suggested_stake),
        confidenceBand=recommendation.confidence_band,
        confidenceBandLabel=label_confidence_band(recommendation.confidence_band),
        riskLevel=recommendation.risk_level,
        riskLevelLabel=label_risk_level(recommendation.risk_level),
        decisionTier=decision_tier,
        decisionTierLabel=label_decision_tier(decision_tier),
        priceSource=price_source,
        priceCapturedAt=price_captured_at,
        predictionModelName=recommendation.prediction_market.prediction.model_version.model_name
        if recommendation.prediction_market.prediction.model_version
        else None,
        recommendationState=runtime_state.state,
        recommendationStateLabel=runtime_state.state_label,
        recommendationDetail=runtime_state.detail,
        isCurrent=runtime_state.is_current,
        isActionable=runtime_state.is_actionable,
        priceAgeMinutes=runtime_state.price_age_minutes,
        priceMaxAgeMinutes=runtime_state.max_price_age_minutes,
        blockReason=recommendation.block_reason,
        blockReasonLabel=label_block_reason(recommendation.block_reason),
        rationale=rationale,
    )


def list_recommendations(
    db: Session,
    match_id: int | None = None,
    play_type: str | None = None,
    min_edge: float = 0.02,
    include_blocked: bool = False,
    state: str | None = None,
) -> list[BetRecommendationResponse]:
    stmt = (
        select(BetRecommendation)
        .options(
            joinedload(BetRecommendation.prediction_market)
            .joinedload(PredictionMarket.prediction)
            .joinedload(Prediction.model_version),
            joinedload(BetRecommendation.payout_snapshot),
            joinedload(BetRecommendation.odds_snapshot),
            joinedload(BetRecommendation.run),
            joinedload(BetRecommendation.match),
        )
        .order_by(BetRecommendation.created_at.desc())
    )
    if match_id is not None:
        stmt = stmt.where(BetRecommendation.match_id == match_id)

    recommendations = db.scalars(stmt).all()
    runtime = RecommendationRuntimeService()
    match_ids = sorted({item.match_id for item in recommendations})
    prediction_ids = sorted({item.prediction_market.prediction.id for item in recommendations})
    prediction_rows = db.scalars(
        select(Prediction)
        .options(joinedload(Prediction.model_version))
        .where(Prediction.is_current.is_(True), Prediction.match_id.in_(match_ids))
    ).all()
    run_rows = db.scalars(
        select(RecommendationRun).where(RecommendationRun.prediction_id.in_(prediction_ids))
    ).all()
    current_prediction_by_match = runtime.latest_prediction_by_match(prediction_rows)
    latest_run_by_prediction = runtime.latest_run_by_prediction(run_rows)

    latest_items: list[BetRecommendation] = []
    runtime_lookup: dict[int, object] = {}
    seen_keys: set[tuple[int, str, str]] = set()
    for item in recommendations:
        key = (item.match_id, item.prediction_market.play_type, item.prediction_market.selection)
        if key in seen_keys:
            continue
        runtime_state = runtime.recommendation_state(
            item,
            current_prediction_by_match=current_prediction_by_match,
            latest_run_by_prediction=latest_run_by_prediction,
        )
        if state and runtime_state.state != state:
            continue
        if not include_blocked and not runtime_state.is_actionable:
            continue
        if item.edge < Decimal(str(min_edge)):
            continue
        latest_items.append(item)
        seen_keys.add(key)
        runtime_lookup[item.id] = runtime_state

    if play_type:
        latest_items = [item for item in latest_items if item.prediction_market.play_type == play_type]

    return [
        _build_recommendation_response(
            item,
            runtime_state=runtime_lookup[item.id],
        )
        for item in latest_items
    ]


def _build_ticket_response(ticket: BetTicket) -> BetTicketResponse:
    return BetTicketResponse(
        id=ticket.id,
        status=ticket.status,
        ticketType=ticket.ticket_type,
        totalStake=float(ticket.total_stake),
        expectedValue=decimal_to_float(ticket.expected_value),
        expectedRoi=decimal_to_float(ticket.expected_roi),
        resultPnl=decimal_to_float(ticket.result_pnl),
        items=[
            BetTicketItemResponse(
                id=item.id,
                recommendationId=item.recommendation_id,
                matchId=item.match_id,
                playType=item.play_type,
                selection=item.selection,
                stakeAmount=float(item.stake_amount),
                resultStatus=item.result_status,
            )
            for item in ticket.items
        ],
    )


def create_bet_ticket(db: Session, payload: CreateBetTicketRequest) -> BetTicketResponse:
    if not payload.items:
        raise HTTPException(status_code=400, detail="Ticket items cannot be empty")

    recommendation_ids = [item.recommendationId for item in payload.items]
    stmt = (
        select(BetRecommendation)
        .options(
            joinedload(BetRecommendation.prediction_market)
            .joinedload(PredictionMarket.prediction)
            .joinedload(Prediction.model_version),
            joinedload(BetRecommendation.payout_snapshot),
            joinedload(BetRecommendation.odds_snapshot),
            joinedload(BetRecommendation.run),
            joinedload(BetRecommendation.match),
        )
        .where(BetRecommendation.id.in_(recommendation_ids))
    )
    recommendations = db.scalars(stmt).all()
    recommendation_map = {item.id: item for item in recommendations}

    missing = [item_id for item_id in recommendation_ids if item_id not in recommendation_map]
    if missing:
        raise HTTPException(status_code=400, detail=f"Unknown recommendation ids: {missing}")

    runtime = RecommendationRuntimeService()
    prediction_rows = [item.prediction_market.prediction for item in recommendations]
    run_rows = [item.run for item in recommendations]
    current_prediction_by_match = runtime.latest_prediction_by_match(prediction_rows)
    latest_run_by_prediction = runtime.latest_run_by_prediction(run_rows)

    total_stake = Decimal("0")
    total_expected_value = Decimal("0")
    ticket = BetTicket(status=payload.status, ticket_type=payload.ticketType)
    db.add(ticket)
    db.flush()

    for requested_item in payload.items:
        recommendation = recommendation_map[requested_item.recommendationId]
        if payload.status == "placed":
            runtime_state = runtime.recommendation_state(
                recommendation,
                current_prediction_by_match=current_prediction_by_match,
                latest_run_by_prediction=latest_run_by_prediction,
            )
            if not runtime_state.is_actionable:
                raise HTTPException(
                    status_code=400,
                    detail=f"Recommendation {recommendation.id} is not actionable: {runtime_state.state_label}",
                )
        stake = Decimal(str(requested_item.stakeAmount))
        total_stake += stake
        total_expected_value += stake * recommendation.expected_value

        item = BetTicketItem(
            ticket_id=ticket.id,
            recommendation_id=recommendation.id,
            match_id=recommendation.match_id,
            play_type=recommendation.prediction_market.play_type,
            selection=recommendation.prediction_market.selection,
            line_value=None,
            odds_taken=recommendation.odds_snapshot.odds_decimal if recommendation.odds_snapshot else None,
            payout_taken=recommendation.payout_snapshot.payout_value if recommendation.payout_snapshot else None,
            stake_amount=stake,
        )
        db.add(item)

    ticket.total_stake = total_stake
    ticket.expected_value = total_expected_value
    ticket.expected_roi = (total_expected_value / total_stake) if total_stake > 0 else Decimal("0")
    if payload.status == "placed":
        ticket.placed_at = datetime.now(timezone.utc)
        latest_ledger = db.scalars(select(BankrollLedger).order_by(BankrollLedger.txn_time.desc())).first()
        current_balance = latest_ledger.balance_after if latest_ledger else Decimal("0")
        new_balance = current_balance - total_stake
        ledger_entry = BankrollLedger(
            txn_time=datetime.now(timezone.utc),
            txn_type="bet_stake",
            amount=-total_stake,
            balance_after=new_balance,
            reference_type="bet_ticket",
            reference_id=ticket.id,
            note_text="Ticket placed from API",
        )
        db.add(ledger_entry)

    db.commit()

    refreshed = db.scalars(
        select(BetTicket).options(selectinload(BetTicket.items)).where(BetTicket.id == ticket.id)
    ).one()
    return _build_ticket_response(refreshed)


def list_bet_history(db: Session, status: str | None = None) -> list[BetTicketResponse]:
    stmt = select(BetTicket).options(selectinload(BetTicket.items)).order_by(BetTicket.created_at.desc())
    if status:
        stmt = stmt.where(BetTicket.status == status)
    tickets = db.scalars(stmt).all()
    return [_build_ticket_response(item) for item in tickets]


def _decision_tier(recommendation: BetRecommendation) -> str:
    if recommendation.is_blocked:
        return "C"
    if recommendation.confidence_band == "high" and recommendation.risk_level == "medium":
        return "A"
    if recommendation.confidence_band in {"high", "medium"}:
        return "B"
    return "C"
