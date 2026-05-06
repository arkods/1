from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any


CHINA_TZ = timezone(timedelta(hours=8))


@dataclass(frozen=True)
class SportteryMarketEntry:
    play_type: str
    selection: str
    price: Decimal
    line_value: Decimal | None
    updated_at: datetime | None
    pool_code: str
    payload: dict[str, Any]


def sporttery_market_entries(row: dict[str, Any]) -> list[SportteryMarketEntry]:
    entries: list[SportteryMarketEntry] = []
    entries.extend(_had_entries(_pool_payload(row, "had", "HAD")))
    entries.extend(_hhad_entries(_pool_payload(row, "hhad", "HHAD")))
    entries.extend(_ttg_entries(_pool_payload(row, "ttg", "TTG")))
    entries.extend(_crs_entries(_pool_payload(row, "crs", "CRS")))
    entries.extend(_hafu_entries(_pool_payload(row, "hafu", "HAFU")))
    return entries


def sporttery_line_slug(line_value: Decimal | None) -> str:
    if line_value is None:
        return "na"
    text = f"{line_value:.1f}".replace("-", "m").replace(".", "_")
    return text.replace("+", "p")


def _pool_payload(row: dict[str, Any], top_level_key: str, pool_code: str) -> dict[str, Any]:
    payload = row.get(top_level_key) or {}
    if any(value not in ("", None) for key, value in payload.items() if key not in {"goalLine", "goalLineValue", "updateDate", "updateTime", "id"}):
        return payload
    latest: dict[str, Any] | None = None
    latest_at: datetime | None = None
    for item in row.get("oddsList") or []:
        if (item.get("poolCode") or "").upper() != pool_code:
            continue
        updated_at = _parse_updated_at(item)
        if latest is None or (updated_at and (latest_at is None or updated_at > latest_at)):
            latest = item
            latest_at = updated_at
    return latest or {}


def _had_entries(payload: dict[str, Any]) -> list[SportteryMarketEntry]:
    return _three_way_entries(payload, "win_draw_loss", None, "HAD")


def _hhad_entries(payload: dict[str, Any]) -> list[SportteryMarketEntry]:
    line_value = _decimal_or_none(payload.get("goalLineValue") or payload.get("goalLine"))
    line_slug = sporttery_line_slug(line_value)
    return _three_way_entries(
        payload,
        "handicap_1x2",
        {
            "h": f"home_win_{line_slug}",
            "d": f"draw_{line_slug}",
            "a": f"away_win_{line_slug}",
        },
        "HHAD",
        line_value=line_value,
    )


def _ttg_entries(payload: dict[str, Any]) -> list[SportteryMarketEntry]:
    updated_at = _parse_updated_at(payload)
    entries: list[SportteryMarketEntry] = []
    for index in range(0, 8):
        key = f"s{index}"
        value = payload.get(key)
        if value in (None, ""):
            continue
        selection = f"goals_{index}" if index < 7 else "goals_7_plus"
        entries.append(
            SportteryMarketEntry(
                play_type="total_goals_exact",
                selection=selection,
                price=Decimal(str(value)),
                line_value=Decimal(index) if index < 7 else Decimal("7"),
                updated_at=updated_at,
                pool_code="TTG",
                payload=payload,
            )
        )
    return entries


def _crs_entries(payload: dict[str, Any]) -> list[SportteryMarketEntry]:
    updated_at = _parse_updated_at(payload)
    entries: list[SportteryMarketEntry] = []
    for key, value in payload.items():
        if not key.startswith("s") or key.endswith("f") or key in {"goalLine", "goalLineValue"}:
            continue
        if value in (None, ""):
            continue
        selection = _crs_selection(key)
        if selection is None:
            continue
        entries.append(
            SportteryMarketEntry(
                play_type="scoreline",
                selection=selection,
                price=Decimal(str(value)),
                line_value=None,
                updated_at=updated_at,
                pool_code="CRS",
                payload=payload,
            )
        )
    return entries


def _hafu_entries(payload: dict[str, Any]) -> list[SportteryMarketEntry]:
    updated_at = _parse_updated_at(payload)
    mapping = {
        "hh": "home_home",
        "hd": "home_draw",
        "ha": "home_away",
        "dh": "draw_home",
        "dd": "draw_draw",
        "da": "draw_away",
        "ah": "away_home",
        "ad": "away_draw",
        "aa": "away_away",
    }
    entries: list[SportteryMarketEntry] = []
    for key, selection in mapping.items():
        value = payload.get(key)
        if value in (None, ""):
            continue
        entries.append(
            SportteryMarketEntry(
                play_type="half_full_time",
                selection=selection,
                price=Decimal(str(value)),
                line_value=None,
                updated_at=updated_at,
                pool_code="HAFU",
                payload=payload,
            )
        )
    return entries


def _three_way_entries(
    payload: dict[str, Any],
    play_type: str,
    selection_mapping: dict[str, str] | None,
    pool_code: str,
    *,
    line_value: Decimal | None = None,
) -> list[SportteryMarketEntry]:
    updated_at = _parse_updated_at(payload)
    mapping = selection_mapping or {
        "h": "home_win",
        "d": "draw",
        "a": "away_win",
    }
    entries: list[SportteryMarketEntry] = []
    for key, selection in mapping.items():
        value = payload.get(key)
        if value in (None, ""):
            continue
        entries.append(
            SportteryMarketEntry(
                play_type=play_type,
                selection=selection,
                price=Decimal(str(value)),
                line_value=line_value,
                updated_at=updated_at,
                pool_code=pool_code,
                payload=payload,
            )
        )
    return entries


def _crs_selection(key: str) -> str | None:
    if key == "s1sh":
        return "home_other"
    if key == "s1sd":
        return "draw_other"
    if key == "s1sa":
        return "away_other"
    if len(key) == 6 and key.startswith("s") and key[3] == "s":
        try:
            home = int(key[1:3])
            away = int(key[4:6])
        except ValueError:
            return None
        return f"{home}:{away}"
    return None


def _parse_updated_at(payload: dict[str, Any]) -> datetime | None:
    update_date = payload.get("updateDate")
    update_time = payload.get("updateTime")
    if not update_date or not update_time:
        return None
    try:
        local_dt = datetime.fromisoformat(f"{update_date}T{update_time}").replace(tzinfo=CHINA_TZ)
    except ValueError:
        return None
    return local_dt.astimezone(timezone.utc)


def _decimal_or_none(value: str | int | float | Decimal | None) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None
