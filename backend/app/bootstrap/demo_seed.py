from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    BankrollLedger,
    Competition,
    CompetitionEdition,
    Match,
    OddsSnapshot,
    PayoutSnapshot,
    Team,
    TeamRankingFifa,
)


def seed_demo_data(db: Session) -> None:
    existing_team = db.scalar(select(Team.id).limit(1))
    if existing_team is not None:
        return

    teams = [
        Team(name="Argentina", short_name="Argentina", fifa_code="ARG", confederation="CONMEBOL"),
        Team(name="Brazil", short_name="Brazil", fifa_code="BRA", confederation="CONMEBOL"),
        Team(name="United States", short_name="USA", fifa_code="USA", confederation="CONCACAF", is_host=True),
        Team(name="Mexico", short_name="Mexico", fifa_code="MEX", confederation="CONCACAF", is_host=True),
        Team(name="France", short_name="France", fifa_code="FRA", confederation="UEFA"),
        Team(name="Spain", short_name="Spain", fifa_code="ESP", confederation="UEFA"),
    ]
    db.add_all(teams)
    db.flush()
    team_by_code = {team.fifa_code: team for team in teams}

    competitions = [
        Competition(code="fifa-world-cup", name="FIFA World Cup", competition_type="world_cup", gender="men"),
        Competition(code="friendlies", name="International Friendlies", competition_type="friendly", gender="men"),
    ]
    db.add_all(competitions)
    db.flush()
    competitions_by_code = {competition.code: competition for competition in competitions}

    world_cup_edition = CompetitionEdition(
        competition_id=competitions_by_code["fifa-world-cup"].id,
        season_label="2026",
        start_date=date(2026, 6, 11),
        end_date=date(2026, 7, 19),
        host_country="United States, Canada, Mexico",
        format_name="48 teams 104 matches",
    )
    friendly_edition = CompetitionEdition(
        competition_id=competitions_by_code["friendlies"].id,
        season_label="2025",
        start_date=date(2025, 1, 1),
        end_date=date(2026, 4, 1),
        host_country="Various",
        format_name="international_window",
    )
    db.add_all([world_cup_edition, friendly_edition])
    db.flush()

    historical_matches = [
        ("2025-11-18T18:00:00+00:00", "ARG", "BRA", 2, 1),
        ("2025-11-20T18:00:00+00:00", "USA", "MEX", 1, 1),
        ("2026-01-10T18:00:00+00:00", "FRA", "ESP", 2, 0),
        ("2026-01-15T18:00:00+00:00", "ARG", "USA", 3, 1),
        ("2026-02-12T18:00:00+00:00", "BRA", "MEX", 2, 0),
        ("2026-03-01T18:00:00+00:00", "ESP", "ARG", 1, 1),
        ("2026-03-15T18:00:00+00:00", "FRA", "BRA", 0, 1),
        ("2026-03-28T18:00:00+00:00", "MEX", "USA", 2, 1),
        ("2026-04-01T18:00:00+00:00", "ARG", "FRA", 1, 0),
    ]
    for kickoff, home_code, away_code, home_score, away_score in historical_matches:
        db.add(
            Match(
                edition_id=friendly_edition.id,
                external_source="demo",
                external_id=f"friendly-{home_code}-{away_code}-{kickoff[:10]}",
                stage="friendly",
                kickoff_at=datetime.fromisoformat(kickoff),
                venue_name="Demo Stadium",
                home_team_id=team_by_code[home_code].id,
                away_team_id=team_by_code[away_code].id,
                status="finished",
                is_neutral_site=True,
                home_score_ft=home_score,
                away_score_ft=away_score,
                result_notes="finished",
            )
        )

    group_schedule = [
        ("2026-06-11T18:00:00+00:00", "ARG", "BRA"),
        ("2026-06-12T18:00:00+00:00", "USA", "MEX"),
        ("2026-06-16T18:00:00+00:00", "ARG", "USA"),
        ("2026-06-17T18:00:00+00:00", "BRA", "MEX"),
        ("2026-06-21T18:00:00+00:00", "ARG", "MEX"),
        ("2026-06-21T21:00:00+00:00", "BRA", "USA"),
    ]
    upcoming_matches: list[Match] = []
    for index, (kickoff, home_code, away_code) in enumerate(group_schedule, start=1):
        match = Match(
            edition_id=world_cup_edition.id,
            external_source="demo",
            external_id=f"wc-{index}",
            stage="group",
            group_name="A",
            matchday=index if index <= 3 else index - 3,
            kickoff_at=datetime.fromisoformat(kickoff),
            venue_name="World Cup Venue",
            venue_city="New York",
            venue_country="United States",
            home_team_id=team_by_code[home_code].id,
            away_team_id=team_by_code[away_code].id,
            status="scheduled",
            is_neutral_site=True,
        )
        db.add(match)
        upcoming_matches.append(match)

    ranking_rows = [
        ("FRA", 1, 1887.2),
        ("ARG", 2, 1876.5),
        ("BRA", 4, 1812.4),
        ("ESP", 5, 1798.0),
        ("MEX", 14, 1677.4),
        ("USA", 16, 1658.9),
    ]
    for code, rank, points in ranking_rows:
        db.add(
            TeamRankingFifa(
                team_id=team_by_code[code].id,
                ranking_date=date(2026, 4, 1),
                rank_position=rank,
                ranking_points=Decimal(str(points)),
                movement=0,
            )
        )

    db.flush()

    odds_rows = {
        "wc-1": {"home_win": 2.55, "draw": 3.15, "away_win": 2.80, "over_2_5": 1.94, "under_2_5": 1.86},
        "wc-2": {"home_win": 2.20, "draw": 3.20, "away_win": 3.30, "over_2_5": 2.01, "under_2_5": 1.80},
        "wc-3": {"home_win": 1.95, "draw": 3.40, "away_win": 4.10, "over_2_5": 1.88, "under_2_5": 1.92},
        "wc-4": {"home_win": 1.80, "draw": 3.55, "away_win": 4.40, "over_2_5": 1.90, "under_2_5": 1.90},
        "wc-5": {"home_win": 1.72, "draw": 3.60, "away_win": 4.90, "over_2_5": 1.97, "under_2_5": 1.84},
        "wc-6": {"home_win": 2.40, "draw": 3.20, "away_win": 3.05, "over_2_5": 1.95, "under_2_5": 1.86},
    }
    captured_at = datetime.now(timezone.utc) - timedelta(hours=2)
    for match in upcoming_matches:
        prices = odds_rows[match.external_id]
        for selection in ("home_win", "draw", "away_win"):
            db.add(
                OddsSnapshot(
                    match_id=match.id,
                    captured_at=captured_at,
                    provider="market-benchmark",
                    market_type="h2h",
                    selection=selection,
                    odds_decimal=Decimal(str(prices[selection])),
                    payload_json={"source": "demo"},
                )
            )
        for selection in ("over_2_5", "under_2_5"):
            db.add(
                OddsSnapshot(
                    match_id=match.id,
                    captured_at=captured_at,
                    provider="market-benchmark",
                    market_type="totals",
                    selection=selection,
                    line_value=Decimal("2.5"),
                    odds_decimal=Decimal(str(prices[selection])),
                    payload_json={"source": "demo"},
                )
            )
            db.add(
                PayoutSnapshot(
                    match_id=match.id,
                    captured_at=captured_at,
                    operator_name="synthetic",
                    play_type="total_goals",
                    selection=selection,
                    payout_value=(Decimal(str(prices[selection])) * Decimal("0.97")).quantize(Decimal("0.0001")),
                    is_floating=False,
                    payload_json={"source": "demo"},
                )
            )
        for selection in ("home_win", "draw", "away_win"):
            db.add(
                PayoutSnapshot(
                    match_id=match.id,
                    captured_at=captured_at,
                    operator_name="synthetic",
                    play_type="win_draw_loss",
                    selection=selection,
                    payout_value=(Decimal(str(prices[selection])) * Decimal("0.97")).quantize(Decimal("0.0001")),
                    is_floating=False,
                    payload_json={"source": "demo"},
                )
            )

    db.add(
        BankrollLedger(
            txn_time=datetime.now(timezone.utc),
            txn_type="deposit",
            amount=Decimal("1000.00"),
            balance_after=Decimal("1000.00"),
            currency_code="CNY",
            note_text="Demo bankroll seed",
        )
    )

    db.commit()
