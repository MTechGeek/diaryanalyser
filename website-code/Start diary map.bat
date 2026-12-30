@echo off
title Diary map (close this window to stop it)
cd /d "%~dp0diary-map"
py -3 app.py --open
pause
