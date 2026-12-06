@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY="
if exist "python_path.txt" set /p PY=<python_path.txt
if not defined PY set "PY=pythonw.exe"
if not exist "%PY%" set "PY=pythonw.exe"
start "" "%PY%" "main.py"
