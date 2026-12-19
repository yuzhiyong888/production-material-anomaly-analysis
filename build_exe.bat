@echo off
chcp 65001 >nul
title 生产物料异常智能排查系统 - Windows 打包工具
cd /d "%~dp0"

echo ====================================================================
echo   正在开始打包《生产物料异常智能排查系统》Windows 免安装版...
echo ====================================================================

python generate_mock_data.py

python -m PyInstaller --noconfirm --clean ^
  --onedir ^
  --name "生产物料异常智能排查系统" ^
  --add-data "templates;templates" ^
  --add-data "static;static" ^
  --hidden-import core.insights ^
  --add-data "config.json;." ^
  --add-data "mock_data;mock_data" ^
  --exclude-module pandas ^
  --exclude-module numpy ^
  --exclude-module pytest ^
  app.py

if exist "dist\生产物料异常智能排查系统" (
  copy /Y "config.json" "dist\生产物料异常智能排查系统\config.json" >nul
  xcopy /E /I /Y "mock_data" "dist\生产物料异常智能排查系统\mock_data" >nul
  if exist "output" xcopy /E /I /Y "output" "dist\生产物料异常智能排查系统\output" >nul
  echo.
  echo ====================================================================
  echo   打包成功！
  echo   可执行文件路径：dist\生产物料异常智能排查系统\生产物料异常智能排查系统.exe
  echo   您可以将该文件夹复制到任意无 Python 环境的 Win10/Win11 电脑双击运行。
  echo ====================================================================
) else (
  echo [错误] 打包未成功，请检查 Python 与 PyInstaller 环境。
)
pause
