import html
import smtplib
import threading
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from logger_setup import sys_logger


def _esc(val) -> str:
    return html.escape(str(val or ""), quote=True)


def _get_smtp_config(conn) -> dict:
    cfg = {
        "smtp_enabled": "0",
        "smtp_host": "",
        "smtp_port": "587",
        "smtp_user": "",
        "smtp_password": "",
        "smtp_from_name": "Enterprise QMS Portal",
        "capa_reminder_hours": "48",
    }
    try:
        rows = conn.execute("SELECT cfg_key, cfg_value FROM app_config").fetchall()
        for r in rows:
            cfg[r["cfg_key"]] = str(r["cfg_value"] or "")
    except Exception:
        pass
    return cfg


def resolve_recipient_emails(conn, factory: str, department: str, extra_names: list = None) -> list[str]:
    """جمع الإيميلات ذات الصلة بالإدارة والمصنع (من departments_master ومن users_sign)."""
    emails = set()
    fac = str(factory or "").strip()
    dept = str(department or "").strip()

    try:
        # 1. من جدول الإدارات المرجعية
        r_dept = conn.execute(
            """
            SELECT email FROM departments_master
            WHERE LOWER(TRIM(COALESCE(department, ''))) = LOWER(TRIM(?))
              AND (
                  TRIM(COALESCE(factory, '')) = ''
                  OR LOWER(TRIM(COALESCE(factory, ''))) = 'الكل'
                  OR LOWER(TRIM(COALESCE(factory, ''))) = LOWER(TRIM(?))
              )
            """,
            (dept, fac),
        ).fetchall()
        for rd in r_dept:
            if rd and str(rd["email"] or "").strip():
                for e in str(rd["email"]).replace(";", ",").split(","):
                    if "@" in e.strip():
                        emails.add(e.strip().lower())

        # 2. من جدول المستخدمين التابعين لنفس الإدارة والمصنع
        u_rows = conn.execute(
            """
            SELECT email FROM users_sign
            WHERE is_active = 1
              AND TRIM(COALESCE(email, '')) != ''
              AND (
                  TRIM(COALESCE(factory, '')) = ''
                  OR LOWER(TRIM(COALESCE(factory, ''))) = 'الكل'
                  OR LOWER(TRIM(COALESCE(factory, ''))) = LOWER(TRIM(?))
              )
              AND LOWER(TRIM(COALESCE(department, ''))) = LOWER(TRIM(?))
            """,
            (fac, dept),
        ).fetchall()
        for ur in u_rows:
            if "@" in str(ur["email"]):
                emails.add(str(ur["email"]).strip().lower())

        # 3. أسماء محددة (مثل المسؤول عن التنفيذ أو المراجع عليه)
        if extra_names:
            for nm in extra_names:
                clean_nm = str(nm or "").strip()
                if not clean_nm:
                    continue
                if "@" in clean_nm:
                    emails.add(clean_nm.lower())
                else:
                    match_u = conn.execute(
                        "SELECT email FROM users_sign WHERE is_active = 1 AND LOWER(TRIM(full_name)) = LOWER(TRIM(?)) AND TRIM(COALESCE(email, '')) != ''",
                        (clean_nm,),
                    ).fetchone()
                    if match_u and "@" in str(match_u["email"]):
                        emails.add(str(match_u["email"]).strip().lower())
    except Exception as e:
        sys_logger.warning(f"Error resolving recipient emails: {e}")

    return sorted(list(emails))


