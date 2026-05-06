from __future__ import annotations

from decimal import Decimal

from app.services.recommendation_service import RecommendationService


def test_expected_value_and_fractional_kelly_cap(db_session) -> None:
    service = RecommendationService(db_session)

    expected_value = service._expected_value(Decimal("0.55"), Decimal("2.10"))
    stake_ratio = service._fractional_kelly(Decimal("0.55"), Decimal("2.10"))

    assert expected_value == Decimal("0.1550")
    assert stake_ratio == Decimal("0.02")
