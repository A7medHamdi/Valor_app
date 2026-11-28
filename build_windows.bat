@echo off
chcp 65001 >nul
REM Builds dist\VALOR\VALOR.exe (and dist\VALOR_Setup.exe if Inno Setup is installed).
REM Requires Python 3.11/3.12 for Windows ONLY on the machine that builds - not on the store PC.
python -m pip install -r requirements-build.txt || goto :err
python -m tests.test_core || goto :err
python -m PyInstaller --noconfirm --clean --windowed --name VALOR --icon assets\valor.ico ^
  --collect-all customtkinter --add-data "assets;assets" --add-data "fonts;fonts" main.py || goto :err
copy /Y assets\valor.ico dist\VALOR\ >nul
where iscc >nul 2>nul && iscc installer\VALOR.iss
echo.
echo Done. See the dist folder.
exit /b 0
:err
echo BUILD FAILED
exit /b 1
