@echo off
chcp 65001 > nul
cd /d "%~dp0"

if exist "AuditSystem.exe" (
    start "" "%~dp0AuditSystem.exe"
    exit /b 0
)

if exist "WPy64-313180\scripts\env.bat" (
    call "WPy64-313180\scripts\env.bat"
    streamlit run app.py
    pause
    exit /b 0
)

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m streamlit run app.py
    pause
    exit /b 0
)

where python > nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] لم يتم العثور على Python على هذا الجهاز. يرجى تثبيت Python 3.11+ ثم إعادة المحاولة.
    pause
    exit /b 1
)

python -c "import streamlit" > nul 2>&1
if %errorlevel% neq 0 (
    echo [INFO] جاري تثبيت المكتبات المطلوبة من requirements.txt لأول مرة...
    python -m pip install -r requirements.txt
)

if not exist "AuditSystem.exe" (
    if exist "build_launcher.bat" call build_launcher.bat > nul 2>&1
)

if exist "AuditSystem.exe" (
    start "" "%~dp0AuditSystem.exe"
    exit /b 0
)

python -m streamlit run app.py
pause
