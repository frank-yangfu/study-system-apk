@echo off
chcp 65001 >nul
setlocal

echo ======================================
echo   全量同步到 APK 构建副本
echo   (web + core + data + app.py)
echo ======================================
echo.

set "PROJ=%~dp0"
set "DSTBASE=C:\Users\Administrator\study-apk\app\src\main\python"

if not exist "%DSTBASE%" (
    echo [错误] 目标目录不存在: %DSTBASE%
    pause
    exit /b 1
)

echo 同步 app.py ...
copy /Y "%PROJ%app.py" "%DSTBASE%\app.py" >nul 2>&1
if errorlevel 1 (echo [失败] app.py) else (echo [成功] app.py)

echo 同步 core ...
robocopy "%PROJ%core" "%DSTBASE%\core" /E /XD "__pycache__" /NFL /NDL /NJH /NJS /NP /R:1 /W:1 >nul
echo [完成] core

echo 同步 web ...
robocopy "%PROJ%web" "%DSTBASE%\web" /E /XF "*.bak" /NFL /NDL /NJH /NJS /NP /R:1 /W:1 >nul
echo [完成] web

echo 同步 data ...
robocopy "%PROJ%data" "%DSTBASE%\data" /E /XD "_tmp" "_src" /XF "*.bak" /NFL /NDL /NJH /NJS /NP /R:1 /W:1 >nul
echo [完成] data

echo.
echo ======================================
echo   全量同步完成
echo   下一步: 在 study-apk 目录运行 gradlew assembleRelease 重新构建 APK
echo ======================================
pause
