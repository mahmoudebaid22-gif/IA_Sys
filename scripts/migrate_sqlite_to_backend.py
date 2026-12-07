"""
Safe legacy SQLite -> Enterprise SQLAlchemy/PostgreSQL migration utility.

Rules:
- Defaults to --dry-run (reads source, validates counts/mappings, writes nothing).
- Prints ONLY aggregate statistics and error counts — NEVER prints PII, names, emails, or PINs.
- Idempotent by natural keys across ALL tables (factories, departments, reference_documents,
  checklists, auditors, certificates, plans, plan_items, audits, audit_responses, capa_actions).
"""

import argparse
import sqlite3
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[1])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from backend.app.db.session import Base
from backend.app.models.entities import (
    Audit,
    Auditor,
    AuditorCertificate,
    AuditPlan,
    AuditPlanItem,
    AuditResponse,
    CapaAction,
    ChecklistItem,
    ChecklistTemplate,
    Department,
    Factory,
    Organization,
    ReferenceDocument,
)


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
    ref_docs_read: int = 0
    ref_docs_inserted: int = 0
    checklist_items_read: int = 0
    checklist_items_inserted: int = 0
    auditors_read: int = 0
    auditors_inserted: int = 0
    certificates_read: int = 0
    certificates_inserted: int = 0
    plan_items_read: int = 0
    plan_items_inserted: int = 0
    responses_read: int = 0
    responses_inserted: int = 0
    capas_read: int = 0
    capas_inserted: int = 0
    skipped_rows: int = 0


def _table_exists(src: sqlite3.Connection, name: str) -> bool:
    row = src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
    return row is not None


def _cols_of(src: sqlite3.Connection, name: str) -> set[str]:
    if not _table_exists(src, name):
        return set()
    return {str(r[1]) for r in src.execute(f'PRAGMA table_info("{name}")').fetchall()}


def _row_get(row: sqlite3.Row, key: str, default: str = "") -> str:
    try:
        v = row[key]
        return str(v if v is not None else default).strip()
    except (IndexError, KeyError):
        return default


def _parse_iso_dt(raw: str) -> datetime | None:
    s = str(raw or "").strip()[:10]
    if len(s) != 10:
        return None
    try:
        dt = datetime.strptime(s, "%Y-%m-%d")
        return dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _map_verification(val: str) -> str:
    s = str(val or "").strip().lower()
    if s in ("مطابق", "compliant", "pass", "ok", "yes"):
        return "COMPLIANT"
    if s in ("غير مطابق", "non_compliant", "non-compliant", "nc", "fail", "no"):
        return "NON_COMPLIANT"
    return "NOT_APPLICABLE"


def _map_capa_status(val: str) -> str:
    s = str(val or "").strip().lower()
    if s in ("مغلق", "closed", "close"):
        return "CLOSED"
    if s in ("ملغى", "cancelled", "canceled"):
        return "CANCELLED"
    if s in ("قيد التنفيذ", "in_progress", "in progress"):
        return "IN_PROGRESS"
    return "OPEN"


def _map_voe_status(val: str) -> str:
    s = str(val or "").strip().lower()
    if s in ("فعال", "effective"):
        return "EFFECTIVE"
    if s in ("غير فعال", "not_effective", "not effective"):
        return "NOT_EFFECTIVE"
    return "PENDING"


