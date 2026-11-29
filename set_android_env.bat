@echo off
chcp 65001 >nul
echo ======================================
echo   设置 Android SDK 环境变量
echo ======================================
echo.

set "SDK_PATH=%LOCALAPPDATA%\Android\Sdk"

if not exist "%SDK_PATH%" (
    echo ✗ 未找到 Android SDK: %SDK_PATH%
    echo 请先启动一次 Android Studio 完成 SDK 安装
    pause
    exit /b 1
)

echo ✓ SDK 路径: %SDK_PATH%
echo.

echo [1/2] 设置用户环境变量 ANDROID_HOME...
setx ANDROID_HOME "%SDK_PATH%" /M
if %ERRORLEVEL% equ 0 (
    echo ✓ ANDROID_HOME 已设置（系统级，新终端生效）
) else (
    echo ⚠ ANDROID_HOME 设置失败，可能需要管理员权限
)

echo.
echo [2/2] 设置用户环境变量 ANDROID_SDK_ROOT...
setx ANDROID_SDK_ROOT "%SDK_PATH%" /M
if %ERRORLEVEL% equ 0 (
    echo ✓ ANDROID_SDK_ROOT 已设置（系统级，新终端生效）
) else (
    echo ⚠ ANDROID_SDK_ROOT 设置失败
)

echo.
echo ======================================
echo   完成！
echo ======================================
echo.
echo 注意：环境变量需要重启命令行窗口（或新开终端）才能生效。
pause
