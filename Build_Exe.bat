@echo off
cd /d "%~dp0"
echo Building PinDock standalone executable...
pyinstaller --noconsole --onefile --name "PinDock" --clean main.py
echo Done!
pause
