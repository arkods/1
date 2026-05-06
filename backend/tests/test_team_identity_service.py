from __future__ import annotations

from sqlalchemy import select

from app.db.models import Team, TeamAlias
from app.services.team_identity_service import TeamIdentityService


def test_team_identity_merges_cross_source_aliases(db_session) -> None:
    service = TeamIdentityService(db_session)

    team_a, created_a = service.resolve_team(
        source_name="espn",
        external_id="100",
        display_name="T\u00c3\u00bcrkiye",
        short_name="Turkiye",
        fifa_code="TUR",
    )
    team_b, created_b = service.resolve_team(
        source_name="football-data",
        external_id="200",
        display_name="T\u00fcrkiye",
        short_name="Turkey",
        fifa_code="TUR",
    )
    db_session.commit()

    teams = db_session.scalars(select(Team)).all()
    aliases = db_session.scalars(select(TeamAlias).where(TeamAlias.team_id == team_a.id)).all()

    assert created_a is True
    assert created_b is False
    assert team_a.id == team_b.id
    assert len(teams) == 1
    assert team_a.name == "T\u00fcrkiye"
    assert any(alias.alias_source == "espn:external_id" and alias.alias_key == "100" for alias in aliases)
    assert any(alias.alias_source == "football-data:external_id" and alias.alias_key == "200" for alias in aliases)


def test_team_identity_suggests_closest_team(db_session) -> None:
    service = TeamIdentityService(db_session)
    argentina, _ = service.resolve_team(
        source_name="seed",
        external_id="1",
        display_name="Argentina",
        short_name="ARG",
        fifa_code="ARG",
    )
    service.resolve_team(
        source_name="seed",
        external_id="2",
        display_name="Australia",
        short_name="AUS",
        fifa_code="AUS",
    )
    db_session.commit()

    suggestions = service.suggest_teams("Argentin")

    assert suggestions
    assert suggestions[0].team_id == argentina.id
    assert suggestions[0].match_score > 0.8


def test_team_identity_matches_variant_family_without_fifa_code(db_session) -> None:
    service = TeamIdentityService(db_session)
    team_a, created_a = service.resolve_team(
        source_name="seed",
        external_id="irn-1",
        display_name="Iran",
        short_name=None,
        fifa_code=None,
    )
    team_b, created_b = service.resolve_team(
        source_name="api-football",
        external_id="irn-2",
        display_name="IR Iran",
        short_name=None,
        fifa_code=None,
    )

    assert created_a is True
    assert created_b is False
    assert team_a.id == team_b.id


def test_team_identity_supports_chinese_variant_suggestions(db_session) -> None:
    service = TeamIdentityService(db_session)
    usa, _ = service.resolve_team(
        source_name="seed",
        external_id="usa-1",
        display_name="United States",
        short_name="USA",
        fifa_code="USA",
    )
    db_session.commit()

    suggestions = service.suggest_teams("美国")

    assert suggestions
    assert suggestions[0].team_id == usa.id
    assert suggestions[0].match_score == 1.0
