from app.bootstrap.demo_seed import seed_demo_data
from app.db.base import Base
from app.db.session import SessionLocal, engine


def main() -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_demo_data(db)
    print("Demo data seeded.")


if __name__ == "__main__":
    main()
