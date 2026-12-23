@echo off
chcp 65001 >nul
cd /d "%~dp0"
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "%~dp0skin_control_center.py"
) else (
    python "%~dp0skin_control_center.py"
)
