"""
Idempotent synthetic data seeder for local FastAPI development & demo ONLY.
Never uses real company or employee data.
"""

import argparse
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.app.core.config import get_settings
from backend.app.core.security import hash_secret
from backend.app.db.session import Base
from backend.app.models.entities import (
    Audit,
    AuditPlan,
    CapaAction,
    Department,
    Factory,
    Organization,
    User,
    UserScopeAssignment,
)


def seed_synthetic_data(database_url: str | None = None) -> dict[str, int]:
    url = database_url or get_settings().database_url
    engine = create_engine(url, future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    db = Session()
    try:
        org = db.execute(select(Organization).where(Organization.name == "Synthetic Demo Corp")).scalar_one_or_none()
        if org is None:
            org = Organization(name="Synthetic Demo Corp", status="active")
            db.add(org)
            db.flush()

        f1 = db.execute(select(Factory).where(Factory.organization_id == org.id, Factory.code == "DEMO-F1")).scalar_one_or_none()
        if f1 is None:
            f1 = Factory(organization_id=org.id, code="DEMO-F1", name="Demo Plant Alpha")
            db.add(f1)
            db.flush()

        d1 = db.execute(select(Department).where(Department.factory_id == f1.id, Department.name == "Demo Production")).scalar_one_or_none()
        if d1 is None:
            d1 = Department(organization_id=org.id, factory_id=f1.id, name="Demo Production")
            db.add(d1)
            db.flush()

        admin = db.execute(select(User).where(User.organization_id == org.id, User.username == "demo_admin")).scalar_one_or_none()
        if admin is None:
            admin = User(
                organization_id=org.id,
                username="demo_admin",
                display_name="Demo System Admin",
                email="demo_admin@example.local",
                role_key="admin",
                scope_mode="all",
                password_hash=hash_secret("DemoAdmin!2026"),
            )
            db.add(admin)
            db.flush()

        auditee = db.execute(select(User).where(User.organization_id == org.id, User.username == "demo_auditee")).scalar_one_or_none()
        if auditee is None:
            auditee = User(
                organization_id=org.id,
                username="demo_auditee",
                display_name="Demo Auditee",
                email="demo_auditee@example.local",
                role_key="auditee",
                scope_mode="factory_dept",
                password_hash=hash_secret("DemoAuditee!2026"),
            )
            db.add(auditee)
            db.flush()
            db.add(UserScopeAssignment(user_id=auditee.id, factory_id=f1.id, department_id=d1.id))

        plan = db.execute(
            select(AuditPlan).where(AuditPlan.organization_id == org.id, AuditPlan.factory_id == f1.id, AuditPlan.year == 2026, AuditPlan.quarter == "Q3")
        ).scalar_one_or_none()
        if plan is None:
            plan = AuditPlan(organization_id=org.id, factory_id=f1.id, year=2026, quarter="Q3", status="OPEN")
            db.add(plan)
            db.flush()

        audit = db.execute(select(Audit).where(Audit.organization_id == org.id, Audit.audit_number == "DEMO-IA-01")).scalar_one_or_none()
        if audit is None:
            audit = Audit(
                organization_id=org.id,
                factory_id=f1.id,
                department_id=d1.id,
                plan_id=plan.id,
                audit_number="DEMO-IA-01",
                status="DRAFT",
                summary_notes="Synthetic demo audit record",
            )
            db.add(audit)
            db.flush()
            db.add(
                CapaAction(
                    organization_id=org.id,
                    audit_id=audit.id,
                    factory_id=f1.id,
                    department_id=d1.id,
                    action_number="DEMO-CAPA-01",
                    description="Synthetic calibration finding",
                    status="OPEN",
                )
            )

        db.commit()
        return {"organization_id": org.id, "factory_id": f1.id, "department_id": d1.id}
    finally:
        db.close()
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed synthetic local demo data (dev only).")
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args()
    res = seed_synthetic_data(args.database_url)
    print(f"Synthetic demo seeded: {res} | demo_admin / DemoAdmin!2026 (LOCAL DEV ONLY)")
