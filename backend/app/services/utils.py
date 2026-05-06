from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from decimal import Decimal
from typing import Iterable


MOJIBAKE_TOKENS = ("脙", "鑴", "鑺", "閳", "Ã", "Â")


def parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def clean_text(value: str | None) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    # Public football feeds occasionally surface mojibake such as T脙录rkiye or T鑴欏綍rkiye.
    if any(token in text for token in MOJIBAKE_TOKENS):
        try:
            repaired = text.encode("latin-1").decode("utf-8")
            if repaired:
                text = repaired
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return unicodedata.normalize("NFKC", text).strip()


def ascii_fold(value: str | None) -> str:
    text = clean_text(value)
    if not text:
        return ""
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(char for char in normalized if not unicodedata.combining(char))


def normalize_team_name(value: str) -> str:
    normalized = ascii_fold(value).lower()
    return "".join(char for char in normalized if char.isalnum())


def outcome_name_to_slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_fold(value).lower()).strip("_")
    return slug or "unknown"


def decimal_average(values: Iterable[Decimal]) -> Decimal | None:
    items = list(values)
    if not items:
        return None
    return sum(items) / Decimal(len(items))


def build_team_alias_keys(*values: str | None) -> set[str]:
    return {normalize_team_name(value) for value in values if value and normalize_team_name(value)}
