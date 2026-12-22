@echo off
rem Builds dist\MaplewoodDashboard.exe. Run from the project folder with the venv active:
rem     packaging\build_exe.bat
rem --onefile: a single .exe to share.  --windowed: no console window behind the app.
rem The exe uses Microsoft Edge (already on every Windows 10/11 PC) to log in, so no
rem browser is bundled and the file stays small.
pip install -q "pyinstaller>=6.6"
pyinstaller --noconfirm --clean --onefile --windowed ^
  --name MaplewoodDashboard ^
  --icon packaging\icon.ico ^
  --collect-submodules maplewood ^
  packaging\maplewood_app.py