def run_migration(
    source_sqlite_path: str,
    target_database_url: str,
    org_name: str = "Primary Organization",
    dry_run: bool = True,
) -> MigrationReport:
    report = MigrationReport(dry_run=dry_run)
    src = sqlite3.connect(source_sqlite_path)
    src.row_factory = sqlite3.Row

    engine = create_engine(target_database_url, future=True)
    if not dry_run:
        Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    try:
        fac_rows = (
            src.execute("SELECT * FROM factories_master WHERE COALESCE(is_active, 1) = 1").fetchall()
            if _table_exists(src, "factories_master")
            else []
        )
        dept_rows = (
            src.execute("SELECT * FROM departments_master").fetchall()
            if _table_exists(src, "departments_master")
            else []
        )
        plan_rows = (
            src.execute("SELECT * FROM audit_plans_master").fetchall()
            if _table_exists(src, "audit_plans_master")
            else []
        )
        hdr_rows = (
            src.execute("SELECT * FROM audit_headers").fetchall()
            if _table_exists(src, "audit_headers")
            else []
        )
        doc_rows = (
            src.execute("SELECT * FROM dept_documents").fetchall()
            if _table_exists(src, "dept_documents")
            else []
        )
        chk_rows = (
            src.execute("SELECT * FROM dept_checklist ORDER BY id ASC").fetchall()
            if _table_exists(src, "dept_checklist")
            else []
        )
        aud_team_rows = (
            src.execute("SELECT * FROM auditors_team ORDER BY id ASC").fetchall()
            if _table_exists(src, "auditors_team")
            else []
        )
        cert_rows = (
            src.execute("SELECT * FROM auditor_certificates ORDER BY id ASC").fetchall()
            if _table_exists(src, "auditor_certificates")
            else []
        )
        sched_rows = (
            src.execute("SELECT * FROM audit_schedule ORDER BY id ASC").fetchall()
            if _table_exists(src, "audit_schedule")
            else []
        )
        arch_rows = (
            src.execute("SELECT * FROM audit_archive ORDER BY id ASC").fetchall()
            if _table_exists(src, "audit_archive")
            else []
        )
        capa_rows = (
            src.execute("SELECT * FROM capa_actions ORDER BY id ASC").fetchall()
            if _table_exists(src, "capa_actions")
            else []
        )

        report.factories_read = len(fac_rows)
        report.departments_read = len(dept_rows)
        report.plans_read = len(plan_rows)
        report.audits_read = len(hdr_rows)
        report.ref_docs_read = len(doc_rows)
        report.checklist_items_read = len(chk_rows)
        report.auditors_read = len(aud_team_rows)
        report.certificates_read = len(cert_rows)
        report.plan_items_read = len(sched_rows)
        report.responses_read = len(arch_rows)
        report.capas_read = len(capa_rows)

        if dry_run:
            return report

        db = Session()
        try:
            org = db.execute(select(Organization).where(Organization.name == org_name)).scalar_one_or_none()
            if org is None:
                org = Organization(name=org_name, status="active")
                db.add(org)
                db.flush()

            # 1. Factories
            fac_map: dict[str, Factory] = {}
            for f_ex in db.execute(select(Factory).where(Factory.organization_id == org.id)).scalars().all():
                fac_map[f_ex.name.strip().lower()] = f_ex

            for r in fac_rows:
                name = _row_get(r, "factory_name")
                code = _row_get(r, "factory_code") or name[:32]
                if not name:
                    report.skipped_rows += 1
                    continue
                existing = db.execute(
                    select(Factory).where(Factory.organization_id == org.id, Factory.code == code)
                ).scalar_one_or_none()
                if existing is None:
                    existing = Factory(
                        organization_id=org.id,
                        code=code,
                        name=name,
                        name_en=_row_get(r, "factory_name_en"),
                        notes=_row_get(r, "notes"),
                    )
                    db.add(existing)
                    db.flush()
                    report.factories_inserted += 1
                else:
                    if not existing.name_en and _row_get(r, "factory_name_en"):
                        existing.name_en = _row_get(r, "factory_name_en")
                    if not existing.notes and _row_get(r, "notes"):
                        existing.notes = _row_get(r, "notes")
                fac_map[name.lower()] = existing

            # 2. Departments
            dept_map: dict[tuple[int, str], Department] = {}
            for d_ex in db.execute(select(Department).where(Department.organization_id == org.id)).scalars().all():
                dept_map[(d_ex.factory_id, d_ex.name.strip().lower())] = d_ex

            for r in dept_rows:
                fname = _row_get(r, "factory").lower()
                dname = _row_get(r, "department")
                fac = fac_map.get(fname)
                if not fac or not dname:
                    report.skipped_rows += 1
                    continue
                existing = db.execute(
                    select(Department).where(Department.factory_id == fac.id, Department.name == dname)
                ).scalar_one_or_none()
                if existing is None:
                    existing = Department(
                        organization_id=org.id,
                        factory_id=fac.id,
                        name=dname,
                        manager_name=_row_get(r, "manager_name"),
                        manager_email=_row_get(r, "email"),
                    )
                    db.add(existing)
                    db.flush()
                    report.departments_inserted += 1
                else:
                    if not existing.manager_name and _row_get(r, "manager_name"):
                        existing.manager_name = _row_get(r, "manager_name")
                    if not existing.manager_email and _row_get(r, "email"):
                        existing.manager_email = _row_get(r, "email")
                dept_map[(fac.id, dname.lower())] = existing

            # 3. Audit Plans
            plan_map: dict[tuple[int, int, str], AuditPlan] = {}
            for p_ex in db.execute(select(AuditPlan).where(AuditPlan.organization_id == org.id)).scalars().all():
                plan_map[(p_ex.factory_id, int(p_ex.year), p_ex.quarter)] = p_ex

            for r in plan_rows:
                fname = _row_get(r, "factory").lower()
                fac = fac_map.get(fname)
                if not fac:
                    report.skipped_rows += 1
                    continue
                yr = int(_row_get(r, "plan_year", "2026") or 2026)
                raw_q = _row_get(r, "plan_quarter", "Q1")
                q_code = next((q for q in ("Q1", "Q2", "Q3", "Q4") if q in raw_q.upper()), "Q1")
                existing = plan_map.get((fac.id, yr, q_code))
                if existing is None:
                    existing = AuditPlan(
                        organization_id=org.id,
                        factory_id=fac.id,
                        year=yr,
                        quarter=q_code,
                        status=_row_get(r, "plan_status", "OPEN").upper(),
                    )
                    db.add(existing)
                    db.flush()
                    report.plans_inserted += 1
                    plan_map[(fac.id, yr, q_code)] = existing

            # 4. Audits (from audit_headers)
            audit_by_key: dict[tuple[int, int, str], Audit] = {}
            audit_by_uk: dict[str, Audit] = {}
            for a_ex in db.execute(select(Audit).where(Audit.organization_id == org.id)).scalars().all():
                audit_by_key[(a_ex.factory_id, a_ex.department_id, a_ex.audit_number.strip())] = a_ex

            for r in hdr_rows:
                fname = _row_get(r, "factory").lower()
                dname = _row_get(r, "department").lower()
                fac = fac_map.get(fname)
                dept = dept_map.get((fac.id, dname)) if fac else None
                if not fac or not dept:
                    report.skipped_rows += 1
                    continue
                uk = _row_get(r, "unique_key")
                anum = (_row_get(r, "audit_number") or uk)[:64]
                wf = "CLOSED" if _row_get(r, "workflow_status").upper() in ("CLOSE", "CLOSED") else "DRAFT"
                audit_dt = _parse_iso_dt(_row_get(r, "audit_date"))
                existing = audit_by_key.get((fac.id, dept.id, anum))
                if existing is None:
                    existing = Audit(
                        organization_id=org.id,
                        factory_id=fac.id,
                        department_id=dept.id,
                        audit_number=anum,
                        status=wf,
                        summary_notes=_row_get(r, "checklist_notes"),
                        closed_at=audit_dt if wf == "CLOSED" else None,
                    )
                    db.add(existing)
                    db.flush()
                    report.audits_inserted += 1
                    audit_by_key[(fac.id, dept.id, anum)] = existing
                elif wf == "CLOSED" and existing.closed_at is None and audit_dt is not None:
                    existing.closed_at = audit_dt
                if uk:
                    audit_by_uk[uk] = existing

            # 5. Reference Documents (dept_documents)
            existing_docs = {
                (d.factory_id, d.department_id, d.doc_code.strip().lower())
                for d in db.execute(
                    select(ReferenceDocument).where(ReferenceDocument.organization_id == org.id)
                )
                .scalars()
                .all()
            }
            for idx, r in enumerate(doc_rows, start=1):
                fname = _row_get(r, "factory").lower()
                dname = _row_get(r, "department").lower()
                fac = fac_map.get(fname)
                dept = dept_map.get((fac.id, dname)) if fac else None
                title = _row_get(r, "doc_title")
                if not fac or not dept or not title:
                    report.skipped_rows += 1
                    continue
                code = (_row_get(r, "doc_code") or f"DOC-{_row_get(r, 'id') or idx}")[:120]
                key = (fac.id, dept.id, code.lower())
                if key in existing_docs:
                    continue
                db.add(
                    ReferenceDocument(
                        organization_id=org.id,
                        factory_id=fac.id,
                        department_id=dept.id,
                        doc_code=code,
                        doc_title=title[:300],
                        issue_no=(_row_get(r, "issue_no", "1") or "1")[:32],
                        rev_no=(_row_get(r, "rev_no", "0") or "0")[:32],
                    )
                )
                existing_docs.add(key)
                report.ref_docs_inserted += 1

            # 6. Checklist Templates & Items (dept_checklist)
            tpl_by_dept: dict[tuple[int, int], ChecklistTemplate] = {}
            item_by_dept_key: dict[tuple[int, int, str, str], ChecklistItem] = {}
            for t_ex in db.execute(select(ChecklistTemplate).where(ChecklistTemplate.organization_id == org.id)).scalars().all():
                tpl_by_dept[(t_ex.factory_id, t_ex.department_id)] = t_ex
                for it in t_ex.items:
                    item_by_dept_key[(t_ex.factory_id, t_ex.department_id, it.clause_ref.strip().lower(), it.question.strip().lower())] = it

            def _get_or_create_tpl(fac_id: int, dept_id: int, dept_name: str) -> ChecklistTemplate:
                tpl = tpl_by_dept.get((fac_id, dept_id))
                if tpl is None:
                    tpl = ChecklistTemplate(
                        organization_id=org.id,
                        factory_id=fac_id,
                        department_id=dept_id,
                        title=f"قائمة فحص {dept_name}"[:200],
                        version=1,
                        status="active",
                    )
                    db.add(tpl)
                    db.flush()
                    tpl_by_dept[(fac_id, dept_id)] = tpl
                return tpl

            sort_counter: dict[int, int] = {}
            for r in chk_rows:
                fname = _row_get(r, "factory").lower()
                dname = _row_get(r, "department").lower()
                fac = fac_map.get(fname)
                dept = dept_map.get((fac.id, dname)) if fac else None
                q_txt = _row_get(r, "question_text")
                if not fac or not dept or not q_txt:
                    report.skipped_rows += 1
                    continue
                clause = (_row_get(r, "doc_code") or "GENERAL")[:120]
                ikey = (fac.id, dept.id, clause.lower(), q_txt.lower())
                if ikey in item_by_dept_key:
                    continue
                tpl = _get_or_create_tpl(fac.id, dept.id, dept.name)
                sort_counter[tpl.id] = sort_counter.get(tpl.id, len(tpl.items)) + 1
                it = ChecklistItem(
                    template_id=tpl.id,
                    clause_ref=clause,
                    question=q_txt,
                    sort_order=sort_counter[tpl.id],
                )
                db.add(it)
                db.flush()
                item_by_dept_key[ikey] = it
                report.checklist_items_inserted += 1

            # 7. Auditors & Certificates (auditors_team + auditor_certificates)
            auditor_by_name: dict[str, Auditor] = {
                a.full_name.strip().lower(): a
                for a in db.execute(select(Auditor).where(Auditor.organization_id == org.id)).scalars().all()
            }
            legacy_aud_id_map: dict[int, Auditor] = {}
            for r in aud_team_rows:
                full_name = _row_get(r, "full_name")
                if not full_name:
                    report.skipped_rows += 1
                    continue
                fac = fac_map.get(_row_get(r, "factory").lower())
                existing = auditor_by_name.get(full_name.lower())
                if existing is None:
                    existing = Auditor(
                        organization_id=org.id,
                        factory_id=fac.id if fac else None,
                        full_name=full_name[:200],
                        emp_code=_row_get(r, "emp_code")[:64],
                        job_title=_row_get(r, "job_title")[:200],
                        auditor_dept=_row_get(r, "auditor_dept")[:200],
                        team_role=(_row_get(r, "team_role", "عضو") or "عضو")[:64],
                        qualification_degree=_row_get(r, "qualification_degree")[:200],
                        approval_date=_row_get(r, "approval_date")[:20],
                        audit_scopes=_row_get(r, "audit_scopes"),
                        qualification_status=(_row_get(r, "qualification_status", "مؤهل") or "مؤهل")[:64],
                    )
                    db.add(existing)
                    db.flush()
                    auditor_by_name[full_name.lower()] = existing
                    report.auditors_inserted += 1
                raw_id = _row_get(r, "id")
                if raw_id.isdigit():
                    legacy_aud_id_map[int(raw_id)] = existing

            existing_certs = {
                (c.auditor_id, c.cert_title.strip().lower(), c.issue_date.strip())
                for c in db.execute(
                    select(AuditorCertificate).where(AuditorCertificate.organization_id == org.id)
                )
                .scalars()
                .all()
            }
            for r in cert_rows:
                raw_aid = _row_get(r, "auditor_id")
                aud = legacy_aud_id_map.get(int(raw_aid)) if raw_aid.isdigit() else None
                title = _row_get(r, "cert_title")
                if not aud or not title:
                    report.skipped_rows += 1
                    continue
                iss_dt = _row_get(r, "issue_date")[:20]
                ckey = (aud.id, title.lower(), iss_dt)
                if ckey in existing_certs:
                    continue
                db.add(
                    AuditorCertificate(
                        organization_id=org.id,
                        auditor_id=aud.id,
                        cert_title=title[:300],
                        issuer=_row_get(r, "issuer")[:200],
                        issue_date=iss_dt,
                        expiry_date=_row_get(r, "expiry_date")[:20],
                    )
                )
                existing_certs.add(ckey)
                report.certificates_inserted += 1

            # 8. Distribution Plan Items (audit_schedule -> audit_plan_items) + link Audit.plan_id
            existing_plan_items = {
                (pi.plan_id, pi.department_id, pi.audit_number.strip().lower())
                for pi in db.execute(select(AuditPlanItem).where(AuditPlanItem.organization_id == org.id)).scalars().all()
            }
            for r in sched_rows:
                fname = _row_get(r, "factory").lower()
                dname = _row_get(r, "department").lower()
                fac = fac_map.get(fname)
                dept = dept_map.get((fac.id, dname)) if fac else None
                if not fac or not dept:
                    report.skipped_rows += 1
                    continue
                yr = int(_row_get(r, "plan_year", "2026") or 2026)
                raw_q = _row_get(r, "plan_quarter", "Q1")
                q_code = next((q for q in ("Q1", "Q2", "Q3", "Q4") if q in raw_q.upper()), "Q1")
                plan = plan_map.get((fac.id, yr, q_code))
                if plan is None:
                    plan = AuditPlan(organization_id=org.id, factory_id=fac.id, year=yr, quarter=q_code, status="OPEN")
                    db.add(plan)
                    db.flush()
                    plan_map[(fac.id, yr, q_code)] = plan
                    report.plans_inserted += 1

                anum = _row_get(r, "audit_number")[:64]
                uk = _row_get(r, "unique_key")
                linked_audit = audit_by_uk.get(uk) or audit_by_key.get((fac.id, dept.id, anum))
                act_dt_str = _row_get(r, "actual_date")[:10]
                if linked_audit is not None:
                    if linked_audit.plan_id is None:
                        linked_audit.plan_id = plan.id
                    if linked_audit.closed_at is None and act_dt_str:
                        parsed_act = _parse_iso_dt(act_dt_str)
                        if parsed_act:
                            linked_audit.closed_at = parsed_act

                pikey = (plan.id, dept.id, anum.lower())
                if pikey in existing_plan_items:
                    continue
                st_raw = _row_get(r, "status")
                pi_status = "COMPLETED" if (act_dt_str or st_raw == "منفذ") else "PLANNED"
                db.add(
                    AuditPlanItem(
                        organization_id=org.id,
                        plan_id=plan.id,
                        factory_id=fac.id,
                        department_id=dept.id,
                        auditor_name=_row_get(r, "auditor_name")[:200],
                        auditor_dept=_row_get(r, "auditor_dept")[:200],
                        audit_number=anum,
                        planned_date=_row_get(r, "planned_date")[:10],
                        actual_date=act_dt_str,
                        status=pi_status,
                        linked_audit_id=linked_audit.id if linked_audit else None,
                    )
                )
                existing_plan_items.add(pikey)
                report.plan_items_inserted += 1

            # 9. Audit Responses (audit_archive -> audit_responses)
            existing_resps = {
                (ar.audit_id, ar.checklist_item_id)
                for ar in db.execute(select(AuditResponse).where(AuditResponse.organization_id == org.id)).scalars().all()
            }
            for r in arch_rows:
                uk = _row_get(r, "unique_key")
                fname = _row_get(r, "factory_name").lower()
                dname = _row_get(r, "department").lower()
                anum = _row_get(r, "audit_number")[:64]
                fac = fac_map.get(fname)
                dept = dept_map.get((fac.id, dname)) if fac else None
                audit = audit_by_uk.get(uk) or (audit_by_key.get((fac.id, dept.id, anum)) if (fac and dept) else None)
                q_txt = _row_get(r, "question_text")
                if not audit or not fac or not dept or not q_txt:
                    report.skipped_rows += 1
                    continue
                clause = (_row_get(r, "clause_ref") or "GENERAL")[:120]
                ikey = (fac.id, dept.id, clause.lower(), q_txt.lower())
                item = item_by_dept_key.get(ikey)
                if item is None:
                    tpl = _get_or_create_tpl(fac.id, dept.id, dept.name)
                    sort_counter[tpl.id] = sort_counter.get(tpl.id, len(tpl.items)) + 1
                    item = ChecklistItem(
                        template_id=tpl.id,
                        clause_ref=clause,
                        question=q_txt,
                        sort_order=sort_counter[tpl.id],
                    )
                    db.add(item)
                    db.flush()
                    item_by_dept_key[ikey] = item

                rkey = (audit.id, item.id)
                if rkey in existing_resps:
                    continue
                db.add(
                    AuditResponse(
                        organization_id=org.id,
                        audit_id=audit.id,
                        checklist_item_id=item.id,
                        result=_map_verification(_row_get(r, "verification")),
                        evidence_note=_row_get(r, "notes"),
                        action_number=_row_get(r, "action_number")[:64],
                    )
                )
                existing_resps.add(rkey)
                report.responses_inserted += 1

            # 10. CAPA Actions (capa_actions)
            existing_capas = {
                (c.audit_id, c.action_number.strip().lower())
                for c in db.execute(select(CapaAction).where(CapaAction.organization_id == org.id)).scalars().all()
            }
            for idx, r in enumerate(capa_rows, start=1):
                uk = _row_get(r, "unique_key")
                fname = _row_get(r, "factory").lower()
                dname = _row_get(r, "department").lower()
                fac = fac_map.get(fname)
                dept = dept_map.get((fac.id, dname)) if fac else None
                audit = audit_by_uk.get(uk)
                if audit is None and fac and dept:
                    audit = next(
                        (a for (fid, did, _), a in audit_by_key.items() if fid == fac.id and did == dept.id),
                        None,
                    )
                if audit is None:
                    report.skipped_rows += 1
                    continue
                act_num = (_row_get(r, "action_number") or f"CAPA-MIG-{idx}")[:64]
                ckey = (audit.id, act_num.lower())
                if ckey in existing_capas:
                    continue
                desc = _row_get(r, "nc_description") or _row_get(r, "clause_ref") or "Legacy CAPA"
                c_status = _map_capa_status(_row_get(r, "capa_status"))
                db.add(
                    CapaAction(
                        organization_id=org.id,
                        audit_id=audit.id,
                        factory_id=audit.factory_id,
                        department_id=audit.department_id,
                        action_number=act_num,
                        description=desc,
                        root_cause=_row_get(r, "root_cause"),
                        corrective_action=_row_get(r, "corrective_action"),
                        responsible_person=_row_get(r, "responsible_person")[:200],
                        due_date=_row_get(r, "due_date")[:20],
                        voe_status=_map_voe_status(_row_get(r, "voe_status")),
                        voe_notes=_row_get(r, "voe_notes"),
                        status=c_status,
                        closed_at=datetime.now(timezone.utc) if c_status == "CLOSED" else None,
                    )
                )
                existing_capas.add(ckey)
                report.capas_inserted += 1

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
