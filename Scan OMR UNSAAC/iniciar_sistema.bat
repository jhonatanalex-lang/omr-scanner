@echo off
cd /d "%~dp0"
title Sistema OMR UNSAAC - Calificador de Fichas
echo ==========================================
echo    Iniciando Sistema OMR UNSAAC...
echo ==========================================
python app_gui.py
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Ocurrio un error al ejecutar el sistema.
    pause
)
