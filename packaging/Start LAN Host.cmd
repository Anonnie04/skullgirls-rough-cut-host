@echo off
"%~dp0skullgirls-rough-cut-host.exe" --bind 0.0.0.0 %*
if errorlevel 1 pause
