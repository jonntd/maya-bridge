#!/usr/bin/env bash
# maya-bridge 一键安装器
# 用法: curl -fsSL https://raw.githubusercontent.com/jonntd/maya-bridge/main/install.sh | bash
# 或克隆仓库后执行: bash install.sh
set -euo pipefail

REPO_URL="https://github.com/jonntd/maya-bridge.git"
DEST="${MAYA_BRIDGE_HOME:-$HOME/.maya-bridge}"

echo "==> maya-bridge 安装器"

# 1. 获取代码（已克隆仓库内执行则跳过）
if [ -f "$(dirname "$0")/maya_send.py" ]; then
    SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
    echo "==> 检测到仓库本地副本: $SRC_DIR"
    cd "$SRC_DIR"
elif [ -d "$DEST/.git" ]; then
    echo "==> 已安装于 $DEST，拉取最新版本..."
    git -C "$DEST" pull --ff-only
    cd "$DEST"
else
    echo "==> 克隆至 $DEST ..."
    git clone --depth 1 "$REPO_URL" "$DEST"
    cd "$DEST"
fi

# 2. 安装 MCP 依赖
PYTHON="${MAYA_BRIDGE_PYTHON:-python3}"
if ! "$PYTHON" -c "import mcp" 2>/dev/null; then
    echo "==> 安装 mcp 依赖..."
    # PEP 668 管控环境（Homebrew/新版 Debian）需要 --break-system-packages
    "$PYTHON" -m pip install --user mcp || \
        "$PYTHON" -m pip install --user --break-system-packages mcp || \
        echo "!! pip install mcp 失败，MCP Server 将不可用（CLI 不受影响）"
fi

# 3. 挂载 MCP Server 至各 IDE 客户端配置
"$PYTHON" maya_send.py --install-mcp

# 4. 写入 Maya userSetup.py 自动开端口
"$PYTHON" maya_send.py --install-user-setup

# 5. 同步技能至各 IDE 技能目录 (~/.claude/skills 等)
"$PYTHON" maya_send.py --sync

echo ""
echo "✅ maya-bridge 安装完成！"
echo "   验证: $PYTHON maya_send.py --list   (需 Maya 已启动)"
echo "   下次重启 Maya 后 commandPort 将自动开启。"
