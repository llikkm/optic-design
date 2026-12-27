@echo off
cd /d "%~dp0"
python -X utf8 optimize.py --open --audit %*
pause
