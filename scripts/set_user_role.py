"""Provision a trusted global admin role from the local operator shell."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.database.database import SessionLocal  # noqa: E402
from backend.app.database.models import User  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("username", help="Exact existing username to update")
    parser.add_argument("role", choices=("analyst", "admin"))
    parser.add_argument("--confirm", action="store_true", help="Apply the role change")
    args = parser.parse_args()
    if not args.confirm:
        parser.error("No change made. Re-run with --confirm after verifying the exact account and role.")

    with SessionLocal() as session:
        user = session.query(User).filter(User.username == args.username).one_or_none()
        if user is None:
            print("No account with that username exists.", file=sys.stderr)
            return 2
        user.role = args.role
        session.commit()
        print(f"Updated role for {user.username!r} to {args.role!r}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
