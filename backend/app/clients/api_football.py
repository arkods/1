from __future__ import annotations

from datetime import date
from typing import Any

import httpx


class ApiFootballClient:
    def __init__(self, api_key: str, base_url: str, timeout_seconds: int = 20) -> None:
        if not api_key:
            raise ValueError("API_FOOTBALL_API_KEY is required")
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout_seconds,
            headers={
                "x-apisports-key": api_key,
                "User-Agent": "Mozilla/5.0",
            },
        )

    def list_fixtures(self, *, date_from: date, date_to: date, timezone: str) -> list[dict[str, Any]]:
        response = self._client.get(
            "/fixtures",
            params={
                "from": date_from.isoformat(),
                "to": date_to.isoformat(),
                "timezone": timezone,
            },
        )
        response.raise_for_status()
        return (response.json() or {}).get("response") or []

    def get_fixture_lineups(self, fixture_id: int | str) -> list[dict[str, Any]]:
        response = self._client.get("/fixtures/lineups", params={"fixture": fixture_id})
        response.raise_for_status()
        return (response.json() or {}).get("response") or []

    def get_fixture_injuries(self, fixture_id: int | str) -> list[dict[str, Any]]:
        response = self._client.get("/injuries", params={"fixture": fixture_id})
        response.raise_for_status()
        return (response.json() or {}).get("response") or []

    def get_fixture_player_statistics(self, fixture_id: int | str) -> list[dict[str, Any]]:
        response = self._client.get("/fixtures/players", params={"fixture": fixture_id})
        response.raise_for_status()
        return (response.json() or {}).get("response") or []

    def list_team_injuries(
        self,
        *,
        team_id: int | str,
        league_id: int | str | None = None,
        season: int | str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, int | str] = {"team": team_id}
        if league_id is not None:
            params["league"] = league_id
        if season is not None:
            params["season"] = season
        response = self._client.get("/injuries", params=params)
        response.raise_for_status()
        return (response.json() or {}).get("response") or []

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "ApiFootballClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
