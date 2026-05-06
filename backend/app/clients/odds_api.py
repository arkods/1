from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx


class OddsApiClient:
    def __init__(self, api_key: str, base_url: str, timeout_seconds: int = 20) -> None:
        if not api_key:
            raise ValueError("ODDS_API_KEY is required")
        self._api_key = api_key
        self._client = httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout_seconds)

    def list_odds(
        self,
        sport_key: str,
        regions: str,
        markets: str,
        commence_time_from: datetime | None = None,
        commence_time_to: datetime | None = None,
        bookmakers: str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, str] = {
            "apiKey": self._api_key,
            "regions": regions,
            "markets": markets,
            "oddsFormat": "decimal",
            "dateFormat": "iso",
        }
        if commence_time_from:
            params["commenceTimeFrom"] = commence_time_from.isoformat().replace("+00:00", "Z")
        if commence_time_to:
            params["commenceTimeTo"] = commence_time_to.isoformat().replace("+00:00", "Z")
        if bookmakers:
            params["bookmakers"] = bookmakers

        response = self._client.get(f"/sports/{sport_key}/odds", params=params)
        response.raise_for_status()
        return response.json()

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "OddsApiClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
