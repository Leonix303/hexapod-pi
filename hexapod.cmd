@echo off
rem hexapod.cmd - startet Pi mit Hexapod-Skill und Hexapod-Tools.
rem Aufruf:  hexapod.cmd                 (interaktiv, Skill geladen)
rem           hexapod.cmd "geh vorwaerts" (startet direkt mit Auftrag)

setlocal
set "HEXAPOD_SCRIPT=%~dp0skill\scripts\hexapod.py"
pi --skill "%~dp0skill" -e "%~dp0extension\hexapod.ts" --append-system-prompt "Antworte dem Nutzer immer auf Deutsch." "/skill:hexapod" %*
endlocal
