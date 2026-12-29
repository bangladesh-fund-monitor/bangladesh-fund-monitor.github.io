@echo off
title Bangladesh Fund Monitor
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Setting up for the first time. This takes about a minute...
  python -m venv .venv || (echo Python 3.13 is needed: https://www.python.org/downloads/ & pause & exit /b 1)
  .venv\Scripts\python -m pip install -q --disable-pip-version-check -r requirements.txt || (echo The setup did not finish. Check the internet connection and try again. & pause & exit /b 1)
)
.venv\Scripts\python run.py
pause
