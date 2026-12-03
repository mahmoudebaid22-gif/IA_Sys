@echo off
cd /d "%~dp0"
call WPy64-313180\scripts\env.bat
streamlit run app.py --theme.base="dark" --theme.primaryColor="#10B981" --theme.backgroundColor="#0B1120" --theme.secondaryBackgroundColor="#0F172A" --theme.textColor="#F8FAFC"
pause