def send_html_email(conn, recipients: list[str], subject: str, html_body: str) -> tuple[bool, str]:
    """إرسال بريد إلكتروني HTML عبر SMTP."""
    if not recipients:
        return False, "لا يوجد بريد إلكتروني مسجل للمستلمين."

    cfg = _get_smtp_config(conn)
    if cfg.get("smtp_enabled", "0") != "1":
        return False, "خدمة إرسال الإيميلات معطلة في إعدادات الإدارة."

    host = cfg.get("smtp_host", "").strip()
    try:
        port = int(cfg.get("smtp_port") or 587)
    except ValueError:
        port = 587
    user = cfg.get("smtp_user", "").strip()
    password = cfg.get("smtp_password", "")
    from_name = cfg.get("smtp_from_name", "Enterprise QMS Portal").strip()

    if not host or not user or not password:
        return False, "بيانات خادم SMTP غير مكتملة."

    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"{from_name} <{user}>"
        msg["To"] = ", ".join(recipients)
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=15)
        else:
            server = smtplib.SMTP(host, port, timeout=15)
            server.ehlo()
            server.starttls()
            server.ehlo()

        server.login(user, password)
        server.sendmail(user, recipients, msg.as_string())
        server.quit()
        sys_logger.info(f"EMAIL_SENT: to={recipients} subject='{subject}'")
        return True, f"تم إرسال الإشعار بنجاح إلى ({len(recipients)}) مستلم."
    except Exception as e:
        sys_logger.error(f"EMAIL_FAILED: to={recipients} error={e}")
        return False, f"فشل إرسال البريد: {e}"


def _wrap_qms_email_template(title: str, badge: str, content_html: str) -> str:
    from database import get_org_profile
    prof = get_org_profile()
    org_lbl = prof.get("org_name_ar") or "منصة إدارة المراجعات الداخلية والجودة"
    std_lbl = prof.get("org_standard_label") or "ISO 9001 / 19011"
    return f"""
    <div dir="rtl" style="font-family: 'Segoe UI', Tahoma, Arial, sans-serif; background-color: #f1f5f9; padding: 24px; color: #0f172a;">
        <div style="max-width: 660px; margin: 0 auto; background: #ffffff; border-radius: 12px; overflow: hidden; border: 1px solid #cbd5e1; box-shadow: 0 4px 12px rgba(0,0,0,0.06);">
            <div style="background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%); padding: 20px 24px; border-bottom: 4px solid #10b981;">
                <div style="font-size: 11px; color: #34d399; font-weight: bold; letter-spacing: 0.6px;">ENTERPRISE QMS PORTAL • {_esc(std_lbl)}</div>
                <h2 style="margin: 6px 0 0 0; color: #ffffff; font-size: 19px;">{_esc(title)}</h2>
                <span style="display: inline-block; margin-top: 8px; background: rgba(16,185,129,0.2); color: #6ee7b7; padding: 3px 10px; border-radius: 6px; font-size: 12px; font-weight: bold;">{_esc(badge)}</span>
            </div>
            <div style="padding: 24px; font-size: 14px; line-height: 1.7; color: #1e293b;">
                {content_html}
            </div>
            <div style="background: #f8fafc; padding: 14px 24px; border-top: 1px solid #e2e8f0; font-size: 12px; color: #64748b; text-align: center;">
                هذا إشعار آلي صادر من نظام إدارة المراجعات الداخلية والجودة ({_esc(org_lbl)}). يرجى الدخول للنظام لاتخاذ الإجراء اللازم.
            </div>
        </div>
    </div>
    """


