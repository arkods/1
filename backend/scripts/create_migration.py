from __future__ import annotations

import subprocess
import sys


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("Usage: python scripts/create_migration.py <message>")
    message = sys.argv[1]
    subprocess.run(["alembic", "revision", "--autogenerate", "-m", message], check=True)


if __name__ == "__main__":
    main()
