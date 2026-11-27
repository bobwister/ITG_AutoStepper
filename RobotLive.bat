@echo off
cd /d "%~dp0"
rem --reseau : les autres PC du reseau peuvent regarder le robot (le jeu et le simulateur restent reserves a ce PC).
python -m robot_live --reseau %*
if errorlevel 1 pause
