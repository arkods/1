from __future__ import annotations

from app.core.config import Settings
from app.services.sync.open_data_history_import_service import OpenDataHistoryImportService


def test_parse_openfootball_cup_extracts_matches(db_session) -> None:
    service = OpenDataHistoryImportService(db_session, Settings())
    content = """
= World Cup 2022

▪ Group A
Sun Nov 20
  19:00 Qatar 0-2 Ecuador @ Al Bayt Stadium, Al Khor
Mon Nov 21
  19:00 Senegal 0-2 Netherlands @ Al Thumama Stadium, Doha
"""

    items = service._parse_openfootball_cup(content, 2022)

    assert len(items) == 2
    assert items[0]["stage"] == "group"
    assert items[0]["group_name"] == "Group A"
    assert items[0]["home_team_name"] == "Qatar"
    assert items[0]["away_team_name"] == "Ecuador"
    assert items[0]["home_score_ft"] == 0
    assert items[0]["away_score_ft"] == 2


def test_parse_fjelstul_kickoff_handles_basic_row(db_session) -> None:
    service = OpenDataHistoryImportService(db_session, Settings())

    kickoff = service._parse_fjelstul_kickoff("1930-07-13", "15:00")

    assert kickoff is not None
    assert kickoff.year == 1930
    assert kickoff.hour == 15
