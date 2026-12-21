"""Create an administrator, or give one a new password when nobody can sign in any more.

Usage: python scripts/create_admin.py USERNAME [--name "Display name"] [--reset-password]
The password is asked for, so that it does not end up in the shell history.
"""

import argparse
import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from pydantic import ValidationError  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.db import migrate, write_session  # noqa: E402
from app.models import User  # noqa: E402
from app.schemas import AdminSetup  # noqa: E402
from app.security import hash_password  # noqa: E402
from app.services import audit  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Create an administrator")
    parser.add_argument("username")
    parser.add_argument("--name")
    parser.add_argument("--reset-password", action="store_true", help="for an existing user, who also becomes an active administrator")
    args = parser.parse_args()
    migrate()
    password = getpass.getpass("Password (at least 10 characters): ")
    if password != getpass.getpass("Repeat the password: "):
        sys.exit("The passwords are different.")
    try:
        body = AdminSetup(username=args.username, display_name=args.name or args.username, password=password)
    except ValidationError as exc:
        sys.exit("\n".join(f"{e['loc'][0]}: {e['msg']}" for e in exc.errors()))
    with write_session() as db:
        user = db.scalar(select(User).where(User.username == body.username))
        if user and not args.reset_password:
            sys.exit(f"{user.username} exists already. Use --reset-password to set a new password.")
        if not user and args.reset_password:
            sys.exit(f"There is no user called {args.username}.")
        if user:
            user.password_hash, user.role, user.is_active = hash_password(body.password), "admin", 1
        else:
            user = User(username=body.username, display_name=body.display_name, role="admin", password_hash=hash_password(body.password))
            db.add(user)
        db.flush()
        audit.record(db, "PASSWORD_RESET" if args.reset_password else "USER_CREATED", "user", user.id, None, {"by": "command line"})
    print(f"{body.username} can sign in as an administrator.")


if __name__ == "__main__":
    main()
