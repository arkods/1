from __future__ import annotations

from datetime import date

from sqlalchemy import select

from app.core.config import Settings
from app.db.models import Match
from app.services.sync.football_data_sync_service import FootballDataSyncService


class _EspnClientWithSummaryFailure:
    def __init__(self, *args, **kwargs) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def list_scoreboard_events(self, league_slug: str, date_from: date, date_to: date) -> dict:
        return {
            "leagues": [
                {
                    "id": "1",
                    "slug": league_slug,
                    "name": "FIFA World Cup",
                    "abbreviation": "WC",
                    "season": {
                        "year": 2026,
                        "startDate": "2026-06-11",
                        "endDate": "2026-07-19",
                    },
                }
            ],
            "events": [
                {
                    "id": "9001",
                    "date": "2026-06-12T18:00:00Z",
                    "season": {"slug": "group-stage"},
                    "competitions": [
                        {
                            "status": {"type": {"state": "pre", "detail": "Scheduled"}},
                            "venue": {"fullName": "Demo Stadium", "address": {"city": "Miami", "country": "United States"}},
                            "competitors": [
                                {
                                    "homeAway": "home",
                                    "score": "0",
                                    "team": {
                                        "id": "101",
                                        "displayName": "United States",
                                        "name": "United States",
                                        "shortDisplayName": "USA",
                                        "abbreviation": "USA",
                                    },
                                },
                                {
                                    "homeAway": "away",
                                    "score": "0",
                                    "team": {
                                        "id": "102",
                                        "displayName": "Mexico",
                                        "name": "Mexico",
                                        "shortDisplayName": "MEX",
                                        "abbreviation": "MEX",
                                    },
                                },
                            ],
                        }
                    ],
                }
            ],
        }

    def get_event_summary(self, league_slug: str, event_id: str | int) -> dict:
        raise RuntimeError("summary disconnected")


def test_sync_espn_leagues_continues_when_summary_fails(db_session, monkeypatch) -> None:
    monkeypatch.setattr(
        "app.services.sync.football_data_sync_service.EspnPublicClient",
        _EspnClientWithSummaryFailure,
    )
    settings = Settings()
    service = FootballDataSyncService(db_session, settings)

    summary = service.sync_espn_leagues(
        date_from=date(2026, 6, 1),
        date_to=date(2026, 6, 20),
        league_slugs=["fifa.world"],
        restrict_world_cup_window=False,
    )

    match = db_session.scalars(select(Match)).first()

    assert summary.leagues_seen == 1
    assert summary.leagues_failed == 0
    assert summary.events_seen == 1
    assert summary.summary_failures == 1
    assert summary.event_failures == 0
    assert summary.matches_created == 1
    assert match is not None
    assert match.group_name is None