def notify_f02_approved(conn, factory: str, department: str, audit_num: str, audit_date: str, audit_time: str, auditee_name: str, lead_auditor: str):
    """إشعار تلقائي عند اعتماد إخطار المراجعة IMP-IA-F02."""
    recipients = resolve_recipient_emails(conn, factory, department, extra_names=[auditee_name])
    if not recipients:
        return False, "لا يوجد بريد مسجل للإدارة."

    subject = f"📅 إخطار مراجعة داخلية معتمد ({audit_num}) — إدارة {department} ({factory})"
    body = f"""
    <p>السيد/ة <strong>{_esc(auditee_name or 'مدير الإدارة')}</strong> المحترم،</p>
    <p>نحيطكم علماً بأنه تم اعتماد <strong>إخطار المراجعة الداخلية (IMP-IA-F02)</strong> لإدارتكم وفقاً للبيانات التالية:</p>
    <table style="width: 100%; border-collapse: collapse; margin: 16px 0; font-size: 13.5px;">
        <tr><td style="padding: 8px 12px; background: #f8fafc; border: 1px solid #cbd5e1; font-weight: bold; width: 35%;">المصنع / الموقع</td><td style="padding: 8px 12px; border: 1px solid #cbd5e1;">{_esc(factory)}</td></tr>
        <tr><td style="padding: 8px 12px; background: #f8fafc; border: 1px solid #cbd5e1; font-weight: bold;">الإدارة المراجع عليها</td><td style="padding: 8px 12px; border: 1px solid #cbd5e1;">{_esc(department)}</td></tr>
        <tr><td style="padding: 8px 12px; background: #f8fafc; border: 1px solid #cbd5e1; font-weight: bold;">رقم المراجعة</td><td style="padding: 8px 12px; border: 1px solid #cbd5e1;">{_esc(audit_num)}</td></tr>
        <tr><td style="padding: 8px 12px; background: #f8fafc; border: 1px solid #cbd5e1; font-weight: bold;">موعد التنفيذ المحدد</td><td style="padding: 8px 12px; border: 1px solid #cbd5e1; color: #059669; font-weight: bold;">{_esc(audit_date)} — الساعة {_esc(audit_time)}</td></tr>
        <tr><td style="padding: 8px 12px; background: #f8fafc; border: 1px solid #cbd5e1; font-weight: bold;">رئيس فريق المراجعة</td><td style="padding: 8px 12px; border: 1px solid #cbd5e1;">{_esc(lead_auditor or 'فريق توكيد الجودة')}</td></tr>
    </table>
    <p>يرجى الدخول إلى البوابة الإلكترونية لمراجعة البنود واعتماد التوقيع الإلكتروني بالعلم على الإخطار.</p>
    """
    html_out = _wrap_qms_email_template("إخطار تنفيذ مراجعة داخلية (IMP-IA-F02)", f"مراجعة رقم {audit_num}", body)
    return send_html_email(conn, recipients, subject, html_out)


def notify_audit_closed_with_capa(conn, factory: str, department: str, audit_num: str, auditee_name: str, nc_items: list, due_date_default: str = ""):
    """إشعار تلقائي عند إغلاق المراجعة بوجود حالات عدم مطابقة CAPA."""
    if not nc_items:
        return False, "لا توجد حالات عدم مطابقة."

    recipients = resolve_recipient_emails(conn, factory, department, extra_names=[auditee_name])
    if not recipients:
        return False, "لا يوجد بريد مسجل للإدارة."

    rows_html = ""
    for idx, item in enumerate(nc_items, start=1):
        rows_html += f"""
        <tr>
            <td style="padding: 8px; border: 1px solid #cbd5e1; text-align: center;">{idx}</td>
            <td style="padding: 8px; border: 1px solid #cbd5e1; font-weight: bold; color: #b91c1c;">{_esc(item.get('action_number', '-'))}</td>
            <td style="padding: 8px; border: 1px solid #cbd5e1;">{_esc(item.get('clause_ref', '-'))}</td>
            <td style="padding: 8px; border: 1px solid #cbd5e1;">{_esc(item.get('nc_description', '-'))}</td>
        </tr>
        """

    subject = f"🚨 تسجيل ({len(nc_items)}) حالة عدم مطابقة (CAPA) — مراجعة {department} ({audit_num})"
    body = f"""
    <p>السيد/ة <strong>{_esc(auditee_name or 'مدير الإدارة')}</strong> المحترم،</p>
    <p>تم اعتماد وإغلاق تقرير المراجعة الداخلية رقم <strong>({_esc(audit_num)})</strong> لإدارة <strong>{_esc(department)} — {_esc(factory)}</strong>، وقد أسفرت المراجعة عن تسجيل عدد <strong>({len(nc_items)})</strong> حالة عدم مطابقة تتطلب إجراءات تصحيحية (CAPA):</p>
    <table style="width: 100%; border-collapse: collapse; margin: 14px 0; font-size: 13px;">
        <thead>
            <tr style="background: #f1f5f9;">
                <th style="padding: 8px; border: 1px solid #cbd5e1;">#</th>
                <th style="padding: 8px; border: 1px solid #cbd5e1;">رقم الإجراء</th>
                <th style="padding: 8px; border: 1px solid #cbd5e1;">المرجع / الوثيقة</th>
                <th style="padding: 8px; border: 1px solid #cbd5e1;">وصف حالة عدم المطابقة</th>
            </tr>
        </thead>
        <tbody>{rows_html}</tbody>
    </table>
    <p><strong>تاريخ الاستحقاق المستهدف:</strong> {_esc(due_date_default or 'يرجى تحديده واعتماده على النظام')}</p>
    <p>يرجى الدخول إلى تبويب <strong>(التنفيذ والتوقيع والـ CAPA — القسم 07)</strong> لتسجيل السبب الجذري (Root Cause) والإجراء التصحيحي وإرفاق صور الأدلة الميدانية.</p>
    """
    html_out = _wrap_qms_email_template("إشعار حالات عدم مطابقة (CAPA Required)", f"{len(nc_items)} حالة عدم مطابقة", body)
    return send_html_email(conn, recipients, subject, html_out)


