# دليل التشغيل المجاني 100% على Windows (بدون Docker Desktop)

> **مصمّم خصيصاً لأجهزة مثل Dell OptiPlex 3020 (`Core i3` + `8 GB RAM`) بتكلفة صفر جنيه للأبد.**

---

## 1. المكوّنات المجانية بالكامل (صفر تراخيص)
1. **قاعدة البيانات:** `PostgreSQL 16/17` (تثبيت Native على Windows — مجاني للأبد بدون حد لحجم البيانات).
2. **واجهة الـ API:** `FastAPI + Uvicorn` داخل بيئة Python المحمولة، يعمل كخدمة ويندوز عبر `nssm.exe`.
3. **تخزين المرفقات:** مجلد محلي محمي خارج مجلد المشروع (`D:\QMS_Storage` أو على الـ SSD) عبر `LocalFilesystemStorage` (`STORAGE_LOCAL_DIR`).
4. **HTTPS و Reverse Proxy:** `Caddy` أو `Nginx` على Windows (شهادة داخلية مجانية للشبكة المحلية LAN).
5. **الجدولة والنسخ الاحتياطي:** `Windows Task Scheduler` + `pg_dump` (مدمج ومجاني).

---

## 2. متغيرات البيئة المطلوبة (تُحفظ في `.env` غير متعقب في Git)

```ini
APP_ENV=production
DATABASE_URL=postgresql+psycopg://ia_user:STRONG_PASSWORD@127.0.0.1:5432/ia_sys
JWT_SECRET=GENERATE_64_CHAR_RANDOM_HEX_SECRET
ACCESS_TOKEN_EXPIRE_MINUTES=60
STORAGE_LOCAL_DIR=D:\QMS_Storage
```

*(لا تشغّل قاعدة البيانات `PostgreSQL` على `0.0.0.0`؛ اجعلها تستمع على `127.0.0.1` فقط بحيث لا يتصل بها إلا الـ FastAPI المحلي.)*

---

## 3. أوامر التشغيل والترحيل (Runbook)

### أ) تطبيق ترقيات قاعدة البيانات (Alembic)
```powershell
cd E:\AuditSystem\backend
..\WPy64-313180\python\python.exe -m alembic upgrade head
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

## 4. خطة النسخ الاحتياطي والاستعادة الدورية (Restore Drill)
1. **نسخ يومي مجدول (الساعة 02:00 صباحاً عبر Task Scheduler):**
   * `pg_dump -Fc -f D:\QMS_Backups\ia_sys_%DATE%.dump ia_sys`
   * نسخ متزامن لمجلد `STORAGE_LOCAL_DIR` إلى هارد ثانوي أو Network Share.
2. **اختبار استعادة شهري (إلزامي على قاعدة تجريبية معزولة):**
   * `pg_restore -d ia_sys_restore_test D:\QMS_Backups\latest.dump`
   * التحقق من عدد الصفوف + فحص تنزيل مرفق عشوائي عبر API ومطابقة بصمة `sha256_checksum`.
