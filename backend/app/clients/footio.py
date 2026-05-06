from __future__ import annotations

from typing import Any

import httpx


class FootioClient:
    def __init__(self, api_key: str, base_url: str, timeout_seconds: int = 20) -> None:
        if not api_key:
            raise ValueError("FOOTIO_API_KEY is required")
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout_seconds,
            headers={
                "Authorization": f"Bearer {api_key}",
                "User-Agent": "Mozilla/5.0",
            },
        )

    def list_player_injuries(self, *, team_id: int | str | None = None, player_id: int | str | None = None) -> list[dict[str, Any]]:
        params: dict[str, int | str] = {}
        if team_id is not None:
            params["team_id"] = team_id
        if player_id is not None:
            params["player_id"] = player_id
        response = self._client.get("/player_injuries", params=params)
        response.raise_for_status()
        payload = response.json() or {}
        return payload.get("data") or payload.get("response") or []

    def list_player_market_values(self, *, player_id: int | str) -> list[dict[str, Any]]:
        response = self._client.get("/player_market_values", params={"player_id": player_id})
        response.raise_for_status()
        payload = response.json() or {}
        return payload.get("data") or payload.get("response") or []

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "FootioClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
