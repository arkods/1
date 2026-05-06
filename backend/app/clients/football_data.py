from __future__ import annotations

from datetime import date
from typing import Any

import httpx


class FootballDataClient:
    def __init__(self, api_key: str, base_url: str, timeout_seconds: int = 20) -> None:
        if not api_key:
            raise ValueError("FOOTBALL_DATA_API_KEY is required")
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"X-Auth-Token": api_key},
            timeout=timeout_seconds,
        )

    def get_competition(self, competition_code: str) -> dict[str, Any]:
        response = self._client.get(f"/competitions/{competition_code}")
        response.raise_for_status()
        return response.json()

    def list_competition_matches(
        self,
        competition_code: str,
        date_from: date,
        date_to: date,
    ) -> list[dict[str, Any]]:
        response = self._client.get(
            f"/competitions/{competition_code}/matches",
            params={
                "dateFrom": date_from.isoformat(),
                "dateTo": date_to.isoformat(),
            },
        )
        response.raise_for_status()
        payload = response.json()
        return payload.get("matches", [])

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "FootballDataClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
