from __future__ import annotations

from datetime import datetime, timezone

from app.core.config import Settings
from app.db.models import Competition, CompetitionEdition, Match, Team
from app.services.sync_issue_service import SyncIssueService
from app.services.team_identity_service import TeamIdentityService
from app.services.unmatched_maintenance_service import UnmatchedMaintenanceService


def test_unmatched_maintenance_ignores_out_of_scope_sporttery_rows(db_session) -> None:
    issue_service = SyncIssueService(db_session)
    issue_service.record_unmatched(
        source_name="sporttery-public",
        entity_type="odds_event",
        external_key="ucl-1",
        payload={
            "leagueCode": "UCL",
            "leagueAllName": "欧洲冠军联赛",
            "matchDate": "2026-05-01",
            "matchTime": "03:00:00",
            "homeTeamAllName": "Arsenal",
            "awayTeamAllName": "Atletico Madrid",
        },
        normalized_home_key="arsenal",
        normalized_away_key="atleticomadrid",
    )
    db_session.commit()

    summary = UnmatchedMaintenanceService(db_session, Settings()).maintain()
    rows = issue_service.list_groups(status="ignored", limit=10)

    assert summary.rows_scanned == 1
    assert summary.rows_ignored == 1
    assert rows[0].sample_external_key == "ucl-1"


def test_unmatched_maintenance_resolves_in_scope_sporttery_rows(db_session) -> None:
    home = Team(name="United States", short_name="USA", fifa_code="USA", is_active=True)
    away = Team(name="Mexico", short_name="MEX", fifa_code="MEX", is_active=True)
    db_session.add_all([home, away])
    db_session.flush()

    TeamIdentityService(db_session).register_aliases(
        team=home,
        source_name="seed",
        external_id="home",
        display_name="United States",
        short_name="USA",
        fifa_code="USA",
        extra_aliases=["US"],
    )
    TeamIdentityService(db_session).register_aliases(
        team=away,
        source_name="seed",
        external_id="away",
        display_name="Mexico",
        short_name="MEX",
        fifa_code="MEX",
    )

    competition = Competition(code="wc-2026", name="FIFA World Cup", competition_type="world_cup", gender="men")
    db_session.add(competition)
    db_session.flush()
    edition = CompetitionEdition(competition_id=competition.id, season_label="2026")
    db_session.add(edition)
    db_session.flush()

    match = Match(
        edition_id=edition.id,
        stage="group",
        kickoff_at=datetime(2026, 6, 13, 2, 0, tzinfo=timezone.utc),
        home_team_id=home.id,
        away_team_id=away.id,
        status="scheduled",
    )
    db_session.add(match)
    db_session.flush()

    issue_service = SyncIssueService(db_session)
    issue_service.record_unmatched(
        source_name="sporttery-public",
        entity_type="odds_event",
        external_key="wc-1",
        payload={
            "leagueCode": "WC",
            "leagueAllName": "世界杯",
            "matchDate": "2026-06-13",
            "matchTime": "10:00:00",
            "homeTeamAllName": "United States",
            "awayTeamAllName": "Mexico",
        },
        event_time=datetime(2026, 6, 13, 2, 0, tzinfo=timezone.utc),
        normalized_home_key="unitedstates",
        normalized_away_key="mexico",
    )
    db_session.commit()

    summary = UnmatchedMaintenanceService(db_session, Settings()).maintain()
    rows = issue_service.list_groups(status="resolved", limit=10)

    assert summary.rows_scanned == 1
    assert summary.rows_resolved == 1
    assert rows[0].sample_external_key == "wc-1"


def test_unmatched_maintenance_ignores_unmapped_elo_noise(db_session) -> None:
    issue_service = SyncIssueService(db_session)
    issue_service.record_unmatched(
        source_name="elo-ratings-public",
        entity_type="ranking_team",
        external_key="AS",
        payload={"team_name": "Eastern Samoa", "source_code": "AS"},
        normalized_home_key="easternsamoa",
    )
    db_session.commit()

    summary = UnmatchedMaintenanceService(db_session, Settings()).maintain()
    rows = issue_service.list_groups(status="ignored", limit=10)

    assert summary.rows_scanned == 1
    assert summary.rows_ignored == 1
    assert rows[0].sample_external_key == "AS"
