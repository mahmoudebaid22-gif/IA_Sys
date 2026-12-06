@echo off
chcp 65001 > nul
title Install Factory Audit System as Windows Service (NSSM)

set SERVICE_NAME=FactoryAuditQMS
set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"

:: مسار بايثون المحمول داخل مجلد المشروع
set "PYTHON_EXE=%APP_DIR%\WPy64-313180\python\python.exe"

if not exist "%PYTHON_EXE%" (
    echo [ERROR] لم يتم العثور على ملف python.exe في المسار: %PYTHON_EXE%
    echo يرجى فتح مجلد WPy64-313180 والتأكد من اسم المجلد الفرعي لبايثون وتعديله في هذا الملف.
    pause
    exit /b 1
)

if not exist "%APP_DIR%\logs" mkdir "%APP_DIR%\logs"

"%APP_DIR%\nssm.exe" stop %SERVICE_NAME% > nul 2>&1
"%APP_DIR%\nssm.exe" remove %SERVICE_NAME% confirm > nul 2>&1

"%APP_DIR%\nssm.exe" install %SERVICE_NAME% "%PYTHON_EXE%" "-m streamlit run \"%APP_DIR%\app.py\" --server.address 0.0.0.0 --server.port 8501 --server.headless true"
"%APP_DIR%\nssm.exe" set %SERVICE_NAME% AppDirectory "%APP_DIR%"
"%APP_DIR%\nssm.exe" set %SERVICE_NAME% DisplayName "Factory Internal Audit & QMS System"
"%APP_DIR%\nssm.exe" set %SERVICE_NAME% Description "نظام إدارة المراجعات الداخلية والجودة ISO 19011"
"%APP_DIR%\nssm.exe" set %SERVICE_NAME% Start SERVICE_AUTO_START

"%APP_DIR%\nssm.exe" set %SERVICE_NAME% AppStdout "%APP_DIR%\logs\service_stdout.log"
"%APP_DIR%\nssm.exe" set %SERVICE_NAME% AppStderr "%APP_DIR%\logs\service_stderr.log"
"%APP_DIR%\nssm.exe" set %SERVICE_NAME% AppRotateFiles 1
"%APP_DIR%\nssm.exe" set %SERVICE_NAME% AppRotateOnline 1
"%APP_DIR%\nssm.exe" set %SERVICE_NAME% AppRotateBytes 5242880

"%APP_DIR%\nssm.exe" set %SERVICE_NAME% AppExit Default Restart
"%APP_DIR%\nssm.exe" set %SERVICE_NAME% AppRestartDelay 5000

netsh advfirewall firewall delete rule name="FactoryAuditQMS_8501" > nul 2>&1
netsh advfirewall firewall add rule name="FactoryAuditQMS_8501" dir=in action=allow protocol=TCP localport=8501

"%APP_DIR%\nssm.exe" start %SERVICE_NAME%

echo.
echo [OK] تم تثبيت وتشغيل الخدمة بنجاح!
pause