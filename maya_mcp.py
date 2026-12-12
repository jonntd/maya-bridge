#!/usr/bin/env python3
"""Maya MCP Server - 原生 Model Context Protocol 驱动的 Maya 远程执行与智能诊断服务。

提供原子级结构化工具调用，免疫一切终端引号与 Shell 转义问题：
- eval_python: 执行任意 Python 代码（内置 AST 预检、单步撤销块与输出截断）
- list_instances: 毫秒级探测当前运行中的所有 Maya 实例与端口
- ping: 诊断指定端口的 Maya 存活与当前打开场景
- inspect_scene: 一键只读体检场景拓扑、变形器历史栈、骨骼数与自定义插件
- capture_viewport: 一键静默截取当前视口 PNG 用于视觉验证
- reload_plugin: 防崩溃安全热重载插件 (Python / C++)
- reload_python_module: 热重载普通 Python 模块
- run_recipe: 调度 recipes 目录下的高频配方
"""

import os
import re
import sys
import json
import tempfile
import time
from datetime import datetime

SKILL_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SKILL_DIR)
from maya_send import (
    send,
    check_local_syntax,
    truncate_output,
    append_error_hint,
    read_file_safely,
    probe_instances,
    resolve_target_port,
    sync_skills,
    _ping_code,
    _inspect_scene_code,
    _capture_viewport_code,
    _restart_plugin_code,
    _reload_py_code,
    list_recipes,
    DEFAULT_HOST,
    DEFAULT_PORT,
    RECIPES_DIR,
)

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    try:
        from mcp.server.fastmcp import FastMCP as MCPServer
    except ImportError:
        MCPServer = None


