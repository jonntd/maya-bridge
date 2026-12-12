#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""maya-bridge 跨平台一键安装器 (Windows / macOS / Linux)。

用法（无需克隆仓库，任何操作系统）:
    python install.py

或克隆仓库后在仓库根目录运行。安装内容与 install.sh / install.ps1 完全一致：
  1. 克隆/更新仓库至 ~/.maya-bridge（已在仓库内则原地使用）
  2. 自动安装 mcp 依赖
  3. --install-mcp    挂载 MCP Server 至本机检测到的所有 IDE
  4. --install-user-setup  写入 Maya 自动开 commandPort 配置
  5. --sync          同步技能至各 IDE 技能目录
"""

import os
import subprocess
import sys
import urllib.request

import zipfile

# Windows 控制台默认 GBK 编码，脚本里的 ✔/🎉 等字符走管道时可能直接 UnicodeEncodeError
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

REPO_URL = "https://github.com/jonntd/maya-bridge"
REPO_TAR = "https://github.com/jonntd/maya-bridge/archive/refs/heads/main.zip"
DEST = os.environ.get("MAYA_BRIDGE_HOME", os.path.join(os.path.expanduser("~"), ".maya-bridge"))


def sh(cmd, cwd=None):
    """运行子命令，Windows 下自动去壳。"""
    try:
        subprocess.run(cmd, cwd=cwd, check=True)
        return True
    except Exception as e:
        print(f"!! 命令执行失败: {' '.join(cmd)}\n   {e}")
        return False


def clone_or_pull():
    """克隆仓库到 ~/.maya-bridge；已存在则 git pull；无 git 时下载 zip。"""
    marker = os.path.join(DEST, "maya_send.py")
    if os.path.isfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "maya_send.py")):
        print(f"==> 检测到仓库本地副本，原地安装: {os.path.dirname(os.path.abspath(__file__))}")
        return os.path.dirname(os.path.abspath(__file__))

    if os.path.isfile(marker):
        print(f"==> 已安装于 {DEST}，尝试更新...")
        if sh(["git", "-C", DEST, "pull", "--ff-only"]):
            return DEST
    else:
        print(f"==> 克隆 {REPO_URL} -> {DEST}")
        if sh(["git", "clone", "--depth", "1", REPO_URL + ".git", DEST]):
            return DEST

    # 无 git 的兜底：直接下载 zip 解压
    print("==> 未检测到 git，改用下载 zip 方式...")
    os.makedirs(DEST, exist_ok=True)
    zpath = os.path.join(DEST, "maya-bridge-main.zip")
    try:
        urllib.request.urlretrieve(REPO_TAR, zpath)
        with zipfile.ZipFile(zpath) as zf:
            for name in zf.namelist():
                target = os.path.join(DEST, os.path.relpath(name, "maya-bridge-main"))
                if name.endswith("/"):
                    os.makedirs(target, exist_ok=True)
                else:
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with open(target, "wb") as out, open(zf.open(name), "rb") as src:
                        out.write(src.read())
        print(f"==> 下载解压完成: {DEST}")
        return DEST
    except Exception as e:
        print(f"!! 下载失败: {e}")
        return None


def main():
    src_dir = clone_or_pull()
    if not src_dir:
        sys.exit(1)

    # 安装 mcp 依赖
    try:
        import mcp  # noqa: F401
        print("==> mcp 依赖已安装")
    except ImportError:
        print("==> 安装 mcp 依赖...")
        pip_cmd = [sys.executable, "-m", "pip", "install", "--user", "mcp"]
        r = subprocess.run(pip_cmd, check=False)
        if r.returncode != 0:
            # PEP 668 管控环境（Homebrew/新版 Debian）需要 --break-system-packages
            subprocess.run(pip_cmd + ["--break-system-packages"], check=False)

    for args in (["--install-mcp"], ["--install-user-setup"], ["--sync"]):
        cmd = [sys.executable, os.path.join(src_dir, "maya_send.py")] + args
        print(f"==> python maya_send.py {' '.join(args)}")
        subprocess.run(cmd, check=False)

    print()
    print("✅ maya-bridge 安装完成！")
    print(f"   验证: python maya_send.py --list   (需 Maya 已启动)")
    print("   下次重启 Maya 后 commandPort 将自动开启。")


if __name__ == "__main__":
    main()
