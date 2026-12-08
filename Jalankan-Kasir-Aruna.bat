@echo off
setlocal
cd /d "%~dp0"

py -3 --version >nul 2>nul
if errorlevel 1 (
  python --version >nul 2>nul
  if errorlevel 1 (
    echo Python 3 belum terpasang.
    echo Pasang Python 3 dari https://www.python.org/downloads/ lalu jalankan file ini lagi.
    pause
    exit /b 1
  )
  python server.py --open-browser
) else (
  py -3 server.py --open-browser
)

if errorlevel 1 (
  echo.
  echo Server tidak dapat dijalankan. Pastikan port 8765 tidak sedang digunakan.
  pause
)
