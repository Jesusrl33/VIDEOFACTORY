@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo No se encontro el entorno .venv en esta carpeta.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" "gui_app.py"
if errorlevel 1 pause
endlocal
