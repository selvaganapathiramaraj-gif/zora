"""Manage sign-in accounts.

Usage (from backend/):
  python -m app.auth.users add USERNAME "Display Name"   # asks for the password twice
  python -m app.auth.users list
  python -m app.auth.users password USERNAME             # set a new password; signs the user out everywhere
  python -m app.auth.users disable USERNAME              # blocks sign-in and ends their sessions
  python -m app.auth.users enable USERNAME
"""

import argparse
import getpass
import sys

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from app.auth import AuthError, create_user, hash_password
from app.config import settings
from app.db.models import User, UserSession


def _ask_password() -> str:
    first = getpass.getpass("Password (at least 10 characters): ")
    if first != getpass.getpass("Repeat the password: "):
        raise AuthError("the passwords do not match")
    return first


def main(argv: list[str] | None = None, ask_password=_ask_password) -> int:
    parser = argparse.ArgumentParser(description="Manage ZORA sign-in accounts.")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add")
    add.add_argument("username")
    add.add_argument("display_name")
    sub.add_parser("list")
    for name in ("password", "disable", "enable"):
        sub.add_parser(name).add_argument("username")
    args = parser.parse_args(argv)
    engine = create_engine(settings.database_url)

    try:
        if args.command == "add":
            create_user(engine, args.username, args.display_name, ask_password())
            print(f"created {args.username.strip().lower()}")
            return 0
        if args.command == "list":
            with Session(engine) as session:
                for user in session.scalars(select(User).order_by(User.username)):
                    last = user.last_login_at.strftime("%Y-%m-%d %H:%M") if user.last_login_at else "never"
                    print(f"{user.username:<20} {user.display_name:<25} {'active' if user.active else 'disabled':<9} last sign-in {last}")
            return 0
        with Session(engine) as session, session.begin():
            user = session.scalar(select(User).where(User.username == args.username.strip().lower()))
            if user is None:
                raise AuthError(f"no user {args.username}")
            if args.command == "password":
                user.password_hash = hash_password(ask_password())
            else:
                user.active = args.command == "enable"
            if args.command in ("password", "disable"):
                session.execute(delete(UserSession).where(UserSession.user_id == user.id))
            username = user.username
        print(f"{args.command}: done for {username}")
        return 0
    except AuthError as exc:
        print(f"failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
