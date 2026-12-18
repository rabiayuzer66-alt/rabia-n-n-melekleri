@echo off
chcp 65001 >nul
set "PY=C:\Users\rabia.RABIA.000\AppData\Local\Python\pythoncore-3.15-64\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0baslat_modul3.py"
pause
