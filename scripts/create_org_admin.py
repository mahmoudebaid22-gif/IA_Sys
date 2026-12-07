"""
Secure local CLI to create or reset an initial Organization Admin in PostgreSQL.
Reads DATABASE_URL from local .env and prompts for password securely via getpass (never echoed or logged).
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.app.core.security import hash_secret
from backend.app.models.entities import Organization, User


def _load_dotenv(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def main() -> None:
    _load_dotenv(Path(_REPO_ROOT) / ".env")
    parser = argparse.ArgumentParser(description="Create an initial admin user for an organization.")
    parser.add_argument("--org-id", type=int, required=True, help="Target Organization ID (e.g. 2).")
    parser.add_argument("--username", required=True, help="Admin username (e.g. qms_admin).")
    parser.add_argument("--display-name", default="QMS Administrator", help="Display name.")
    parser.add_argument("--email", default="", help="Admin email address.")
    args = parser.parse_args()

    db_url = os.environ.get("DATABASE_URL", "").strip()
    if not db_url:
        raise SystemExit("ERROR: DATABASE_URL is not set in environment or .env.")

    pw1 = getpass.getpass("Enter new admin password (min 8 chars): ")
    if len(pw1.strip()) < 8:
        raise SystemExit("ERROR: Password must be at least 8 characters.")
    pw2 = getpass.getpass("Confirm admin password: ")
    if pw1 != pw2:
        raise SystemExit("ERROR: Passwords do not match.")

    engine = create_engine(db_url, future=True)
    Session = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    db = Session()
    try:
        org = db.get(Organization, args.org_id)
        if org is None:
            raise SystemExit(f"ERROR: Organization ID {args.org_id} not found.")

        uname = args.username.strip()
        existing = db.execute(
            select(User).where(User.organization_id == org.id, User.username == uname)
        ).scalar_one_or_none()
        if existing is not None:
            existing.password_hash = hash_secret(pw1)
            existing.role_key = "admin"
            existing.scope_mode = "all"
            existing.is_active = True
            db.commit()
            print(f"[OK] Updated admin user '{uname}' (id={existing.id}) in Org #{org.id} ({org.name}).")
        else:
            user = User(
                organization_id=org.id,
                username=uname,
                display_name=args.display_name.strip(),
                email=args.email.strip(),
                role_key="admin",
                scope_mode="all",
                password_hash=hash_secret(pw1),
                is_active=True,
            )
            db.add(user)
            db.commit()
            print(f"[OK] Created admin user '{uname}' (id={user.id}) in Org #{org.id} ({org.name}).")
    finally:
        db.close()
        engine.dispose()


if __name__ == "__main__":
    main()
