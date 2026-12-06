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
