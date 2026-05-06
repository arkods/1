from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select

from app.bootstrap.demo_seed import seed_demo_data
from app.core.config import Settings
from app.db.models import Competition, CompetitionEdition, Match, Team, TeamRankingFifa, UnmatchedSyncRecord
from app.services.monitoring_service import MonitoringService
from app.services.sync.fifa_ranking_sync_service import FifaRankingSyncService
from app.services.sync.odds_sync_service import OddsSyncService
from app.services.team_identity_service import TeamIdentityService


class _SportteryClubOnlyClient:
    def __init__(self, *args, **kwargs) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def get_match_calculator(self) -> list[dict]:
        return [
            {
                "matchNumStr": "001",
                "matchDate": "2026-05-01",
                "matchTime": "03:00:00",
                "leagueCode": "UCL",
                "leagueAllName": "欧洲冠军联赛",
                "homeTeamAllName": "Arsenal",
                "awayTeamAllName": "Atletico Madrid",
                "had": {"h": "2.10", "d": "3.20", "a": "3.30", "updateDate": "2026-05-01", "updateTime": "02:30:00"},
            }
        ]


def test_scope_service_prefers_world_cup_match_over_other_competition(db_session) -> None:
    usa = Team(name="United States", short_name="USA", fifa_code="USA")
    mex = Team(name="Mexico", short_name="Mexico", fifa_code="MEX")
    db_session.add_all([usa, mex])
    db_session.flush()

    world_cup = Competition(code="wc-test", name="FIFA World Cup", competition_type="world_cup", gender="men")
    friendly = Competition(code="friendly-test", name="Friendly", competition_type="friendly", gender="men")
    db_session.add_all([world_cup, friendly])
    db_session.flush()

    world_cup_edition = CompetitionEdition(
        competition_id=world_cup.id,
        season_label="2026",
        start_date=date(2026, 6, 1),
        end_date=date(2026, 7, 20),
    )
    friendly_edition = CompetitionEdition(
        competition_id=friendly.id,
        season_label="2026",
        start_date=date(2026, 6, 1),
        end_date=date(2026, 7, 20),
    )
    db_session.add_all([world_cup_edition, friendly_edition])
    db_session.flush()

    world_cup_match = Match(
        edition_id=world_cup_edition.id,
        stage="group",
        kickoff_at=datetime(2026, 6, 12, 18, 0, tzinfo=timezone.utc),
        home_team_id=usa.id,
        away_team_id=mex.id,
        status="scheduled",
    )
    friendly_match = Match(
        edition_id=friendly_edition.id,
        stage="friendly",
        kickoff_at=datetime(2026, 6, 12, 18, 5, tzinfo=timezone.utc),
        home_team_id=usa.id,
        away_team_id=mex.id,
        status="scheduled",
    )
    db_session.add_all([world_cup_match, friendly_match])
    db_session.commit()

    service = OddsSyncService(db_session, Settings())
    row = {
        "matchNumStr": "002",
        "matchDate": "2026-06-13",
        "matchTime": "02:00:00",
        "leagueCode": "WC",
        "leagueAllName": "世界杯",
        "homeTeamAllName": "United States",
        "awayTeamAllName": "Mexico",
    }

    match_pool = service._load_match_pool(
        datetime(2026, 6, 11, 0, 0, tzinfo=timezone.utc),
        datetime(2026, 6, 13, 23, 59, tzinfo=timezone.utc),
    )
    scope_decision = service.scope.classify_sporttery_row(row)
    resolution = service._match_local_sporttery_row(match_pool, row, scope_decision)

    assert scope_decision.is_in_scope is True
    assert resolution is not None
    assert resolution.match.id == world_cup_match.id


def test_odds_sync_filters_out_of_scope_sporttery_rows_as_ignored(db_session, monkeypatch) -> None:
    seed_demo_data(db_session)
    monkeypatch.setattr("app.services.sync.odds_sync_service.SportteryPublicClient", _SportteryClubOnlyClient)

    service = OddsSyncService(db_session, Settings())
    summary = service.sync_world_cup_odds(
        commence_time_from=datetime.now(timezone.utc) - timedelta(days=1),
        commence_time_to=datetime.now(timezone.utc) + timedelta(days=30),
    )

    row = db_session.scalars(select(UnmatchedSyncRecord)).first()
    monitoring = MonitoringService(db_session).build_summary()

    assert summary.events_processed == 1
    assert summary.events_filtered == 1
    assert summary.unmatched_events == 0
    assert row is not None
    assert row.resolution_status == "ignored"
    assert monitoring["coverage"]["ignoredNoiseCount"] == 1
    assert monitoring["coverage"]["scopedUnmatchedCount"] == 0
    assert sum(item["openCount"] for item in monitoring["unmatched"]) == 0


def test_ranking_sync_maps_common_aliases_to_existing_team(db_session) -> None:
    team = Team(name="Republic of Ireland", short_name="IRL", fifa_code="IRL", is_active=True)
    db_session.add(team)
    db_session.flush()
    TeamIdentityService(db_session).register_aliases(
        team=team,
        source_name="seed",
        external_id="irl",
        display_name="Republic of Ireland",
        short_name="IRL",
        fifa_code="IRL",
    )
    db_session.commit()

    service = FifaRankingSyncService(db_session, source_file=None)
    summary = service._persist_rows(
        [
            {
                "team_name": "Ireland",
                "rank": 50,
                "points": 1450.0,
                "ranking_date": "2026-04-30",
                "source_code": "IE",
            }
        ]
    )

    ranking = db_session.scalars(select(TeamRankingFifa)).first()
    unresolved = db_session.scalars(select(UnmatchedSyncRecord)).all()

    assert summary.rows_written == 1
    assert ranking is not None
    assert ranking.team_id == team.id
    assert unresolved == []


def test_ranking_sync_marks_non_tracked_noise_as_ignored(db_session) -> None:
    service = FifaRankingSyncService(db_session, source_file=None)
    summary = service._persist_rows(
        [
            {
                "team_name": "Kurdistan",
                "rank": 210,
                "points": 800.0,
                "ranking_date": "2026-04-30",
                "source_code": "KU",
            }
        ]
    )

    row = db_session.scalars(select(UnmatchedSyncRecord)).first()

    assert summary.rows_written == 0
    assert summary.rows_skipped == 1
    assert row is not None
    assert row.resolution_status == "ignored"
