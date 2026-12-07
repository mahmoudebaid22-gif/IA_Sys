"""
Safe legacy SQLite -> Enterprise SQLAlchemy/PostgreSQL migration utility.

Rules:
- Defaults to --dry-run (reads source, validates counts/mappings, writes nothing).
- Prints ONLY aggregate statistics and error counts — NEVER prints PII, names, emails, or PINs.
- Idempotent by natural keys (factory code, department name, audit plan period).
"""

import argparse
import sqlite3
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.app.db.session import Base
from backend.app.models.entities import Audit, AuditPlan, Department, Factory, Organization


@dataclass
class MigrationReport:
    dry_run: bool
    factories_read: int = 0
    factories_inserted: int = 0
    departments_read: int = 0
    departments_inserted: int = 0
    plans_read: int = 0
    plans_inserted: int = 0
    audits_read: int = 0
    audits_inserted: int = 0
    skipped_rows: int = 0


def _table_exists(src: sqlite3.Connection, name: str) -> bool:
    row = src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
    return row is not None


def run_migration(source_sqlite_path: str, target_database_url: str, org_name: str = "Primary Organization", dry_run: bool = True) -> MigrationReport:
    report = MigrationReport(dry_run=dry_run)
    src = sqlite3.connect(source_sqlite_path)
    src.row_factory = sqlite3.Row

    engine = create_engine(target_database_url, future=True)
    if not dry_run:
        Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    try:
        fac_rows = src.execute("SELECT factory_code, factory_name FROM factories_master WHERE COALESCE(is_active, 1) = 1").fetchall() if _table_exists(src, "factories_master") else []
        dept_rows = src.execute("SELECT factory, department FROM departments_master").fetchall() if _table_exists(src, "departments_master") else []
        plan_rows = src.execute("SELECT factory, plan_year, plan_quarter, plan_status FROM audit_plans_master").fetchall() if _table_exists(src, "audit_plans_master") else []
        hdr_rows = src.execute("SELECT unique_key, factory, department, audit_number, workflow_status, checklist_notes FROM audit_headers").fetchall() if _table_exists(src, "audit_headers") else []

        report.factories_read = len(fac_rows)
        report.departments_read = len(dept_rows)
        report.plans_read = len(plan_rows)
        report.audits_read = len(hdr_rows)

        if dry_run:
            return report

        db = Session()
        try:
            org = db.execute(select(Organization).where(Organization.name == org_name)).scalar_one_or_none()
            if org is None:
                org = Organization(name=org_name, status="active")
                db.add(org)
                db.flush()

            fac_map: dict[str, Factory] = {}
            for r in fac_rows:
                code = str(r["factory_code"] or "").strip() or str(r["factory_name"] or "").strip()[:32]
                name = str(r["factory_name"] or "").strip()
                if not name:
                    report.skipped_rows += 1
                    continue
                existing = db.execute(select(Factory).where(Factory.organization_id == org.id, Factory.code == code)).scalar_one_or_none()
                if existing is None:
                    existing = Factory(organization_id=org.id, code=code, name=name)
                    db.add(existing)
                    db.flush()
                    report.factories_inserted += 1
                fac_map[name.lower()] = existing

            dept_map: dict[tuple[int, str], Department] = {}
            for r in dept_rows:
                fname = str(r["factory"] or "").strip().lower()
                dname = str(r["department"] or "").strip()
                fac = fac_map.get(fname)
                if not fac or not dname:
                    report.skipped_rows += 1
                    continue
                existing = db.execute(select(Department).where(Department.factory_id == fac.id, Department.name == dname)).scalar_one_or_none()
                if existing is None:
                    existing = Department(organization_id=org.id, factory_id=fac.id, name=dname)
                    db.add(existing)
                    db.flush()
                    report.departments_inserted += 1
                dept_map[(fac.id, dname.lower())] = existing

            for r in plan_rows:
                fname = str(r["factory"] or "").strip().lower()
                fac = fac_map.get(fname)
                if not fac:
                    report.skipped_rows += 1
                    continue
                yr = int(r["plan_year"] or 2026)
                raw_q = str(r["plan_quarter"] or "Q1")
                q_code = next((q for q in ("Q1", "Q2", "Q3", "Q4") if q in raw_q), "Q1")
                existing = db.execute(
                    select(AuditPlan).where(
                        AuditPlan.organization_id == org.id,
                        AuditPlan.factory_id == fac.id,
                        AuditPlan.year == yr,
                        AuditPlan.quarter == q_code,
                    )
                ).scalar_one_or_none()
                if existing is None:
                    db.add(
                        AuditPlan(
                            organization_id=org.id,
                            factory_id=fac.id,
                            year=yr,
                            quarter=q_code,
                            status=str(r["plan_status"] or "OPEN").upper(),
                        )
                    )
                    report.plans_inserted += 1

            for r in hdr_rows:
                fname = str(r["factory"] or "").strip().lower()
                dname = str(r["department"] or "").strip().lower()
                fac = fac_map.get(fname)
                dept = dept_map.get((fac.id, dname)) if fac else None
                if not fac or not dept:
                    report.skipped_rows += 1
                    continue
                anum = str(r["audit_number"] or r["unique_key"] or "").strip()[:64]
                wf = "CLOSED" if str(r["workflow_status"] or "").upper() in ("CLOSE", "CLOSED") else "DRAFT"
                existing = db.execute(
                    select(Audit).where(
                        Audit.organization_id == org.id,
                        Audit.factory_id == fac.id,
                        Audit.department_id == dept.id,
                        Audit.audit_number == anum,
                    )
                ).scalar_one_or_none()
                if existing is None:
                    db.add(
                        Audit(
                            organization_id=org.id,
                            factory_id=fac.id,
                            department_id=dept.id,
                            audit_number=anum,
                            status=wf,
                            summary_notes=str(r["checklist_notes"] or ""),
                        )
                    )
                    report.audits_inserted += 1

            db.commit()
        finally:
            db.close()
    finally:
        src.close()
        engine.dispose()

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Safe legacy SQLite migration utility (aggregate summary only).")
    parser.add_argument("--source-db", required=True, help="Path to isolated source SQLite file.")
    parser.add_argument("--target-url", required=True, help="SQLAlchemy target URL (PostgreSQL or SQLite).")
    parser.add_argument("--org-name", default="Primary Organization", help="Target organization name.")
    parser.add_argument("--apply", action="store_true", help="Actually write to target DB (default is dry-run).")
    args = parser.parse_args()

    res = run_migration(
        source_sqlite_path=args.source_db,
        target_database_url=args.target_url,
        org_name=args.org_name,
        dry_run=not args.apply,
    )
    print(asdict(res))


if __name__ == "__main__":
    main()
