# قائمة المتطلبات المطلوبة من فريق تقنية المعلومات (IT Handoff Checklist)

> **الغرض:** حصر كل الخطوات التي تتطلب صلاحيات Administrator أو إعدادات شبكة/سيرفر من فريق الـ IT قبل فتح النظام (**IA_Sys Enterprise**) لمستخدمي الشركة على الشبكة الداخلية (Pilot / Production).  
> **ملاحظة:** جميع المكوّنات مجانية 100% ومفتوحة المصدر على Windows بدون Docker Desktop وبدون أي تراخيص.

---

## ملخص سريع لما هو جاهز بالفعل (لا يحتاج تدخل IT)
* ✅ قاعدة البيانات **PostgreSQL 17.4** مثبّتة ومهيّأة (`E:\PostgreSQL\17` و`E:\PostgreSQL\data`) ومحصورة على `127.0.0.1:5432`.
* ✅ خادم الـ API والبوابة (**FastAPI + `/portal`**) وجميع الترحيلات (**Alembic**) والاختبارات الآلية (**37/37 على PostgreSQL الفعلي**) جاهزة وتعمل محلياً على `127.0.0.1:8000`.
* ✅ سكربت النسخ الاحتياطي والاستعادة الفعلي ([backup_and_restore_drill.ps1](../../scripts/backup_and_restore_drill.ps1)) مجرّب ومُثبت نجاحه بنسبة 100% (18/18 جدولاً).

---

## المتطلبات المطلوبة من فريق الـ IT فقط

### 1. تفعيل HTTPS داخلي على الشبكة المحلية (Reverse Proxy) — **إلزامي قبل الـ Pilot**
* **الهدف:** إتاحة البوابة لمستخدمي الشبكة الداخلية عبر **HTTPS** (منفذ `443`) وتوجيه الطلبات إلى `http://127.0.0.1:8000`، دون كشف التطبيق أو قاعدة البيانات للإنترنت.
* **خياران مجانيان بالكامل:**
  * **الخيار أ (الأسرع — Caddy):** السماح بتشغيل `caddy.exe` (في `E:\Caddy`) وتعديل العنوان في [infra/caddy/Caddyfile](../../infra/caddy/Caddyfile) من `127.0.0.1:8443` إلى اسم الخادم الداخلي (مثلاً `https://audit.company.local`) بشهادة الشركة الداخلية أو `tls internal`.
  * **الخيار ب (IIS / Nginx المعتمد بالشركة):** إنشاء Reverse Proxy على منفذ `443` يوجّه إلى `http://127.0.0.1:8000` مع تفعيل ترويسات `X-Forwarded-Proto` و`X-Real-IP` وحد حجم طلب `20 MB`.
* **قواعد جدار الحماية (Firewall):**
  * فتح منفذ `443` (HTTPS) **للشبكة الداخلية LAN فقط** (ممنوع فتحه للإنترنت).
  * إبقاء منفذ `5432` (PostgreSQL) ومنفذ `8000` (FastAPI) **محصورين على `127.0.0.1` فقط**.

### 2. تفعيل جدولة النسخ الاحتياطي التلقائي (Windows Task Scheduler) — **إلزامي قبل الـ Pilot**
* تشغيل الأمر التالي مرة واحدة من **PowerShell بصلاحيات Administrator** (بسبب تقييد `schtasks.exe` في Group Policy):
  ```powershell
  powershell -ExecutionPolicy Bypass -File E:\AuditSystem\scripts\register_backup_task.ps1
  ```
* هذا الأمر يسجّل تلقائياً:
  1. `IA_Sys_Daily_PG_Backup` — نسخ مضغوط يومي الساعة `02:00` صباحاً إلى `E:\QMS_Backups` مع بصمة `.sha256`.
  2. `IA_Sys_Monthly_Restore_Drill` — اختبار استعادة تلقائي يوم 1 من كل شهر الساعة `03:00` صباحاً.
* **النسخة الخارجية (Off-Machine Backup):** إعداد مهمة نسخ متزامن (Robocopy / Backup Agent) لنقل مجلد `E:\QMS_Backups` ومجلد المرفقات `E:\QMS_Storage` إلى هارد ثانوي أو Network Share معزول.

### 3. التشغيل التلقائي عند إقلاع السيرفر (Windows Services) — **موصى به جداً للـ Pilot**
* تسجيل الخدمتين عبر `nssm.exe` (مجاني) أو `sc.exe` ليعمل النظام تلقائياً بعد أي إعادة تشغيل للسيرفر:
  1. **PostgreSQL 17.4:** `E:\PostgreSQL\17\pgsql\bin\pg_ctl.exe register -N IA_Sys_PostgreSQL -D E:\PostgreSQL\data`
  2. **FastAPI API:** تشغيل `E:\AuditSystem\WPy64-313180\python\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 2` مع مجلد العمل `E:\AuditSystem`.

### 4. إعدادات اختيارية (حسب سياسة الشركة)
* **إرسال البريد الإلكتروني (SMTP):** تزويد متغيرات البيئة في `.env` المحلي فقط (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`) — لا تُخزّن أبداً في قاعدة البيانات أو Git.
* **الدخول الموحّد (OIDC / SSO):** إذا رغبت الشركة في ربط الدخول بـ Microsoft Entra ID أو Keycloak، يُضاف `OIDC_ISSUER_URL` في `.env` ويُعطّل الدخول المحلي تلقائياً في وضع `APP_ENV=production`.
* **فحص المرفقات (Antivirus/EDR):** التأكد أن برنامج الحماية على السيرفر يفحص مجلد `E:\QMS_Storage` في الوقت الفعلي.

---

## 5. قائمة القبول قبل البدء الفعلي (IT + Project Owner Sign-Off)
- [ ] فتح `https://<internal-host>/portal/` بنجاح من جهاز مستخدم داخل الشبكة بشهادة صالحة.
- [ ] التأكد أن منفذ `5432` غير قابل للوصول من خارج السيرفر.
- [ ] ظهور مهمتي `IA_Sys_Daily_PG_Backup` و`IA_Sys_Monthly_Restore_Drill` في Task Scheduler بحالة `Ready`.
- [ ] نجاح إعادة تشغيل السيرفر وعودة `/health/ready` تلقائياً بحالة `200 {"status": "ready"}`.
- [ ] اعتماد خطة إخراج الملفات الحساسة القديمة من Git (بالتنسيق مع مالك المشروع).
