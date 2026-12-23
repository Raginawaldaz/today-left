@echo off
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (
  python -m venv venv
  if errorlevel 1 exit /b 1
)
"venv\Scripts\python.exe" -m pip install -r requirements-dev.txt
if errorlevel 1 exit /b 1
"venv\Scripts\python.exe" -m pytest -q
if errorlevel 1 exit /b 1
"venv\Scripts\python.exe" -m PyInstaller today-left.spec --noconfirm
if errorlevel 1 exit /b 1
echo 打包完成：dist\today-left\today-left.exe
