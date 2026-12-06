@echo off
chcp 65001 > nul
cd /d "%~dp0"
set "CSC=C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" (
    echo [ERROR] لم يتم العثور على .NET Framework Compiler: %CSC%
    pause
    exit /b 1
)
"%CSC%" /nologo /target:winexe /optimize+ /win32icon:logos\app_icon.ico /out:AuditSystem.exe /r:System.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll launcher.cs
if %errorlevel% neq 0 (
    echo [ERROR] فشل بناء AuditSystem.exe
    pause
    exit /b 1
)
echo [OK] تم بناء AuditSystem.exe بنجاح.
