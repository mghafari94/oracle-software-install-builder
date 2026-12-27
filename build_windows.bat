@echo off
cd /d "%~dp0"
if not defined PYTHON set "PYTHON=py"
%PYTHON% -m pip install -r requirements.txt pyinstaller || exit /b 1
%PYTHON% -m PyInstaller --noconfirm --clean --onefile --windowed --icon "%~dp0packaging\app.ico" --name OracleSoftwareInstallBuilder run.py || exit /b 1
start "" /wait dist\OracleSoftwareInstallBuilder.exe --self-check build\selfcheck.txt || (type build\selfcheck.txt & exit /b 1)
echo Built dist\OracleSoftwareInstallBuilder.exe
