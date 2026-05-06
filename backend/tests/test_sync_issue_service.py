from __future__ import annotations

from app.services.sync_issue_service import SyncIssueService


def test_sync_issue_groups_merge_same_home_away_keys(db_session) -> None:
    service = SyncIssueService(db_session)
    service.record_unmatched(
        source_name="sporttery-public",
        entity_type="odds_event",
        external_key="1",
        payload={"homeTeamAllName": "United States", "awayTeamAllName": "Mexico"},
        normalized_home_key="unitedstates",
        normalized_away_key="mexico",
    )
    service.record_unmatched(
        source_name="sporttery-public",
        entity_type="odds_event",
        external_key="2",
        payload={"homeTeamAllName": "USA", "awayTeamAllName": "Mexico"},
        normalized_home_key="unitedstates",
        normalized_away_key="mexico",
    )
    db_session.commit()

    groups = service.list_groups(limit=10)

    assert len(groups) == 1
    assert groups[0].total_records == 2
    assert groups[0].total_seen_count == 2
    assert groups[0].normalized_home_key == "unitedstates"
    assert groups[0].normalized_away_key == "mexico"


def test_sync_issue_groups_hide_ignored_rows_by_default(db_session) -> None:
    service = SyncIssueService(db_session)
    service.record_unmatched(
        source_name="sporttery-public",
        entity_type="odds_event",
        external_key="club-1",
        payload={"leagueAllName": "欧洲冠军联赛"},
        normalized_home_key="arsenal",
        normalized_away_key="atleticomadrid",
        resolution_status="ignored",
    )
    service.record_unmatched(
        source_name="sporttery-public",
        entity_type="odds_event",
        external_key="wc-1",
        payload={"leagueAllName": "世界杯"},
        normalized_home_key="unitedstates",
        normalized_away_key="mexico",
        resolution_status="open",
    )
    db_session.commit()

    open_groups = service.list_groups(limit=10)
    ignored_groups = service.list_groups(status="ignored", limit=10)

    assert len(open_groups) == 1
    assert open_groups[0].sample_external_key == "wc-1"
    assert len(ignored_groups) == 1
    assert ignored_groups[0].sample_external_key == "club-1"


def test_sync_issue_ignored_rows_do_not_reopen(db_session) -> None:
    service = SyncIssueService(db_session)
    service.record_unmatched(
        source_name="sporttery-public",
        entity_type="odds_event",
        external_key="club-2",
        payload={"leagueAllName": "欧洲冠军联赛"},
        normalized_home_key="arsenal",
        normalized_away_key="atleticomadrid",
        resolution_status="ignored",
    )
    db_session.commit()

    service.record_unmatched(
        source_name="sporttery-public",
        entity_type="odds_event",
        external_key="club-2",
        payload={"leagueAllName": "欧洲冠军联赛"},
        normalized_home_key="arsenal",
        normalized_away_key="atleticomadrid",
        resolution_status="open",
    )
    db_session.commit()

    ignored_groups = service.list_groups(status="ignored", limit=10)
    open_groups = service.list_groups(status="open", limit=10)

    assert len(ignored_groups) == 1
    assert ignored_groups[0].sample_external_key == "club-2"
    assert open_groups == []
