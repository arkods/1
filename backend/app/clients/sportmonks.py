from __future__ import annotations

from typing import Any

import httpx


class SportmonksClient:
    def __init__(self, api_token: str, base_url: str, timeout_seconds: int = 20) -> None:
        if not api_token:
            raise ValueError("SPORTMONKS_API_TOKEN is required")
        self._api_token = api_token
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout_seconds,
            headers={"User-Agent": "Mozilla/5.0"},
        )

    def list_fixtures_by_date_range(self, *, date_from: str, date_to: str, includes: str = "") -> list[dict[str, Any]]:
        params = {
            "api_token": self._api_token,
            "filters": f"fixtureDateBetween:{date_from},{date_to}",
        }
        if includes:
            params["include"] = includes
        response = self._client.get("/fixtures", params=params)
        response.raise_for_status()
        return (response.json() or {}).get("data") or []

    def get_fixture(self, fixture_id: int | str, *, includes: str = "") -> dict[str, Any]:
        params = {"api_token": self._api_token}
        if includes:
            params["include"] = includes
        response = self._client.get(f"/fixtures/{fixture_id}", params=params)
        response.raise_for_status()
        return (response.json() or {}).get("data") or {}

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "SportmonksClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
