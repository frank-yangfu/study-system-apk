@echo off
chcp 65001 >nul
setlocal

echo ======================================
echo   学习系统 离线 APK 构建工具（Chaquopy）
echo ======================================
echo.

set "PROJ=%~dp0"
set "ANDROID=%PROJ%android"

echo [1/5] 检查 Java...
java -version >nul 2>&1
if errorlevel 1 (
    echo ✗ 未检测到 Java，请先安装 JDK 17+
    pause
    exit /b 1
)
echo ✓ Java 已安装

echo.
echo [2/5] 检查 Android SDK...
if "%ANDROID_HOME%"=="" (
    if exist "%LOCALAPPDATA%\Android\Sdk" set "ANDROID_HOME=%LOCALAPPDATA%\Android\Sdk"
)
if "%ANDROID_HOME%"=="" (
    echo ✗ 未检测到 Android SDK，请先安装 Android Studio
    echo   安装后其自带 SDK，或手动设置 ANDROID_HOME 环境变量
    pause
    exit /b 1
)
echo ✓ Android SDK: %ANDROID_HOME%

echo.
echo [3/5] 同步源码到 assets...
powershell -NoProfile -Command "Set-Location '%ANDROID%'; $p='%PROJ%'; Copy-Item "$p\app.py" 'app\src\main\assets\app.py' -Force; if(Test-Path 'app\src\main\assets\core'){Remove-Item 'app\src\main\assets\core' -Recurse -Force}; Copy-Item "$p\core" 'app\src\main\assets\core' -Recurse -Force; if(Test-Path 'app\src\main\assets\web'){Remove-Item 'app\src\main\assets\web' -Recurse -Force}; Copy-Item "$p\web" 'app\src\main\assets\web' -Recurse -Force; if(Test-Path 'app\src\main\assets\core\__pycache__'){Remove-Item 'app\src\main\assets\core\__pycache__' -Recurse -Force}; Write-Host '  assets 已同步'"
if errorlevel 1 (
    echo ✗ 源码同步失败
    pause
    exit /b 1
)

echo.
echo [4/5] 构建 APK（首次会下载 Gradle / Chaquopy Python，请耐心等待）...
set "ANDROID_HOME=%ANDROID_HOME%"
call "%ANDROID%\gradlew.bat" assembleRelease
if errorlevel 1 (
    echo ✗ 构建失败，请检查上面的错误信息
    pause
    exit /b 1
)

echo.
echo [5/5] 完成！
echo.
set "APK=%ANDROID%\app\build\outputs\apk\release\app-release.apk"
if exist "%APK%" (
    echo ✓ APK 已生成：%APK%
) else (
    echo ✗ 未找到 APK，请检查构建日志
)
echo.
echo 安装：把 APK 发送到平板，点击安装即可（无需联网，完全离线运行）
pause
