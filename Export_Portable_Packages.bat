@echo off
chcp 65001 > nul
cd /d "%~dp0"
set "DIST_DIR=%~dp0dist"
set "CLIENT_DIR=%DIST_DIR%\AuditSystem_Client_Only"
set "STANDALONE_DIR=%DIST_DIR%\AuditSystem_Standalone_Fresh"

echo جاري تجهيز حزم النقل للتشغيل على أي جهاز...

if exist "%CLIENT_DIR%" rmdir /s /q "%CLIENT_DIR%"
mkdir "%CLIENT_DIR%\logos"
copy /y "AuditSystem.exe" "%CLIENT_DIR%\" > nul
copy /y "Install_Desktop_Shortcut.bat" "%CLIENT_DIR%\" > nul
if exist "logos\app_icon.ico" copy /y "logos\app_icon.ico" "%CLIENT_DIR%\logos\" > nul

if exist "%STANDALONE_DIR%" rmdir /s /q "%STANDALONE_DIR%"
mkdir "%STANDALONE_DIR%"
for %%F in (AuditSystem.exe Start_Audit_System.bat Install_Desktop_Shortcut.bat install_service.bat nssm.exe app.py auth.py backup_manager.py database.py email_notifier.py i18n.py logger_setup.py management_review_pack.py print_templates.py ui_components.py utils.py) do (
    if exist "%%F" copy /y "%%F" "%STANDALONE_DIR%\" > nul
)
robocopy ".streamlit" "%STANDALONE_DIR%\.streamlit" /E /NFL /NDL /NJH /NJS > nul
robocopy "assets" "%STANDALONE_DIR%\assets" /E /NFL /NDL /NJH /NJS > nul
robocopy "tabs" "%STANDALONE_DIR%\tabs" /E /XD __pycache__ /NFL /NDL /NJH /NJS > nul
robocopy "logos" "%STANDALONE_DIR%\logos" /E /NFL /NDL /NJH /NJS > nul
robocopy "WPy64-313180" "%STANDALONE_DIR%\WPy64-313180" /E /NFL /NDL /NJH /NJS > nul

echo.
echo [OK] تم تجهيز الحزمتين داخل مجلد dist:
echo   1) AuditSystem_Client_Only      --^> للأجهزة المتصلة بسيرفر الشبكة (ملف خفيف جداً)
echo   2) AuditSystem_Standalone_Fresh --^> للتشغيل المستقل على أي جهاز جديد بقاعدة بيانات نظيفة
echo.
pause
