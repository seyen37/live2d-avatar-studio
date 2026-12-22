@echo off
chcp 65001 >nul
cd /d "%~dp0"
where node >nul 2>nul && (node serve.mjs & goto :eof)
where py >nul 2>nul && (py serve.py & goto :eof)
where python >nul 2>nul && (python serve.py & goto :eof)
echo Node.js or Python is required: https://nodejs.org/
pause
