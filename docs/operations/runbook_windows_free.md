# دليل التشغيل المجاني 100% على Windows (بدون Docker Desktop)

> **مصمّم خصيصاً لأجهزة مثل Dell OptiPlex 3020 (`Core i3` + `8 GB RAM`) بتكلفة صفر جنيه للأبد.**

---

## 1. المكوّنات المجانية بالكامل (صفر تراخيص)
1. **قاعدة البيانات:** `PostgreSQL 17.4` (نسخة EDB Portable Windows x64 Binaries في `E:\PostgreSQL\17` مع مجلد البيانات `E:\PostgreSQL\data` — مجانية للأبد بدون حد لحجم البيانات وبدون Docker Desktop أو صلاحيات مسؤول).
2. **واجهة الـ API:** `FastAPI + Uvicorn` داخل بيئة Python المحمولة (`WPy64-313180`)، مع مشغّل `psycopg[binary]>=3.2.0`، ويمكن تشغيلها كخدمة ويندوز عبر `nssm.exe`.
3. **تخزين المرفقات:** مجلد محلي محمي خارج مجلد المشروع (`D:\QMS_Storage` أو `E:\QMS_Storage`) عبر `LocalFilesystemStorage` (`STORAGE_LOCAL_DIR`).
4. **HTTPS و Reverse Proxy:** `Caddy` أو `Nginx` على Windows (شهادة داخلية مجانية للشبكة المحلية LAN).
5. **الجدولة والنسخ الاحتياطي:** `Windows Task Scheduler` + `pg_dump` (مدمج ومجاني).

---

## 1.1 تشغيل وإيقاف حزمة الـ Pilot المحلية بسطر واحد (Portable بدون Docker)

```powershell
# تشغيل PostgreSQL 17.4 + Alembic + بوابة FastAPI على http://127.0.0.1:8000/portal/
powershell -ExecutionPolicy Bypass -File E:\AuditSystem\scripts\start_pilot_local.ps1

# (اختياري لأول مرة فقط لتغذية بيانات تجريبية اصطناعية 100%)
powershell -ExecutionPolicy Bypass -File E:\AuditSystem\scripts\start_pilot_local.ps1 -SeedSynthetic

# إيقاف نظيف لكل من FastAPI وPostgreSQL
powershell -ExecutionPolicy Bypass -File E:\AuditSystem\scripts\stop_pilot_local.ps1
```

### أوامر PostgreSQL المنفردة (عند الحاجة)
```powershell
# تشغيل الخادم محلياً (يستمع على 127.0.0.1:5432 فقط)
E:\PostgreSQL\17\pgsql\bin\pg_ctl.exe -D E:\PostgreSQL\data -l E:\PostgreSQL\pg.log start

# فحص الحالة والجاهزية
E:\PostgreSQL\17\pgsql\bin\pg_isready.exe -h 127.0.0.1 -p 5432

# إيقاف نظيف
E:\PostgreSQL\17\pgsql\bin\pg_ctl.exe -D E:\PostgreSQL\data stop -m fast
```

---

## 2. متغيرات البيئة المطلوبة (تُحفظ في `.env` غير متعقب في Git)

```ini
APP_ENV=production
DATABASE_URL=postgresql+psycopg://ia_user:STRONG_PASSWORD@127.0.0.1:5432/ia_sys
TEST_DATABASE_URL=postgresql+psycopg://ia_user:STRONG_PASSWORD@127.0.0.1:5432/ia_sys_test
JWT_SECRET=GENERATE_64_CHAR_RANDOM_HEX_SECRET
ACCESS_TOKEN_EXPIRE_MINUTES=60
STORAGE_LOCAL_DIR=E:\QMS_Storage
```

*(لا تشغّل قاعدة البيانات `PostgreSQL` على `0.0.0.0`؛ اجعلها تستمع على `127.0.0.1` فقط بحيث لا يتصل بها إلا الـ FastAPI المحلي.)*

---

## 3. أوامر التشغيل والترحيل والاختبار (Runbook)

### أ) تطبيق ترقيات قاعدة البيانات (Alembic)
```powershell
cd E:\AuditSystem\backend
..\WPy64-313180\python\python.exe -m alembic upgrade head
```

### ب) تشغيل اختبارات الـ Backend على PostgreSQL الفعلي (`ia_sys_test`)
```powershell
cd E:\AuditSystem
Get-Content .env | ForEach-Object { if ($_ -match '^([^#=]+)=(.*)$') { [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), 'Process') } }
.\WPy64-313180\python\python.exe -m pytest backend/tests -v
```

### ب) تشغيل الـ API محلياً (للتجربة أو عبر NSSM)
```powershell
cd E:\AuditSystem
.\WPy64-313180\python\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 2
```
* فحص الجاهزية:
  * `GET http://127.0.0.1:8000/health/live` ← `{"status": "ok"}`
  * `GET http://127.0.0.1:8000/health/ready` ← `{"status": "ready"}`

