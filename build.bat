@echo off
setlocal

echo === Personal Diary Windows EXE Build ===
cd /d "%~dp0"

if not exist ".venv" (
    echo Creating virtual environment...
    python -m venv .venv
    if errorlevel 1 goto :error
)

call .venv\Scripts\activate.bat
if errorlevel 1 goto :error

echo Installing dependencies...
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 goto :error

echo Running unit tests...
python -m pytest -q
if errorlevel 1 goto :error

echo Building single-file Windows EXE with PyInstaller...
python -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --name PersonalDiary ^
    --icon assets\app_icon.ico ^
    --add-data "assets;assets" ^
    --paths . ^
    --hidden-import keyring.backends.Windows ^
    --hidden-import win32ctypes.pywin32 ^
    src/main.py
if errorlevel 1 goto :error

echo.
echo Build succeeded! Executable is at:
echo   %~dp0dist\PersonalDiary.exe
exit /b 0

:error
echo.
echo Build failed! Check the output above.
exit /b 1
