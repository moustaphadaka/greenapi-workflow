@echo off
setlocal
cd /d "%~dp0"
python -m greenapi %*
exit /b %errorlevel%
