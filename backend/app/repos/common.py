from __future__ import annotations

from decimal import Decimal


def decimal_to_float(value: Decimal | None) -> float | None:
    if value is None:
        return None
    return float(value)


def build_tournament_slug(competition_code: str | None, season_label: str) -> str:
    code = competition_code or "competition"
    return f"{code}-{season_label}".lower()
