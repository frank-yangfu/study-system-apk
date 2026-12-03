@echo off
chcp 65001 >nul
setlocal

echo ======================================
echo   同步 web 文件到 APK 构建副本
echo ======================================
echo.

set "PROJ=%~dp0"
set "SRC=%PROJ%web"
set "DST=C:\Users\Administrator\study-apk\app\src\main\python\web"

if not exist "%SRC%" (
    echo [错误] 源目录不存在: %SRC%
    pause
    exit /b 1
)
if not exist "%DST%" (
    echo [错误] 目标目录不存在: %DST%
    echo 请确认 APK 构建副本路径是否正确
    pause
    exit /b 1
)

echo 源目录:   %SRC%
echo 目标目录: %DST%
echo.

set OK=0
set FAIL=0

for %%f in (index.html app.css app.js) do (
    if exist "%SRC%\%%f" (
        copy /Y "%SRC%\%%f" "%DST%\%%f" >nul 2>&1
        if errorlevel 1 (
            echo [失败] %%f
            set /a FAIL+=1
        ) else (
            echo [成功] %%f
            set /a OK+=1
        )
    ) else (
        echo [跳过] %%f ^(源文件不存在^)
    )
)

echo.
echo ======================================
echo   完成: 成功 %OK% 个, 失败 %FAIL% 个
echo ======================================
echo.
echo 提示:
echo   - 电脑浏览器测试: 直接刷新页面 (Ctrl+F5)
echo   - 手机 APK 测试: 需重新构建 APK
echo.
pause
