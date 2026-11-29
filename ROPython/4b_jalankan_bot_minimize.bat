@echo off
rem Menyalakan bot TERSEMBUNYI (tanpa jendela, tidak ada di taskbar). Ditulis otomatis oleh bot (sembunyi.py).
cd /d "%~dp0"
start "" wscript.exe "%~dp0jalankan_bot_diam.vbs"