_CAPA_REMINDER_LOCK = threading.Lock()


def run_automated_capa_reminders(conn) -> int:
    """فحص الـ CAPA المفتوحة التي اقترب موعد استحقاقها أو تأخرت وإرسال تذكير يومي مرة واحدة بأمان ضد التكرار."""
    if not _CAPA_REMINDER_LOCK.acquire(blocking=False):
        return 0
    try:
        return _run_automated_capa_reminders_impl(conn)
    finally:
        _CAPA_REMINDER_LOCK.release()


def _run_automated_capa_reminders_impl(conn) -> int:
    cfg = _get_smtp_config(conn)
    if cfg.get("smtp_enabled", "0") != "1":
        return 0

    today_str = datetime.now().strftime("%Y-%m-%d")
    last_run_row = conn.execute("SELECT cfg_value FROM app_config WHERE cfg_key = 'last_capa_reminder_date'").fetchone()
    if last_run_row and str(last_run_row["cfg_value"] or "").strip() == today_str:
        return 0

    try:
        rem_hours = int(cfg.get("capa_reminder_hours") or 48)
    except ValueError:
        rem_hours = 48

    now_dt = datetime.now()
    threshold_dt = now_dt + timedelta(hours=rem_hours)

    open_capas = conn.execute("""
        SELECT * FROM capa_actions
        WHERE TRIM(COALESCE(capa_status, '')) != 'مغلق' AND TRIM(COALESCE(due_date, '')) != ''
    """).fetchall()

    sent_count = 0
    for c in open_capas:
        due_str = str(c["due_date"]).strip()[:10]
        try:
            due_dt = datetime.strptime(due_str, "%Y-%m-%d").replace(hour=23, minute=59)
        except ValueError:
            continue

        if due_dt <= threshold_dt:
            is_overdue = due_dt < now_dt
            status_tag = "⚠️ متأخر عن الموعد (OVERDUE)" if is_overdue else f"⏳ يقترب موعد الاستحقاق (خلال {rem_hours} ساعة)"
            recipients = resolve_recipient_emails(
                conn,
                c["factory"],
                c["department"],
                extra_names=[c["responsible_person"]],
            )
            if recipients:
                subject = f"🔔 تذكير CAPA [{c['action_number']}] — {c['department']} ({status_tag})"
                body = f"""
                <p>تذكير بمتابعة الإجراء التصحيحي المفتوح رقم <strong>{_esc(c['action_number'])}</strong> الخاص بإدارة <strong>{_esc(c['department'])} ({_esc(c['factory'])})</strong>:</p>
                <ul>
                    <li><strong>الحالة الحالية:</strong> {_esc(c['capa_status'])} ({_esc(status_tag)})</li>
                    <li><strong>تاريخ الاستحقاق:</strong> {_esc(due_str)}</li>
                    <li><strong>المسؤول عن التنفيذ:</strong> {_esc(c['responsible_person'] or 'مدير الإدارة')}</li>
                    <li><strong>وصف عدم المطابقة:</strong> {_esc(c['nc_description'])}</li>
                </ul>
                <p>يرجى استكمال الإجراء التصحيحي ورفع صور الأدلة الميدانية على بوابة الجودة لإغلاق الحالة.</p>
                """
                html_out = _wrap_qms_email_template("تذكير بموعد استحقاق إجراء تصحيحي (CAPA)", status_tag, body)
                ok, _ = send_html_email(conn, recipients, subject, html_out)
                if ok:
                    sent_count += 1

    conn.execute(
        "INSERT OR REPLACE INTO app_config (cfg_key, cfg_value) VALUES ('last_capa_reminder_date', ?)",
        (today_str,),
    )
    conn.commit()
    return sent_count