# المرحلة الأولى — وثيقة الاستكشاف والمعمارية والمخاطر (Phase 1 Discovery)

> **نطاق هذه الوثيقة:** توثيق الوضع الحالي للنظام (`IA_Sys`) بناءً على الكود والمخطط البرمجي فقط، دون قراءة أو تضمين أي بيانات تشغيلية حقيقية.

---

## 1. تدفق المستخدم الأساسي (End-to-End User Flow)

```text
[تسجيل الدخول (auth.py)]
        |  (تحقق PBKDF2 + قفل بعد 3 محاولات + تحميل الصلاحيات والنطاق)
        v
[خطة توزيع المراجعين (tab_plan.py)]  --->  حالة الخطة: OPEN -> APPROVED (مقفولة ضد التعديل)
        |
        v
[تنفيذ المراجعة الميدانية (tab_exec.py)]
  ├── 01: اختيار المراجعة (مع عزل النطاق matches_user_scope)
  ├── 02-03: بيانات الموعد + قائمة الفحص (Checklist)
  ├── 04-05: خلاصة التقرير الفني + التوقيع الإلكتروني (F02 / F03 / F04 مع SHA-256)
  ├── 06: حفظ مسودة (OPEN) أو إغلاق نهائي (CLOSE) مع Optimistic Locking (updated_at)
  └── 07: إدارة الإجراءات التصحيحية (CAPA) ورفع الأدلة والتحقق من الفاعلية (VoE)
        |
        v
[النماذج الرسمية A4 وباقة مراجعة الإدارة (tab_reports.py / print_templates.py / management_review_pack.py)]
        |
        v
[لوحة المؤشرات التنفيذية (tab_dashboard.py)] + [سجل التدقيق المركزي (tab_admin.py)]
```

---

## 2. جرد الجداول الحالية والعلاقات المنطقية (من `database.py` DDL)

| الجدول | الغرض | الفهارس / المفاتيح الأساسية | ملاحظات معمارية للانتقال إلى PostgreSQL |
|---|---|---|---|
| `app_config` | إعدادات النظام (الترويسة، النسخ الاحتياطي، SMTP) | `PK(cfg_key)` | يجب نقل أسرار SMTP إلى متغيرات بيئة / Secret Manager |
| `factories_master` | المواقع / المصانع النشطة | `id / factory_code` | يُربط لاحقاً بـ `organization_id` ومفتاح أجنبي `factory_id` |
| `departments_master` | الإدارات والمديرين والبريد الإلكتروني | `id` | حالياً الربط باسم المصنع/الإدارة كنص؛ يُحوّل إلى FK |
| `users_sign` | المستخدمون، الأدوار، النطاق، `pin_pbkdf2`، القفل الأمني | `id` | يُفصل لاحقاً إلى `users`, `user_roles`, `user_scope_assignments` |
| `roles_master` | قوالب الأدوار الوظيفية (`permissions_json`) | `role_key` | يُحوّل إلى `roles` + `permissions` + `role_permissions` |
| `user_permissions` | الاستثناءات الفردية للصلاحيات لكل مستخدم | `idx_user_perms_uid(user_id)` | جيد؛ يُحتفظ به مع FK صارم |
| `audit_plans_master` | رؤوس خطط التوزيع الربعية | `PK(plan_key)` | يُحوّل إلى `audit_plans(id, organization_id, factory_id, year, quarter)` |
| `audit_schedule` | صفوف جدول خطة المراجعات التفصيلية | `idx_sched_plan_key`, `idx_sched_uk` | يُحوّل إلى `audit_plan_items` |
| `audit_headers` | بيانات الترويسة والتقرير و`workflow_status` و`updated_at` | `PK(unique_key)` | يحتوي الآن على `updated_at` و`updated_by` لمنع الكتابة المتزامنة |
| `audit_archive` | إجابات بنود قائمة الفحص لكل مراجعة | `idx_arch_uk`, `idx_arch_dept` | حالياً يُعاد كتابته بـ `DELETE+INSERT`؛ يُحوّل إلى `audit_responses` |
| `audit_signatures` | التوقيعات الإلكترونية وبصمة `payload_hash` | `idx_sigs_uk`, `UNIQUE(unique_key, form_code, role_key)` | يُربط بـ `signer_user_id` من الجلسة الموثّقة على الخادم فقط |
| `capa_actions` | سجل حالات عدم المطابقة والإجراءات التصحيحية والأدلة | `idx_capa_uk`, `idx_capa_status` | يُفصل إلى Service مستقلة دون حذف السجل التاريخي |
| `auditors_team` & `auditor_certificates` | بيانات فريق المراجعين وشهادات التأهيل | `idx_aud_certs_aud` | نقل ملفات الشهادات إلى تخزين معزول خارج Git |
| `dept_documents` & `dept_checklist` | الوثائق المرجعية وبنود الفحص لكل إدارة | `id` | يُحوّل إلى `checklist_templates` و`checklist_items` بإصدارات |
| `system_audit_log` | سجل التدقيق المركزي للأحداث | `idx_syslog_time` | يُوسّع بـ `organization_id`, `actor_user_id`, `request_id` |

