@echo off
chcp 65001 > nul
cd /d "%~dp0"
set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"
set "EXE_PATH=%APP_DIR%\AuditSystem.exe"
set "ICO_PATH=%APP_DIR%\logos\app_icon.ico"
if not exist "%ICO_PATH%" set "ICO_PATH=%EXE_PATH%"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $desk = [Environment]::GetFolderPath('Desktop'); $s1 = $ws.CreateShortcut((Join-Path $desk 'منصة المراجعة الداخلية QMS.lnk')); $s1.TargetPath = '%EXE_PATH%'; $s1.WorkingDirectory = '%APP_DIR%'; $s1.IconLocation = '%ICO_PATH%'; $s1.Description = 'نظام إدارة المراجعات الداخلية والجودة ISO 19011'; $s1.Save(); $s2 = $ws.CreateShortcut((Join-Path $desk 'إعدادات اتصال المراجعة.lnk')); $s2.TargetPath = '%EXE_PATH%'; $s2.Arguments = '--setup'; $s2.WorkingDirectory = '%APP_DIR%'; $s2.IconLocation = '%ICO_PATH%'; $s2.Description = 'تبديل وضع التشغيل (محلي / سيرفر شبكة)'; $s2.Save()"

echo.
echo [OK] تم تثبيت اختصارات منصة المراجعة الداخلية على سطح المكتب بنجاح.
pause
