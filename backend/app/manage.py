"""Explicit operator-only account role provisioning commands."""
import argparse
import sys

from email_validator import EmailNotValidError, validate_email

from .db import SessionLocal
from .models import AuditLog, User


def promote_admin(email: str) -> int:
    try:
        normalized = validate_email(email, check_deliverability=False).normalized.lower()
    except EmailNotValidError as exc:
        print(f"Invalid email address: {exc}", file=sys.stderr)
        return 2
    with SessionLocal() as db:
        user = db.query(User).filter_by(email=normalized).first()
        if user is None:
            print("Account not found. Register the account first, then promote it.", file=sys.stderr)
            return 1
        if user.role == "admin":
            print(f"{normalized} is already an administrator.")
            return 0
        previous = user.role
        user.role = "admin"
        db.add(AuditLog(subject_user_id=user.id, action="operator_promoted_admin",
                        target_type="user", target_id=user.id,
                        details={"from": previous, "to": "admin"}))
        db.commit()
    print(f"Promoted {normalized} to administrator.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="TrustLens operator account management")
    commands = parser.add_subparsers(dest="command", required=True)
    promote = commands.add_parser("promote-admin", help="Promote an existing account to administrator")
    promote.add_argument("email")
    args = parser.parse_args()
    if args.command == "promote-admin":
        return promote_admin(args.email)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
