@echo off
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py
%PY% -m pip install -q -r requirements.txt
%PY% santa.py
pause
