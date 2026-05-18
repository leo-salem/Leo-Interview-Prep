@echo off
REM Stop all interview-prep containers. Data preserved.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop.ps1"
