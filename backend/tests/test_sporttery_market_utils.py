from __future__ import annotations

from app.services.sporttery_market_utils import sporttery_market_entries


def test_sporttery_market_entries_expand_multiple_pools() -> None:
    row = {
        "had": {"h": "2.65", "d": "2.95", "a": "2.42", "updateDate": "2026-04-28", "updateTime": "18:34:07"},
        "hhad": {"h": "1.41", "d": "4.20", "a": "5.50", "goalLineValue": "+1.00", "updateDate": "2026-04-28", "updateTime": "18:34:50"},
        "ttg": {
            "s0": "8.50",
            "s1": "4.00",
            "s2": "3.05",
            "s3": "3.75",
            "s4": "6.60",
            "s5": "14.00",
            "s6": "25.00",
            "s7": "36.00",
            "updateDate": "2026-04-28",
            "updateTime": "09:38:08",
        },
        "crs": {
            "s01s00": "7.30",
            "s03s03": "70.00",
            "s1sh": "120.0",
            "s1sd": "300.0",
            "s1sa": "100.0",
            "updateDate": "2026-04-28",
            "updateTime": "15:38:16",
        },
        "hafu": {
            "hh": "4.70",
            "dd": "4.60",
            "aa": "3.80",
            "updateDate": "2026-04-28",
            "updateTime": "09:38:09",
        },
    }

    entries = sporttery_market_entries(row)
    selection_map = {(item.play_type, item.selection): item for item in entries}

    assert ("win_draw_loss", "home_win") in selection_map
    assert ("handicap_1x2", "home_win_1_0") in selection_map
    assert ("total_goals_exact", "goals_7_plus") in selection_map
    assert ("scoreline", "1:0") in selection_map
    assert ("scoreline", "home_other") in selection_map
    assert ("half_full_time", "home_home") in selection_map
