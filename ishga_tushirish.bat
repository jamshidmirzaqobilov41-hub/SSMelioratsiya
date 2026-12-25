@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe python -m venv .venv
.venv\Scripts\python -c "import openpyxl, gapiring" 2>nul || .venv\Scripts\python -m pip install -q -r requirements.txt
.venv\Scripts\python bot.py
pause
