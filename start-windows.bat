@echo off
rem Double-click to start. The first run downloads what the app needs into this folder.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_windows.ps1" %*
if errorlevel 1 pause
