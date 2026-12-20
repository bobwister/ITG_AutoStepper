@echo off
rem Lance RobotLiveNoWindow.bat a chaque ouverture de session Windows, console reduite dans la barre des taches.
rem Un premier lancement l'active, un second le desactive. Pas besoin des droits administrateur.
rem C'est un raccourci dans le dossier Demarrage de l'utilisateur : si ce dossier-ci est deplace, desactiver puis reactiver.
set "ROBOT_DIR=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
 "$ErrorActionPreference = 'Stop';" ^
 "$link = Join-Path ([Environment]::GetFolderPath('Startup')) 'RobotLive.lnk';" ^
 "if (Test-Path -LiteralPath $link) { Remove-Item -LiteralPath $link; 'Demarrage automatique DESACTIVE.'; exit }" ^
 "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($link);" ^
 "$s.TargetPath = $env:ROBOT_DIR + 'RobotLiveNoWindow.bat';" ^
 "$s.WorkingDirectory = $env:ROBOT_DIR;" ^
 "$s.WindowStyle = 7;" ^
 "$s.Save();" ^
 "'Demarrage automatique ACTIVE : le robot se lancera a la prochaine ouverture de session.'"
if errorlevel 1 echo Echec : voir le message ci-dessus.
pause
