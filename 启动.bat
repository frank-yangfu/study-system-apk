@echo off
chcp 65001 >nul
title 初中数学 AI 语音学习系统
cd /d "%~dp0"
echo ============================================
echo   初中数学 AI 语音学习系统 · 首版
echo ============================================
where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 没有找到 python，请先安装 Python 3.10+
  pause
  exit /b 1
)
set PYTHONIOENCODING=utf-8
start "" http://127.0.0.1:8765
python app.py --port 8765
pause
