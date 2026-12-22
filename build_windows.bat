@echo off
cd /d "%~dp0"
py -m pip install -r requirements.txt pyinstaller || exit /b 1
py -m PyInstaller --noconfirm --onefile --windowed --icon packaging\app.ico --name OracleSoftwareInstallBuilder run.py || exit /b 1
echo Built dist\OracleSoftwareInstallBuilder.exe
