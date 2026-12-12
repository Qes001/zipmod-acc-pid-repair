@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "APP_NAME=KK修复饰品头发落地"
set "APP_NAME_EN=KK Accessory Hair Fixer"

rem UnityPy 会带入大量与本工具无关的可选依赖，这里统一排除，避免体积膨胀和 Qt 绑定冲突
set "EXCLUDES=--exclude-module PyQt5 --exclude-module PyQt6 --exclude-module PySide2 --exclude-module PySide6"
set "EXCLUDES=%EXCLUDES% --exclude-module tkinter --exclude-module pandas --exclude-module scipy"
set "EXCLUDES=%EXCLUDES% --exclude-module matplotlib --exclude-module IPython --exclude-module pythonnet"
set "EXCLUDES=%EXCLUDES% --exclude-module zmq --exclude-module jedi --exclude-module parso"
set "EXCLUDES=%EXCLUDES% --exclude-module sklearn --exclude-module torch"
set "EXCLUDES=%EXCLUDES% --exclude-module numba --exclude-module seaborn"
set "COMMON=--onefile --console --noupx --clean --noconfirm --collect-all UnityPy %EXCLUDES%"

where py >nul 2>nul
if errorlevel 1 (set "PY=python") else (set "PY=py")

echo [1/3] 安装依赖...
%PY% -m pip install -r requirements.txt
%PY% -m pip install PyInstaller
if errorlevel 1 goto failed

echo.
echo [2/3] 打包中文版 exe...
%PY% -m PyInstaller %COMMON% --name "%APP_NAME%" kk_accessory_fixer.py
if errorlevel 1 goto failed

echo.
echo [3/3] 打包英文版 exe...
%PY% -m PyInstaller %COMMON% --name "%APP_NAME_EN%" kk_accessory_fixer_en.py
if errorlevel 1 goto failed

echo.
echo 构建完成：
echo   dist\%APP_NAME%.exe
echo   dist\%APP_NAME_EN%.exe
pause
exit /b 0

:failed
echo.
echo 构建失败，请查看上面的错误信息。
pause
exit /b 1
