## MVP build notes

This is the execution order that keeps risk under control.

### 1. Build data ingestion first

Do not start with the frontend. The system value depends on clean time-series data and reproducible snapshots.

Priority sources:

1. Match schedule and results
2. Team metadata
3. Odds snapshots
4. Payout snapshots
5. Injury and lineup notes

Recommended jobs:

- `sync_teams`
- `sync_competitions`
- `sync_matches`
- `sync_fifa_rankings`
- `sync_odds_snapshots`
- `sync_payout_snapshots`
- `rebuild_team_ratings`
- `generate_pre_match_features`
- `run_match_predictions`
- `run_recommendation_engine`
- `run_tournament_simulation`

### 2. Keep prediction layers separate

Avoid a single black-box model. Use a layered pipeline:

1. `rating model`
   - Elo or Glicko
   - Time decay
   - Competition weighting
2. `scoreline model`
   - Poisson or Dixon-Coles
   - Output score matrix
3. `market model`
   - Derived 90-minute markets
   - Optional tree-based correction layer
4. `recommendation engine`
   - Compare against payout or odds
   - Apply edge threshold
   - Apply bankroll rules

This separation matters because it keeps debugging possible when results look wrong.

### 3. Feature set for v1

Minimum pre-match features:

- Current Elo difference
- Attack rating difference
- Defense rating difference
- FIFA ranking difference
- Last 5 match points per game
- Last 10 match xG for and against
- Rest days
- Neutral site flag
- Host nation flag
- Stage flag
- Injury count
- Suspended starter count
- Expected lineup continuity
- Opponent weighted form

### 4. Recommendation engine rules

Keep the first release strict.

- Do not recommend a bet when:
  - no current prediction exists
  - payout snapshot is stale
  - injury inputs changed after the last prediction
  - model calibration confidence is below threshold
- Default thresholds:
  - `min_edge = 0.02`
  - `min_expected_value = 0.03`
  - `max_single_bet_stake = 0.02 bankroll`
  - `max_same_match_exposure = 0.03 bankroll`
- Scoreline bets:
  - lower default stake cap than 1X2 or totals
  - mark as `high` risk

### 5. Suggested FastAPI module layout

```text
backend/
  app/
    api/
      deps.py
      router.py
      routes/
        health.py
        matches.py
        predictions.py
        tournaments.py
        bets.py
        bankroll.py
        admin.py
    core/
      config.py
      logging.py
    db/
      base.py
      session.py
      models/
    repos/
      matches.py
      predictions.py
      recommendations.py
      bankroll.py
    schemas/
      common.py
      matches.py
      predictions.py
      tournament.py
      bets.py
      admin.py
    services/
      feature_service.py
      prediction_service.py
      recommendation_service.py
      payout_service.py
      bankroll_service.py
      simulation_service.py
    tasks/
      scheduler.py
      jobs/
```

### 6. Suggested repository boundaries

- `repos/*` only reads and writes database state
- `services/*` contains domain logic
- `tasks/*` orchestrates scheduled workflows
- `api/routes/*` should stay thin

If business logic leaks into the route handlers, the codebase will become hard to test very quickly.

### 7. Testing plan

You need three classes of tests.

1. `data tests`
   - no duplicate match external ids
   - prediction probabilities sum to 1
   - payout values are positive
2. `domain tests`
   - EV calculation
   - bankroll stake sizing
   - tournament tiebreak ordering
3. `API tests`
   - prediction payload shape
   - admin override validation
   - ticket creation validation

### 8. First implementation milestone

The first useful milestone is not the full UI. It is:

1. database created
2. one data source ingested
3. one match prediction generated
4. one recommendation stored
5. one API endpoint returns the prediction JSON

That is the earliest point where the system becomes real.
