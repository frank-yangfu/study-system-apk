# 学习系统 · Android 离线 APK

基于 **Chaquopy**（Android 原生 Python 运行时）打包的完全离线版本。

## 工作原理

```
┌─────────────────────────────────────────────┐
│              APK（学习系统）                   │
│                                             │
│   MainActivity (Java)                        │
│   ├── 启动 Chaquopy Python 运行时             │
│   ├── 调用 assets/app_main.py 启动服务        │
│   │    └── 后台线程运行 app.py (HTTP:8765)    │
│   └── WebView 加载 http://127.0.0.1:8765    │
│                                             │
│   assets/（打包进 APK，只读）                 │
│   ├── app.py / core/ / web/ / data/         │
│   └── app_main.py（启动入口）                 │
│                                             │
│   内部存储（可写）                            │
│   ├── files/study.db（学习记录数据库）        │
│   └── files/exports/（导出文件）              │
└─────────────────────────────────────────────┘
```

**零第三方 Python 依赖**：后端仅用 Python 标准库（http.server + sqlite3），
Chaquopy 无需 pip 安装任何包。

## 前置条件

1. **JDK 17+**
2. **Android Studio**（自带 Android SDK），或单独安装 Android SDK
3. 首次构建需联网（下载 Gradle、Chaquopy Python 运行时）

## 构建

### 方式一：一键脚本

双击项目根目录的 `build_offline_apk.bat`（自动同步源码 + 构建）

### 方式二：命令行

```bat
cd android
gradlew assembleRelease
```

### 方式三：Android Studio

1. File → Open → 选择 `android` 目录
2. 等待 Gradle 同步完成
3. Build → Build APK → Generate Signed → release

## APK 输出

```
android\app\build\outputs\apk\release\app-release.apk
```

## 安装使用

1. APK 发送到平板（微信/QQ/云盘）
2. 点击安装（允许"未知来源"）
3. 打开即用，**完全离线**，无需任何后端服务

## 数据说明

- **学习记录**：保存在平板内部存储 `files/study.db`，卸载 App 会清除
- **语音朗读**：离线时无 edge-tts 神经语音，自动回落到系统语音（WebView speechSynthesis），功能不受影响
- **源码更新**：修改 `app.py`/`core/`/`web/` 后，重新运行 `build_offline_apk.bat` 会自动同步最新源码

## 目录结构

```
android/
├── settings.gradle          # Gradle 配置（含 Chaquopy 插件）
├── build.gradle             # 根构建文件
├── gradle.properties
├── sync_assets.ps1          # 源码同步脚本
├── app/
│   ├── build.gradle         # App 构建配置（Chaquopy Python 3.11, arm64）
│   ├── proguard-rules.pro
│   └── src/main/
│       ├── AndroidManifest.xml
│       ├── assets/          # Python 源码 + Web 前端（构建时自动同步）
│       │   ├── app_main.py  # 启动入口
│       │   ├── app.py
│       │   ├── core/
│       │   ├── web/
│       │   └── data/
│       ├── java/com/studysystem/offline/MainActivity.java
│       └── res/
```
