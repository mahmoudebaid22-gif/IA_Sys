import os
import html
import json
from datetime import datetime
import pandas as pd
import streamlit as st
from database import (
    BASE_DIR,
    clear_db_cache,
    sync_capa_from_checklist,
    compress_and_save_evidence,
    log_system_event,
)
from auth import get_current_user, has_permission, get_user_scope, ROLE_LABELS_AR
from email_notifier import notify_f02_approved, notify_audit_closed_with_capa, _get_smtp_config
from logger_setup import sys_logger
from tabs.tab_qualifications import find_auditor_row_by_name, render_single_auditor_dossier
from utils import (
    QUARTERS_LIST,
    make_plan_key,
    clean_text,
    strip_arabic_titles,
    format_date_ar,
    parse_date_safe,
    get_arabic_day_name,
    check_audit_workflow_state,
    verify_pin_with_lockout,
    compute_audit_payload_hash,
)


def get_current_quarter_name(month: int) -> str:
    idx = (month - 1) // 3
    return QUARTERS_LIST[idx]


REQUIRED_SIGNATURES_MAP = {
    "إخطار المراجعة (IMP-IA-F02) — مدير إدارة توكيد الجودة": ("IMP-IA-F02", "qa_manager"),
    "إخطار المراجعة (IMP-IA-F02) — المراجع عليه (مدير الإدارة)": ("IMP-IA-F02", "auditee"),
    "قائمة المراجعة (IMP-IA-F03) — القائم بالمراجعة": ("IMP-IA-F03", "auditor"),
    "تقرير المراجعة (IMP-IA-F04) — القائم بالمراجعة (رئيس الفريق)": ("IMP-IA-F04", "auditor"),
    "تقرير المراجعة (IMP-IA-F04) — المراجع عليه بالعلم": ("IMP-IA-F04", "auditee"),
}


def find_signer_id_by_name(target_name: str, signer_map: dict):
    """مطابقة دقيقة لاسم الموقّع دون التباس مع الأسماء المتشابهة."""
    raw_target = clean_text(target_name)
    if not raw_target or not signer_map:
        return None

    for full_name, uid in signer_map.items():
        if clean_text(full_name) == raw_target:
            return uid

    clean_target = strip_arabic_titles(raw_target)
    if not clean_target:
        return None
    exact_stripped = [uid for full_name, uid in signer_map.items() if strip_arabic_titles(full_name) == clean_target]
    if len(exact_stripped) == 1:
        return exact_stripped[0]

    partial = [
        uid for full_name, uid in signer_map.items()
        if clean_target in strip_arabic_titles(full_name) or strip_arabic_titles(full_name) in clean_target
    ]
    if len(partial) == 1:
        return partial[0]

    return None


def _is_role_eligible_for_slot(user_obj: dict, role_key: str, selected_factory: str, selected_dept: str) -> tuple[bool, str]:
    """التحقق من أهلية الدور الوظيفي ونطاق المستخدم النشط لتوقيع الموضع المطلوب."""
    if not user_obj or user_obj.get("id") is None:
        return False, "❌ لا يوجد مستخدم نشط مسجل الدخول."

    u_role = str(user_obj.get("role") or "").lower().strip()
    u_fac = clean_text(user_obj.get("factory") or "")
    u_dept = clean_text(user_obj.get("department") or "")
    sel_fac_c = clean_text(selected_factory)
    sel_dept_c = clean_text(selected_dept)

    if role_key == "qa_manager":
        if u_role not in ("admin", "quality_manager"):
            return False, "⛔ التوقيع بصفة (مدير توكيد الجودة) مقتصر على دوري مدير الجودة أو مدير النظام فقط."
        return True, ""

    if role_key == "auditor":
        if u_role not in ("admin", "quality_manager", "auditor"):
            return False, "⛔ التوقيع بصفة (المراجع الداخلي) غير متاح للجهة المراجع عليها."
        return True, ""

    if role_key == "auditee":
        if u_role == "auditee":
            if u_fac and u_fac != "الكل" and sel_fac_c and u_fac != sel_fac_c:
                return False, "⛔ حسابك مقيد بمصنع آخر ولا يحق له التوقيع لهذه الجهة."
            if not u_dept or (sel_dept_c and u_dept != sel_dept_c):
                return False, "⛔ حسابك مقيد بإدارة أخرى ولا يحق له التوقيع كمراجع عليه لهذه الإدارة."
            return True, ""
        if u_role in ("admin", "quality_manager", "auditor") and u_dept and sel_dept_c and u_dept == sel_dept_c:
            if not u_fac or u_fac == "الكل" or not sel_fac_c or u_fac == sel_fac_c:
                return True, ""
        return False, "⛔ التوقيع بصفة (المراجع عليه) مقتصر على ممثل الإدارة المراجع عليها فقط."

    return False, f"⛔ موضع توقيع غير معروف: {role_key}"


def _does_active_user_match_name(curr_u: dict, expected_name: str, signer_map: dict) -> bool:
    """التحقق من تطابق المستخدم النشط مع الشخص المعين لموضع التوقيع."""
    if not curr_u or curr_u.get("id") is None:
        return False
    matched_uid = find_signer_id_by_name(expected_name, signer_map)
    if matched_uid is not None:
        return int(matched_uid) == int(curr_u["id"])
    exp_clean = strip_arabic_titles(expected_name)
    cur_clean = strip_arabic_titles(curr_u.get("full_name", ""))
    return bool(exp_clean and cur_clean and exp_clean == cur_clean)


def _resolve_safe_evidence_path(rel_p: str) -> str | None:
    """التحقق من وجود ملف الصورة فعلياً على القرص وداخل مجلد النظام."""
    clean_rel = str(rel_p or "").strip()
    if not clean_rel:
        return None
    base_real = os.path.realpath(BASE_DIR)
    cand = os.path.realpath(os.path.join(base_real, clean_rel.lstrip("/\\")))
    try:
        if os.path.commonpath([base_real, cand]) != base_real:
            return None
    except ValueError:
        return None
    if os.path.isfile(cand):
        return cand
    return None