---

## 3. حالات سير العمل والانتقالات المسموحة

1. **خطة التوزيع (`audit_plans_master.plan_status`):**
   * `OPEN` → `APPROVED` (يتطلب صلاحية `approve_plan`).
   * `APPROVED` → `OPEN` (فك قفل منضبط لتصحيح البيانات، مسجّل في `system_audit_log`).
2. **المراجعة الميدانية (`audit_headers.workflow_status`):**
   * `OPEN` → `CLOSE` (يتطلب استكمال كل بنود الفحص، إدخال أرقام الإجراءات لكل `غير مطابق`، واستكمال التوقيعات الإلزامية، وتجميد `docs_snapshot_json`).
   * `CLOSE` → `OPEN` (يتطلب صلاحية `reopen_closed_audit`، مع تصفير التوقيعات وتسجيل الحدث).
3. **الإجراءات التصحيحية (`capa_actions.capa_status`):**
   * `مفتوح` → `قيد التنفيذ` / `تم الرد` → التحقق من الفاعلية (`verify_capa_voe`) → `مغلق`.

---

## 4. المخاطر المسجّلة، الافتراضات، والقرارات المؤجّلة

### مخاطر تم احتواؤها في المرحلة الأولى
* ✅ تحويل المستودع على GitHub إلى **Private** (تم بواسطة مالك المشروع).
* ✅ تحديث `.gitignore` لمنع تتبع أي قواعد بيانات أو توقيعات أو مستندات أو `.env` جديدة مستقبلاً.
* ✅ إصلاح ثغرة **Fail-Open** في `compute_user_scope()` و`matches_user_scope()` بملف `auth.py` مع اختبارات آلية (`tests/test_auth_scope.py`).
* ✅ تحصين SQLite (`busy_timeout=30000`, `WAL`, `run_write_with_retry`), نقل المهام اليومية لخيط خلفي محمي بـ Lock، وإضافة Optimistic Locking في `tab_exec.py`.

### مخاطر متبقية ومؤجّلة للمراحل القادمة
1. **ملفات حساسة ما زالت متعقّبة في تاريخ Git القديم:** (`factory_audit.db`, `factory_audit_SAFE_BACKUP.db`, `signatures/*`, `auditor_docs/*`, `logos/*`, `*.xlsx`, `*.xlsm`).
   * *خطة المعالجة الآمنة المقترحة (تُنفّذ فقط بعد موافقة المالك):*
     1. عمل نسخة احتياطية كاملة خارج مجلد المشروع أولاً.
     2. إخراجها من تتبع Git المستقبلي دون حذفها من القرص: `git rm --cached <paths>` ثم Commit.
     3. (اختياري لاحقاً) تنظيف تاريخ Git القديم عبر `git filter-repo` وتدوير أي بيانات اعتماد/كلمات مرور SMTP.
2. **كلمة مرور SMTP في `app_config`:** ما زالت تُخزّن داخل جدول الإعدادات؛ تُنقل لمتغير بيئة عند بناء الـ Backend في المرحلة الثانية.
3. **الاتصال غير المشفّر (HTTP على منفذ 8501):** يحتاج Nginx/Caddy بـ HTTPS داخلي قبل التوسّع.
4. **قيود العتاد الحالي (`Core i3-4130` + `8 GB RAM`):**
   * يُفضّل تشغيل `PostgreSQL` و`FastAPI` محلياً (Native) بدون `Docker Desktop` الثقيل، واستخدام تخزين ملفات محلي معزول خلف `Storage Adapter` بدل `MinIO` لتوفير الذاكرة والحفاظ على مجانية 100% للأبد.
