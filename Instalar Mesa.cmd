@echo off
chcp 65001 >nul
title Instalar a Mesa
cd /d "%~dp0"
if not exist "abrir.py" goto zip
if not exist "mesa\server.py" goto zip

set "PY=py -3"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && goto abrir
set "PY=python"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && goto abrir

echo.
echo  A Mesa precisa do Python 3.10 ou mais novo, que é gratuito.
echo  Vou abrir a página oficial. Instale, marque "Add python.exe to PATH"
echo  e clique duas vezes neste arquivo de novo.
echo.
start "" "https://www.python.org/downloads/windows/"
pause
exit /b 1

:abrir
echo.
echo  Criando o atalho "Mesa" na área de trabalho e abrindo...
%PY% "%~dp0abrir.py" --atalho
if errorlevel 1 goto erro
exit /b 0

:zip
echo.
echo  Extraia o arquivo .zip inteiro para uma pasta antes de instalar.
echo  Clique com o botão direito no .zip e escolha "Extrair tudo".
echo.
pause
exit /b 1

:erro
echo.
echo  A Mesa não conseguiu abrir. A mensagem acima explica o motivo.
echo.
pause
exit /b 1
