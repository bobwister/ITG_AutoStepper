@echo off
cd /d "%~dp0"
python -m autostepper %*
if errorlevel 1 pause
