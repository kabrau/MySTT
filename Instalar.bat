@echo off
setlocal
cd /d "%~dp0"
title MyStt - instalacao

echo ============================================
echo   MyStt - instalacao
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERRO] Python nao encontrado no PATH.
    echo.
    echo Instale o Python 3.10 ou superior em https://www.python.org/downloads/
    echo e marque a opcao "Add python.exe to PATH".
    echo.
    pause
    exit /b 1
)

python "%~dp0instalar.py"
if errorlevel 1 (
    echo.
    echo [ERRO] A instalacao falhou. Veja as mensagens acima.
    pause
    exit /b 1
)

echo.
echo Iniciando o MyStt agora ...
start "" wscript.exe "%~dp0MyStt.vbs"

echo.
echo Pronto! O MyStt fica rodando e abre junto com o Windows.
echo Para remover o inicio automatico, use Desinstalar.bat.
echo.
pause
