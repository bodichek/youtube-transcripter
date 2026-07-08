@echo off
REM CZ: Spustí desktopové okno aplikace nad existujícím (Vimeo) venv, který má whisperx + torch cu128.
REM EN: Launches the desktop app window using the existing (Vimeo) venv with whisperx + torch cu128.
setlocal
set VENV_PY=C:\Users\brona\Documents\scaleupboard_BR\transcription\.venv\Scripts\python.exe
cd /d "%~dp0"
if not exist "%VENV_PY%" (
  echo [!] Nenalezen venv python: %VENV_PY%
  echo     Uprav cestu v run.bat, nebo vytvor vlastni venv dle README.
  pause
  exit /b 1
)
"%VENV_PY%" app.py
