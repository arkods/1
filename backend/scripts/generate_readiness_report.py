from __future__ import annotations

import json

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.services.readiness_service import ReadinessService


def main() -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        payload = ReadinessService(db, get_settings()).generate_report()
    print(json.dumps(payload, indent=2, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
