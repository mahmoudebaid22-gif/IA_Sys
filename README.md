# منصة المراجعة الداخلية — Internal Audit & QMS Platform

منصة متكاملة لإدارة برنامج المراجعات الداخلية (ISO 19011 / ISO 9001)، خطط التوزيع، قوائم الفحص، التوقيع الإلكتروني، الإجراءات التصحيحية (CAPA)، تأهيل المراجعين، ولوحة المؤشرات التنفيذية (**يعمل Offline 100%**).

## التشغيل في المنزل أو على أي جهاز جديد

1. اسحب المستودع:
   ```bash
   git clone https://github.com/mahmoudebaid22-gif/IA_Sys.git
   cd IA_Sys
   ```
2. شغّل [Start_Audit_System.bat](Start_Audit_System.bat) (سيقوم بتثبيت المكتبات من `requirements.txt` تلقائياً عند أول تشغيل وبناء `AuditSystem.exe` وتشغيل البرنامج في نافذة مستقلة).
3. أو يدوياً:
   ```bash
   pip install -r requirements.txt
   build_launcher.bat
   AuditSystem.exe
   ```

## التطوير والاختبار ببيانات اصطناعية (Clean Local Dev)

* **سياسة البيانات:** لا تضف أي قواعد بيانات حقيقية (`*.db`) أو توقيعات (`signatures/`) أو مستندات (`auditor_docs/`, `evidence/`) أو ملفات Excel أو `.env` إلى Git. استخدم `.env.example` كمرجع فقط.
* **تشغيل الاختبارات (بدون استخدام قاعدة بيانات حقيقية):**
  ```bash
  pip install -r requirements-dev.txt
  pytest -v
  ```
  أو باستخدام `unittest` المدمج في Python بدون تثبيت إضافي:
  ```bash
  python -m unittest discover -s tests -v
  ```
