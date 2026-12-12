# maya-bridge 一键安装器 (Windows PowerShell 5.1+ / pwsh 7+)
# 用法: irm https://raw.githubusercontent.com/jonntd/maya-bridge/main/install.ps1 | iex
# 或克隆仓库后执行: powershell -ExecutionPolicy Bypass -File install.ps1
$ErrorActionPreference = "Stop"
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
} catch {}

$RepoUrl = "https://github.com/jonntd/maya-bridge.git"
$RepoZip = "https://github.com/jonntd/maya-bridge/archive/refs/heads/main.zip"
$Dest = if ($env:MAYA_BRIDGE_HOME) { $env:MAYA_BRIDGE_HOME } else { Join-Path $HOME ".maya-bridge" }

Write-Host "==> maya-bridge 安装器 (Windows)" -ForegroundColor Cyan

# 0. 定位 Python（优先 MAYA_BRIDGE_PYTHON，其次 python / py 启动器）
$Python = $env:MAYA_BRIDGE_PYTHON
if (-not $Python) {
    foreach ($cmd in @("python", "py")) {
        if (Get-Command $cmd -ErrorAction SilentlyContinue) { $Python = $cmd; break }
    }
}
if (-not $Python) {
    Write-Host "!! 未找到 Python。请先安装 Python 3 (https://www.python.org/downloads/，安装时勾选 Add python.exe to PATH)，再重新运行本脚本。" -ForegroundColor Red
    exit 1
}

# 1. 获取代码（在仓库本地副本内执行则跳过克隆）
$SrcDir = $null
if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot "maya_send.py"))) {
    $SrcDir = $PSScriptRoot
    Write-Host "==> 检测到仓库本地副本: $SrcDir"
} elseif (Test-Path (Join-Path $Dest "maya_send.py")) {
    Write-Host "==> 已安装于 $Dest，拉取最新版本..."
    $SrcDir = $Dest
    if (Get-Command git -ErrorAction SilentlyContinue) {
        git -C $Dest pull --ff-only
        if ($LASTEXITCODE -ne 0) {
            Write-Host "   (git pull 失败，继续使用本地已有版本)" -ForegroundColor Yellow
        }
    }
} elseif (Get-Command git -ErrorAction SilentlyContinue) {
    Write-Host "==> 克隆至 $Dest ..."
    git clone --depth 1 $RepoUrl $Dest
    if ($LASTEXITCODE -ne 0) {
        Write-Host "!! git clone 失败。可改用纯 Python 安装器: python -c \"import urllib.request;urllib.request.urlretrieve('https://raw.githubusercontent.com/jonntd/maya-bridge/main/install.py','install.py')\" && python install.py" -ForegroundColor Red
        exit 1
    }
    $SrcDir = $Dest
} else {
    Write-Host "==> 未检测到 git，改用下载 zip 方式 -> $Dest ..."
    $zip = Join-Path $env:TEMP "maya-bridge-main.zip"
    Invoke-WebRequest -Uri $RepoZip -OutFile $zip -UseBasicParsing
    Expand-Archive -Path $zip -DestinationPath $env:TEMP -Force
    if (Test-Path $Dest) { Remove-Item $Dest -Recurse -Force }
    Move-Item (Join-Path $env:TEMP "maya-bridge-main") $Dest
    $SrcDir = $Dest
}

# 2. 安装 MCP 依赖
#    注意: 本机的 python 不带 mcp 时，import 的报错走 stderr；
#    在 $ErrorActionPreference=Stop 下 2>$null 会把 stderr 当异常终止脚本，
#    因此这里临时降级为 Continue，用退出码判断结果。
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& $Python -c "import mcp" 2>$null
$hasMcp = ($LASTEXITCODE -eq 0)
$ErrorActionPreference = $prevEap

if (-not $hasMcp) {
    Write-Host "==> 安装 mcp 依赖..."
    & $Python -m pip install --user mcp
    if ($LASTEXITCODE -ne 0) {
        # PEP 668 管控环境需要 --break-system-packages（Windows 上较少见，兜底防御）
        & $Python -m pip install --user --break-system-packages mcp
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Host "!! pip 安装 mcp 失败。请手动执行后再试: $Python -m pip install mcp" -ForegroundColor Red
        exit 1
    }
}

# 3. 挂载 MCP Server 至各 IDE 客户端配置 (自动检测 Claude Desktop / Cline / Roo Code / Cursor 等)
& $Python (Join-Path $SrcDir "maya_send.py") --install-mcp

# 4. 写入 Maya userSetup.py 自动开端口
& $Python (Join-Path $SrcDir "maya_send.py") --install-user-setup

# 5. 同步技能至各 IDE 技能目录
& $Python (Join-Path $SrcDir "maya_send.py") --sync

Write-Host ""
Write-Host "OK maya-bridge 安装完成！" -ForegroundColor Green
Write-Host "   验证: $Python maya_send.py --list   (需 Maya 已启动)"
Write-Host "   下次重启 Maya 后 commandPort 将自动开启。"
