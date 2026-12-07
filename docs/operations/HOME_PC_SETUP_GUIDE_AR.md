# دليل تشغيل البوابة المؤسسية خطوة بخطوة على جهاز البيت (Windows + PostgreSQL 17)

هذا الدليل يوضح جميع الخطوات بالترتيب لتشغيل **منصة المراجعة الداخلية (Enterprise Audit Portal)** على جهاز البيت بنفس الإعدادات والبيانات الموجودة على جهاز العمل.

---

## قبل ما تمشي من جهاز العمل (اختياري لو عايز نفس البيانات الحقيقية)
انسخ الملف التالي فقط على فلاشة USB (لأنه غير مرفوع على GitHub حفاظاً على الخصوصية):
- `E:\AuditSystem\factory_audit.db` *(قاعدة البيانات القديمة التي نرحّل منها الـ 567 وثيقة، الـ 873 بند فحص، الـ 37 مراجعة، الـ 16 مراجع، والـ 6 CAPA)*.

---

## الخطوة 1: تحميل أو تحديث الكود من GitHub
افتح **PowerShell** على جهاز البيت:

- **لو أول مرة تنزّل المشروع على جهاز البيت:**
  ```powershell
  cd E:\
  git clone https://github.com/mahmoudebaid22-gif/IA_Sys.git AuditSystem
  cd E:\AuditSystem
  ```
- **لو المشروع موجود عندك بالفعل في البيت:**
  ```powershell
  cd E:\AuditSystem
  git pull IA master
  ```

---

## الخطوة 2: تجهيز بيئة Python
- **إذا كنت تستخدم WinPython (`WPy64-313180`)** الموجود داخل المجلد:
  المسار هو: `.\WPy64-313180\python\python.exe` (وكل المكتبات مثبتة فيه بالفعل).
- **أما إذا كنت تستخدم Python العادي المثبّت على جهاز البيت (Python 3.11+):**
  ```powershell
  python -m venv .venv
  .\.venv\Scripts\Activate.ps1
  pip install -r backend\requirements.txt
  pip install openpyxl pytest httpx
  ```
  *(في الأوامر التالية استبدل `python` بـ `.\WPy64-313180\python\python.exe` إذا كنت تستخدم WinPython).*

---

## الخطوة 3: تجهيز قاعدة بيانات PostgreSQL 17
1. تأكد من تثبيت **PostgreSQL 17** على جهاز البيت وأن الخدمة تعمل (`services.msc` → `postgresql-x64-17` → `Running`).
2. افتح **pgAdmin** أو **SQL Shell (psql)** وأنشئ قاعدتي بيانات:
   ```sql
   CREATE DATABASE audit_enterprise;
   CREATE DATABASE audit_enterprise_test;
   ```

---

## الخطوة 4: إنشاء ملف الإعدادات `.env`
انسخ `.env.example` إلى `.env` في المجلد الرئيسي `E:\AuditSystem\.env` وضع فيه القيم المناسبة لجهاز البيت:

```ini
APP_ENV=development
DATABASE_URL=postgresql+psycopg://postgres:YOUR_PG_PASSWORD@127.0.0.1:5432/audit_enterprise
TEST_DATABASE_URL=postgresql+psycopg://postgres:YOUR_PG_PASSWORD@127.0.0.1:5432/audit_enterprise_test
JWT_SECRET=PUT_ANY_LONG_RANDOM_SECRET_AT_LEAST_32_CHARS_HERE
ACCESS_TOKEN_EXPIRE_MINUTES=480
STORAGE_LOCAL_DIR=./storage_objects
```
> استبدل `YOUR_PG_PASSWORD` بكلمة مرور مستخدم `postgres` على جهاز البيت.

---

## الخطوة 5: بناء الجداول عبر Alembic (`0001` → `0005`)
في PowerShell داخل `E:\AuditSystem`:
```powershell
Get-Content .env | ForEach-Object { if ($_ -match '^([^#=]+)=(.*)$') { [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), 'Process') } }
Push-Location backend
python -m alembic -c alembic.ini upgrade head
Pop-Location
```
يجب أن ترى في النهاية: `Running upgrade ... -> 0005_auditors_and_certificates`.

---

## الخطوة 6: ترحيل البيانات من `factory_audit.db` (إذا نسخت الملف معك)
ضع ملف `factory_audit.db` داخل `E:\AuditSystem\` ثم شغّل:

1. **معاينة بدون كتابة (`--dry-run`):**
   ```powershell
   python scripts\migrate_sqlite_to_backend.py --source-db factory_audit.db --target-url "$env:DATABASE_URL" --org-name "Primary Organization"
   ```
2. **التنفيذ الفعلي (`--apply`):**
   ```powershell
   python scripts\migrate_sqlite_to_backend.py --source-db factory_audit.db --target-url "$env:DATABASE_URL" --org-name "Primary Organization" --apply
   ```
> ملاحظة: إذا أنشأت المؤسسة لأول مرة على قاعدة فارغة، سيكون رقم المؤسسة **`Org ID = 1`** (بدلاً من `2`). للتأكد من الرقم الصحيح، راجع مخرجات الخطوة التالية.

---

## الخطوة 7: إنشاء حساب الأدمن للدخول إلى البوابة
شغّل السكربت التفاعلي الآمن:
```powershell
python scripts\bootstrap_org_admin.py
```
- أدخل اسم المؤسسة: `Primary Organization` (أو الرقم الظاهر لها).
- أدخل اسم المستخدم (مثلاً: `admin`) وكلمة مرور قوية (8 أحرف على الأقل).
- احفظ رقم الـ **`Org ID`** الذي يطبعه السكربت في النهاية.

---

## الخطوة 8: تشغيل البرنامج بضغطة واحدة!
اضغط **دبل كليك** على:
- **`Start_Enterprise_Portal.bat`**

سيقوم تلقائياً بتحميل `.env` وتشغيل السيرفر وفتح المتصفح على:
- `http://127.0.0.1:8000/portal`

سجّل الدخول بـ **`Org ID`** وحساب الأدمن الذي أنشأته في الخطوة 7.

---

## الخطوة 9 (اختياري): التحقق بتشغيل الاختبارات الـ 48
```powershell
Get-Content .env | ForEach-Object { if ($_ -match '^([^#=]+)=(.*)$') { [Environment]::SetEnvironmentVariable($matches[1].Trim(), $matches[2].Trim(), 'Process') } }
python -m pytest backend\tests -q
```
النتيجة المتوقعة: **`48 passed`**.
