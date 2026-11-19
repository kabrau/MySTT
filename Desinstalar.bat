@echo off
setlocal
cd /d "%~dp0"
title MyStt - desinstalar inicio automatico

echo Removendo o MyStt da inicializacao do Windows ...

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m mystt.autostart --disable
) else (
    reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v MyStt /f >nul 2>nul
)

echo.
echo Pronto! O MyStt nao vai mais abrir junto com o Windows.
echo Se ele estiver rodando agora, clique com o botao direito no
echo microfone flutuante e escolha "Sair".
echo.
echo (Os arquivos e a pasta .venv continuam aqui; basta usar
echo  Instalar.bat novamente para reativar.)
echo.
pause
