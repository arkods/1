from __future__ import annotations

import json

from app.db.base import Base
from app.db.session import engine
from app.tasks.job_runner import JobRunner


def main() -> None:
    Base.metadata.create_all(bind=engine)
    result = JobRunner().bootstrap_history()
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
