import streamlit as st
import pandas as pd
from datetime import datetime
from auth import get_user_scope
from print_templates import (
    render_schedule_matrix_html,
    render_form_f02_html,
    render_form_f03_html,
    render_form_f04_html,
)


def _fetch_docs_for_header(conn, header: dict) -> list:
    fac = str(header.get("factory") or "").strip()
    dept = str(header.get("department") or "").strip()
    if not dept:
        return []
    rows = conn.execute(
        """
        SELECT doc_code, doc_title, issue_no, rev_no
        FROM dept_documents
        WHERE LOWER(TRIM(COALESCE(department, ''))) = LOWER(TRIM(?))
          AND (
              TRIM(COALESCE(factory, '')) = ''
              OR LOWER(TRIM(COALESCE(factory, ''))) = 'الكل'
              OR LOWER(TRIM(COALESCE(factory, ''))) = LOWER(TRIM(?))
          )
        ORDER BY id
        """,
        (dept, fac),
    ).fetchall()
    return [dict(r) for r in rows]


def _fetch_archive_for_header(conn, header: dict) -> list:
    uk = str(header.get("unique_key") or "").strip()
    anum = str(header.get("audit_number") or "").strip()
    dept = str(header.get("department") or "").strip()
    fac = str(header.get("factory") or "").strip()

    rows = []
    if uk:
        rows = conn.execute(
            "SELECT * FROM audit_archive WHERE TRIM(COALESCE(unique_key, '')) = ? ORDER BY id",
            (uk,),
        ).fetchall()

    if not rows and anum and dept:
        rows = conn.execute(
            """
            SELECT * FROM audit_archive
            WHERE TRIM(COALESCE(audit_number, '')) = ?
              AND LOWER(TRIM(COALESCE(department, ''))) = LOWER(TRIM(?))
              AND (
                  TRIM(COALESCE(factory_name, '')) = ''
                  OR LOWER(TRIM(COALESCE(factory_name, ''))) = LOWER(TRIM(?))
              )
            ORDER BY id
            """,
            (anum, dept, fac),
        ).fetchall()

    return [dict(r) for r in rows]


