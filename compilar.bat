@echo off
REM Compila Brisa.exe en tu PC (lo mismo que hace GitHub Actions)
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m PyInstaller --noconfirm --clean --onefile --windowed --name Brisa --icon assets\brisa.ico --add-data "assets;assets" main.py
echo.
echo Listo: el programa esta en dist\Brisa.exe
pause
