@echo off
rem Starts ITPE live mode and opens the page. Reads Sierra files only; places no orders.
cd /d "%~dp0"
start "" "reports\live_nq.html"
".venv\Scripts\python.exe" scripts\live.py "D:\SierraChart\Data"
pause
