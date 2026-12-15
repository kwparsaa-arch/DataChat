@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo DataChat - installing requirements...
py -m pip install -r requirements.txt
echo.
py app.py
pause
