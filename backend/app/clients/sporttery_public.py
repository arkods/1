from __future__ import annotations

from typing import Any

import httpx


class SportteryPublicClient:
    def __init__(self, base_url: str, client_code: str = "3001", timeout_seconds: int = 20) -> None:
        self.client_code = client_code
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout_seconds,
            headers={
                "User-Agent": "Mozilla/5.0",
                "Referer": "https://www.sporttery.cn/",
            },
        )

    def get_match_calculator(self) -> list[dict[str, Any]]:
        response = self._client.get("/getMatchCalculatorV1.qry", params={"clientCode": self.client_code})
        response.raise_for_status()
        payload = response.json()
        rows: list[dict[str, Any]] = []
        for day in (payload.get("value") or {}).get("matchInfoList") or []:
            rows.extend(day.get("subMatchList") or [])
        return rows

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "SportteryPublicClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
