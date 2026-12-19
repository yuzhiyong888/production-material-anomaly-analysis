@echo off
chcp 65001 >nul
title 生产物料异常智能排查系统
cd /d "%~dp0"

if exist "%~dp0dist\生产物料异常智能排查系统\生产物料异常智能排查系统.exe" (
  echo 正在启动免安装版《生产物料异常智能排查系统》...
  "%~dp0dist\生产物料异常智能排查系统\生产物料异常智能排查系统.exe"
) else (
  echo 正在通过本地 Python 启动《生产物料异常智能排查系统》...
  python "%~dp0app.py"
)
