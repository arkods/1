from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.base import Base
from app.db.session import engine
from app.tasks.job_runner import JobRunner


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(
            "Usage: python scripts/run_job.py <sync_matches|sync_rankings|sync_odds|sync_payouts|sync_weather|sync_team_context|maintain_unmatched|refresh_pipeline|run_backtest|run_backtest_search|run_score_evaluation|run_score_ab_test|run_score_exact_tuning|run_data_source_audit|run_score_data_pipeline|compare_score_models|run_readiness_snapshot|bootstrap_history|import_openfootball_history|import_fjelstul_history|audit_clean_world_cup_history|full_cycle>"
        )

    Base.metadata.create_all(bind=engine)
    job_name = sys.argv[1]
    result = JobRunner().run_job(job_name)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
