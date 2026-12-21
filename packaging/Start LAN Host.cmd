@echo off
"%~dp0skullgirls-rough-cut-host.exe" --bind 0.0.0.0 --allow-insecure-lan %*
if errorlevel 1 pause
