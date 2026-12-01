@echo off
cd /d "%~dp0"
python -u scripts\launch_lab.py
if errorlevel 1 pause
