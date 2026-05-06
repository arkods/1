from __future__ import annotations

from collections import OrderedDict
from datetime import date, datetime, time, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db.models import CompetitionEdition, Match, OddsSnapshot, PayoutSnapshot, Prediction
from app.repos.common import build_tournament_slug, decimal_to_float
from app.schemas.matches import MatchCurrentPrediction, MatchDetail, MatchListItem, MatchListResponse, MatchResult, OddsSnapshotResponse, PayoutSnapshotResponse, TeamRef


def _latest_current_prediction(match: Match) -> Prediction | None:
    current = [prediction for prediction in match.predictions if prediction.is_current]
    current.sort(key=lambda item: item.predicted_at, reverse=True)
    return current[0] if current else None


def _build_team_ref(team) -> TeamRef:
    return TeamRef(id=team.id, name=team.name, fifaCode=team.fifa_code)


def _build_current_prediction(match: Match) -> MatchCurrentPrediction | None:
    prediction = _latest_current_prediction(match)
    if prediction is None:
        return None
    return MatchCurrentPrediction(
        homeWin=float(prediction.home_win_prob),
        draw=float(prediction.draw_prob),
        awayWin=float(prediction.away_win_prob),
        bestPlay=None,
    )


def _build_match_list_item(match: Match) -> MatchListItem:
    return MatchListItem(
        id=match.id,
        kickoffAt=match.kickoff_at,
        stage=match.stage,
        groupName=match.group_name,
        homeTeam=_build_team_ref(match.home_team),
        awayTeam=_build_team_ref(match.away_team),
        currentPrediction=_build_current_prediction(match),
    )


def _latest_snapshots(items: list[OddsSnapshot] | list[PayoutSnapshot], key_builder) -> list:
    latest: OrderedDict[tuple[str, str], object] = OrderedDict()
    ordered = sorted(items, key=lambda item: item.captured_at, reverse=True)
    for item in ordered:
        key = key_builder(item)
        if key not in latest:
            latest[key] = item
    return list(latest.values())


def list_matches(
    db: Session,
    from_date: date,
    to_date: date,
    edition_slug: str | None = None,
    stage: str | None = None,
) -> list[MatchListItem]:
    start_dt = datetime.combine(from_date, time.min, tzinfo=timezone.utc)
    end_dt = datetime.combine(to_date, time.max, tzinfo=timezone.utc)

    stmt = (
        select(Match)
        .options(
            selectinload(Match.home_team),
            selectinload(Match.away_team),
            selectinload(Match.predictions),
            selectinload(Match.edition).selectinload(CompetitionEdition.competition),
        )
        .where(Match.kickoff_at >= start_dt, Match.kickoff_at <= end_dt)
        .order_by(Match.kickoff_at.asc())
    )

    if stage:
        stmt = stmt.where(Match.stage == stage)

    matches = db.scalars(stmt).all()
    if edition_slug:
        matches = [
            match
            for match in matches
            if build_tournament_slug(match.edition.competition.code, match.edition.season_label) == edition_slug.lower()
        ]

    return [_build_match_list_item(match) for match in matches]


def get_match_detail(db: Session, match_id: int) -> MatchDetail:
    stmt = (
        select(Match)
        .options(
            selectinload(Match.home_team),
            selectinload(Match.away_team),
            selectinload(Match.predictions),
            selectinload(Match.odds_snapshots),
            selectinload(Match.payout_snapshots),
        )
        .where(Match.id == match_id)
    )
    match = db.scalars(stmt).first()
    if match is None:
        raise HTTPException(status_code=404, detail="Match not found")

    latest_odds = _latest_snapshots(match.odds_snapshots, lambda item: (item.market_type, item.selection))
    latest_payouts = _latest_snapshots(match.payout_snapshots, lambda item: (item.play_type, item.selection))

    return MatchDetail(
        id=match.id,
        kickoffAt=match.kickoff_at,
        stage=match.stage,
        groupName=match.group_name,
        homeTeam=_build_team_ref(match.home_team),
        awayTeam=_build_team_ref(match.away_team),
        currentPrediction=_build_current_prediction(match),
        venueName=match.venue_name,
        venueCity=match.venue_city,
        status=match.status,
        result=MatchResult(homeScoreFt=match.home_score_ft, awayScoreFt=match.away_score_ft)
        if match.home_score_ft is not None and match.away_score_ft is not None
        else None,
        latestOdds=[
            OddsSnapshotResponse(
                provider=item.provider,
                capturedAt=item.captured_at,
                marketType=item.market_type,
                selection=item.selection,
                lineValue=decimal_to_float(item.line_value),
                oddsDecimal=float(item.odds_decimal),
            )
            for item in latest_odds
        ],
        latestPayouts=[
            PayoutSnapshotResponse(
                playType=item.play_type,
                selection=item.selection,
                payoutValue=float(item.payout_value),
                isFloating=item.is_floating,
                capturedAt=item.captured_at,
            )
            for item in latest_payouts
        ],
    )
