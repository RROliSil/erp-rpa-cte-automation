@echo off
cd /d "%~dp0"
echo Gerando CTeAvulso.exe com PyInstaller...
python -m PyInstaller --noconfirm --clean --onefile --windowed --name CTeAvulso --icon "assets\cte_avulso.ico" --hidden-import win32com.client --hidden-import pythoncom --hidden-import pywintypes --hidden-import keyboard --hidden-import mss main.py
if errorlevel 1 (
    echo Erro ao gerar executavel!
    pause
    exit /b 1
)
copy /Y "dist\CTeAvulso.exe" "CTeAvulso.exe" >nul
echo.
echo Executavel atualizado com sucesso em: %~dp0CTeAvulso.exe
