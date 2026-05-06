-- PostgreSQL schema for the World Cup betting decision MVP.
-- Scope:
-- - Pre-match prediction only
-- - 90-minute result markets first
-- - Manual order placement, no broker automation
--
-- Suggested PostgreSQL version: 15+

BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE SCHEMA IF NOT EXISTS app;

SET search_path TO app, public;

CREATE TABLE teams (
    id                  BIGSERIAL PRIMARY KEY,
    external_source     TEXT NOT NULL DEFAULT 'internal',
    external_id         TEXT,
    name                TEXT NOT NULL,
    short_name          TEXT,
    fifa_code           CHAR(3) UNIQUE,
    confederation       TEXT,
    is_host             BOOLEAN NOT NULL DEFAULT FALSE,
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_teams_name ON teams (name);

CREATE TABLE competitions (
    id                  BIGSERIAL PRIMARY KEY,
    external_source     TEXT NOT NULL DEFAULT 'internal',
    external_id         TEXT,
    code                TEXT UNIQUE,
    name                TEXT NOT NULL,
    competition_type    TEXT NOT NULL,
    gender              TEXT NOT NULL DEFAULT 'men',
    country             TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_competitions_type
        CHECK (competition_type IN ('world_cup', 'continental', 'qualifier', 'friendly', 'nations_league', 'other')),
    CONSTRAINT chk_competitions_gender
        CHECK (gender IN ('men', 'women', 'mixed'))
);

CREATE TABLE competition_editions (
    id                  BIGSERIAL PRIMARY KEY,
    competition_id      BIGINT NOT NULL REFERENCES competitions (id),
    season_label        TEXT NOT NULL,
    start_date          DATE,
    end_date            DATE,
    host_country        TEXT,
    format_name         TEXT,
    metadata_json       JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (competition_id, season_label)
);

CREATE TABLE matches (
    id                  BIGSERIAL PRIMARY KEY,
    edition_id          BIGINT NOT NULL REFERENCES competition_editions (id),
    external_source     TEXT NOT NULL DEFAULT 'internal',
    external_id         TEXT,
    stage               TEXT NOT NULL,
    group_name          TEXT,
    matchday            INTEGER,
    kickoff_at          TIMESTAMPTZ NOT NULL,
    venue_name          TEXT,
    venue_city          TEXT,
    venue_country       TEXT,
    home_team_id        BIGINT NOT NULL REFERENCES teams (id),
    away_team_id        BIGINT NOT NULL REFERENCES teams (id),
    status              TEXT NOT NULL DEFAULT 'scheduled',
    is_neutral_site     BOOLEAN NOT NULL DEFAULT TRUE,
    home_score_ft       SMALLINT,
    away_score_ft       SMALLINT,
    home_score_et       SMALLINT,
    away_score_et       SMALLINT,
    home_penalties      SMALLINT,
    away_penalties      SMALLINT,
    result_notes        TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_matches_status
        CHECK (status IN ('scheduled', 'live', 'finished', 'postponed', 'cancelled')),
    CONSTRAINT chk_matches_scores_non_negative
        CHECK (
            (home_score_ft IS NULL OR home_score_ft >= 0) AND
            (away_score_ft IS NULL OR away_score_ft >= 0) AND
            (home_score_et IS NULL OR home_score_et >= 0) AND
            (away_score_et IS NULL OR away_score_et >= 0) AND
            (home_penalties IS NULL OR home_penalties >= 0) AND
            (away_penalties IS NULL OR away_penalties >= 0)
        ),
    CONSTRAINT chk_matches_distinct_teams CHECK (home_team_id <> away_team_id)
);

CREATE UNIQUE INDEX uq_matches_external ON matches (external_source, external_id)
    WHERE external_id IS NOT NULL;
CREATE INDEX idx_matches_kickoff_at ON matches (kickoff_at);
CREATE INDEX idx_matches_edition_stage ON matches (edition_id, stage, group_name);
CREATE INDEX idx_matches_home_team ON matches (home_team_id, kickoff_at DESC);
CREATE INDEX idx_matches_away_team ON matches (away_team_id, kickoff_at DESC);

CREATE TABLE match_events (
    id                  BIGSERIAL PRIMARY KEY,
    match_id            BIGINT NOT NULL REFERENCES matches (id) ON DELETE CASCADE,
    external_source     TEXT NOT NULL DEFAULT 'internal',
    external_event_id   TEXT,
    minute              SMALLINT NOT NULL,
    second              SMALLINT,
    period              TEXT NOT NULL DEFAULT 'regular',
    team_id             BIGINT REFERENCES teams (id),
    player_name         TEXT,
    event_type          TEXT NOT NULL,
    outcome             TEXT,
    xg                  NUMERIC(6,4),
    payload_json        JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_match_events_minute CHECK (minute >= 0),
    CONSTRAINT chk_match_events_second CHECK (second IS NULL OR second BETWEEN 0 AND 59),
    CONSTRAINT chk_match_events_period CHECK (period IN ('regular', 'stoppage', 'extra_time', 'penalty_shootout'))
);

CREATE INDEX idx_match_events_match ON match_events (match_id, minute, second);
CREATE UNIQUE INDEX uq_match_events_external ON match_events (external_source, external_event_id)
    WHERE external_event_id IS NOT NULL;

CREATE TABLE team_rankings_fifa (
    id                  BIGSERIAL PRIMARY KEY,
    team_id             BIGINT NOT NULL REFERENCES teams (id),
    ranking_date        DATE NOT NULL,
    rank_position       INTEGER NOT NULL,
    ranking_points      NUMERIC(10,3) NOT NULL,
    movement            INTEGER,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (team_id, ranking_date)
);

CREATE INDEX idx_team_rankings_fifa_date ON team_rankings_fifa (ranking_date DESC, rank_position);

CREATE TABLE team_ratings_internal (
    id                  BIGSERIAL PRIMARY KEY,
    team_id             BIGINT NOT NULL REFERENCES teams (id),
    rating_date         DATE NOT NULL,
    model_name          TEXT NOT NULL,
    overall_rating      NUMERIC(8,3) NOT NULL,
    attack_rating       NUMERIC(8,3),
    defense_rating      NUMERIC(8,3),
    form_rating         NUMERIC(8,3),
    rating_deviation    NUMERIC(8,3),
    metadata_json       JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (team_id, rating_date, model_name)
);

CREATE INDEX idx_team_ratings_internal_lookup ON team_ratings_internal (team_id, model_name, rating_date DESC);

CREATE TABLE squad_snapshots (
    id                  BIGSERIAL PRIMARY KEY,
    match_id            BIGINT NOT NULL REFERENCES matches (id) ON DELETE CASCADE,
    team_id             BIGINT NOT NULL REFERENCES teams (id),
    captured_at         TIMESTAMPTZ NOT NULL,
    source              TEXT NOT NULL,
    expected_lineup_json JSONB NOT NULL DEFAULT '[]'::JSONB,
    bench_json          JSONB NOT NULL DEFAULT '[]'::JSONB,
    formation           TEXT,
    confidence_score    NUMERIC(4,3),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_squad_snapshots_match_team ON squad_snapshots (match_id, team_id, captured_at DESC);

CREATE TABLE injury_notes (
    id                  BIGSERIAL PRIMARY KEY,
    team_id             BIGINT NOT NULL REFERENCES teams (id),
    player_name         TEXT NOT NULL,
    player_external_id  TEXT,
    status              TEXT NOT NULL,
    expected_return_at  DATE,
    severity            TEXT,
    source              TEXT NOT NULL,
    note_text           TEXT,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_injury_status CHECK (status IN ('fit', 'doubtful', 'injured', 'suspended', 'out'))
);

CREATE INDEX idx_injury_notes_team_status ON injury_notes (team_id, status, updated_at DESC);

CREATE TABLE feature_snapshots (
    id                  BIGSERIAL PRIMARY KEY,
    match_id            BIGINT NOT NULL REFERENCES matches (id) ON DELETE CASCADE,
    feature_set_name    TEXT NOT NULL,
    feature_version     TEXT NOT NULL,
    generated_at        TIMESTAMPTZ NOT NULL,
    home_features_json  JSONB NOT NULL DEFAULT '{}'::JSONB,
    away_features_json  JSONB NOT NULL DEFAULT '{}'::JSONB,
    diff_features_json  JSONB NOT NULL DEFAULT '{}'::JSONB,
    metadata_json       JSONB NOT NULL DEFAULT '{}'::JSONB,
    UNIQUE (match_id, feature_set_name, feature_version, generated_at)
);

CREATE INDEX idx_feature_snapshots_match ON feature_snapshots (match_id, generated_at DESC);

CREATE TABLE model_versions (
    id                  BIGSERIAL PRIMARY KEY,
    model_name          TEXT NOT NULL,
    version             TEXT NOT NULL,
    task_type           TEXT NOT NULL,
    trained_at          TIMESTAMPTZ NOT NULL,
    training_window_start DATE,
    training_window_end DATE,
    metrics_json        JSONB NOT NULL DEFAULT '{}'::JSONB,
    artifact_uri        TEXT,
    is_active           BOOLEAN NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (model_name, version),
    CONSTRAINT chk_model_versions_task CHECK (task_type IN ('rating', 'scoreline', 'market_probability', 'simulation'))
);

CREATE INDEX idx_model_versions_active ON model_versions (model_name, is_active);

CREATE TABLE predictions (
    id                  BIGSERIAL PRIMARY KEY,
    match_id            BIGINT NOT NULL REFERENCES matches (id) ON DELETE CASCADE,
    model_version_id    BIGINT NOT NULL REFERENCES model_versions (id),
    prediction_scope    TEXT NOT NULL DEFAULT 'pre_match',
    predicted_at        TIMESTAMPTZ NOT NULL,
    home_expected_goals NUMERIC(6,3),
    away_expected_goals NUMERIC(6,3),
    home_win_prob       NUMERIC(6,5) NOT NULL,
    draw_prob           NUMERIC(6,5) NOT NULL,
    away_win_prob       NUMERIC(6,5) NOT NULL,
    home_qualify_prob   NUMERIC(6,5),
    away_qualify_prob   NUMERIC(6,5),
    score_matrix_json   JSONB NOT NULL DEFAULT '{}'::JSONB,
    top_scorelines_json JSONB NOT NULL DEFAULT '[]'::JSONB,
    explanations_json   JSONB NOT NULL DEFAULT '[]'::JSONB,
    calibration_version TEXT,
    is_current          BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_predictions_scope CHECK (prediction_scope IN ('pre_match', 'closing_line', 'manual_override')),
    CONSTRAINT chk_predictions_probabilities CHECK (
        home_win_prob BETWEEN 0 AND 1 AND
        draw_prob BETWEEN 0 AND 1 AND
        away_win_prob BETWEEN 0 AND 1 AND
        ABS((home_win_prob + draw_prob + away_win_prob) - 1.0) < 0.02
    )
);

CREATE INDEX idx_predictions_match_current ON predictions (match_id, is_current, predicted_at DESC);
CREATE INDEX idx_predictions_model ON predictions (model_version_id, predicted_at DESC);

CREATE TABLE prediction_markets (
    id                  BIGSERIAL PRIMARY KEY,
    prediction_id       BIGINT NOT NULL REFERENCES predictions (id) ON DELETE CASCADE,
    play_type           TEXT NOT NULL,
    selection           TEXT NOT NULL,
    model_probability   NUMERIC(8,6) NOT NULL,
    fair_odds           NUMERIC(10,4),
    probability_source  TEXT NOT NULL DEFAULT 'derived',
    metadata_json       JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (prediction_id, play_type, selection),
    CONSTRAINT chk_prediction_markets_prob CHECK (model_probability BETWEEN 0 AND 1)
);

CREATE INDEX idx_prediction_markets_play_type ON prediction_markets (play_type, selection);

CREATE TABLE odds_snapshots (
    id                  BIGSERIAL PRIMARY KEY,
    match_id            BIGINT NOT NULL REFERENCES matches (id) ON DELETE CASCADE,
    captured_at         TIMESTAMPTZ NOT NULL,
    provider            TEXT NOT NULL,
    market_type         TEXT NOT NULL,
    selection           TEXT NOT NULL,
    line_value          NUMERIC(8,3),
    odds_decimal        NUMERIC(10,4) NOT NULL,
    is_closing_line     BOOLEAN NOT NULL DEFAULT FALSE,
    payload_json        JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_odds_decimal CHECK (odds_decimal > 1.0)
);

CREATE INDEX idx_odds_snapshots_lookup ON odds_snapshots (match_id, provider, market_type, captured_at DESC);
CREATE INDEX idx_odds_snapshots_closing_line ON odds_snapshots (match_id, is_closing_line);

CREATE TABLE payout_snapshots (
    id                  BIGSERIAL PRIMARY KEY,
    match_id            BIGINT NOT NULL REFERENCES matches (id) ON DELETE CASCADE,
    captured_at         TIMESTAMPTZ NOT NULL,
    operator_name       TEXT NOT NULL DEFAULT 'sporttery',
    play_type           TEXT NOT NULL,
    selection           TEXT NOT NULL,
    payout_value        NUMERIC(10,4) NOT NULL,
    is_floating         BOOLEAN NOT NULL DEFAULT FALSE,
    sale_cutoff_at      TIMESTAMPTZ,
    payload_json        JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_payout_value CHECK (payout_value > 0)
);

CREATE INDEX idx_payout_snapshots_lookup ON payout_snapshots (match_id, play_type, captured_at DESC);

CREATE TABLE recommendation_runs (
    id                  BIGSERIAL PRIMARY KEY,
    run_label           TEXT NOT NULL,
    prediction_id       BIGINT NOT NULL REFERENCES predictions (id) ON DELETE CASCADE,
    bankroll_snapshot   NUMERIC(14,2) NOT NULL,
    config_json         JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE bet_recommendations (
    id                  BIGSERIAL PRIMARY KEY,
    run_id              BIGINT NOT NULL REFERENCES recommendation_runs (id) ON DELETE CASCADE,
    match_id            BIGINT NOT NULL REFERENCES matches (id) ON DELETE CASCADE,
    prediction_market_id BIGINT NOT NULL REFERENCES prediction_markets (id) ON DELETE CASCADE,
    payout_snapshot_id  BIGINT REFERENCES payout_snapshots (id),
    odds_snapshot_id    BIGINT REFERENCES odds_snapshots (id),
    model_probability   NUMERIC(8,6) NOT NULL,
    implied_probability NUMERIC(8,6),
    edge                NUMERIC(8,6) NOT NULL,
    expected_value      NUMERIC(10,6) NOT NULL,
    stake_ratio         NUMERIC(8,6) NOT NULL,
    suggested_stake     NUMERIC(14,2),
    confidence_band     TEXT NOT NULL,
    risk_level          TEXT NOT NULL,
    rationale_json      JSONB NOT NULL DEFAULT '[]'::JSONB,
    is_blocked          BOOLEAN NOT NULL DEFAULT FALSE,
    block_reason        TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_bet_recommendations_band CHECK (confidence_band IN ('low', 'medium', 'high')),
    CONSTRAINT chk_bet_recommendations_risk CHECK (risk_level IN ('low', 'medium', 'high')),
    CONSTRAINT chk_bet_recommendations_stake CHECK (stake_ratio >= 0)
);

CREATE INDEX idx_bet_recommendations_match ON bet_recommendations (match_id, created_at DESC);
CREATE INDEX idx_bet_recommendations_run ON bet_recommendations (run_id);

CREATE TABLE bankroll_ledger (
    id                  BIGSERIAL PRIMARY KEY,
    txn_time            TIMESTAMPTZ NOT NULL,
    txn_type            TEXT NOT NULL,
    amount              NUMERIC(14,2) NOT NULL,
    balance_after       NUMERIC(14,2) NOT NULL,
    currency_code       CHAR(3) NOT NULL DEFAULT 'CNY',
    reference_type      TEXT,
    reference_id        BIGINT,
    note_text           TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_bankroll_ledger_txn CHECK (txn_type IN ('deposit', 'withdrawal', 'bet_stake', 'bet_return', 'manual_adjustment'))
);

CREATE INDEX idx_bankroll_ledger_time ON bankroll_ledger (txn_time DESC);

CREATE TABLE bet_tickets (
    id                  BIGSERIAL PRIMARY KEY,
    placed_at           TIMESTAMPTZ,
    source              TEXT NOT NULL DEFAULT 'manual',
    ticket_type         TEXT NOT NULL DEFAULT 'single',
    status              TEXT NOT NULL DEFAULT 'draft',
    total_stake         NUMERIC(14,2) NOT NULL DEFAULT 0,
    expected_value      NUMERIC(14,2),
    expected_roi        NUMERIC(8,4),
    result_pnl          NUMERIC(14,2),
    notes_json          JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_bet_tickets_type CHECK (ticket_type IN ('single', 'parlay')),
    CONSTRAINT chk_bet_tickets_status CHECK (status IN ('draft', 'placed', 'settled', 'cancelled'))
);

CREATE TABLE bet_ticket_items (
    id                  BIGSERIAL PRIMARY KEY,
    ticket_id           BIGINT NOT NULL REFERENCES bet_tickets (id) ON DELETE CASCADE,
    recommendation_id   BIGINT NOT NULL REFERENCES bet_recommendations (id),
    match_id            BIGINT NOT NULL REFERENCES matches (id),
    play_type           TEXT NOT NULL,
    selection           TEXT NOT NULL,
    line_value          NUMERIC(8,3),
    odds_taken          NUMERIC(10,4),
    payout_taken        NUMERIC(10,4),
    stake_amount        NUMERIC(14,2) NOT NULL,
    result_status       TEXT NOT NULL DEFAULT 'pending',
    result_pnl          NUMERIC(14,2),
    settled_at          TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_bet_ticket_items_status CHECK (result_status IN ('pending', 'won', 'lost', 'void'))
);

CREATE INDEX idx_bet_ticket_items_ticket ON bet_ticket_items (ticket_id);
CREATE INDEX idx_bet_ticket_items_match ON bet_ticket_items (match_id);

CREATE TABLE simulation_runs (
    id                  BIGSERIAL PRIMARY KEY,
    edition_id          BIGINT NOT NULL REFERENCES competition_editions (id),
    model_version_id    BIGINT NOT NULL REFERENCES model_versions (id),
    run_at              TIMESTAMPTZ NOT NULL,
    iterations          INTEGER NOT NULL,
    config_json         JSONB NOT NULL DEFAULT '{}'::JSONB,
    summary_json        JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_simulation_runs_iterations CHECK (iterations > 0)
);

CREATE INDEX idx_simulation_runs_edition ON simulation_runs (edition_id, run_at DESC);

CREATE TABLE simulation_team_results (
    id                  BIGSERIAL PRIMARY KEY,
    simulation_run_id   BIGINT NOT NULL REFERENCES simulation_runs (id) ON DELETE CASCADE,
    team_id             BIGINT NOT NULL REFERENCES teams (id),
    group_finish_probs_json JSONB NOT NULL DEFAULT '{}'::JSONB,
    advance_group_prob  NUMERIC(8,6),
    round_of_32_prob    NUMERIC(8,6),
    round_of_16_prob    NUMERIC(8,6),
    quarterfinal_prob   NUMERIC(8,6),
    semifinal_prob      NUMERIC(8,6),
    final_prob          NUMERIC(8,6),
    champion_prob       NUMERIC(8,6),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (simulation_run_id, team_id)
);

CREATE TABLE manual_overrides (
    id                  BIGSERIAL PRIMARY KEY,
    target_type         TEXT NOT NULL,
    target_id           BIGINT NOT NULL,
    field_name          TEXT NOT NULL,
    old_value_json      JSONB,
    new_value_json      JSONB NOT NULL,
    reason              TEXT NOT NULL,
    operator_name       TEXT NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_manual_overrides_target CHECK (
        target_type IN ('match', 'injury_note', 'squad_snapshot', 'odds_snapshot', 'payout_snapshot', 'prediction')
    )
);

CREATE INDEX idx_manual_overrides_target ON manual_overrides (target_type, target_id, created_at DESC);

CREATE TABLE backtest_runs (
    id                  BIGSERIAL PRIMARY KEY,
    run_label           TEXT NOT NULL,
    started_at          TIMESTAMPTZ NOT NULL,
    ended_at            TIMESTAMPTZ,
    config_json         JSONB NOT NULL DEFAULT '{}'::JSONB,
    metrics_json        JSONB NOT NULL DEFAULT '{}'::JSONB,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE backtest_daily_results (
    id                  BIGSERIAL PRIMARY KEY,
    backtest_run_id     BIGINT NOT NULL REFERENCES backtest_runs (id) ON DELETE CASCADE,
    result_date         DATE NOT NULL,
    stake_amount        NUMERIC(14,2) NOT NULL,
    pnl_amount          NUMERIC(14,2) NOT NULL,
    balance_after       NUMERIC(14,2) NOT NULL,
    bet_count           INTEGER NOT NULL DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (backtest_run_id, result_date)
);

CREATE OR REPLACE VIEW vw_current_predictions AS
SELECT p.*
FROM predictions p
WHERE p.is_current = TRUE;

CREATE OR REPLACE VIEW vw_latest_match_payouts AS
SELECT DISTINCT ON (match_id, play_type, selection)
    id,
    match_id,
    captured_at,
    operator_name,
    play_type,
    selection,
    payout_value,
    is_floating,
    sale_cutoff_at
FROM payout_snapshots
ORDER BY match_id, play_type, selection, captured_at DESC;

COMMIT;
