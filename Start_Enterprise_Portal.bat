@echo off
chcp 65001 > nul
title Enterprise Audit Portal (FastAPI + PostgreSQL 17.4)
cd /d "%~dp0"

set "PY_EXE=%~dp0WPy64-313180\python\python.exe"
if not exist "%PY_EXE%" (
    for /f "delims=" %%i in ('where python 2^>nul') do set "PY_EXE=%%i"
)
if not exist "%PY_EXE%" (
    echo [ERROR] لم يتم العثور على Python.
    pause
    exit /b 1
)

if exist ".env" (
    for /f "usebackq eol=# tokens=1,* delims==" %%A in (".env") do (
        if not "%%A"=="" set "%%A=%%B"
    )
)

powershell -NoProfile -Command "try { $r = Invoke-RestMethod http://127.0.0.1:8000/health/live -TimeoutSec 2; if ($r.status -eq 'ok') { exit 0 } else { exit 1 } } catch { exit 1 }"
if %errorlevel% equ 0 (
    echo [INFO] البوابة تعمل بالفعل على المنفذ 8000 — جاري فتح المتصفح...
    start "" "http://127.0.0.1:8000/portal"
    exit /b 0
)

echo ============================================================
echo   منصة المراجعة الداخلية — Enterprise Audit Portal
echo   URL: http://127.0.0.1:8000/portal
echo   (أغلق هذه النافذة فقط عند الانتهاء من العمل)
echo ============================================================

start "" /b powershell -NoProfile -Command "for ($i=0; $i -lt 30; $i++) { Start-Sleep -Milliseconds 500; try { $r = Invoke-RestMethod http://127.0.0.1:8000/health/ready -TimeoutSec 2; if ($r.status -eq 'ready') { Start-Process 'http://127.0.0.1:8000/portal'; break } } catch {} }"

"%PY_EXE%" -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
pause
