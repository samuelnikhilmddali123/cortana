@echo off
setlocal
title Cortana Voice Assistant

pushd "%~dp0"

set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"

if not exist "%PYTHON_EXE%" (
    set "PYTHON_EXE="
    where py >nul 2>&1
    if not errorlevel 1 set "PYTHON_EXE=py"
)

if not defined PYTHON_EXE (
    echo Cortana could not find Python. Run setup or create the .venv environment.
    popd
    exit /b 1
)

if not exist "%~dp0main.py" (
    echo Cortana could not find main.py in %~dp0
    popd
    exit /b 1
)

"%PYTHON_EXE%" "%~dp0main.py"
set "EXIT_CODE=%ERRORLEVEL%"

popd
exit /b %EXIT_CODE%