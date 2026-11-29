@echo off
rem RobotLive.bat sans la fenetre du robot : le serveur seul, pour regarder le robot depuis un autre PC (navigateur, OBS).
rem Il tourne tant que cette console reste ouverte : Ctrl+C ou fermer la console pour l'arreter.
call "%~dp0RobotLive.bat" --no-window %*