def _parse_due_date_strict(val: str) -> tuple[bool, str]:
    s = str(val or "").strip()
    if not s:
        return True, ""
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return True, datetime.strptime(s[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return False, s


def _fetch_dept_docs_list(conn, factory: str, dept: str) -> list:
    docs_list = [
        dict(d) for d in conn.execute(
            "SELECT * FROM dept_documents WHERE factory = ? AND department = ? ORDER BY id ASC",
            (factory, dept)
        ).fetchall()
    ]
    if not docs_list and dept:
        docs_list = [
            dict(d) for d in conn.execute(
                "SELECT * FROM dept_documents WHERE department = ? ORDER BY id ASC",
                (dept,)
            ).fetchall()
        ]
    return docs_list


def _extract_nc_items_from_df(edited_df: pd.DataFrame) -> list:
    """استخراج بنود عدم المطابقة من جدول الـ Checklist لمزامنتها مع جدول capa_actions."""
    if edited_df is None or edited_df.empty:
        return []
    nc_items = []
    for _, row in edited_df.iterrows():
        ver_val = str(row["الحالة"] or "").strip()
        if ver_val == "غير مطابق":
            clause_ref = str(row["كود الوثيقة"] or "").strip()
            q_txt = str(row["بند المراجعة"] or "").strip()
            ev_txt = str(row["ما تم التحقق منه (الدلائل)"] or "").strip()
            desc = f"{q_txt} — الدلائل: {ev_txt}" if ev_txt else q_txt
            nc_items.append({
                "action_number": str(row["رقم الإجراء"] or "").strip(),
                "clause_ref": clause_ref,
                "nc_description": desc,
                "item_key": f"{clean_text(clause_ref)}|{clean_text(q_txt)}",
            })
    return nc_items


def _build_header_dict_for_hash(
    unique_key: str, factory: str, dept: str, audit_num: str,
    notif_date, audit_date, audit_time: str, audit_type: str,
    auditee_name: str, qa_manager: str, team_records: list,
    gen_res: tuple, eff_res: tuple, opp_res: tuple,
    unreviewed_items: str, checklist_notes: str,
    capa_cnt: int, date_agreed: str, alt_date: str,
    capa_date_agreed: str, capa_alt_date: str, capa_delay_reason: str
) -> dict:
    return {
        "unique_key": unique_key,
        "factory": factory,
        "department": dept,
        "audit_number": audit_num,
        "notification_date": notif_date.strftime("%Y-%m-%d"),
        "audit_date": audit_date.strftime("%Y-%m-%d"),
        "audit_day": get_arabic_day_name(audit_date),
        "audit_time": audit_time,
        "audit_type": audit_type,
        "auditee_name": auditee_name,
        "qa_manager": qa_manager,
        "team_json": json.dumps(team_records, ensure_ascii=False),
        "gen_result_1": gen_res[0],
        "gen_result_2": gen_res[1],
        "gen_result_3": gen_res[2],
        "eff_1": eff_res[0],
        "eff_2": eff_res[1],
        "eff_3": eff_res[2],
        "opp_1": opp_res[0],
        "opp_2": opp_res[1],
        "opp_3": opp_res[2],
        "unreviewed_items": unreviewed_items,
        "checklist_notes": checklist_notes,
        "capa_count": str(capa_cnt),
        "date_agreed": date_agreed,
        "alt_date": alt_date,
        "capa_date_agreed": capa_date_agreed,
        "capa_alt_date": capa_alt_date,
        "capa_delay_reason": capa_delay_reason,
    }


def _df_to_archive_hash_rows(edited_df: pd.DataFrame) -> list:
    if edited_df is None or edited_df.empty:
        return []
    rows = []
    for _, row in edited_df.iterrows():
        ver_val = str(row["الحالة"] or "").strip()
        if ver_val != "":
            rows.append({
                "clause_ref": str(row["كود الوثيقة"] or ""),
                "question_text": str(row["بند المراجعة"] or ""),
                "verification": ver_val,
                "notes": str(row["ما تم التحقق منه (الدلائل)"] or ""),
                "action_number": str(row["رقم الإجراء"] or "").strip(),
            })
    return rows


def _upsert_audit_header(
    cur, unique_key: str, factory: str, dept: str, audit_num: str,
    notif_date, audit_date, audit_time: str, audit_type: str,
    auditee_name: str, qa_manager: str, team_records: list,
    gen_res: tuple, eff_res: tuple, opp_res: tuple,
    unreviewed_items: str, checklist_notes: str,
    capa_cnt: int, date_agreed: str, alt_date: str,
    capa_date_agreed: str, capa_alt_date: str, capa_delay_reason: str,
    wf_status: str, docs_snapshot_json: str = None
):
    cur.execute("""
        INSERT INTO audit_headers (
            unique_key, factory, department, audit_number, notification_date,
            audit_date, audit_day, audit_time, audit_type, auditee_name,
            qa_manager, team_json, gen_result_1, gen_result_2, gen_result_3,
            eff_1, eff_2, eff_3, opp_1, opp_2, opp_3,
            unreviewed_items, checklist_notes, capa_count, date_agreed, alt_date,
            capa_date_agreed, capa_alt_date, capa_delay_reason,
            workflow_status, docs_snapshot_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(unique_key) DO UPDATE SET
            factory = excluded.factory,
            department = excluded.department,
            audit_number = excluded.audit_number,
            notification_date = excluded.notification_date,
            audit_date = excluded.audit_date,
            audit_day = excluded.audit_day,
            audit_time = excluded.audit_time,
            audit_type = excluded.audit_type,
            auditee_name = excluded.auditee_name,
            qa_manager = excluded.qa_manager,
            team_json = excluded.team_json,
            gen_result_1 = excluded.gen_result_1,
            gen_result_2 = excluded.gen_result_2,
            gen_result_3 = excluded.gen_result_3,
            eff_1 = excluded.eff_1,
            eff_2 = excluded.eff_2,
            eff_3 = excluded.eff_3,
            opp_1 = excluded.opp_1,
            opp_2 = excluded.opp_2,
            opp_3 = excluded.opp_3,
            unreviewed_items = excluded.unreviewed_items,
            checklist_notes = excluded.checklist_notes,
            capa_count = excluded.capa_count,
            date_agreed = excluded.date_agreed,
            alt_date = excluded.alt_date,
            capa_date_agreed = excluded.capa_date_agreed,
            capa_alt_date = excluded.capa_alt_date,
            capa_delay_reason = excluded.capa_delay_reason,
            workflow_status = excluded.workflow_status,
            docs_snapshot_json = COALESCE(excluded.docs_snapshot_json, audit_headers.docs_snapshot_json)
    """, (
        unique_key, factory, dept, audit_num, notif_date.strftime("%Y-%m-%d"),
        audit_date.strftime("%Y-%m-%d"), get_arabic_day_name(audit_date), audit_time, audit_type, auditee_name,
        qa_manager, json.dumps(team_records, ensure_ascii=False),
        gen_res[0], gen_res[1], gen_res[2],
        eff_res[0], eff_res[1], eff_res[2],
        opp_res[0], opp_res[1], opp_res[2],
        unreviewed_items, checklist_notes, str(capa_cnt), date_agreed, alt_date,
        capa_date_agreed, capa_alt_date, capa_delay_reason,
        wf_status, docs_snapshot_json
    ))


def _save_archive_rows(cur, unique_key: str, factory: str, audit_type: str, dept: str,
                       audit_num: str, audit_date_str: str, auditee_name: str,
                       qa_manager: str, lead_name: str, edited_df: pd.DataFrame, wf_status: str) -> int:
    cur.execute("DELETE FROM audit_archive WHERE unique_key = ?", (unique_key,))
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    saved_rows_count = 0
    for _, row in edited_df.iterrows():
        ver_val = str(row["الحالة"] or "").strip()
        if ver_val != "":
            saved_rows_count += 1
            cur.execute("""
                INSERT INTO audit_archive (
                    factory_name, col_a_info, department, audit_number, audit_date,
                    col_e_info, col_f_info, auditor_name, clause_ref, question_text,
                    verification, notes, action_number, unique_key, audit_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                factory,
                audit_type,
                dept,
                audit_num,
                audit_date_str,
                auditee_name,
                qa_manager,
                lead_name,
                row["كود الوثيقة"],
                row["بند المراجعة"],
                ver_val,
                row["ما تم التحقق منه (الدلائل)"],
                str(row["رقم الإجراء"] or "").strip(),
                unique_key,
                wf_status,
                now_str
            ))
    return saved_rows_count


def sync_draft_and_save_signature(
    conn, unique_key: str, factory: str, dept: str, audit_num: str,
    notif_date, audit_date, audit_time: str, audit_type: str,
    auditee_name: str, qa_manager: str, team_records: list,
    gen_res: tuple, eff_res: tuple, opp_res: tuple,
    unreviewed_items: str, checklist_notes: str,
    capa_cnt: int, date_agreed: str, alt_date: str,
    capa_date_agreed: str, capa_alt_date: str, capa_delay_reason: str,
    edited_df: pd.DataFrame,
    f_code: str, r_key: str, signer_info: dict, sig_date_obj,
    can_write_audit_body: bool = True,
    delegation_note: str = "",
):
    """حفظ المسودة كاملة ومزامنة الـ CAPA ثم اعتماد التوقيع مع البصمة الرقمية SHA-256."""
    cur_wf = check_audit_workflow_state(conn, unique_key)
    if cur_wf == "CLOSE":
        raise PermissionError("🔒 لا يمكن تعديل المراجعة أو توقيعاتها بعد الاعتماد النهائي (CLOSE).")

    curr_u = get_current_user() or {}
    if not curr_u or curr_u.get("id") is None or int(signer_info.get("id", -1)) != int(curr_u.get("id", -2)):
        raise PermissionError("⛔ عدم تطابق هوية الموقّع مع المستخدم النشط في الجلسة.")
    if clean_text(signer_info.get("full_name", "")) != clean_text(curr_u.get("full_name", "")):
        raise PermissionError("⛔ عدم تطابق اسم الموقّع مع الحساب النشط.")

    eligible, elig_err = _is_role_eligible_for_slot(curr_u, r_key, factory, dept)
    if not eligible:
        raise PermissionError(elig_err)

    wf_to_save = "OPEN"
    lead_name = team_records[0]["full_name"] if team_records else ""
    audit_date_str = audit_date.strftime("%Y-%m-%d")

    docs_list = _fetch_dept_docs_list(conn, factory, dept)
    hdr_dict = _build_header_dict_for_hash(
        unique_key, factory, dept, audit_num,
        notif_date, audit_date, audit_time, audit_type,
        auditee_name, qa_manager, team_records,
        gen_res, eff_res, opp_res,
        unreviewed_items, checklist_notes,
        capa_cnt, date_agreed, alt_date,
        capa_date_agreed, capa_alt_date, capa_delay_reason
    )
    arch_hash_rows = _df_to_archive_hash_rows(edited_df)
    p_hash = compute_audit_payload_hash(hdr_dict, docs=docs_list, archive_rows=arch_hash_rows, form_code=f_code)

    cur = conn.cursor()
    if can_write_audit_body:
        _upsert_audit_header(
            cur, unique_key, factory, dept, audit_num,
            notif_date, audit_date, audit_time, audit_type, auditee_name,
            qa_manager, team_records, gen_res, eff_res, opp_res,
            unreviewed_items, checklist_notes, capa_cnt, date_agreed, alt_date,
            capa_date_agreed, capa_alt_date, capa_delay_reason, wf_to_save
        )
        if edited_df is not None:
            _save_archive_rows(
                cur, unique_key, factory, audit_type, dept, audit_num,
                audit_date_str, auditee_name, qa_manager, lead_name, edited_df, wf_to_save
            )
            nc_items = _extract_nc_items_from_df(edited_df)
            sync_capa_from_checklist(
                conn, unique_key, factory, dept, nc_items,
                responsible_default=auditee_name, due_date_default=capa_alt_date
            )

    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sig_dt_str = sig_date_obj.strftime("%Y-%m-%d")
    cur.execute("""
        INSERT INTO audit_signatures (
            unique_key, form_code, role_key, signer_id, signer_name, signed_date, signed_at, payload_hash
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(unique_key, form_code, role_key) DO UPDATE SET
            signer_id = excluded.signer_id,
            signer_name = excluded.signer_name,
            signed_date = excluded.signed_date,
            signed_at = excluded.signed_at,
            payload_hash = excluded.payload_hash
    """, (
        unique_key, f_code, r_key, signer_info["id"], signer_info["full_name"], sig_dt_str, now_ts, p_hash
    ))
    conn.commit()
    clear_db_cache()

    del_txt = f" | تفويض: {delegation_note}" if delegation_note else ""
    log_system_event(
        conn,
        username=curr_u.get("username", ""),
        full_name=curr_u.get("full_name", ""),
        role=curr_u.get("role", ""),
        action="SIGN_FORM",
        target=f"{unique_key}:{f_code}:{r_key}",
        details=f"توقيع إلكتروني باسم ({signer_info['full_name']}) على {f_code} ({r_key}){del_txt}"
    )
    sys_logger.info(f"SIGN_FORM: uk={unique_key} form={f_code} role={r_key} signer={signer_info['full_name']} by_session={curr_u.get('username')}")


def save_single_signature(conn, unique_key: str, f_code: str, r_key: str, signer_info: dict, sig_date_obj, payload_hash: str = ""):
    if check_audit_workflow_state(conn, unique_key) == "CLOSE":
        raise PermissionError("🔒 لا يمكن تعديل التوقيعات لمراجعة مغلقة (CLOSE).")
    curr_u = get_current_user() or {}
    if not curr_u or curr_u.get("id") is None or int(signer_info.get("id", -1)) != int(curr_u.get("id", -2)):
        raise PermissionError("⛔ عدم تطابق هوية الموقّع مع المستخدم النشط في الجلسة.")

    now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sig_dt_str = sig_date_obj.strftime("%Y-%m-%d")
    conn.execute("""
        INSERT INTO audit_signatures (
            unique_key, form_code, role_key, signer_id, signer_name, signed_date, signed_at, payload_hash
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(unique_key, form_code, role_key) DO UPDATE SET
            signer_id = excluded.signer_id,
            signer_name = excluded.signer_name,
            signed_date = excluded.signed_date,
            signed_at = excluded.signed_at,
            payload_hash = excluded.payload_hash
    """, (
        unique_key, f_code, r_key, signer_info["id"], signer_info["full_name"], sig_dt_str, now_ts, payload_hash
    ))
    conn.commit()
    clear_db_cache()


def _section_header(num_badge: str, title: str, subtitle: str = ""):
    safe_badge = html.escape(str(num_badge or ""), quote=True)
    safe_title = html.escape(str(title or ""), quote=True)
    safe_sub = html.escape(str(subtitle or ""), quote=True)
    sub_html = f'<span style="font-size: 12.5px; color: #94A3B8; margin-right: 10px;">{safe_sub}</span>' if subtitle else ""
    st.markdown(f"""<div style="display: flex; align-items: center; gap: 10px; margin-bottom: 12px; padding-bottom: 8px; border-bottom: 1px solid rgba(255,255,255,0.08);">
<span style="background: linear-gradient(135deg, #059669 0%, #10B981 100%); color: #FFFFFF; font-weight: 900; font-size: 13px; padding: 3px 10px; border-radius: 7px;">{safe_badge}</span>
<span style="font-size: 16px; font-weight: 800; color: #FFFFFF;">{safe_title}</span>
{sub_html}
</div>""", unsafe_allow_html=True)


def _render_capa_management_section(conn, unique_key: str, selected_factory: str, selected_dept: str):
    """القسم 07: وحدة متابعة الـ CAPA والتحقق من الفعالية والأدلة المصورة المضغوطة."""
    if not has_permission("manage_capa"):
        return

    curr_u = get_current_user() or {}
    u_role = str(curr_u.get("role", "auditee")).lower().strip()
    user_scope = get_user_scope()
    is_restricted = bool(user_scope.get("is_restricted"))
    scope_fac = clean_text(user_scope.get("factory") or "")
    scope_dept = clean_text(user_scope.get("department") or "")

    can_verify_voe = (u_role in ("admin", "quality_manager", "auditor")) and (not is_restricted)

    with st.container(border=True):
        _section_header("07", "متابعة الإجراءات التصحيحية (CAPA) والأدلة الميدانية المصورة", "Root Cause • VoE • Compressed Evidence")

        if is_restricted and not scope_dept:
            st.warning("⚠️ حسابك مقيد كجهة مراجع عليها بدون إدارة محددة، لذا لا يمكن عرض بنود الـ CAPA.")
            return

        scope_col1, scope_col2 = st.columns([1.8, 1.2])
        with scope_col1:
            if is_restricted:
                capa_scope_opts = ["المراجعة الحالية فقط", f"حالات إدارتي ({scope_dept})"]
            else:
                capa_scope_opts = ["المراجعة الحالية فقط", f"جميع حالات مصنع ({selected_factory})", "كافة المصانع"]
            capa_scope = st.radio(
                "نطاق عرض حالات عدم المطابقة:",
                capa_scope_opts,
                horizontal=True,
                key="capa_view_scope",
            )
        with scope_col2:
            status_filter = st.selectbox(
                "تصفية بحالة الـ CAPA:",
                ["الكل", "مفتوح", "قيد التنفيذ", "مغلق"],
                key="capa_status_filter",
            )

        query = "SELECT * FROM capa_actions WHERE 1=1"
        params = []
        if capa_scope == "المراجعة الحالية فقط":
            query += " AND unique_key = ?"
            params.append(unique_key)
        elif not is_restricted and capa_scope.startswith("جميع حالات مصنع"):
            query += " AND TRIM(COALESCE(factory, '')) = ?"
            params.append(clean_text(selected_factory))

        if is_restricted:
            query += " AND TRIM(COALESCE(department, '')) = ?"
            params.append(scope_dept)
            if scope_fac and scope_fac != "الكل":
                query += " AND TRIM(COALESCE(factory, '')) = ?"
                params.append(scope_fac)

        if status_filter != "الكل":
            query += " AND capa_status = ?"
            params.append(status_filter)

        query += " ORDER BY id DESC"
        capa_rows = conn.execute(query, tuple(params)).fetchall()

        if not capa_rows:
            st.info("✅ لا توجد حالات عدم مطابقة (CAPA) مسجلة في النطاق المحدد حالياً.")
            return

        total_c = len(capa_rows)
        open_c = sum(1 for r in capa_rows if r["capa_status"] == "مفتوح")
        prog_c = sum(1 for r in capa_rows if r["capa_status"] == "قيد التنفيذ")
        closed_c = sum(1 for r in capa_rows if r["capa_status"] == "مغلق")

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("إجمالي الإجراءات", total_c)
        m2.metric("🔴 مفتوح", open_c)
        m3.metric("🟡 قيد التنفيذ", prog_c)
        m4.metric("🟢 مغلق (Closed)", closed_c)

        st.markdown('<div style="height: 10px;"></div>', unsafe_allow_html=True)

        for r in capa_rows:
            cid = r["id"]
            act_num = r["action_number"] or f"CAPA-{cid}"
            c_status = r["capa_status"] or "مفتوح"
            v_status = r["voe_status"] or "لم يتم التحقق"
            badge_icon = "🟢" if c_status == "مغلق" else ("🟡" if c_status == "قيد التنفيذ" else "🔴")
            is_closed_capa_for_auditee = (not can_verify_voe) and (c_status == "مغلق")

            exp_title = f"{badge_icon} [{act_num}] — {r['department']} ({r['clause_ref'] or 'بند عام'}) | الحالة: {c_status} | VoE: {v_status}"
            with st.expander(exp_title, expanded=(capa_scope == "المراجعة الحالية فقط" and c_status != "مغلق")):
                st.markdown(f"**وصف حالة عدم المطابقة:** {r['nc_description']}")

                c1, c2 = st.columns(2)
                with c1:
                    root_cause_in = st.text_area(
                        "تحليل السبب الجذري (Root Cause):",
                        value=r["root_cause"] or "",
                        height=85,
                        disabled=is_closed_capa_for_auditee,
                        key=f"capa_rc_{cid}",
                    )
                    resp_in = st.text_input(
                        "المسؤول عن التنفيذ:",
                        value=r["responsible_person"] or "",
                        disabled=is_closed_capa_for_auditee,
                        key=f"capa_resp_{cid}",
                    )
                    st_opts = ["مفتوح", "قيد التنفيذ", "مغلق"] if can_verify_voe else ["مفتوح", "قيد التنفيذ"]
                    if c_status not in st_opts:
                        st_opts.append(c_status)
                    st_idx = st_opts.index(c_status)
                    capa_st_in = st.selectbox(
                        "حالة الإجراء التصحيحي:",
                        st_opts,
                        index=st_idx,
                        disabled=is_closed_capa_for_auditee,
                        key=f"capa_st_{cid}",
                    )

                with c2:
                    corr_act_in = st.text_area(
                        "الإجراء التصحيحي / الوقائي المنفذ (Corrective Action):",
                        value=r["corrective_action"] or "",
                        height=85,
                        disabled=is_closed_capa_for_auditee,
                        key=f"capa_ca_{cid}",
                    )
                    due_in = st.text_input(
                        "تاريخ الاستحقاق (Due Date):",
                        value=r["due_date"] or "",
                        placeholder="YYYY-MM-DD",
                        disabled=is_closed_capa_for_auditee,
                        key=f"capa_due_{cid}",
                    )
                    voe_opts = ["لم يتم التحقق", "فعال", "غير فعال"]
                    voe_idx = voe_opts.index(v_status) if v_status in voe_opts else 0
                    voe_st_in = st.selectbox(
                        "التحقق من الفعالية (VoE Status — لفريق الجودة):",
                        voe_opts,
                        index=voe_idx,
                        disabled=(not can_verify_voe),
                        key=f"capa_voe_{cid}",
                    )

                voe_notes_in = st.text_input(
                    "ملاحظات التحقق من الفعالية (VoE Notes):",
                    value=r["voe_notes"] or "",
                    disabled=(not can_verify_voe),
                    key=f"capa_voenotes_{cid}",
                )

                uploaded_imgs = st.file_uploader(
                    "📎 إرفاق صور الأدلة الميدانية للإغلاق (تُضغط وتُحفظ تلقائياً):",
                    type=["png", "jpg", "jpeg", "webp"],
                    accept_multiple_files=True,
                    disabled=is_closed_capa_for_auditee,
                    key=f"capa_files_{cid}",
                )

                try:
                    existing_paths = json.loads(r["evidence_paths_json"] or "[]")
                    if not isinstance(existing_paths, list):
                        existing_paths = []
                except Exception:
                    existing_paths = []

                valid_img_entries = []
                missing_img_names = []
                for rel_p in existing_paths:
                    safe_full = _resolve_safe_evidence_path(rel_p)
                    if safe_full:
                        valid_img_entries.append((rel_p, safe_full))
                    elif str(rel_p or "").strip():
                        missing_img_names.append(os.path.basename(str(rel_p)))

                if valid_img_entries:
                    st.caption(f"🖼️ الأدلة المرفقة المحفوظة ({len(valid_img_entries)} صورة متاحة على القرص):")
                    img_cols = st.columns(min(4, len(valid_img_entries)))
                    for idx_img, (rel_p, full_img_p) in enumerate(valid_img_entries):
                        with img_cols[idx_img % 4]:
                            st.image(full_img_p, caption=os.path.basename(str(rel_p)), width="stretch")

                if missing_img_names:
                    st.warning(f"⚠️ تنبيه: تعذّر العثور على ({len(missing_img_names)}) ملف دليل مصور على القرص: {', '.join(missing_img_names)}")

                if not is_closed_capa_for_auditee:
                    if st.button(f"💾 حفظ تحديثات الإجراء ({act_num})", key=f"save_capa_btn_{cid}", type="primary"):
                        if not has_permission("manage_capa"):
                            st.error("⛔ غير مصرح لك بتحديث إجراءات CAPA.")
                            st.stop()

                        db_row = conn.execute("SELECT * FROM capa_actions WHERE id = ?", (cid,)).fetchone()
                        if not db_row:
                            st.error("❌ لم يتم العثور على سجل CAPA المطلوب.")
                            st.stop()

                        if is_restricted:
                            if clean_text(db_row["department"]) != scope_dept or (
                                scope_fac and scope_fac != "الكل" and clean_text(db_row["factory"]) != scope_fac
                            ):
                                st.error("⛔ غير مصرح لك بتعديل إجراء CAPA خارج نطاق إدارتك.")
                                st.stop()

                        if not can_verify_voe:
                            if str(db_row["capa_status"] or "").strip() == "مغلق":
                                st.error("⛔ لا يمكن تعديل إجراء CAPA بعد إغلاقه نهائياً.")
                                st.stop()
                            if capa_st_in == "مغلق":
                                st.error("⛔ إغلاق حالة CAPA نهائياً واعتماد الفعالية (VoE) متاح لفريق الجودة والمراجعين فقط.")
                                st.stop()

                        due_ok, due_norm = _parse_due_date_strict(due_in)
                        if not due_ok:
                            st.error("❌ صيغة تاريخ الاستحقاق غير صحيحة. استخدم الصيغة YYYY-MM-DD.")
                            st.stop()

                        save_voe_st = voe_st_in if can_verify_voe else (db_row["voe_status"] or "لم يتم التحقق")
                        save_voe_notes = voe_notes_in if can_verify_voe else (db_row["voe_notes"] or "")

                        if capa_st_in == "مغلق" and save_voe_st != "فعال":
                            st.warning("⚠️ يُنصح بتعيين حالة التحقق من الفعالية (VoE) إلى (فعال) عند إغلاق الإجراء نهائياً.")

                        try:
                            base_paths = json.loads(db_row["evidence_paths_json"] or "[]")
                            if not isinstance(base_paths, list):
                                base_paths = []
                        except Exception:
                            base_paths = []

                        updated_paths = list(base_paths)
                        if uploaded_imgs:
                            for uf in uploaded_imgs:
                                saved_rel = compress_and_save_evidence(db_row["unique_key"] or unique_key, cid, uf)
                                updated_paths.append(saved_rel)

                        now_ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        conn.execute("""
                            UPDATE capa_actions
                            SET root_cause = ?, corrective_action = ?, responsible_person = ?,
                                due_date = ?, capa_status = ?, voe_status = ?, voe_notes = ?,
                                evidence_paths_json = ?, updated_at = ?
                            WHERE id = ?
                        """, (
                            root_cause_in, corr_act_in, resp_in, due_norm,
                            capa_st_in, save_voe_st, save_voe_notes,
                            json.dumps(updated_paths, ensure_ascii=False), now_ts, cid
                        ))
                        conn.commit()
                        clear_db_cache()
                        log_system_event(
                            conn,
                            username=curr_u.get("username", ""),
                            full_name=curr_u.get("full_name", ""),
                            role=u_role,
                            action="UPDATE_CAPA",
                            target=f"{act_num} ({db_row['department']})",
                            details=f"تحديث CAPA إلى ({capa_st_in}) | VoE: ({save_voe_st}) | مرفقات: {len(updated_paths)}"
                        )
                        sys_logger.info(f"UPDATE_CAPA: action={act_num} status={capa_st_in} voe={save_voe_st} by={curr_u.get('username')}")
                        st.success(f"✅ تم حفظ تحديثات الإجراء ({act_num}) بنجاح.")
                        st.rerun()


def render_tab_exec(conn):
    if not (has_permission("exec_audit") or has_permission("manage_capa")):
        st.error("⛔ غير مصرح لك بالوصول إلى شاشة التنفيذ والتوقيعات.")
        return

    curr_u = get_current_user() or {}
    u_name = curr_u.get("username", "unknown")
    u_fname = curr_u.get("full_name", "غير معروف")
    u_role = str(curr_u.get("role", "auditee")).lower().strip()

    user_scope = get_user_scope()
    is_restricted = bool(user_scope.get("is_restricted"))
    scope_factory = clean_text(user_scope.get("factory") or "")
    scope_dept = clean_text(user_scope.get("department") or "")

    # المراجع عليه يملك حق الرد على CAPA والتوقيع كمراجع عليه، لكن لا يعدّل أسئلة الفحص أو يغلق المراجعة
    is_auditor_or_above = (u_role in ("admin", "quality_manager", "auditor")) and (not is_restricted) and has_permission("exec_audit")

    today_dt = datetime.now().date()
    curr_year = today_dt.year
    curr_q_name = get_current_quarter_name(today_dt.month)

    active_plan = st.session_state.get("active_schedule_item", None)
    if is_restricted and active_plan:
        ap_fac = clean_text(active_plan.get("factory") or "")
        ap_dept = clean_text(active_plan.get("department") or "")
        fac_mismatch = bool(scope_factory and scope_factory != "الكل" and ap_fac != scope_factory)
        dept_mismatch = (not scope_dept) or (ap_dept != scope_dept)
        if fac_mismatch or dept_mismatch:
            active_plan = None
            st.session_state.pop("active_schedule_item", None)

    if is_restricted:
        st.info(
            f"🔒 وضع العزل المؤسسي (**{ROLE_LABELS_AR.get(u_role, u_role)}**): النطاق مقيد بمصنع "
            f"**{scope_factory or 'المخصص'}** وإدارة **{scope_dept or 'غير محددة'}** فقط — "
            f"يمكنك الاطلاع على بنود الفحص واعتماد توقيع (المراجع عليه) وتحديث ردود الـ CAPA في القسم 07."
        )
    elif not is_auditor_or_above:
        st.info(f"ℹ️ صلاحيتك الحالية (**{ROLE_LABELS_AR.get(u_role, u_role)}**): يمكنك مراجعة بنود الفحص، اعتماد التوقيع كـ (مراجع عليه)، وتحديث إجراءات الـ CAPA والأدلة الميدانية في القسم 07.")

    # القسم 1: بيانات المراجعة والتحكم في المسودة
    with st.container(border=True):
        _section_header("01", "بيانات المراجعة والتحكم في المسودة", "OPEN / CLOSE Workflow")

        factories_df = pd.read_sql_query(
            "SELECT DISTINCT factory FROM departments_master WHERE factory IS NOT NULL AND TRIM(factory) != ''",
            conn,
        )
        factories = [clean_text(f) for f in factories_df["factory"].tolist() if clean_text(f)] if not factories_df.empty else ["فيرست ورق", "باك لاين"]
        if is_restricted:
            if scope_factory and scope_factory != "الكل":
                factories = [scope_factory]
            if not scope_dept:
                st.warning("⚠️ لم يتم ربط حسابك بإدارة محددة، لذا لا يمكن عرض أي مراجعات.")
                return

        default_fac_idx = factories.index(clean_text(active_plan["factory"])) if (active_plan and clean_text(active_plan.get("factory")) in factories) else 0

        col1, col2, col3, col4, col5 = st.columns([1.0, 1.25, 1.35, 0.85, 0.9])
        with col1:
            selected_factory = st.selectbox("المصنع:", factories, index=default_fac_idx, key="exec_factory")

        plans_for_fac = conn.execute(
            "SELECT plan_key, plan_year, plan_quarter, plan_status FROM audit_plans_master WHERE TRIM(COALESCE(factory, '')) = ? ORDER BY plan_year DESC, plan_quarter DESC",
            (clean_text(selected_factory),)
        ).fetchall()
        curr_default_pk = make_plan_key(selected_factory, curr_year, curr_q_name)

        cycle_options = {}
        for pr in plans_for_fac:
            lbl = f"{pr['plan_quarter']} {pr['plan_year']}"
            cycle_options[lbl] = pr["plan_key"]
        if curr_default_pk not in cycle_options.values():
            cycle_options[f"{curr_q_name} {curr_year}"] = curr_default_pk

        cycle_labels = list(cycle_options.keys())
        default_cycle_idx = 0
        target_pk = active_plan.get("plan_key") if (active_plan and clean_text(active_plan.get("factory")) == clean_text(selected_factory)) else curr_default_pk
        for i_c, lbl_c in enumerate(cycle_labels):
            if cycle_options[lbl_c] == target_pk:
                default_cycle_idx = i_c
                break

        with col2:
            selected_cycle_lbl = st.selectbox("الدورة الربعية:", cycle_labels, index=default_cycle_idx, key="exec_cycle")
        curr_plan_key = cycle_options[selected_cycle_lbl]

        plan_meta = conn.execute("SELECT * FROM audit_plans_master WHERE plan_key = ?", (curr_plan_key,)).fetchone()
        sched_curr_df = pd.read_sql_query(
            "SELECT * FROM audit_schedule WHERE plan_key = ? ORDER BY id ASC",
            conn,
            params=(curr_plan_key,)
        )

        if is_restricted:
            dept_mask = sched_curr_df["department"].fillna("").apply(clean_text) == scope_dept
            if scope_factory and scope_factory != "الكل":
                dept_mask = dept_mask & (sched_curr_df["factory"].fillna("").apply(clean_text) == scope_factory)
            sched_curr_df = sched_curr_df[dept_mask].copy()

        if sched_curr_df.empty:
            if is_restricted:
                st.warning(f"⚠️ لا توجد مراجعة مجدولة لإدارتك (**{scope_dept}**) في (**{selected_factory} — {selected_cycle_lbl}**).")
            else:
                st.warning(f"⚠️ لا توجد إدارات مدرجة في قائمة توزيع (**{selected_factory} — {selected_cycle_lbl}**). يرجى أولاً إضافة الإدارات في تبويب **(📅 خطة توزيع المراجعين)**.")
            return

        if plan_meta and str(plan_meta["plan_status"] or "OPEN").upper() != "APPROVED" and not is_restricted:
            st.info(f"ℹ️ ملاحظة: قائمة توزيع **{selected_cycle_lbl}** ما زالت بحالة مسودة (OPEN). يُفضل اعتمادها في التبويب الأول قبل تنفيذ المراجعات.")

        depts = sched_curr_df["department"].tolist()
        default_dept_idx = depts.index(active_plan["department"]) if (active_plan and active_plan.get("department") in depts) else 0

        with col3:
            selected_dept = st.selectbox("الإدارة المراجع عليها:", depts, index=default_dept_idx, key="exec_dept")

        matched_row_df = sched_curr_df[sched_curr_df["department"] == selected_dept]
        sched_context = matched_row_df.iloc[0].to_dict() if not matched_row_df.empty else {}

        with col4:
            plan_yr_ctx = int(sched_context.get("plan_year") or curr_year)
            default_audit_num = sched_context.get("audit_number") or f"{((today_dt.month - 1) // 3) + 1}/{plan_yr_ctx}"
            audit_number = st.text_input("رقم المراجعة:", value=default_audit_num, disabled=True)
        with col5:
            audit_type = st.selectbox("نوع المراجعة:", ["مخططة", "غير مخططة", "متابعة"], key="exec_audit_type")

        base_unique_key = f"{selected_factory}_{selected_dept}_{audit_number}".replace(" ", "_").replace("/", "-")
        base_wf_state = check_audit_workflow_state(conn, base_unique_key)
        is_followup_record = (audit_type == "متابعة" and base_wf_state == "CLOSE")
        unique_key = f"{base_unique_key}_FOLLOWUP" if is_followup_record else base_unique_key

        if is_followup_record:
            st.info(f"🔁 وضع مراجعة المتابعة: تم فتح سجل مستقل (`{unique_key}`) حفاظاً على المراجعة الأصلية المغلقة (`{base_unique_key}`).")

        wf_state = check_audit_workflow_state(conn, unique_key)
        is_closed_permanently = (wf_state == "CLOSE")
        lock_audit_fields = is_closed_permanently or (not is_auditor_or_above)

        safe_uk_html = html.escape(str(unique_key), quote=True)
        if is_closed_permanently:
            st.markdown(f"""<div class="closed-banner">
🔒 تنبيه: هذه المراجعة (<code>{safe_uk_html}</code>) مُغلقة نهائياً بحالة (CLOSE) ومعتمدة. لا يمكن تعديل بياناتها أو توقيعاتها إلا بصلاحية مدير النظام (Admin) مع توثيق السبب.
</div>""", unsafe_allow_html=True)

            if u_role == "admin":
                with st.expander("🔓 صلاحية مدير النظام (Admin): إعادة فتح المراجعة المغلقة للتعديل الاستثنائي"):
                    st.warning("تحذير حوكمة: إعادة فتح مراجعة مغلقة (CLOSE → OPEN) يتطلب سبباً موثقاً وتأكيد الرمز السري لمدير النظام، وسيتم تسجيل الحدث في سجل التدقيق المركزي.")
                    reopen_reason = st.text_input(
                        "سبب إعادة الفتح والتعديل (إلزامي):",
                        placeholder="مثال: تصحيح تقييم بند أو إعادة اعتماد توقيع بعد مراجعة الجودة",
                        key=f"reopen_reason_{unique_key}",
                    )
                    clear_old_sigs = st.checkbox(
                        "مسح التوقيعات السابقة لإعادة اعتمادها بعد التعديل (موصى به)",
                        value=True,
                        key=f"reopen_clear_sigs_{unique_key}",
                    )
                    admin_reopen_pin = st.text_input(
                        "أدخل الرمز السري (PIN) الخاص بحساب Admin:",
                        type="password",
                        key=f"reopen_pin_{unique_key}",
                    )
                    if st.button("🔓 تأكيد إعادة فتح المراجعة للتعديل", type="primary", key=f"reopen_btn_{unique_key}"):
                        if str((get_current_user() or {}).get("role") or "").lower().strip() != "admin":
                            st.error("⛔ هذه العملية مقتصرة على مدير النظام (Admin) فقط.")
                            st.stop()
                        if not reopen_reason.strip():
                            st.error("❌ يرجى كتابة سبب إعادة الفتح أولاً لتوثيقه في سجل التدقيق.")
                            st.stop()
                        ok_pin, _, pin_err = verify_pin_with_lockout(curr_u["id"], admin_reopen_pin, conn=conn)
                        if not ok_pin:
                            st.error(pin_err)
                            st.stop()

                        try:
                            cur_re = conn.cursor()
                            cur_re.execute("UPDATE audit_headers SET workflow_status = 'OPEN' WHERE unique_key = ?", (unique_key,))
                            cur_re.execute("UPDATE audit_archive SET audit_status = 'OPEN' WHERE unique_key = ?", (unique_key,))
                            if not is_followup_record:
                                if sched_context.get("id"):
                                    cur_re.execute(
                                        "UPDATE audit_schedule SET actual_day = '', actual_date = '', status = 'مخطط' WHERE id = ? OR unique_key = ?",
                                        (int(sched_context["id"]), unique_key),
                                    )
                                else:
                                    cur_re.execute(
                                        "UPDATE audit_schedule SET actual_day = '', actual_date = '', status = 'مخطط' WHERE unique_key = ?",
                                        (unique_key,),
                                    )
                            if clear_old_sigs:
                                cur_re.execute("DELETE FROM audit_signatures WHERE unique_key = ?", (unique_key,))
                            conn.commit()
                            clear_db_cache()
                            log_system_event(
                                conn,
                                username=u_name,
                                full_name=u_fname,
                                role="admin",
                                action="REOPEN_CLOSED_AUDIT",
                                target=unique_key,
                                details=f"إعادة فتح مراجعة مغلقة (CLOSE -> OPEN) | السبب: {reopen_reason.strip()} | مسح التوقيعات: {'نعم' if clear_old_sigs else 'لا'}"
                            )
                            sys_logger.warning(
                                f"REOPEN_CLOSED_AUDIT: uk={unique_key} clear_sigs={clear_old_sigs} reason={reopen_reason.strip()} by={u_name}"
                            )
                            st.success("🔓 تم إعادة فتح المراجعة بحالة (OPEN) وتوثيق السبب في سجل التدقيق.")
                            st.rerun()
                        except Exception as ex:
                            conn.rollback()
                            sys_logger.exception(f"Error reopening audit {unique_key}: {ex}")
                            st.error(f"❌ تعذّر إعادة فتح المراجعة: {ex}")
        elif wf_state == "OPEN":
            st.markdown(f"""<div class="draft-banner">
📝 يوجد مسودة محفوظة بحالة (OPEN) لهذه المراجعة (<code>{safe_uk_html}</code>). تم استرجاع الإجابات المحفوظة تلقائياً لاستكمالها.
</div>""", unsafe_allow_html=True)

        saved_hdr_row = conn.execute("SELECT * FROM audit_headers WHERE unique_key = ?", (unique_key,)).fetchone()
        saved_hdr = dict(saved_hdr_row) if saved_hdr_row else {}

        depts_master_df = pd.read_sql_query(
            "SELECT department, manager_name FROM departments_master WHERE factory = ?",
            conn,
            params=(selected_factory,)
        )

        default_mgr = saved_hdr.get("auditee_name", "")
        if not default_mgr and not depts_master_df.empty and selected_dept in depts_master_df["department"].values:
            match_mgr = depts_master_df[depts_master_df["department"] == selected_dept]["manager_name"].values
            if len(match_mgr) > 0:
                default_mgr = match_mgr[0] or ""

        planned_dt_val = parse_date_safe(saved_hdr.get("audit_date") or sched_context.get("planned_date"))
        notif_dt_val = parse_date_safe(saved_hdr.get("notification_date"))

        col5_d, col6_d, col7_d, col8_d = st.columns(4)
        with col5_d:
            notif_date = st.date_input("تاريخ الإخطار:", value=notif_dt_val, disabled=lock_audit_fields)
        with col6_d:
            audit_date = st.date_input("التاريخ الفعلي لتنفيذ المراجعة:", value=planned_dt_val, disabled=lock_audit_fields)
        with col7_d:
            audit_time = st.text_input("توقيت المراجعة:", value=saved_hdr.get("audit_time") or "11:00 ص", disabled=lock_audit_fields)
        with col8_d:
            auditee_name = st.text_input("المراجع عليه (مدير الإدارة / المختص):", value=default_mgr, disabled=lock_audit_fields)

    # القسم 2: فريق المراجعة الداخلية
    with st.container(border=True):
        _section_header("02", "فريق المراجعة الداخلية والاتفاق على الموعد", "IMP-IA-F02")
        auditors_df = pd.read_sql_query("SELECT * FROM auditors_team", conn)
        qa_users_df = pd.read_sql_query("SELECT id, full_name FROM users_sign WHERE is_active = 1", conn)

        qa_mgr_default_name = ""
        if not depts_master_df.empty:
            qa_dept_rows = depts_master_df[depts_master_df["department"].fillna("").str.contains("توكيد الجودة")]
            if not qa_dept_rows.empty:
                qa_mgr_default_name = str(qa_dept_rows.iloc[0]["manager_name"] or "").strip()

        c_team1, c_team2 = st.columns([2, 1])
        with c_team1:
            auditor_names = auditors_df["full_name"].tolist() if not auditors_df.empty else []
            default_aud_list = []
            if saved_hdr.get("team_json"):
                try:
                    t_saved = json.loads(saved_hdr["team_json"])
                    default_aud_list = [m["full_name"] for m in t_saved if m.get("full_name")]
                    for nm in default_aud_list:
                        if nm not in auditor_names:
                            auditor_names.insert(0, nm)
                except Exception:
                    pass
            if not default_aud_list:
                assigned_aud = str(sched_context.get("auditor_name") or "").strip()
                if assigned_aud:
                    matched_names = [
                        n for n in auditor_names
                        if strip_arabic_titles(n) == strip_arabic_titles(assigned_aud)
                        or assigned_aud in n or n in assigned_aud
                    ]
                    if matched_names:
                        default_aud_list = [matched_names[0]]
                    else:
                        auditor_names.insert(0, assigned_aud)
                        default_aud_list = [assigned_aud]
                elif auditor_names:
                    default_aud_list = [auditor_names[0]]

            selected_auditors = st.multiselect(
                "أعضاء فريق المراجعة:",
                auditor_names,
                default=default_aud_list,
                disabled=lock_audit_fields
            )
        with c_team2:
            qa_names = qa_users_df["full_name"].tolist() if not qa_users_df.empty else []
            if qa_mgr_default_name and qa_mgr_default_name not in qa_names:
                qa_names.insert(0, qa_mgr_default_name)
            if not qa_names:
                qa_names = ["م/ هاني سعد"]

            target_qa = saved_hdr.get("qa_manager") or qa_mgr_default_name
            qa_default_idx = 0
            if target_qa:
                for i, qn in enumerate(qa_names):
                    if strip_arabic_titles(target_qa) == strip_arabic_titles(qn) or target_qa in qn or qn in target_qa:
                        qa_default_idx = i
                        break

            qa_manager = st.selectbox("مدير إدارة توكيد الجودة:", qa_names, index=qa_default_idx, disabled=lock_audit_fields)

        team_records = []
        if selected_auditors:
            for idx, name in enumerate(selected_auditors):
                if not auditors_df.empty and name in auditors_df["full_name"].values:
                    row_a = auditors_df[auditors_df["full_name"] == name].iloc[0].to_dict()
                else:
                    row_a = {
                        "full_name": name,
                        "emp_code": "",
                        "job_title": "مراجع داخلي",
                        "auditor_dept": sched_context.get("auditor_dept", "توكيد الجودة"),
                    }
                row_a["team_role"] = "رئيس فريق المراجعة" if idx == 0 else (row_a.get("team_role") or "عضو")
                team_records.append(row_a)

        c_agr1, c_agr2 = st.columns(2)
        with c_agr1:
            agr_idx = 1 if saved_hdr.get("date_agreed") == "لا" else 0
            date_agreed = st.radio("قرار المراجع عليه بخصوص الموعد:", ["نعم", "لا"], index=agr_idx, horizontal=True, disabled=lock_audit_fields)
        with c_agr2:
            alt_date = st.text_input("الموعد البديل (في حالة الرفض خلال 48 ساعة):", value=saved_hdr.get("alt_date") or "", disabled=(date_agreed == "نعم" or lock_audit_fields))

        if team_records and has_permission("view_qualifications"):
            with st.expander("🪪 عرض البطاقة الشخصية وشهادات فريق هذه المراجعة (للرد على المراجع الخارجي)", expanded=False, on_change="rerun") as qual_exp:
                if qual_exp.open:
                    team_names_for_qual = [str(m.get("full_name") or "").strip() for m in team_records if str(m.get("full_name") or "").strip()]
                    sel_team_aud = (
                        st.selectbox("اختر المراجع من فريق هذه المراجعة:", team_names_for_qual, key=f"exec_qual_pick_{unique_key}")
                        if len(team_names_for_qual) > 1
                        else team_names_for_qual[0]
                    )
                    matched_aud_rec = find_auditor_row_by_name(conn, sel_team_aud)
                    if matched_aud_rec:
                        render_single_auditor_dossier(
                            conn, matched_aud_rec,
                            allow_manage=False,
                            key_prefix=f"exec_qual_{unique_key}",
                        )
                    else:
                        st.info(f"ℹ️ المراجع ({sel_team_aud}) غير مسجل في جدول `auditors_team`.")

    # القسم 3: قائمة بنود المراجعة القياسية
    with st.container(border=True):
        _section_header("03", "قائمة بنود المراجعة القياسية (Checklist)", "IMP-IA-F03")

        checklist_df = pd.read_sql_query(
            "SELECT * FROM dept_checklist WHERE factory = ? AND department = ?",
            conn,
            params=(selected_factory, selected_dept)
        )
        if checklist_df.empty and selected_dept:
            checklist_df = pd.read_sql_query(
                "SELECT * FROM dept_checklist WHERE department = ?",
                conn,
                params=(selected_dept,)
            )

        if checklist_df.empty:
            st.warning("⚠️ لا توجد بنود مراجعة مسجلة في جدول `dept_checklist` لهذه الإدارة.")
            return

        if not lock_audit_fields:
            tool_c1, tool_c2, _ = st.columns([1.3, 1.5, 2])
            with tool_c1:
                if st.button("🧹 تصفير الإجابات (مراجعة جديدة)", width="stretch"):
                    st.session_state[f"reset_flag_{unique_key}"] = True
                    st.session_state.pop(f"fetched_map_{unique_key}", None)
                    st.rerun()
            with tool_c2:
                if st.button("🔄 سحب نتائج التحقق المرجعية", width="stretch"):
                    prev_rows = conn.execute(
                        "SELECT question_text, verification, notes FROM audit_archive WHERE department = ? AND verification != '' ORDER BY id DESC",
                        (selected_dept,)
                    ).fetchall()
                    f_map = {}
                    for pr in prev_rows:
                        qk = clean_text(pr["question_text"])
                        if qk and qk not in f_map:
                            f_map[qk] = (pr["verification"], pr["notes"])
                    st.session_state[f"fetched_map_{unique_key}"] = f_map
                    st.session_state.pop(f"reset_flag_{unique_key}", None)
                    st.success(f"✅ تم مطابقة وسحب **{len(f_map)}** بند من الأرشيف المرجعي.")

        arch_saved_rows = conn.execute(
            "SELECT question_text, verification, notes, action_number FROM audit_archive WHERE unique_key = ?",
            (unique_key,)
        ).fetchall()
        saved_answers_map = {}
        for ar in arch_saved_rows:
            qk = clean_text(ar["question_text"])
            if qk:
                saved_answers_map[qk] = (ar["verification"], ar["notes"], ar["action_number"])

        is_reset = st.session_state.get(f"reset_flag_{unique_key}", False)
        fetched_map = st.session_state.get(f"fetched_map_{unique_key}", {})

        ver_list, notes_list, act_list = [], [], []
        for _, row_c in checklist_df.iterrows():
            q_clean = clean_text(row_c["question_text"])
            def_ev = row_c["default_evidence"] or ""

            if is_reset and not lock_audit_fields:
                ver_list.append("")
                notes_list.append("")
                act_list.append("")
            elif q_clean in fetched_map and not lock_audit_fields:
                ver_list.append(fetched_map[q_clean][0] or "")
                notes_list.append(fetched_map[q_clean][1] or def_ev)
                act_list.append("")
            elif q_clean in saved_answers_map:
                ver_list.append(saved_answers_map[q_clean][0] or "")
                notes_list.append(saved_answers_map[q_clean][1] or def_ev)
                act_list.append(saved_answers_map[q_clean][2] or "")
            else:
                ver_list.append("")
                notes_list.append(def_ev)
                act_list.append("")

        prep_df = pd.DataFrame({
            "م": range(1, len(checklist_df) + 1),
            "كود الوثيقة": checklist_df["doc_code"].fillna(""),
            "بند المراجعة": checklist_df["question_text"].fillna(""),
            "ما تم التحقق منه (الدلائل)": notes_list,
            "الحالة": ver_list,
            "رقم الإجراء": act_list,
        })

        edited_df = st.data_editor(
            prep_df,
            width="stretch",
            hide_index=True,
            height=420,
            disabled=True if lock_audit_fields else ["م", "كود الوثيقة", "بند المراجعة"],
            column_config={
                "م": st.column_config.NumberColumn("م", disabled=True, width="small"),
                "كود الوثيقة": st.column_config.TextColumn("كود الوثيقة", disabled=True, width="small"),
                "بند المراجعة": st.column_config.TextColumn("بند المراجعة", disabled=True, width="large"),
                "ما تم التحقق منه (الدلائل)": st.column_config.TextColumn("ما تم التحقق منه (الدلائل)", width="large"),
                "الحالة": st.column_config.SelectboxColumn(
                    "الحالة",
                    options=["", "مطابق", "غير مطابق", "لا ينطبق"],
                    width="small"
                ),
                "رقم الإجراء": st.column_config.TextColumn("رقم الإجراء (إلزامي لغير المطابق)", width="small"),
            }
        )

        checklist_notes = st.text_input(
            "ملاحظات عامة على قائمة المراجعة (تظهر في خانة الملاحظات بنموذج IMP-IA-F03):",
            value=saved_hdr.get("checklist_notes") or "",
            placeholder="اتركه فارغاً ليظهر (لا يوجد) في الطباعة...",
            disabled=lock_audit_fields,
        )

        blank_items_count = int((edited_df["الحالة"].fillna("").str.strip() == "").sum())
        nc_missing_action_mask = (
            (edited_df["الحالة"].fillna("").str.strip() == "غير مطابق") &
            (edited_df["رقم الإجراء"].fillna("").str.strip() == "")
        )
        nc_missing_rows = edited_df[nc_missing_action_mask]["م"].tolist()

        if not lock_audit_fields:
            if blank_items_count > 0:
                b_w1, b_w2 = st.columns([2.5, 1.2])
                with b_w1:
                    st.warning(f"⚠️ تنبيه: يوجد عدد **{blank_items_count}** بند بدون تقييم في عمود (الحالة) — يجب استكمالها قبل الإغلاق النهائي.")
                with b_w2:
                    if st.button(f"☑️ تعيين الفارغ ({blank_items_count}) كـ مطابق", width="stretch", key=f"fill_blanks_{unique_key}"):
                        if check_audit_workflow_state(conn, unique_key) == "CLOSE" or not is_auditor_or_above:
                            st.error("⛔ غير مصرح لك بتعديل بنود الفحص لهذه المراجعة.")
                            st.stop()
                        filled_df = edited_df.copy()
                        empty_mask = filled_df["الحالة"].fillna("").str.strip() == ""
                        filled_df.loc[empty_mask, "الحالة"] = "مطابق"
                        cur_fill = conn.cursor()
                        lead_nm = team_records[0]["full_name"] if team_records else ""
                        _save_archive_rows(
                            cur_fill, unique_key, selected_factory, audit_type, selected_dept,
                            audit_number, audit_date.strftime("%Y-%m-%d"), auditee_name,
                            qa_manager, lead_nm, filled_df, "OPEN"
                        )
                        nc_items_fill = _extract_nc_items_from_df(filled_df)
                        sync_capa_from_checklist(
                            conn, unique_key, selected_factory, selected_dept, nc_items_fill,
                            responsible_default=auditee_name, due_date_default=saved_hdr.get("capa_alt_date") or ""
                        )
                        conn.commit()
                        clear_db_cache()
                        log_system_event(
                            conn, u_name, u_fname, u_role,
                            action="FILL_CHECKLIST_BLANKS",
                            target=unique_key,
                            details=f"تعيين {blank_items_count} بند فارغ كـ (مطابق) ومزامنة {len(nc_items_fill)} بند CAPA"
                        )
                        st.session_state.pop(f"reset_flag_{unique_key}", None)
                        st.session_state.pop(f"fetched_map_{unique_key}", None)
                        st.rerun()

            if nc_missing_rows:
                missing_nums_str = "، ".join([str(x) for x in nc_missing_rows])
                st.error(f"🚨 تنبيه إلزامي: تم اختيار **(غير مطابق)** في البنود رقم (**{missing_nums_str}**) بدون إدخال **(رقم الإجراء)**! لن يُسمح بالإغلاق النهائي (CLOSE) قبل إدخال أرقام الإجراءات التصحيحية.")

    # القسم 4: خلاصة التقرير الفني
    with st.container(border=True):
        _section_header("04", "خلاصة التقرير الفني واتفاق الـ CAPA", "IMP-IA-F04")
        r_col1, r_col2 = st.columns(2)
        with r_col1:
            gen_result_1 = st.text_input("النتيجة العامة (1):", value=saved_hdr.get("gen_result_1") or "تم تنفيذ عملية المراجعة بصورة إيجابية وفعالة.", disabled=lock_audit_fields)
            gen_result_2 = st.text_input("النتيجة العامة (2):", value=saved_hdr.get("gen_result_2") or "تم الحصول على جميع الدلائل المادية المطلوبة من المراجع عليه مما أدى إلى سهولة تنفيذ عملية المراجعة.", disabled=lock_audit_fields)
            gen_result_3 = st.text_input("النتيجة العامة (3):", value=saved_hdr.get("gen_result_3") or "", disabled=lock_audit_fields)
            eff_1 = st.text_input("التوافق والفاعلية (1):", value=saved_hdr.get("eff_1") or "جميع الأنشطة التي تقوم الإدارة بتنفيذها تتوافق مع متطلبات النظام الإداري المتكامل ويتم تطبيقها بفاعلية.", disabled=lock_audit_fields)
            eff_2 = st.text_input("التوافق والفاعلية (2):", value=saved_hdr.get("eff_2") or "", disabled=lock_audit_fields)
            eff_3 = st.text_input("التوافق والفاعلية (3):", value=saved_hdr.get("eff_3") or "", disabled=lock_audit_fields)
        with r_col2:
            opp_1 = st.text_input("فرصة تحسين (1):", value=saved_hdr.get("opp_1") or "", disabled=lock_audit_fields)
            opp_2 = st.text_input("فرصة تحسين (2):", value=saved_hdr.get("opp_2") or "", disabled=lock_audit_fields)
            opp_3 = st.text_input("فرصة تحسين (3):", value=saved_hdr.get("opp_3") or "", disabled=lock_audit_fields)
            unreviewed_items = st.text_input(
                "البنود التي لم تتم مراجعتها:",
                value=saved_hdr.get("unreviewed_items") or "تم المراجعة على جميع البنود المطلوب مراجعتها وفقاً لقائمة المراجعة ولا يوجد بنود لم يتم المراجعة عليها.",
                disabled=lock_audit_fields
            )
            nc_auto_count = int((edited_df["الحالة"].fillna("").str.strip() == "غير مطابق").sum())
            capa_count = st.text_input(
                "عدد طلبات الإجراءات التصحيحية والوقائية (CAPA — يُحسب تلقائياً):",
                value=str(nc_auto_count),
                disabled=True
            )

        st.markdown('<div style="border-top: 1px solid rgba(255,255,255,0.08); margin: 10px 0;"></div>', unsafe_allow_html=True)
        cp_c1, cp_c2, cp_c3 = st.columns([1.1, 1.6, 1.1])
        saved_capa_agr = str(saved_hdr.get("capa_date_agreed") or "").strip()
        capa_agr_opts = ["نعم", "لا", "غير منطبق"]
        capa_agr_idx = capa_agr_opts.index(saved_capa_agr) if saved_capa_agr in capa_agr_opts else (0 if nc_auto_count > 0 else 2)
        with cp_c1:
            capa_date_agreed = st.radio(
                "سادساً: الاتفاق على التاريخ المخطط لتصحيح عدم المطابقة:",
                capa_agr_opts,
                index=capa_agr_idx,
                horizontal=True,
                disabled=lock_audit_fields,
            )
        with cp_c2:
            capa_delay_reason = st.text_input(
                "أسباب عدم الاتفاق (في حالة الإجابة لا):",
                value=saved_hdr.get("capa_delay_reason") or "",
                disabled=(capa_date_agreed != "لا" or lock_audit_fields),
            )
        with cp_c3:
            capa_alt_date = st.text_input(
                "التاريخ المخطط البديل للتنفيذ:",
                value=saved_hdr.get("capa_alt_date") or "",
                placeholder="YYYY-MM-DD",
                disabled=(capa_date_agreed != "لا" or lock_audit_fields),
            )

    # القسم 5: وحدة التوقيع الإلكتروني حسب تسلسل مراحل المراجعة
    with st.container(border=True):
        _section_header("05", "التوقيع الإلكتروني للنماذج حسب مرحلة التنفيذ", "PBKDF2 PIN + SHA-256 Integrity")

        sigs_raw_df = pd.read_sql_query(
            "SELECT form_code, role_key, signer_name, signed_date, signed_at, payload_hash FROM audit_signatures WHERE unique_key = ?",
            conn,
            params=(unique_key,)
        )

        signed_pairs = set()
        signed_names_lookup = {}
        if not sigs_raw_df.empty:
            for _, s_row in sigs_raw_df.iterrows():
                pair = (str(s_row["form_code"]).strip(), str(s_row["role_key"]).strip())
                signed_pairs.add(pair)
                signed_names_lookup[pair] = f"{s_row['signer_name']} ({s_row['signed_date']})"

        missing_signatures_labels = [
            label for label, pair in REQUIRED_SIGNATURES_MAP.items() if pair not in signed_pairs
        ]

        total_req_sigs = len(REQUIRED_SIGNATURES_MAP)
        done_req_sigs = total_req_sigs - len(missing_signatures_labels)

        if not is_closed_permanently:
            if missing_signatures_labels:
                st.info(f"📋 إجمالي التوقيعات المعتمدة لهذه المراجعة: **{done_req_sigs} من {total_req_sigs}** — التوقيع متاح حصرياً للمستخدم النشط المطابق للدور والاسم.")
            else:
                st.success(f"✅ تم استيفاء جميع توقيعات المراحل الثلاث ({total_req_sigs} من {total_req_sigs}) بنجاح. المراجعة جاهزة للإغلاق النهائي.")

            users_df = pd.read_sql_query("SELECT id, full_name FROM users_sign WHERE is_active = 1", conn)
            signer_map = dict(zip(users_df["full_name"], users_df["id"])) if not users_df.empty else {}
            lead_auditor_name = team_records[0]["full_name"] if team_records else ""

            stages_config = [
                {
                    "stage_key": "stage_f02",
                    "title": "مرحلة الإخطار (IMP-IA-F02)",
                    "subtitle": "يُصدر ويُعتمد قبل موعد المراجعة",
                    "form_code": "IMP-IA-F02",
                    "sig_date": notif_date,
                    "slots": [
                        {"role_key": "qa_manager", "role_label": "مدير توكيد الجودة", "auto_name": qa_manager},
                        {"role_key": "auditee", "role_label": "المراجع عليه (مدير الإدارة)", "auto_name": auditee_name},
                    ]
                },
                {
                    "stage_key": "stage_f03",
                    "title": "مرحلة قائمة المراجعة (IMP-IA-F03)",
                    "subtitle": "تُعتمد بعد تنفيذ الـ Checklist",
                    "form_code": "IMP-IA-F03",
                    "sig_date": audit_date,
                    "slots": [
                        {"role_key": "auditor", "role_label": "القائم بالمراجعة", "auto_name": lead_auditor_name},
                    ]
                },
                {
                    "stage_key": "stage_f04",
                    "title": "مرحلة التقرير النهائي (IMP-IA-F04)",
                    "subtitle": "يُعتمد ختاماً بعد حصر النتائج وCAPA",
                    "form_code": "IMP-IA-F04",
                    "sig_date": audit_date,
                    "slots": [
                        {"role_key": "auditor", "role_label": "رئيس فريق المراجعة", "auto_name": lead_auditor_name},
                        {"role_key": "auditee", "role_label": "المراجع عليه بالعلم", "auto_name": auditee_name},
                    ]
                },
            ]

            stage_cols = st.columns(3)
            for idx_s, stg in enumerate(stages_config):
                with stage_cols[idx_s]:
                    with st.container(border=True):
                        f_code = stg["form_code"]
                        stg_done = sum(1 for sl in stg["slots"] if (f_code, sl["role_key"]) in signed_pairs)
                        stg_tot = len(stg["slots"])
                        badge_color = "#10B981" if stg_done == stg_tot else "#F59E0B"

                        safe_stg_title = html.escape(str(stg["title"]), quote=True)
                        safe_stg_sub = html.escape(str(stg["subtitle"]), quote=True)
                        st.markdown(f"""<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:4px;">
<span style="font-size:14.5px; font-weight:800; color:#FFFFFF;">{safe_stg_title}</span>
<span style="background:rgba(255,255,255,0.08); color:{badge_color}; font-size:12px; font-weight:800; padding:2px 8px; border-radius:6px;">{stg_done} / {stg_tot}</span>
</div>
<div style="font-size:12px; color:#94A3B8; margin-bottom:10px;">{safe_stg_sub}</div>""", unsafe_allow_html=True)

                        for sl in stg["slots"]:
                            r_key = sl["role_key"]
                            pair = (f_code, r_key)
                            p_name = str(sl["auto_name"] or "").strip()
                            matched_uid = find_signer_id_by_name(p_name, signer_map)

                            role_ok, role_err_msg = _is_role_eligible_for_slot(curr_u, r_key, selected_factory, selected_dept)
                            active_matches_slot = _does_active_user_match_name(curr_u, p_name, signer_map)

                            st.markdown('<div style="border-top: 1px solid rgba(255,255,255,0.08); margin: 8px 0;"></div>', unsafe_allow_html=True)
                            if pair in signed_pairs:
                                st.success(f"✅ **{sl['role_label']}**\n\n{signed_names_lookup[pair]}")
                            elif not role_ok:
                                st.caption(f"🔒 **{sl['role_label']}**: `{p_name or 'غير محدد'}` — {role_err_msg}")
                            elif not matched_uid:
                                st.markdown(f"⏳ **{sl['role_label']}**: `{p_name or 'غير محدد'}`")
                                st.warning("⚠️ الاسم غير مطابق لمسجل وحيد نشط في `users_sign`")
                            elif not active_matches_slot:
                                st.caption(
                                    f"🔒 **{sl['role_label']}**: `{p_name}` — يجب تسجيل الدخول بحساب ({p_name}) للتوقيع المباشر."
                                )
                            else:
                                st.markdown(f"⏳ **{sl['role_label']}**: `{p_name}`")
                                c_pin, c_btn = st.columns([1.3, 1])
                                with c_pin:
                                    pin_in = st.text_input(
                                        "PIN",
                                        type="password",
                                        placeholder="PIN الخاص بك",
                                        label_visibility="collapsed",
                                        key=f"pin_{stg['stage_key']}_{r_key}_{unique_key}"
                                    )
                                with c_btn:
                                    if st.button("✍️ توقيع", key=f"btn_{stg['stage_key']}_{r_key}_{unique_key}", width="stretch"):
                                        is_valid, signer_info, err_msg = verify_pin_with_lockout(curr_u["id"], pin_in, conn=conn)
                                        if not is_valid:
                                            st.error(err_msg)
                                        else:
                                            try:
                                                sync_draft_and_save_signature(
                                                    conn, unique_key, selected_factory, selected_dept, audit_number,
                                                    notif_date, audit_date, audit_time, audit_type, auditee_name,
                                                    qa_manager, team_records,
                                                    (gen_result_1, gen_result_2, gen_result_3),
                                                    (eff_1, eff_2, eff_3),
                                                    (opp_1, opp_2, opp_3),
                                                    unreviewed_items, checklist_notes,
                                                    nc_auto_count, date_agreed, alt_date,
                                                    capa_date_agreed, capa_alt_date, capa_delay_reason,
                                                    edited_df, f_code, r_key, signer_info, stg["sig_date"],
                                                    can_write_audit_body=is_auditor_or_above
                                                )
                                                if f_code == "IMP-IA-F02" and r_key == "qa_manager":
                                                    try:
                                                        if _get_smtp_config(conn).get("smtp_enabled") == "1":
                                                            notify_f02_approved(
                                                                conn, selected_factory, selected_dept, audit_number,
                                                                audit_date.strftime("%Y-%m-%d"), audit_time, auditee_name, lead_auditor_name
                                                            )
                                                    except Exception as mail_ex:
                                                        sys_logger.warning(f"F02 email notification skipped: {mail_ex}")
                                                st.session_state.pop(f"reset_flag_{unique_key}", None)
                                                st.session_state.pop(f"fetched_map_{unique_key}", None)
                                                st.rerun()
                                            except PermissionError as p_err:
                                                st.error(str(p_err))

            if has_permission("approve_plan") and not is_restricted:
                with st.expander("⚡ أداة سريعة: إصدار واعتماد إخطارات المراجعة (IMP-IA-F02) لجميع إدارات الدورة المختارة دفعة واحدة"):
                    st.caption("تُستخدم هذه الأداة في بداية الربع لتجهيز وحفظ ترويسات الإخطار وتوقيع مدير توكيد الجودة (من حسابه النشط فقط) على جميع الإدارات المجدولة.")
                    b_c1, b_c2 = st.columns([1.5, 1])
                    with b_c1:
                        qa_bulk_pin = st.text_input("أدخل الرمز السري (PIN) الخاص بك (لمدير توكيد الجودة):", type="password", key=f"bulk_f02_pin_{curr_plan_key}")
                    with b_c2:
                        st.markdown('<div style="height: 26px;"></div>', unsafe_allow_html=True)
                        bulk_f02_btn = st.button("⚡ اعتماد توقيع الجودة على كل إخطارات الدورة (F02)", width="stretch")

                    if bulk_f02_btn:
                        qa_role_ok, qa_role_err = _is_role_eligible_for_slot(curr_u, "qa_manager", selected_factory, selected_dept)
                        if not qa_role_ok:
                            st.error(qa_role_err)
                        elif not _does_active_user_match_name(curr_u, qa_manager, signer_map):
                            st.error(f"⛔ يجب أن يكون المستخدم النشط ({u_fname}) مطابقاً لمدير توكيد الجودة المحدد ({qa_manager}).")
                        else:
                            is_valid, signer_info, err_msg = verify_pin_with_lockout(curr_u["id"], qa_bulk_pin, conn=conn)
                            if not is_valid:
                                st.error(err_msg)
                            else:
                                bulk_count = 0
                                for _, s_row in sched_curr_df.iterrows():
                                    b_dept = s_row["department"]
                                    b_num = s_row["audit_number"] or default_audit_num
                                    b_ukey = f"{selected_factory}_{b_dept}_{b_num}".replace(" ", "_").replace("/", "-")

                                    if check_audit_workflow_state(conn, b_ukey) == "CLOSE":
                                        continue

                                    ex_hdr_row = conn.execute("SELECT * FROM audit_headers WHERE unique_key = ?", (b_ukey,)).fetchone()
                                    if not ex_hdr_row:
                                        m_mgr = ""
                                        if not depts_master_df.empty and b_dept in depts_master_df["department"].values:
                                            m_vals = depts_master_df[depts_master_df["department"] == b_dept]["manager_name"].values
                                            m_mgr = m_vals[0] if len(m_vals) > 0 else ""
                                        b_pdate = str(s_row["planned_date"] or audit_date.strftime("%Y-%m-%d"))
                                        b_pday = get_arabic_day_name(parse_date_safe(b_pdate))
                                        b_aud_name = str(s_row["auditor_name"] or "").strip()
                                        b_team = [{"full_name": b_aud_name, "team_role": "رئيس فريق المراجعة"}] if b_aud_name else []
                                        conn.execute("""
                                            INSERT INTO audit_headers (
                                                unique_key, factory, department, audit_number, notification_date,
                                                audit_date, audit_day, audit_time, audit_type, auditee_name,
                                                qa_manager, team_json, date_agreed, workflow_status
                                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN')
                                        """, (
                                            b_ukey, selected_factory, b_dept, b_num, notif_date.strftime("%Y-%m-%d"),
                                            b_pdate, b_pday, "11:00 ص", "مخططة", m_mgr,
                                            qa_manager, json.dumps(b_team, ensure_ascii=False), "نعم"
                                        ))
                                        ex_hdr_dict = {
                                            "unique_key": b_ukey,
                                            "factory": selected_factory,
                                            "department": b_dept,
                                            "audit_number": b_num,
                                            "notification_date": notif_date.strftime("%Y-%m-%d"),
                                            "audit_date": b_pdate,
                                            "audit_time": "11:00 ص",
                                            "audit_type": "مخططة",
                                            "auditee_name": m_mgr,
                                            "qa_manager": qa_manager,
                                            "team_json": json.dumps(b_team, ensure_ascii=False),
                                            "date_agreed": "نعم",
                                            "alt_date": "",
                                        }
                                    else:
                                        ex_hdr_dict = dict(ex_hdr_row)

                                    b_docs = _fetch_dept_docs_list(conn, selected_factory, b_dept)
                                    b_hash = compute_audit_payload_hash(ex_hdr_dict, docs=b_docs, form_code="IMP-IA-F02")
                                    save_single_signature(conn, b_ukey, "IMP-IA-F02", "qa_manager", signer_info, notif_date, payload_hash=b_hash)
                                    bulk_count += 1
                                log_system_event(
                                    conn, u_name, u_fname, u_role,
                                    action="BULK_SIGN_F02",
                                    target=curr_plan_key,
                                    details=f"اعتماد توقيع الجودة الجماعي (IMP-IA-F02) لعدد {bulk_count} إدارة باسم ({signer_info['full_name']})"
                                )
                                sys_logger.info(f"BULK_SIGN_F02: plan={curr_plan_key} count={bulk_count} by={u_name}")
                                st.success(f"✅ تم إصدار وتوقيع إخطارات المراجعة (IMP-IA-F02) لعدد **{bulk_count}** إدارة في الدورة المختارة!")
                                st.rerun()

            eligible_delegate_slots = [
                lbl for lbl, (_, rk) in REQUIRED_SIGNATURES_MAP.items()
                if _is_role_eligible_for_slot(curr_u, rk, selected_factory, selected_dept)[0]
            ]
            if eligible_delegate_slots:
                with st.expander("⚙️ توقيع تفويض / بديل لموضع منفرد (بالحساب النشط فقط)"):
                    st.caption("يُسجَّل التوقيع حصرياً باسم المستخدم النشط المسجّل دخوله بعد التحقق من صلاحية دوره لنوع الموضع ورمز الـ PIN الخاص به.")
                    ex_c1, ex_c2, ex_c3, ex_c4 = st.columns([2, 1.4, 1.1, 1])
                    with ex_c1:
                        chosen_pos_label = st.selectbox("اختر النموذج والموضع:", eligible_delegate_slots, key="ex_pos_lbl")
                    with ex_c2:
                        st.text_input("الموقّع (الحساب النشط):", value=u_fname, disabled=True, key="ex_active_signer_disp")
                    with ex_c3:
                        entered_pin = st.text_input("PIN الخاص بك:", type="password", key="ex_signer_pin")
                    with ex_c4:
                        st.markdown('<div style="height: 26px;"></div>', unsafe_allow_html=True)
                        ex_btn_clicked = st.button("✍️ توقيع بالإنابة", width="stretch", key="ex_sign_btn")
                    delegation_reason = st.text_input(
                        "سبب التفويض / التوقيع البديل (إلزامي عند التوقيع بديلاً عن الاسم المعين):",
                        placeholder="مثال: تكليف بالإنابة أثناء إجازة المسؤول المعين",
                        key=f"ex_del_reason_{unique_key}",
                    )
                    if ex_btn_clicked:
                        f_code, r_key = REQUIRED_SIGNATURES_MAP[chosen_pos_label]
                        role_ok, role_err = _is_role_eligible_for_slot(curr_u, r_key, selected_factory, selected_dept)
                        if not role_ok:
                            st.error(role_err)
                        elif not delegation_reason.strip():
                            st.error("❌ يرجى إدخال سبب التفويض / التوقيع البديل للتوثيق في سجل التدقيق.")
                        else:
                            is_valid, signer_info, err_msg = verify_pin_with_lockout(curr_u["id"], entered_pin, conn=conn)
                            if not is_valid:
                                st.error(err_msg)
                            else:
                                try:
                                    sig_dt = notif_date if f_code == "IMP-IA-F02" else audit_date
                                    sync_draft_and_save_signature(
                                        conn, unique_key, selected_factory, selected_dept, audit_number,
                                        notif_date, audit_date, audit_time, audit_type, auditee_name,
                                        qa_manager, team_records,
                                        (gen_result_1, gen_result_2, gen_result_3),
                                        (eff_1, eff_2, eff_3),
                                        (opp_1, opp_2, opp_3),
                                        unreviewed_items, checklist_notes,
                                        nc_auto_count, date_agreed, alt_date,
                                        capa_date_agreed, capa_alt_date, capa_delay_reason,
                                        edited_df, f_code, r_key, signer_info, sig_dt,
                                        can_write_audit_body=is_auditor_or_above,
                                        delegation_note=delegation_reason.strip(),
                                    )
                                    st.session_state.pop(f"reset_flag_{unique_key}", None)
                                    st.session_state.pop(f"fetched_map_{unique_key}", None)
                                    st.success(f"✅ تم توقيع ({chosen_pos_label}) باسم **{signer_info['full_name']}**")
                                    st.rerun()
                                except PermissionError as p_err:
                                    st.error(str(p_err))

        if not sigs_raw_df.empty:
            with st.expander(f"📜 عرض سجل التوقيعات الإلكترونية المسجلة ({len(sigs_raw_df)} من {total_req_sigs})", expanded=is_closed_permanently):
                disp_df = sigs_raw_df.copy()
                disp_df["بصمة التحقق"] = disp_df["payload_hash"].apply(
                    lambda h: f"🔒 {str(h)[:12].upper()}" if str(h or "").strip() else "—"
                )
                sigs_display_df = disp_df[["form_code", "role_key", "signer_name", "signed_date", "signed_at", "بصمة التحقق"]].rename(columns={
                    "form_code": "النموذج",
                    "role_key": "الموضع",
                    "signer_name": "المُوقّع",
                    "signed_date": "تاريخ التوقيع",
                    "signed_at": "وقت الاعتماد"
                })
                st.dataframe(sigs_display_df, width="stretch", hide_index=True)

    # القسم 6: حفظ المسودة أو الإغلاق النهائي (مخصص لفريق المراجعة والجودة)
    if not is_closed_permanently and is_auditor_or_above:
        with st.container(border=True):
            _section_header("06", "حفظ المسودة (OPEN) أو الإغلاق النهائي للمراجعة (CLOSE)", "Final Commit & Auto-CAPA Sync")
            act_c1, act_c2 = st.columns(2)
            with act_c1:
                save_open_btn = st.button("💾 حفظ كمسودة (OPEN) — للاستكمال لاحقاً", width="stretch")
            with act_c2:
                save_close_btn = st.button("🔒 إغلاق واعتماد نهائي (CLOSE) — وإغلاق الدورة في الخطة", type="primary", width="stretch")

            if save_open_btn or save_close_btn:
                if check_audit_workflow_state(conn, unique_key) == "CLOSE" or not is_auditor_or_above:
                    st.error("⛔ غير مصرح لك بتعديل أو إغلاق هذه المراجعة.")
                    st.stop()

                target_wf_status = "CLOSE" if save_close_btn else "OPEN"

                if target_wf_status == "CLOSE":
                    validation_errors = []

                    if not selected_auditors:
                        validation_errors.append("• يجب اختيار عضو واحد على الأقل في **فريق المراجعة الداخلية**.")

                    if not str(auditee_name or "").strip():
                        validation_errors.append("• يجب إدخال اسم **المراجع عليه (مدير الإدارة / المختص)**.")

                    if blank_items_count > 0:
                        validation_errors.append(f"• يوجد عدد (**{blank_items_count}**) بند في قائمة المراجعة لم يتم تحديد حالته بعد.")

                    if nc_missing_rows:
                        missing_nums_str = "، ".join([str(x) for x in nc_missing_rows])
                        validation_errors.append(f"• يجب إدخال **رقم الإجراء** للبنود المُقيّمة كـ (غير مطابق) وهي البنود رقم: (**{missing_nums_str}**).")

                    if missing_signatures_labels:
                        missing_sigs_bullets = "\n  - " + "\n  - ".join(missing_signatures_labels)
                        validation_errors.append(f"• لم تكتمل التوقيعات الإلكترونية الإلزامية (متبقي **{len(missing_signatures_labels)}** توقيع):{missing_sigs_bullets}")

                    if validation_errors:
                        st.error("⛔ **تعذّر الإغلاق النهائي (CLOSE)! يرجى استيفاء المتطلبات التالية أولاً:**\n\n" + "\n".join(validation_errors))
                        st.stop()

                try:
                    cur = conn.cursor()
                    audit_date_str = audit_date.strftime("%Y-%m-%d")
                    audit_day_ar = get_arabic_day_name(audit_date)
                    lead_name_for_arch = team_records[0]["full_name"] if team_records else ""

                    docs_snapshot_str = None
                    if target_wf_status == "CLOSE":
                        docs_now = _fetch_dept_docs_list(conn, selected_factory, selected_dept)
                        docs_snapshot_str = json.dumps(docs_now, ensure_ascii=False)

                    _upsert_audit_header(
                        cur, unique_key, selected_factory, selected_dept, audit_number,
                        notif_date, audit_date, audit_time, audit_type, auditee_name,
                        qa_manager, team_records,
                        (gen_result_1, gen_result_2, gen_result_3),
                        (eff_1, eff_2, eff_3),
                        (opp_1, opp_2, opp_3),
                        unreviewed_items, checklist_notes,
                        nc_auto_count, date_agreed, alt_date,
                        capa_date_agreed, capa_alt_date, capa_delay_reason,
                        target_wf_status, docs_snapshot_json=docs_snapshot_str
                    )
                    saved_rows_count = _save_archive_rows(
                        cur, unique_key, selected_factory, audit_type, selected_dept,
                        audit_number, audit_date_str, auditee_name, qa_manager,
                        lead_name_for_arch, edited_df, target_wf_status
                    )

                    nc_items = _extract_nc_items_from_df(edited_df)
                    sync_capa_from_checklist(
                        conn, unique_key, selected_factory, selected_dept, nc_items,
                        responsible_default=auditee_name, due_date_default=capa_alt_date
                    )

                    if target_wf_status == "CLOSE" and not is_followup_record:
                        if sched_context.get("id"):
                            cur.execute("""
                                UPDATE audit_schedule
                                SET actual_day = ?, actual_date = ?, status = 'منفذ', unique_key = ?, audit_number = ?
                                WHERE id = ?
                            """, (audit_day_ar, audit_date_str, unique_key, audit_number, int(sched_context["id"])))
                        else:
                            cur.execute("""
                                UPDATE audit_schedule
                                SET actual_day = ?, actual_date = ?, status = 'منفذ', unique_key = ?
                                WHERE TRIM(COALESCE(factory, '')) = ? AND TRIM(COALESCE(department, '')) = ? AND TRIM(COALESCE(audit_number, '')) = ?
                            """, (audit_day_ar, audit_date_str, unique_key, clean_text(selected_factory), clean_text(selected_dept), clean_text(audit_number)))

                    conn.commit()
                    clear_db_cache()
                    st.session_state.pop(f"reset_flag_{unique_key}", None)
                    st.session_state.pop(f"fetched_map_{unique_key}", None)

                    act_code = "CLOSE_AUDIT" if target_wf_status == "CLOSE" else "SAVE_AUDIT_DRAFT"
                    log_system_event(
                        conn, u_name, u_fname, u_role,
                        action=act_code,
                        target=unique_key,
                        details=f"{'إغلاق واعتماد نهائي' if target_wf_status == 'CLOSE' else 'حفظ مسودة'} ({selected_dept}) — البنود: {saved_rows_count} | CAPA: {len(nc_items)}"
                    )
                    sys_logger.info(f"{act_code}: uk={unique_key} items={saved_rows_count} capa={len(nc_items)} by={u_name}")

                    if target_wf_status == "CLOSE":
                        if nc_items:
                            try:
                                if _get_smtp_config(conn).get("smtp_enabled") == "1":
                                    notify_audit_closed_with_capa(
                                        conn, selected_factory, selected_dept, audit_number,
                                        auditee_name, nc_items, due_date_default=capa_alt_date
                                    )
                            except Exception as mail_ex:
                                sys_logger.warning(f"CAPA close email notification skipped: {mail_ex}")
                        st.success(f"🔒 تم إغلاق المراجعة نهائياً (CLOSE) وحفظ ({saved_rows_count}) بند ومزامنة ({len(nc_items)}) إجراء CAPA وتجميد نسخة الوثائق!")
                        st.balloons()
                        st.rerun()
                    else:
                        st.success(f"💾 تم حفظ المسودة بحالة (OPEN) لعدد ({saved_rows_count}) بند ومزامنة ({len(nc_items)}) إجراء CAPA.")
                except Exception as ex:
                    conn.rollback()
                    sys_logger.exception(f"Error saving audit {unique_key}: {ex}")
                    st.error(f"❌ حدث خطأ أثناء الحفظ: {ex}")

    # القسم 7: متابعة الإجراءات التصحيحية (CAPA) والأدلة المصورة
    _render_capa_management_section(conn, unique_key, selected_factory, selected_dept)