### ج) اختبار الترحيل من SQLite (Dry-Run أولاً دائماً)
```powershell
.\WPy64-313180\python\python.exe scripts\migrate_sqlite_to_backend.py --source-db C:\Temp\isolated_copy.db --target-url postgresql+psycopg://...
```
*(أضف `--apply` فقط بعد مراجعة إحصاءات `dry-run` وأخذ نسخة احتياطية كاملة.)*

---

## 4. خطة النسخ الاحتياطي والاستعادة الدورية (Backup & Restore Drill)
1. **تسجيل الجدولة التلقائية في Windows Task Scheduler (يُشغّل عبر PowerShell بصلاحيات مسؤول إذا كانت سياسة الشركة تقيد `schtasks.exe`):**
   ```powershell
   powershell -ExecutionPolicy Bypass -File E:\AuditSystem\scripts\register_backup_task.ps1
   ```
   * يسجّل مهمتين تلقائيتين:
     * `IA_Sys_Daily_PG_Backup` (يومياً 02:00 صباحاً): `pg_dump -Fc` + ملف بصمة `.sha256` في `E:\QMS_Backups`.
     * `IA_Sys_Monthly_Restore_Drill` (يوم 1 من كل شهر 03:00 صباحاً): استعادة فعلية في `ia_sys_test` ومطابقة عدد الصفوف (18 جدولاً).
2. **التشغيل اليدوي عند الحاجة:**
   ```powershell
   powershell -ExecutionPolicy Bypass -File E:\AuditSystem\scripts\backup_and_restore_drill.ps1
   powershell -ExecutionPolicy Bypass -File E:\AuditSystem\scripts\backup_and_restore_drill.ps1 -RestoreDrill
   ```
   * يُضاف نسخ متزامن لمجلد `STORAGE_LOCAL_DIR` إلى هارد ثانوي أو Network Share معزول.

---

## 4.1 تشغيل HTTPS الداخلي عبر Caddy (مجاني 100% بدون Docker)
* ملف الإعداد: `infra/caddy/Caddyfile` (مضبوط افتراضياً على `https://127.0.0.1:8443` بشهادة `tls internal` وترويسات HSTS و`X-Frame-Options: DENY`).
```powershell
# التحقق من صحة الإعداد
E:\Caddy\caddy.exe validate --config E:\AuditSystem\infra\caddy\Caddyfile

# تشغيل البروكسي العكسي الآمن (HTTPS -> FastAPI 127.0.0.1:8000)
E:\Caddy\caddy.exe run --config E:\AuditSystem\infra\caddy\Caddyfile
```
*(عند فتح البوابة لشبكة المصنع الداخلية LAN، يبدّل مسؤول الشبكة العنوان في `Caddyfile` إلى اسم/IP الخادم الداخلي فقط، مع إبقاء PostgreSQL محصوراً على `127.0.0.1:5432`.)*

---

## 5. الاستجابة للحوادث والتصعيد (Incident Response & Rollback)
1. **الاشتباه في تسرب رمز جلسة أو حساب مخترق:**
   * تعطيل الحساب فوراً عبر `PATCH /api/v1/users/{id}` (`{"is_active": false}`) — يوقف الوصول في الطلب التالي فوراً.
   * تدوير `JWT_SECRET` في `.env` وإعادة تشغيل Uvicorn لإبطال كل الجلسات النشطة.
2. **فشل ترقية Alembic أو تحديث الكود:**
   * إيقاف Uvicorn، ثم `python -m alembic downgrade -1` (أو استعادة آخر نسخة `pg_dump` عبر `pg_restore`) والتحقق من `/health/ready`.
3. **ضوابط الأمن التشغيلية المفعّلة في FastAPI:**
   * `X-Request-ID` + سجلات JSON منظّمة دون طباعة كلمات المرور أو الـ tokens.
   * ترويسات الأمن (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`).
   * حد حجم الطلب (`20 MB` ← `413`) وحد معدل محاولات الدخول (`LOGIN_RATE_LIMIT_MAX` ← `429`).

---

## 6. بوابة الجاهزية للـ Pilot (P8 Sign-Off Checklist)
لا يبدأ الاستخدام التجريبي المحدود (Pilot) إلا بعد مراجعة وموافقة المالك على:
- [ ] إقفال ملفات البيانات القديمة المتعقّبة في تاريخ Git (حسب الخطة المنفصلة المعتمدة من المالك).
- [ ] تفعيل HTTPS داخلي عبر Reverse Proxy (`Caddy` أو `Nginx`) على الشبكة المحلية (عدم كشف `5432` أو `8000` للإنترنت).
- [ ] ضبط Task Scheduler للنسخ الاحتياطي اليومي واختبار الاستعادة الشهري.
- [ ] اعتماد مصفوفة الأدوار والصلاحيات ([phase3_identity_rbac.md](../architecture/phase3_identity_rbac.md)) وحدود التوقيع ([phase4_workflow_signatures.md](../architecture/phase4_workflow_signatures.md)).
- [ ] توقيع قبول وظيفي وأمني وتشغيلي (Pilot Sign-Off).
