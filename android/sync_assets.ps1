# 同步项目源码到 Android assets 目录
# 用法：powershell -File sync_assets.ps1

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$assetsDir   = Join-Path $PSScriptRoot "android\app\src\main\assets"

Write-Host "=== 同步源码到 Android assets ==="

# 1. 复制 app.py
$src = Join-Path $projectRoot "app.py"
$dst = Join-Path $assetsDir "app.py"
if (Test-Path $src) {
    Copy-Item $src $dst -Force
    Write-Host "  [1/4] app.py 已复制"
} else {
    Write-Warning "  app.py 不存在，跳过"
}

# 2. 复制 core 目录
$srcCore = Join-Path $projectRoot "core"
$dstCore = Join-Path $assetsDir "core"
if (Test-Path $srcCore) {
    if (Test-Path $dstCore) { Remove-Item $dstCore -Recurse -Force }
    Copy-Item $srcCore $dstCore -Recurse -Force
    Write-Host "  [2/4] core/ 已复制"
}

# 3. 复制 web 目录
$srcWeb = Join-Path $projectRoot "web"
$dstWeb = Join-Path $assetsDir "web"
if (Test-Path $srcWeb) {
    if (Test-Path $dstWeb) { Remove-Item $dstWeb -Recurse -Force }
    Copy-Item $srcWeb $dstWeb -Recurse -Force
    Write-Host "  [3/4] web/ 已复制"
}

# 4. 复制 data 目录（只复制 .json）
$srcData = Join-Path $projectRoot "data"
$dstData = Join-Path $assetsDir "data"
if (Test-Path $srcData) {
    if (Test-Path $dstData) { Remove-Item $dstData -Recurse -Force }
    New-Item -ItemType Directory -Path $dstData -Force | Out-Null
    Get-ChildItem $srcData -Filter "*.json" | ForEach-Object {
        Copy-Item $_.FullName $dstData -Force
    }
    Write-Host "  [4/4] data/*.json 已复制"
}

Write-Host ""
Write-Host "=== 同步完成 ==="
Write-Host "assets 目录内容："
Get-ChildItem $assetsDir | Select-Object -ExpandProperty Name
