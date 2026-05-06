from __future__ import annotations

import time

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import engine
from app.tasks.scheduler import build_scheduler


def main() -> None:
    Base.metadata.create_all(bind=engine)
    scheduler = build_scheduler(get_settings())
    scheduler.start()
    print("Scheduler started.")
    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        scheduler.shutdown(wait=False)


if __name__ == "__main__":
    main()