def render_tab_reports(conn):
    """تبويب النماذج الرسمية والتقارير القابلة للطباعة (IMP-IA-F01 / F02 / F03 / F04)"""
    st.markdown(
        '<div class="section-header">🖨️ النماذج الرسمية المعتمدة والتقارير القابلة للطباعة (A4 Print Center)</div>',
        unsafe_allow_html=True,
    )

    user_scope = get_user_scope()
    if user_scope["is_restricted"]:
        st.info(
            f"🔒 وضع العزل المؤسسي (Department Isolation): تُعرض نماذج وتقارير مصنع "
            f"**{user_scope['factory'] or 'المخصص'}** وإدارة **{user_scope['department'] or 'المخصصة'}** فقط."
        )

    form_choice = st.radio(
        "اختر النموذج الرسمي المراد استعراضه وطباعته:",
        [
            "📅 IMS-IA-PLAN / F01 — خطة توزيع المراجعين السنوية",
            "📨 IMP-IA-F02 — إخطار تنفيذ مراجعة داخلية",
            "📋 IMP-IA-F03 — قائمة أسئلة المراجعة الميدانية (Checklist)",
            "📑 IMP-IA-F04 — تقرير المراجعة الداخلية والـ CAPA",
        ],
        horizontal=True,
        key="rep_form_radio",
    )

    # 1. نموذج الخطة السنوية / توزيع المراجعين
    if "IMS-IA-PLAN" in form_choice or "IMP-IA-F01" in form_choice:
        with st.container(border=True):
            c1, c2, c3 = st.columns(3)
            years_df = pd.read_sql_query("SELECT DISTINCT plan_year FROM audit_schedule ORDER BY plan_year DESC", conn)
            y_opts = [int(y) for y in years_df["plan_year"].tolist()] if not years_df.empty else [datetime.now().year]
            with c1:
                sel_yr = st.selectbox("سنة الخطة:", y_opts, key="f01_yr")

            facs_df = pd.read_sql_query("SELECT DISTINCT factory FROM audit_schedule WHERE TRIM(COALESCE(factory,'')) != ''", conn)
            f_opts = facs_df["factory"].tolist() if not facs_df.empty else ["فيرست ورق"]
            if user_scope["is_restricted"] and user_scope["factory"] and user_scope["factory"] in f_opts:
                f_opts = [user_scope["factory"]]
            with c2:
                fac_list = f_opts if (user_scope["is_restricted"] and user_scope["factory"]) else (["الكل"] + f_opts)
                sel_fc = st.selectbox("المصنع:", fac_list, key="f01_fc")

            q_df = pd.read_sql_query(
                "SELECT DISTINCT plan_quarter FROM audit_schedule WHERE plan_year = ? AND TRIM(COALESCE(plan_quarter,'')) != '' ORDER BY plan_quarter",
                conn,
                params=(sel_yr,),
            )
            q_opts = ["الكل"] + (q_df["plan_quarter"].tolist() if not q_df.empty else [])
            with c3:
                sel_qt = st.selectbox("الربع السنوي:", q_opts, key="f01_qt")

        df_p = pd.read_sql_query(
            "SELECT * FROM audit_schedule WHERE plan_year = ? ORDER BY factory, planned_date, department",
            conn,
            params=(sel_yr,),
        )
        if sel_fc != "الكل" and not df_p.empty:
            df_p = df_p[df_p["factory"].fillna("").str.strip() == sel_fc]
        if sel_qt != "الكل" and not df_p.empty:
            df_p = df_p[df_p["plan_quarter"].fillna("").str.strip() == sel_qt]
        if user_scope["is_restricted"] and user_scope["department"] and not df_p.empty:
            df_p = df_p[df_p["department"].fillna("").str.strip() == user_scope["department"]]

        plan_status = "CLOSE"
        if not df_p.empty and "plan_key" in df_p.columns:
            pkeys = [str(k).strip() for k in df_p["plan_key"].dropna().unique().tolist() if str(k).strip()]
            if pkeys:
                placeholders = ",".join("?" for _ in pkeys)
                st_rows = conn.execute(
                    f"SELECT plan_status FROM audit_plans_master WHERE plan_key IN ({placeholders})",
                    pkeys,
                ).fetchall()
                statuses = {str(r["plan_status"] or "").strip().upper() for r in st_rows}
                if "OPEN" in statuses or not statuses:
                    plan_status = "OPEN"

        cycle_lbl = f"{sel_yr}" if sel_qt == "الكل" else f"{sel_yr} — {sel_qt}"
        full_html = render_schedule_matrix_html(
            schedule_rows=df_p.to_dict(orient="records"),
            factory_label=sel_fc,
            cycle_label=cycle_lbl,
            plan_status=plan_status,
        )

        st.download_button(
            "📥 تحميل وطباعة نموذج الخطة (IMS-IA-PLAN.html)",
            data=full_html.encode("utf-8"),
            file_name=f"IMS-IA-PLAN_{sel_fc}_{sel_yr}.html",
            mime="text/html",
            type="primary",
        )
        st.components.v1.html(full_html, height=740, scrolling=True)
        return

    # 2. نماذج المراجعة الفردية (IMP-IA-F02 / F03 / F04)
    hdrs_rows = conn.execute("SELECT * FROM audit_headers ORDER BY audit_date DESC").fetchall()
    merged_items = {dict(r)["unique_key"]: dict(r) for r in hdrs_rows if dict(r).get("unique_key")}

    if user_scope["is_restricted"]:
        merged_items = {
            k: v
            for k, v in merged_items.items()
            if (not user_scope["factory"] or str(v.get("factory") or "").strip() == user_scope["factory"])
            and (not user_scope["department"] or str(v.get("department") or "").strip() == user_scope["department"])
        }

    if not merged_items:
        st.info("ℹ️ لا توجد سجلات مراجعة محفوظة بعد. يرجى حفظ مسودة أو اعتماد مراجعة من تبويب (📝 تنفيذ المراجعة والتوقيع).")
        return

    item_labels = {
        f"{v.get('audit_number') or k} | {v.get('factory', '')} - {v.get('department', '')} ({v.get('audit_date', '')}) [{v.get('workflow_status', 'OPEN')}]": k
        for k, v in merged_items.items()
    }
    sel_label = st.selectbox("اختر المراجعة المطلوب طباعة نموذجها:", list(item_labels.keys()), key="rep_sel_audit")
    sel_uk = item_labels[sel_label]
    rec = merged_items[sel_uk]

    docs_list = _fetch_docs_for_header(conn, rec)
    archive_rows = _fetch_archive_for_header(conn, rec)
    anum = rec.get("audit_number") or sel_uk

    if "IMP-IA-F02" in form_choice:
        html_out = render_form_f02_html(rec, docs_list)
        fname_out = f"IMP-IA-F02_{anum}.html"
    elif "IMP-IA-F03" in form_choice:
        html_out = render_form_f03_html(rec, docs_list, archive_rows)
        fname_out = f"IMP-IA-F03_{anum}.html"
    else:
        html_out = render_form_f04_html(rec, docs_list, archive_rows)
        fname_out = f"IMP-IA-F04_{anum}.html"

    st.download_button(
        f"📥 تحميل وطباعة النموذج ({fname_out})",
        data=html_out.encode("utf-8"),
        file_name=fname_out,
        mime="text/html",
        type="primary",
    )
    st.components.v1.html(html_out, height=780, scrolling=True)