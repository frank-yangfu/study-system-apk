@echo off
chcp 65001 >nul
echo ======================================
echo   学习系统 APK 打包工具
echo ======================================
echo.

echo [步骤 1/4] 检查依赖...
node --version
python --version
echo.

echo [步骤 2/4] 创建 Node 项目...
if not exist "package.json" (
    npm init -y
    echo 创建了 package.json
) else (
    echo package.json 已存在
)
echo.

echo [步骤 3/4] 安装 Capacitor...
npm install @capacitor/core @capacitor/cli @capacitor/android
echo.

echo [步骤 4/4] 初始化和配置...
npx cap init "学习系统" "com.studysystem.app"
npx cap add android
npx cap sync
echo.

echo ======================================
echo   完成！
echo ======================================
echo.
echo 下一步：
echo 1. 执行: npx cap open android
echo 2. 在 Android Studio 中 Build -^> Generate Signed Bundle/APK
echo 3. 选择 APK -^> release
echo 4. 生成 app-release.apk
echo.
pause
