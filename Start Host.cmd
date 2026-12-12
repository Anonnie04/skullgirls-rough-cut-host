@echo off
python "%~dp0run_host.py" %*
if errorlevel 1 pause
