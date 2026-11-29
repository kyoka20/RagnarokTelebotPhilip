@echo off
rem Dijalankan oleh jalankan_bot_diam.vbs dengan jendela TERSEMBUNYI (tidak ada di taskbar).
rem File ini ditulis otomatis oleh bot (sembunyi.py). Jangan diedit di sini.
chcp 65001 >nul
cd /d "%~dp0"
set RO_BOT_DIAM=1
if not exist ".venv\Scripts\python.exe" exit /b 1

:ulang
if exist "BOT_DIMATIKAN.txt" exit /b 0
".venv\Scripts\python.exe" bot.py
if %errorlevel%==0 exit /b 0
if %errorlevel%==2 exit /b 2
timeout /t 10 /nobreak >nul
goto ulang
