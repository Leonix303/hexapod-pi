@echo off
rem chat.cmd - startet den lokalen Hexapod-Chat (Server + Browser).
rem Aufruf:  chat.cmd
rem Server laeuft im aktuellen Fenster (Strg+C beendet ihn), der Browser
rem wird nach ca. 2 Sekunden auf http://127.0.0.1:8765/ geoeffnet.
setlocal
set "HEXAPOD_SCRIPT=%~dp0skill\scripts\hexapod.py"
start "" /b cmd /c "ping -n 3 127.0.0.1 >nul & start http://127.0.0.1:8765/"
python "%~dp0ui\server.py"
if errorlevel 1 pause
endlocal
