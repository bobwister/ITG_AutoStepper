@echo off
cd /d "%~dp0"

rem Python : "python", sinon le lanceur "py" (Python installe sans l'option PATH).
set "PY=python"
python --version >nul 2>&1
if errorlevel 1 (
    set "PY=py -3"
    py -3 --version >nul 2>&1
    if errorlevel 1 (
        echo Python est introuvable sur ce PC. Installe-le depuis https://www.python.org/downloads/
        echo en cochant "Add python.exe to PATH", puis relance RobotLive.bat.
        pause
        exit /b 1
    )
)

rem Les modules du projet : installes depuis requirements.txt au premier lancement, ou s'il en manque un.
%PY% -c "import fastapi, uvicorn, websockets, numpy, sklearn" >nul 2>&1
if errorlevel 1 (
    echo Installation des modules Python manquants...
    %PY% -m pip install --disable-pip-version-check --no-warn-script-location -r requirements.txt
    if errorlevel 1 (
        echo.
        echo L'installation des modules a echoue : voir les messages ci-dessus.
        pause
        exit /b 1
    )
    echo.
)

rem --reseau : les autres PC du reseau peuvent regarder le robot (le jeu et le simulateur restent reserves a ce PC).
%PY% -m robot_live --reseau %*
if errorlevel 1 pause