if MCPServer:
    mcp = MCPServer(
        "maya",
        instructions="远程控制与智能诊断运行中的 Autodesk Maya 实例 (TCP commandPort 7001~7008)。",
    )

    def _resolve_port(port=7001):
        """若默认端口 7001 未在线：仅 1 个在线实例时自动路由；>=2 个时拒绝猜测并报错列出端口。"""
        if port == DEFAULT_PORT:
            instances = probe_instances(host=DEFAULT_HOST)
            if instances and not any(inst["port"] == port for inst in instances):
                if len(instances) == 1:
                    return instances[0]["port"]
                avail = ", ".join(f"{i['port']}(Maya {i['version']})" for i in instances)
                raise RuntimeError(
                    f"默认端口 {DEFAULT_PORT} 未在线，且检测到多个 Maya 实例 [{avail}]，请显式指定 port 参数。"
                )
        return port

    def _safe_send(code, port=7001, timeout=60.0, check_syntax=True, full_output=False, undoable=False):
        if check_syntax:
            ok, syn_err = check_local_syntax(code)
            if not ok:
                return f"[Local SyntaxError] 第 {syn_err.lineno} 行: {syn_err.msg}\n{syn_err.text or ''}"
        try:
            target_port = _resolve_port(port)
            res = send(
                code,
                host=DEFAULT_HOST,
                port=target_port,
                first_timeout=timeout,
                exit_on_error=False,
                undoable=undoable,
            )
            res = truncate_output(res, max_lines=150, full=full_output)
            return append_error_hint(res)
        except ConnectionError as ce:
            return f"[Maya Connection Error] 无法连接到 Maya 端口 :{port}\n{ce}"
        except Exception as e:
            return f"[Maya Execution Error] {e}"

    @mcp.tool()
    def eval_python(
        code: str,
        port: int = 7001,
        target_year: str = None,
        full_output: bool = False,
        undoable: bool = True,
    ) -> str:
        """【⚠️安全限制：必须经用户明确指示在 Maya 中执行代码时方可调用，严禁修改脚本后擅自自动执行，严禁向多端口广播】在运行中的 Maya 实例内执行 Python 代码，并返回完整的 stdout/stderr 输出与报错堆栈 Traceback。

        参数:
            code: 欲在 Maya 内部执行的 Python 代码字符串（结构化传输，无需任何转义）。
            port: 目标 commandPort 端口号（默认为 7001，多开时为 7002, 7003...）。
            target_year: 可选年份（如 '2024', '2022'），若指定则自动路由至对应版本的端口。
            full_output: 是否关闭长输出自动截断（默认 False，最多保留 150 行防止打爆上下文）。
            undoable: 是否包入单步撤销块（默认 True，用户按一次 Ctrl+Z 即可完整撤销整段脚本）。
        """
        target_port = port
        if target_year:
            try:
                target_port = resolve_target_port(target_year, host=DEFAULT_HOST, exit_on_error=False)
            except RuntimeError as re_err:
                return f"[Maya Target Error] {re_err}"
        return _safe_send(code, port=target_port, full_output=full_output, undoable=undoable)

    @mcp.tool()
    def list_instances() -> str:
        """毫秒级探测并列出当前本机所有正在运行且开启 commandPort 的 Maya 实例信息。"""
        instances = probe_instances(host=DEFAULT_HOST)
        return json.dumps(instances, ensure_ascii=False, indent=2)

    @mcp.tool()
    def ping(port: int = 7001) -> str:
        """探测指定端口的 Maya 实例是否在线，并获取其版本、API 编号、当前打开场景及选中物体。"""
        return _safe_send(_ping_code(), port=port, timeout=5.0, check_syntax=False)

    @mcp.tool()
    def inspect_scene(port: int = 7001, target: str = None, target_year: str = None) -> str:
        """只读智能体检当前 Maya 场景：返回版本、帧范围、骨骼/网格总数、选中物体（或指定 target）的顶点数、完整变形器历史栈顺序（skinCluster 影响骨骼数等）以及已加载的自定义插件。"""
        target_port = port
        if target_year:
            try:
                target_port = resolve_target_port(target_year, host=DEFAULT_HOST, exit_on_error=False)
            except RuntimeError as re_err:
                return f"[Maya Target Error] {re_err}"
        return _safe_send(
            _inspect_scene_code(target=target),
            port=target_port,
            timeout=10.0,
            check_syntax=False,
            full_output=True,
        )

    @mcp.tool()
    def capture_viewport(
        port: int = 7001,
        width: int = 960,
        height: int = 720,
        wireframe: bool = None,
        fit_selection: bool = False,
        camera: str = None,
        out_path: str = None,
    ) -> str:
        """【⚠️安全限制：仅在用户要求测试/截图/查看视口时调用】静默无痕截取指定 Maya 端口的当前视口 PNG 并返回图片路径（支持临时切换 camera='persp'/'front'/'side'/'top' 与 wireframe，截完自动恢复用户原视口状态）。"""
        if not out_path:
            out_path = os.path.join(
                tempfile.gettempdir(), f"maya_vp_{port}_{int(time.time())}.png"
            )
        return _safe_send(
            _capture_viewport_code(
                out_path=out_path,
                width=width,
                height=height,
                wireframe=wireframe,
                fit_selection=fit_selection,
                camera=camera,
            ),
            port=port,
            timeout=15.0,
            check_syntax=False,
        )

    @mcp.tool()
    def reload_plugin(plugin_path: str, port: int = 7001, keep_scene: bool = False, open_scene: str = None) -> str:
        """【⚠️安全限制：必须经用户明确指示重载插件时方可调用，严禁修改源码后擅自自动调用，严禁向多端口广播】防崩溃安全热重载 Maya 插件（支持 Python .py 插件与 C++ .mll 插件）。"""
        code = _restart_plugin_code(plugin_path, open_scene=open_scene, keep_scene=keep_scene)
        return _safe_send(code, port=port, check_syntax=False)

    @mcp.tool()
    def reload_python_module(module_name: str, port: int = 7001) -> str:
        """【⚠️安全限制：必须经用户明确指示重载模块时方可调用，严禁在修改脚本后擅自自动热更，严禁向多个端口广播】热重载 Maya 内部的普通 Python 模块（调用 importlib.reload）。"""
        code = _reload_py_code(module_name)
        return _safe_send(code, port=port, check_syntax=False)

    @mcp.tool()
    def run_recipe(name: str, payload_json: str = "{}", port: int = 7001) -> str:
        """【⚠️安全限制：必须经用户明确指示调度配方时方可调用，严禁擅自自动调用】调度 recipes 目录下的高频配方（传 'LIST' 列出所有可用配方）。"""
        if not name or name.upper() == "LIST":
            all_r = list_recipes()
            return json.dumps([{"name": r[0], "desc": r[1]} for r in all_r], ensure_ascii=False, indent=2)
        clean_name = name[:-3] if name.endswith(".py") else name
        recipe_file = os.path.abspath(os.path.join(RECIPES_DIR, f"{clean_name}.py"))
        recipes_root = os.path.abspath(RECIPES_DIR)
        if os.path.commonpath([recipes_root, recipe_file]) != recipes_root:
            return f"错误: 非法配方名称 {name}"
        if not os.path.isfile(recipe_file):
            return f"错误: 找不到配方 {name} (路径: {recipe_file})"
        code = read_file_safely(recipe_file)
        wrapped_code = f"import json, os\nos.environ['MAYA_BRIDGE_PAYLOAD'] = {repr(payload_json)}\ntry:\n    PAYLOAD = json.loads({repr(payload_json)})\nexcept Exception:\n    PAYLOAD = {{}}\n" + code
        return _safe_send(wrapped_code, port=port, undoable=True)

    def _append_evolution(tag: str, name: str, summary: str):
        ts = datetime.now().strftime("%Y-%m-%d %H:%M")
        log_path = os.path.join(SKILL_DIR, "evolution.log")
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] [{tag}] {name}: {summary}\n")

    @mcp.tool()
    def save_recipe(name: str, description: str, code: str, sync: bool = True) -> str:
        """将可复用的 Maya 实用脚本一键沉淀到 recipes/<name>.py（仅写本地技能库，不触碰运行中的 Maya）：自动做 AST 语法检查、补全 UTF-8 头部与 docstring、追加 evolution.log 并同步各 IDE。"""
        safe_name = re.sub(r"[^a-zA-Z0-9_]", "_", (name or "").strip()).strip("_")
        if not safe_name:
            return "错误: 配方名称不能为空（仅支持英文/数字/下划线）。"
        ok, syn_err = check_local_syntax(code)
        if not ok:
            return f"[Local SyntaxError] 配方语法有误，已拒绝保存（第 {syn_err.lineno} 行: {syn_err.msg}）"

        clean_code = code.strip()
        if not clean_code.startswith("# -*- coding"):
            header = f'# -*- coding: utf-8 -*-\n"""{safe_name}.py — {description.strip()}"""\n\n'
            clean_code = header + clean_code
        os.makedirs(RECIPES_DIR, exist_ok=True)
        out_path = os.path.join(RECIPES_DIR, f"{safe_name}.py")
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(clean_code + "\n")

        _append_evolution("RECIPE", safe_name, description.strip())
        if sync:
            try:
                sync_skills()
            except Exception:
                pass
        return f"已沉淀配方: {out_path}"

    @mcp.tool()
    def record_pitfall(title: str, detail: str, category: str = "OpenMaya API 与变形器陷阱", sync: bool = True) -> str:
        """将经过多轮排错才解决的 Maya 新坑/API 陷阱一键沉淀到 references/pitfalls.md（仅写本地技能库，不触碰 Maya）：自动去重、归类、追加 evolution.log 并同步各 IDE。"""
        title_s = (title or "").strip()
        detail_s = (detail or "").strip()
        if not title_s or not detail_s:
            return "错误: title 与 detail 不能为空。"

        pitfalls_path = os.path.join(SKILL_DIR, "references", "pitfalls.md")
        os.makedirs(os.path.dirname(pitfalls_path), exist_ok=True)
        content = read_file_safely(pitfalls_path) if os.path.isfile(pitfalls_path) else "# Maya 开发高频避坑速查 (Pitfalls)\n"
        if title_s in content:
            return f"跳过: pitfalls.md 中已存在相似条目 '{title_s}'。"

        bullet = f"- **{title_s}**：{detail_s}"
        lines = content.splitlines()
        inserted = False
        cat_kw = (category or "").strip().lower()
        for idx, line in enumerate(lines):
            if line.startswith("## ") and cat_kw and cat_kw in line.lower():
                # 插入到该小节末尾（下一个 ## 标题之前）
                insert_at = len(lines)
                for j in range(idx + 1, len(lines)):
                    if lines[j].startswith("## "):
                        insert_at = j
                        break
                while insert_at > idx + 1 and not lines[insert_at - 1].strip():
                    insert_at -= 1
                lines.insert(insert_at, bullet)
                inserted = True
                break
        if not inserted:
            lines.append("")
            lines.append(bullet)

        with open(pitfalls_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines).rstrip() + "\n")

        _append_evolution("PITFALL", title_s, detail_s[:80])
        if sync:
            try:
                sync_skills()
            except Exception:
                pass
        return f"已沉淀避坑条目至 {pitfalls_path}: {title_s}"


def main():
    if not MCPServer:
        print("错误: 未检测到 mcp 库，请先执行 `pip install mcp`", file=sys.stderr)
        sys.exit(1)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
