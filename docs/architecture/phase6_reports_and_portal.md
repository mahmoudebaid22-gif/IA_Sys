# المرحلة السادسة (P6) — الواجهة والتقارير ومعادلات المؤشرات (KPIs)

## 1. مصدر الحقيقة ومعادلات المؤشرات (`GET /api/v1/reports/kpis` و`/management-review`)
جميع المؤشرات تُحسب حصراً على الخادم (FastAPI + PostgreSQL) بعد تصفية السجلات بنطاق المستخدم (`user_in_scope`):

| المؤشر | المعادلة | معالجة القيم الصفرية/الناقصة |
|---|---|---|
| `total_plans` / `approved_plans` | عدد خطط التوزيع ضمن النطاق / عدد الخطط بحالة `APPROVED` | `0` عند عدم وجود خطط |
| `total_audits` / `closed_audits` / `open_audits` | عدد المراجعات ضمن النطاق / المغلقة (`CLOSED`) / المتبقية | `0` عند عدم وجود مراجعات |
| `audit_completion_pct` | `round((closed_audits / total_audits) * 100, 1)` | `0.0` إذا كان `total_audits == 0` |
| `total_capas` / `cancelled_capas` / `closed_capas` / `open_capas` | `active_capas = total_capas - cancelled_capas`؛ `open_capas = active_capas - closed_capas` | تُستبعد السجلات الملغاة (`CANCELLED`) من مقام نسبة الإغلاق مع حفظها في التاريخ |
| `capa_closure_pct` | `round((closed_capas / active_capas) * 100, 1)` | `0.0` إذا كان `active_capas == 0` |

---

## 2. التقارير الرسمية والتصدير الآمن
* **نموذج تقرير المراجعة A4 (`GET /api/v1/reports/audits/{id}/print`):** HTML عربي/RTL مُعقّم ضد XSS (`html.escape`) ومقيّد بالنطاق.
* **باقة مراجعة الإدارة ISO 9001 بند 9.3 (`GET /api/v1/reports/management-review` و`/print`):** ملخص تنفيذي وتفصيل حسب المصنع ضمن النطاق المسموح فقط.
* **تصدير CSV (`GET /api/v1/reports/audits-export.csv`):** محكوم بصلاحية `data.export`، مع `UTF-8 BOM` لدعم العربية في Excel وتحييد حقن المعادلات (`=`, `+`, `-`, `@`).

---

## 3. بوابة الويب (`/portal`)
* واجهة API client خفيفة مجانية بدون أطر ثقيلة (`frontend/index.html`, `app.js`, `styles.css`) تدعم **RTL/Arabic** و**LTR/English**.
* لا تُنفّذ أي قواعد صلاحيات أو حسابات حاسمة في JavaScript؛ الخادم هو مصدر الحقيقة الوحيد.
* تدعم معايير الوصول الأساسية (`role="tablist"`, `role="tab"`, `aria-selected`, `aria-live="polite"`) وتكامل كامل مع مسار إغلاق/إلغاء CAPA وطباعة تقارير A4 ومراجعة الإدارة.
