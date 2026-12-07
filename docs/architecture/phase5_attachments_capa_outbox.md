# المرحلة الخامسة (P5) — المرفقات وCAPA والإشعارات الموثوقة

## 1. تخزين المرفقات المحصّن (`backend/app/services/storage.py` و`files.py`)
* **واجهة منفصلة (`StorageAdapter`):** التطبيق الحالي `LocalFilesystemStorage` مجاني 100% على القرص المحلي (`STORAGE_LOCAL_DIR`) دون الحاجة إلى MinIO، مع إمكانية التبديل لاحقاً لـ S3 دون تغيير أي endpoint.
* **التحقق والضوابط الأمنية:**
  * فحص الامتداد + فحص المحتوى الفعلي (`Magic Bytes` لملفات PNG/JPEG/WEBP/PDF).
  * حد أقصى للحجم (`15 MB`) وحد أقصى لعدد المرفقات لكل سجل (`MAX_FILES_PER_ENTITY=20`).
  * تنظيف اسم الملف (`sanitize_filename`) لمنع `path traversal` أو حقن ترويسات `Content-Disposition`.
  * مفاتيح تخزين عشوائية (`UUID`) داخل مجلد معزول لكل مؤسسة (`org_<id>/`).
  * التحقق من بصمة `SHA-256` عند التنزيل وإضافة `X-Content-Type-Options: nosniff` مع تسجيل أحداث الرفع والتنزيل في `audit_events`.

## 2. خدمة الإجراءات التصحيحية CAPA (`backend/app/services/capa_service.py`)
* **حفظ التاريخ (لا حذف عشوائي):**
  * تغيير إجابة بند قائمة الفحص من `NON_COMPLIANT` إلى `COMPLIANT` لا يحذف سجلات CAPA المرتبطة.
  * إلغاء الإجراء يتم عبر الحالة النهائية `CANCELLED` (بصلاحية `capa.verify`) مع بقاء السجل للتدقيق.
* **آلة حالات CAPA:** `OPEN` → `IN_PROGRESS` → `CLOSED` / `CANCELLED` (الحالتان `CLOSED` و`CANCELLED` نهائيتان تمنعان التعديل `409 Conflict`).
* **التحقق من الاكتمال:** لا يُقبل إغلاق CAPA (`CLOSED`) دون إدخال `root_cause` و`corrective_action` (`422`) وصلاحية `capa.verify` (`403`).

## 3. الإشعارات الموثوقة (Transactional Outbox + Env-Only SMTP)
* تُدرج الإشعارات (`CAPA_CREATED`, `CAPA_CLOSED`) داخل نفس المعاملة في جدول `notification_outbox` بمفتاح `idempotency_key` فريد.
* فشل إرسال البريد لا يسبب `rollback` لسجل CAPA، ويُعاد إرساله بأمان عبر `dispatch_pending_outbox`.
* إعدادات SMTP تُقرأ حصراً من متغيرات البيئة (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`) عبر `build_env_smtp_sender()`، ولا تُخزّن أبداً في قاعدة البيانات أو تُطبع في السجلات.
* متابعة حالة التسليم متاحة لمسؤولي التدقيق فقط (`audit_log.view`) مع عزل المؤسسة عبر `GET /api/v1/audit-events/outbox`.
