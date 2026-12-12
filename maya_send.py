#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""maya_send.py — 通过 Maya commandPort 向正在运行的 Maya 会话发送命令。

功能特性:
  - 完整回显: 自动捕获多行脚本与 print() 的 stdout 输出和完整报错堆栈 (Traceback)
  - 表达式求值: 单行表达式自动返回值 (如 c.about(v=True) -> 2024)
  - 本地 AST 语法预检: 发送前秒级拦截语法错误，避免浪费通信与 Maya 端异常
  - 插件一步热重启: --restart-plugin <路径/插件名> 一键卸载、清缓存、重新加载、恢复测试场景
  - 多 Maya 实例探测: --list 列出本机所有运行中的 Maya 实例与端口，支持 --target 2024 智能路由
  - 防崩溃重载: 强制 file -new -force + flushUndo，消除 C++ 与 Python 插件野指针与视口崩溃
  - 开箱即用配置: --install-user-setup 智能写入支持多实例端口自动递增的 userSetup.py

退出码: 0 成功; 1 连接失败; 2 Maya 端执行抛出异常; 3 本地语法校验失败。
"""
import argparse
import base64
import ctypes
from concurrent.futures import ThreadPoolExecutor
import json
import os
import shutil
import socket
import sys
import time

DEFAULT_PORT = int(os.environ.get("MAYA_PORT", "7001"))
DEFAULT_HOST = os.environ.get("MAYA_HOST", "127.0.0.1")
PORT_RANGE = range(7001, 7009)
RECIPES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recipes")


class Color:
    """终端彩色渲染助手。"""
    ENABLED = True
    RESET = "\033[0m"
    BOLD = "\033[1m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN = "\033[96m"

    @classmethod
    def init(cls):
        if sys.platform == "win32":
            os.system("")  # 激活 Windows 10/11 控制台 VT100 转义支持
            if hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            if hasattr(sys.stderr, "reconfigure"):
                sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        if not hasattr(sys.stdout, "isatty") or not sys.stdout.isatty():
            cls.ENABLED = False

    @classmethod
    def paint(cls, text, color):
        if not cls.ENABLED:
            return text
        return f"{color}{text}{cls.RESET}"

    @classmethod
    def red(cls, text): return cls.paint(text, cls.RED)
    @classmethod
    def green(cls, text): return cls.paint(text, cls.GREEN)
    @classmethod
    def yellow(cls, text): return cls.paint(text, cls.YELLOW)
    @classmethod
    def cyan(cls, text): return cls.paint(text, cls.CYAN)
    @classmethod
    def bold(cls, text): return cls.paint(text, cls.BOLD)


Color.init()


def _refused_msg(host, port, err):
    return (
        f"{Color.red('ERROR:')} cannot connect to Maya commandPort {host}:{port} ({err})\n"
        "Ensure commandPort is active in Maya (Python):\n"
        "    import maya.cmds as cmds\n"
        f"    if not cmds.commandPort(':{port}', q=True):\n"
        f"        cmds.commandPort(name=':{port}', sourceType='python')\n"
        f"Or run: python maya_send.py --install-user-setup\n"
    )


def check_local_syntax(code_str):
    """本地 AST 语法预检，秒级定位语法错，避免无谓网络通信。"""
    raw = code_str.strip()
    if not raw:
        return True, None
    try:
        compile(raw, "<input>", "eval")
        return True, None
    except SyntaxError:
        pass

    try:
        compile(raw, "<input>", "exec")
        return True, None
    except SyntaxError as e:
        return False, e


def truncate_output(text, max_lines=100, full=False):
    """防止 Maya 海量输出 (如 c.ls() 几万个节点) 打穿 AI 上下文与终端，默认智能截断节省 Token。"""
    if full or not text or max_lines <= 0:
        return text
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return text

    keep_head = max(10, int(max_lines * 0.7))
    keep_tail = max(5, int(max_lines * 0.3))
    omitted = len(lines) - keep_head - keep_tail

    result = lines[:keep_head]
    result.append(Color.yellow(f"\n... [maya-bridge: 自动截断 {omitted} 行海量输出以节省 Token，查看全部请加 --full] ...\n"))
    result.extend(lines[-keep_tail:])
    return "\n".join(result)


def append_error_hint(text):
    """对高频 Maya 报错自动追加 1 行精准排障建议，减少重复查文档。"""
    if not text:
        return text
    hints = [
        ("is in use", "提示: 场景中仍有该插件创建的节点或撤销记录占用，请先删除节点并执行 cmds.flushUndo() 后再卸载。"),
        ("ModuleNotFoundError", "提示: commandPort 继承 Maya 启动时的 sys.path，请在脚本开头显式 sys.path.insert(0, '<模块目录>')。"),
        ("No module named", "提示: commandPort 继承 Maya 启动时的 sys.path，请在脚本开头显式 sys.path.insert(0, '<模块目录>')。"),
        ("Plug-in, \"", "提示: 请确认插件路径存在于磁盘或已加入 MAYA_PLUG_IN_PATH。"),
        ("kInvalidParameter", "提示: OpenMaya 1.0 与 2.0 对象不可混用，或 MObject 在场景变更后已失效。"),
    ]
    for marker, hint in hints:
        if marker in text:
            return f"{text}\n[maya-bridge 诊断] {hint}"
    return text


def _wrap_code(code_str, undoable=False):
    """将代码打包为带 stdout/stderr 捕获、可选单步撤销块与清晰异常堆栈的执行器。"""
    raw = code_str.strip()
    if not raw:
        return "''"

    encoded = base64.b64encode(raw.encode("utf-8")).decode("ascii")
    undo_open = (
        "    _undo_opened = False\n"
        "    try:\n"
        "        import maya.cmds as _uc\n"
        "        _uc.undoInfo(openChunk=True, chunkName='maya_bridge')\n"
        "        _undo_opened = True\n"
        "    except Exception:\n"
        "        pass\n"
    ) if undoable else ""
    undo_close = (
        "        if _undo_opened:\n"
        "            try:\n"
        "                _uc.undoInfo(closeChunk=True)\n"
        "            except Exception:\n"
        "                pass\n"
    ) if undoable else ""

    runner_def = (
        "def __maya_bridge_run__():\n"
        "    import sys, io, traceback, base64\n"
        "    raw = base64.b64decode('" + encoded + "').decode('utf-8')\n"
        "    buf = io.StringIO()\n"
        "    old_out, old_err = sys.stdout, sys.stderr\n"
        "    sys.stdout = sys.stderr = buf\n"
        "    err = None\n"
        + undo_open +
        "    try:\n"
        "        is_eval = False\n"
        "        try:\n"
        "            c = compile(raw, '<maya_bridge>', 'eval')\n"
        "            is_eval = True\n"
        "        except SyntaxError:\n"
        "            pass\n"
        "        if is_eval:\n"
        "            val = eval(c, globals())\n"
        "            if val is not None:\n"
        "                buf.write(str(val) + '\\n')\n"
        "        else:\n"
        "            c = compile(raw, '<maya_bridge>', 'exec')\n"
        "            exec(c, globals())\n"
        "    except Exception:\n"
        "        err = traceback.format_exc()\n"
        "    finally:\n"
        + undo_close +
        "        sys.stdout, sys.stderr = old_out, old_err\n"
        "    res = buf.getvalue()\n"
        "    if err:\n"
        "        res += ('\\n' if res else '') + err\n"
        "    return res.rstrip('\\n')\n"
    )
    return f"[exec({repr(runner_def)}), __maya_bridge_run__()][1]"


def send(code, host=DEFAULT_HOST, port=DEFAULT_PORT,
         first_timeout=60.0, idle_timeout=0.3, exit_on_error=True, undoable=False):
    """向 Maya 发送代码并返回完整执行回显。"""
    wrapped = _wrap_code(code, undoable=undoable)

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(first_timeout)
    try:
        s.connect((host, port))
    except OSError as e:
        msg = _refused_msg(host, port, e)
        if exit_on_error:
            sys.stderr.write(msg)
            sys.exit(1)
        else:
            raise ConnectionError(msg)

    try:
        s.sendall((wrapped + "\n").encode("utf-8"))
        chunks = []
        try:
            first = s.recv(65536)
            if first:
                chunks.append(first)
                # Maya commandPort 协议以 \x00 作为报文结束符，一旦收到即可瞬间退出，避免空等 300ms 超时
                if b"\x00" not in first:
                    s.settimeout(idle_timeout)
                    while True:
                        try:
                            d = s.recv(65536)
                        except socket.timeout:
                            break
                        if not d:
                            break
                        chunks.append(d)
                        if b"\x00" in d:
                            break
        except socket.timeout:
            pass
        out = b"".join(chunks).decode("utf-8", "replace")
        return out.replace("\x00", "").rstrip("\r\n")
    finally:
        s.close()


def _get_active_listening_ports(port_min=7001, port_max=7010):
    """Windows Kernel API (GetExtendedTcpTable): 约 1ms 获取所有去重后的活跃监听端口与 PID。"""
    if sys.platform != "win32":
        return []
    try:
        from ctypes import wintypes

        class _MIB_TCPROW_OWNER_PID(ctypes.Structure):
            _fields_ = [
                ("dwState", wintypes.DWORD),
                ("dwLocalAddr", wintypes.DWORD),
                ("dwLocalPort", wintypes.DWORD),
                ("dwRemoteAddr", wintypes.DWORD),
                ("dwRemotePort", wintypes.DWORD),
                ("dwOwningPid", wintypes.DWORD),
            ]

        iphlpapi = ctypes.windll.iphlpapi
        size = wintypes.DWORD(0)
        AF_INET = 2  # IPv4
        iphlpapi.GetExtendedTcpTable(None, ctypes.byref(size), True, AF_INET, 5, 0)
        # 预留额外空间防止两次调用之间新增连接导致 ERROR_INSUFFICIENT_BUFFER (122)
        size.value += 4096
        buf = (ctypes.c_byte * size.value)()
        if iphlpapi.GetExtendedTcpTable(buf, ctypes.byref(size), True, AF_INET, 5, 0) != 0:
            return []

        num_entries = ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD)).contents.value
        p_rows = ctypes.cast(ctypes.byref(buf, 4), ctypes.POINTER(_MIB_TCPROW_OWNER_PID))
        active = []
        seen_ports = set()
        for i in range(num_entries):
            row = p_rows[i]
            if row.dwState == 2:  # MIB_TCP_STATE_LISTEN
                port = ((row.dwLocalPort & 0xFF) << 8) | ((row.dwLocalPort >> 8) & 0xFF)
                if port_min <= port <= port_max and port not in seen_ports:
                    seen_ports.add(port)
                    active.append((port, row.dwOwningPid))
        active.sort(key=lambda item: item[0])
        return active
    except Exception:
        return []


def _query_maya_instance(port_info, host=DEFAULT_HOST):
    port, pid = port_info if isinstance(port_info, tuple) else (port_info, None)
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.3)
    try:
        s.connect((host, port))
        query = "__import__('maya.cmds').cmds.about(v=True) + '|' + (__import__('maya.cmds').cmds.file(q=True, sn=True) or 'Untitled')\n"
        s.sendall(query.encode("utf-8"))
        s.settimeout(0.4)
        data = s.recv(4096).decode("utf-8", "replace").replace("\x00", "").strip()
        parts = data.split("|", 1)
        ver = parts[0] if parts else "Unknown"
        scene = parts[1] if len(parts) > 1 else "Untitled"
        return {"port": port, "pid": pid, "version": ver, "scene": scene}
    except Exception:
        return None
    finally:
        s.close()


def probe_instances(host=DEFAULT_HOST, ports=PORT_RANGE):
    """毫秒级极速扫描本机所有活跃的 Maya commandPort 实例 (~20ms)。"""
    active_ports = _get_active_listening_ports(min(ports), max(ports))
    targets = active_ports if active_ports else [(p, None) for p in ports]

    with ThreadPoolExecutor(max_workers=max(1, len(targets))) as ex:
        results = [r for r in ex.map(lambda item: _query_maya_instance(item, host=host), targets) if r]
    return results


def resolve_target_port(target, host=DEFAULT_HOST, exit_on_error=True):
    """根据目标（如版本 '2024' 或显式端口）自动解析到对应的端口号。"""
    instances = probe_instances(host=host)

    # 1. 优先在运行中的实例中匹配版本 (如 '2024', '2022', '2025' 等)
    matches = [inst for inst in instances if str(target).lower() in inst["version"].lower()]
    if len(matches) == 1:
        return matches[0]["port"]
    if len(matches) > 1:
        dup = "\n".join(f"  - [{inst['port']}] Maya {inst['version']} ({inst['scene']})" for inst in matches)
        msg = f"检测到 {len(matches)} 个同版本 '{target}' 的 Maya 实例，严禁猜测盲推，请改用明确端口号:\n{dup}"
        if exit_on_error:
            sys.stderr.write(Color.yellow(f"ERROR: {msg}\n"))
            sys.exit(1)
        raise RuntimeError(msg)

    # 2. 若未匹配到版本且为合法高端口号 (且不是常见版本年份)，则作为显式端口使用
    if str(target).isdigit() and int(target) >= 1024 and not (2015 <= int(target) <= 2035):
        return int(target)

    if not instances:
        msg = "未发现任何正在运行并开启 commandPort 的 Maya 实例。"
        if exit_on_error:
            sys.stderr.write(Color.red(f"ERROR: {msg}\n"))
            sys.exit(1)
        raise RuntimeError(msg)

    avail = "\n".join(f"  - [{inst['port']}] Maya {inst['version']} ({inst['scene']})" for inst in instances)
    msg = f"未找到匹配版本 '{target}' 的 Maya 实例。当前可用实例:\n{avail}"
    if exit_on_error:
        sys.stderr.write(Color.red(f"ERROR: {msg}\n"))
        sys.exit(1)
    raise RuntimeError(msg)


def read_file_safely(file_path):
    """安全读取文件文本，自动在 UTF-8-BOM、UTF-8、GBK、CP936 编码间回退容错。"""
    for enc in ("utf-8-sig", "utf-8", "gbk", "cp936"):
        try:
            with open(file_path, "r", encoding=enc) as fh:
                return fh.read()
        except UnicodeDecodeError:
            continue
    with open(file_path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def _unload_code(plugin, keep_scene=False):
    """生成插件安全卸载代码（适用于 C++ .mll 插件与 Python .py 插件）。"""
    return f"""
def __maya_bridge_unload__():
    import maya.cmds as c
    import sys, os
    p_name = {repr(plugin)}
    if not c.pluginInfo(p_name, q=True, loaded=True):
        found = None
        for cand in (p_name + '.py', p_name + '.mll', os.path.splitext(os.path.basename(p_name))[0]):
            if c.pluginInfo(cand, q=True, loaded=True):
                found = cand
                break
        if found:
            p_name = found
        else:
            return 'Plugin ' + repr(p_name) + ' is not loaded.'

    c.setToolTo('selectSuperContext')

    if not {bool(keep_scene)}:
        c.file(new=True, force=True)
        c.flushUndo()

    c.unloadPlugin(p_name)

    base_name = os.path.splitext(os.path.basename(p_name))[0]
    if base_name in sys.modules:
        del sys.modules[base_name]

    return 'Successfully unloaded plugin: ' + repr(p_name)

print(__maya_bridge_unload__())
"""


def _load_code(plugin):
    """生成插件加载代码。"""
    return f"""
import maya.cmds as c
p_name = {repr(plugin)}
if c.pluginInfo(p_name, q=True, loaded=True):
    print('Plugin ' + repr(p_name) + ' is already loaded.')
else:
    c.loadPlugin(p_name)
    print('Successfully loaded plugin: ' + repr(p_name))
"""


def _restart_plugin_code(plugin_path_or_name, open_scene=None, keep_scene=False):
    """一键重启插件（卸载 -> 内存净化 -> 重新加载 -> 恢复测试场景）。"""
    has_sep = ("/" in plugin_path_or_name) or ("\\" in plugin_path_or_name)
    abs_path = os.path.abspath(plugin_path_or_name).replace("\\", "/") if has_sep else ""
    plugin_dir = os.path.dirname(abs_path) if abs_path else ""
    plugin_name = os.path.basename(plugin_path_or_name)
    open_scene_str = (open_scene or "").replace("\\", "/")

    return f"""
def __maya_bridge_restart_plugin__():
    import maya.cmds as c
    import sys, os

    p_abs = {repr(abs_path)}
    p_dir = {repr(plugin_dir)}
    p_name = {repr(plugin_name)}
    open_sc = {repr(open_scene_str)}

    # 1. 确保插件所在目录在 MAYA_PLUG_IN_PATH 与 sys.path 中（跨平台 os.pathsep）
    if p_dir and os.path.isdir(p_dir):
        sep = os.pathsep
        cur_paths = [p for p in os.environ.get('MAYA_PLUG_IN_PATH', '').split(sep) if p]
        if p_dir not in cur_paths:
            os.environ['MAYA_PLUG_IN_PATH'] = sep.join([p_dir] + cur_paths)
        if p_dir not in sys.path:
            sys.path.insert(0, p_dir)

    # 2. 切回选择工具
    c.setToolTo('selectSuperContext')

    # 3. 强制清空场景与撤销栈防崩溃
    if not {bool(keep_scene)}:
        c.file(new=True, force=True)
        c.flushUndo()

    # 4. 若已加载，先卸载并清理 sys.modules
    for target in [p_name, p_name + '.py', os.path.splitext(p_name)[0]]:
        if c.pluginInfo(target, q=True, loaded=True):
            c.unloadPlugin(target)
            break

    base_name = os.path.splitext(os.path.basename(p_name))[0]
    if base_name in sys.modules:
        del sys.modules[base_name]

    # 5. 优先使用绝对路径加载，避免误加载同名旧插件
    load_target = p_abs if (p_abs and os.path.isfile(p_abs)) else p_name
    c.loadPlugin(load_target)
    if {bool(keep_scene)}:
        try:
            c.dgdirty(allPlugs=True)
        except Exception:
            pass

    # 6. 若指定了测试场景，自动恢复重开
    if open_sc and os.path.isfile(open_sc):
        c.file(open_sc, open=True, force=True)
        print('[maya-bridge] 已恢复打开测试场景: ' + open_sc)

    return 'Successfully restarted plugin: ' + repr(load_target)

print(__maya_bridge_restart_plugin__())
"""


def _reload_py_code(mod_name, recursive=True):
    """生成 Python 模块/包热重载代码（支持按子模块深度自底向上递归重载）。"""
    return f"""
import sys, importlib
name = {repr(mod_name)}
recursive = {bool(recursive)}
if name in sys.modules:
    targets = [name]
    if recursive:
        prefix = name + '.'
        subs = [k for k, v in list(sys.modules.items()) if k.startswith(prefix) and v is not None]
        subs.sort(key=lambda s: s.count('.'), reverse=True)
        targets = subs + [name]
    reloaded = []
    for t in targets:
        mod = sys.modules.get(t)
        if mod is not None:
            importlib.reload(mod)
            reloaded.append(t)
    print(f'Successfully reloaded {{len(reloaded)}} module(s): {{", ".join(reloaded)}}')
else:
    importlib.import_module(name)
    print(f'Imported Python module: {{name}}')
"""


def _ping_code():
    """生成 Maya 环境与状态诊断代码。"""
    return """
import maya.cmds as c, sys
ver = c.about(v=True)
api = c.about(api=True)
scene = c.file(q=True, sn=True) or 'Untitled'
mod = c.file(q=True, modified=True)
sel = c.ls(sl=True) or []
print(f"Maya Version : {ver} (API: {api})")
print(f"Current Scene: {scene}{' *' if mod else ''}")
print(f"Selected ({len(sel)}): {sel[:5] if len(sel) > 5 else sel}")
print(f"Python Exec  : {sys.executable}")
"""


def _inspect_scene_code(target=None):
    """生成只读场景智能体检代码（返回版本、帧范围、选区/目标网格拓扑、变形器历史栈、骨骼数与自定义插件）。"""
    return f"""
import json, os, maya.cmds as c

target = {repr(target)}
nodes = [target] if (target and c.objExists(target)) else (c.ls(sl=True) or [])
items = []
for n in nodes[:10]:
    info = {{"name": n, "type": c.nodeType(n)}}
    shapes = c.listRelatives(n, shapes=True, noIntermediate=True, fullPath=True) or []
    mesh_shapes = [s for s in shapes if c.nodeType(s) == "mesh"]
    if mesh_shapes or c.nodeType(n) == "mesh":
        info["verts"] = c.polyEvaluate(n, v=True)
        info["faces"] = c.polyEvaluate(n, f=True)
        hist = c.listHistory(n, pruneDagObjects=True) or []
        deformers = []
        for h in hist:
            ht = c.nodeType(h)
            if "geometryFilter" in (c.nodeType(h, inherited=True) or []):
                entry = {{"node": h, "type": ht}}
                if ht == "skinCluster":
                    infs = c.skinCluster(h, q=True, inf=True) or []
                    entry["influences"] = len(infs)
                deformers.append(entry)
        info["deformers"] = deformers
    items.append(info)

loaded_plugins = c.pluginInfo(q=True, listPlugins=True) or []
custom_plugins = []
maya_root = os.path.normcase(os.environ.get("MAYA_LOCATION", ""))
for plg in loaded_plugins:
    try:
        p = c.pluginInfo(plg, q=True, path=True) or ""
        if maya_root and not os.path.normcase(p).startswith(maya_root):
            custom_plugins.append({{"name": plg, "path": p}})
    except Exception:
        pass

report = {{
    "maya_version": c.about(v=True),
    "scene": c.file(q=True, sn=True) or "Untitled",
    "modified": bool(c.file(q=True, modified=True)),
    "frame": c.currentTime(q=True),
    "frame_range": [c.playbackOptions(q=True, min=True), c.playbackOptions(q=True, max=True)],
    "joint_count": len(c.ls(type="joint") or []),
    "mesh_count": len(c.ls(type="mesh", noIntermediate=True) or []),
    "inspected": items,
    "custom_plugins": custom_plugins[:15],
}}
print(json.dumps(report, ensure_ascii=False, indent=2))
"""


def _capture_viewport_code(out_path, width=960, height=720, wireframe=None, fit_selection=False, camera=None):
    """生成视口静默截图代码（支持临时切相机/线框与聚焦选区，截完自动无痕恢复用户原相机矩阵与视口状态）。"""
    abs_out = os.path.abspath(out_path).replace("\\", "/")
    return f"""
import os, maya.cmds as c
out_img = {repr(abs_out)}
out_dir = os.path.dirname(out_img)
if out_dir:
    os.makedirs(out_dir, exist_ok=True)
panel = c.getPanel(withFocus=True)
if not panel or c.getPanel(typeOf=panel) != "modelPanel":
    panels = c.getPanel(type="modelPanel") or []
    panel = panels[0] if panels else None
if panel:
    c.setFocus(panel)
prev_cam = c.modelPanel(panel, q=True, camera=True) if panel else None
prev_wos = c.modelEditor(panel, q=True, wireframeOnShaded=True) if panel else None
req_cam = {repr(camera)}
req_wos = {repr(wireframe)}
do_fit = {bool(fit_selection)}
active_cam = (req_cam if (req_cam and c.objExists(req_cam)) else prev_cam)
prev_mat = c.xform(active_cam, q=True, ws=True, m=True) if (do_fit and active_cam and c.objExists(active_cam)) else None
prev_coi = c.camera(active_cam, q=True, coi=True) if (do_fit and active_cam and c.objExists(active_cam)) else None
saved = None
try:
    if panel and req_cam and c.objExists(req_cam):
        c.modelPanel(panel, e=True, camera=req_cam)
    if panel and req_wos is not None:
        c.modelEditor(panel, e=True, wireframeOnShaded=bool(req_wos))
    if do_fit and active_cam and c.objExists(active_cam):
        c.viewFit(active_cam, allObjects=not bool(c.ls(sl=True)))
    c.refresh(force=True)
    saved = c.playblast(
        frame=c.currentTime(q=True),
        format="image",
        completeFilename=out_img,
        compression="png",
        showOrnaments=False,
        viewer=False,
        widthHeight=({int(width)}, {int(height)}),
        percent=100,
        forceOverwrite=True,
    )
finally:
    if do_fit and active_cam and prev_mat and c.objExists(active_cam):
        c.xform(active_cam, ws=True, m=prev_mat)
        if prev_coi is not None:
            c.camera(active_cam, e=True, coi=prev_coi)
    if panel and req_cam and prev_cam and c.objExists(prev_cam):
        c.modelPanel(panel, e=True, camera=prev_cam)
    if panel and req_wos is not None and prev_wos is not None:
        c.modelEditor(panel, e=True, wireframeOnShaded=prev_wos)
print(saved if isinstance(saved, str) and os.path.isfile(saved) else out_img)
"""



def _windows_maya_app_dir():
    """Windows 下解析 Maya 实际使用的 Documents 目录（OneDrive 重定向时 ~/Documents 并非真实路径）。"""
    try:
        from ctypes import wintypes

        CSIDL_PERSONAL = 0x0005  # Documents (跟随 OneDrive/域策略重定向)
        SHGFP_TYPE_CURRENT = 0
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        if ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_PERSONAL, None, SHGFP_TYPE_CURRENT, buf) == 0:
            return os.path.join(buf.value, "maya")
    except Exception:
        pass
    return None


def install_user_setup(port=DEFAULT_PORT):
    """一键将支持多实例动态递增端口及窗口标题标记的 commandPort 自启脚本写入 userSetup.py。"""
    maya_dir = os.environ.get("MAYA_APP_DIR")
    if not maya_dir:
        if sys.platform == "win32":
            maya_dir = _windows_maya_app_dir() or os.path.join(os.path.expanduser("~"), "Documents", "maya")
        else:
            maya_dir = os.path.join(os.path.expanduser("~"), "Documents", "maya")
    scripts_dir = os.path.join(maya_dir, "scripts")
    os.makedirs(scripts_dir, exist_ok=True)
    setup_file = os.path.join(scripts_dir, "userSetup.py")

    snippet = f"""
# >>> Added by maya-bridge (Multi-Instance Dynamic Port) >>>
try:
    import maya.cmds as _cmds
    import maya.utils as _utils

    def _create_port_badge(p):
        if _cmds.about(batch=True):
            return
        try:
            import maya.OpenMayaUI as _omui
            try:
                from PySide2 import QtWidgets, QtCore
                import shiboken2 as _shiboken
            except ImportError:
                from PySide6 import QtWidgets, QtCore
                import shiboken6 as _shiboken

            _ptr = _omui.MQtUtil.mainWindow()
            if not _ptr:
                return
            _win = _shiboken.wrapInstance(int(_ptr), QtWidgets.QMainWindow)
            _bar = _win.menuBar()
            _top_right = getattr(getattr(QtCore.Qt, "Corner", QtCore.Qt), "TopRightCorner")
            _corner = _bar.cornerWidget(_top_right)
            if not _corner:
                return
            _layout = _corner.layout()
            if not _layout:
                return

            _old = _corner.findChild(QtWidgets.QLabel, "maya_bridge_port_badge")
            if _old:
                _old.setParent(None)
                _old.deleteLater()

            _badge = QtWidgets.QLabel(f"⚡: {{p}} ", _corner)
            _badge.setObjectName("maya_bridge_port_badge")
            _badge.setStyleSheet('QLabel#maya_bridge_port_badge {{ color: #00FF7F; font-family: Segoe UI, Consolas, sans-serif; font-weight: bold; font-size: 12px; background-color: #11281a; border: 1px solid #00DD66; border-radius: 4px; padding: 1px 7px; margin-right: 6px; }}')
            _layout.insertWidget(0, _badge)
        except Exception:
            pass

    def _init_maya_bridge_port():
        # 优先尝试默认端口，已被占用则自动递增顺延 (7001 -> 7008)
        for _p in range({port}, {port + 8}):
            if not _cmds.commandPort(':' + str(_p), q=True):
                try:
                    _cmds.commandPort(name=':' + str(_p), sourceType='python')
                    print(f'[maya-bridge] commandPort :{{_p}} is ready (Maya {{_cmds.about(v=True)}})')
                    _create_port_badge(_p)
                    break
                except Exception:
                    pass
    _utils.executeDeferred(_init_maya_bridge_port)
except Exception as _mb_err:
    print('[maya-bridge] Failed to start commandPort:', _mb_err)
# <<< Added by maya-bridge <<<
"""
    existing = ""
    if os.path.exists(setup_file):
        with open(setup_file, "r", encoding="utf-8") as f:
            existing = f.read()

    # 清理旧版单端口片段并更新
    if "Added by maya-bridge" in existing:
        import re
        existing = re.sub(r"# >>> Added by maya-bridge.*# <<< Added by maya-bridge <<<\n?", "", existing, flags=re.DOTALL)

    with open(setup_file, "w", encoding="utf-8") as f:
        f.write(existing.rstrip("\n") + "\n" + snippet)

    print(Color.green(f"Successfully configured maya-bridge multi-instance auto-port in:\n  {setup_file}"))


def _yaml_squote(s):
    """YAML 单引号转义（反斜杠字面量，适合 Windows 路径）。"""
    return "'" + s.replace("'", "''") + "'"


def _upsert_goose_yaml(yaml_path, python_exe, mcp_script):
    """向 Goose CLI 的 config.yaml 幂等写入 extensions.maya 段（无 PyYAML 依赖的行级编辑）；成功返回 1。"""
    try:
        content = ""
        if os.path.isfile(yaml_path):
            with open(yaml_path, "r", encoding="utf-8") as f:
                content = f.read()
        block = [
            "  maya:",
            f"    cmd: {_yaml_squote(python_exe)}",
            f"    args: [{_yaml_squote(mcp_script)}]",
            "    enabled: true",
            "    type: stdio",
        ]
        lines = content.splitlines()
        out, i, replaced = [], 0, False
        while i < len(lines):
            line = lines[i]
            if line.rstrip() == "extensions:":
                out.append(line)
                i += 1
                while i < len(lines) and (lines[i].startswith((" ", "\t")) or not lines[i].strip()):
                    nxt = lines[i]
                    if nxt.rstrip() in ("  maya:", "maya:"):
                        # 跳过旧 maya 段直到下一个同级 key，整体替换
                        i += 1
                        while i < len(lines) and lines[i].startswith("    ") and lines[i].strip():
                            i += 1
                        if not replaced:
                            out.extend(block)
                            replaced = True
                        continue
                    out.append(nxt)
                    i += 1
                if not replaced:
                    out.extend(block)
                    replaced = True
                continue
            out.append(line)
            i += 1
        if not replaced:
            if out and out[-1].strip():
                out.append("")
            out.append("extensions:")
            out.extend(block)
        with open(yaml_path, "w", encoding="utf-8") as f:
            f.write("\n".join(out).rstrip("\n") + "\n")
        print(f"  {Color.green('✔')} 成功挂载至 {Color.bold('Goose')}:")
        print(f"     -> {yaml_path}")
        return 1
    except Exception as e:
        print(f"  {Color.red('✘')} 写入 Goose 失败: {e}")
        return 0


def _upsert_codex_toml(toml_path, python_exe, mcp_script):
    """向 Codex CLI 的 config.toml 幂等写入 [mcp_servers.maya] 段；成功返回 1。"""
    try:
        content = ""
        if os.path.isfile(toml_path):
            with open(toml_path, "r", encoding="utf-8") as f:
                content = f.read()
        section = (
            "[mcp_servers.maya]\n"
            f'command = "{python_exe}"\n'
            f'args = ["{mcp_script}"]\n'
        )
        lines = content.splitlines()
        out, i, replaced = [], 0, False
        while i < len(lines):
            if lines[i].strip() == "[mcp_servers.maya]":
                # 跳过旧段直到下一个段头或文件尾，整体替换
                while i < len(lines) and not (lines[i].startswith("[") and lines[i].strip() != "[mcp_servers.maya]"):
                    i += 1
                out.append(section.rstrip("\n"))
                replaced = True
                continue
            out.append(lines[i])
            i += 1
        if not replaced:
            if out and out[-1].strip():
                out.append("")
            out.append(section.rstrip("\n"))
        with open(toml_path, "w", encoding="utf-8") as f:
            f.write("\n".join(out).rstrip("\n") + "\n")
        print(f"  {Color.green('✔')} 成功挂载至 {Color.bold('Codex CLI')}:")
        print(f"     -> {toml_path}")
        return 1
    except Exception as e:
        print(f"  {Color.red('✘')} 写入 Codex CLI 失败: {e}")
        return 0


def install_mcp_server():
    """一键将当前技能目录下的 maya_mcp.py 自动安装/挂载到本机的各个 MCP 客户端配置中。

    实现随处可携带、一键自动化配置：
    1. 自动检查 mcp 依赖，缺失时自动 pip install
    2. 自动定位当前 Python 解释器与本技能所在的绝对路径
    3. 自动注入或更新至 ~/.gemini/config/mcp_config.json
    4. 自动注入或更新至 Claude Desktop (若存在配置目录)
    5. 自动注入或更新至 Cursor / Windsurf (若存在配置目录)
    """
    skill_dir = os.path.dirname(os.path.abspath(__file__))
    mcp_script = os.path.join(skill_dir, "maya_mcp.py")
    if not os.path.isfile(mcp_script):
        print(Color.red(f"错误: 未在当前技能目录下找到 maya_mcp.py ({mcp_script})"))
        return False

    print(Color.cyan("=================================================="))
    print(Color.cyan("📦 maya-mcp 便携式一键配置与安装器"))
    print(Color.cyan("=================================================="))

    # 1. 检查 Python 与 pip 依赖
    python_exe = sys.executable
    print(f"  当前 Python 解释器: {Color.bold(python_exe)}")
    print(f"  当前 MCP 脚本路径:   {Color.bold(mcp_script)}")

    try:
        import mcp
        print(f"  {Color.green('✔')} 已检测到官方 mcp 协议库 (v{getattr(mcp, '__version__', '2.x')})")
    except ImportError:
        print(Color.yellow("  ⚠️ 未检测到 mcp 库，正在自动安装 pip install mcp..."))
        import subprocess
        pip_cmd = [python_exe, "-m", "pip", "install", "mcp"]
        try:
            subprocess.check_call(pip_cmd)
            print(f"  {Color.green('✔')} mcp 库自动安装成功!")
        except Exception:
            # PEP 668 管控环境（Homebrew/新版 Debian）需要 --break-system-packages
            try:
                subprocess.check_call(pip_cmd + ["--break-system-packages"])
                print(f"  {Color.green('✔')} mcp 库自动安装成功 (--break-system-packages)!")
            except Exception as e:
                print(Color.yellow(f"  ⚠️ 自动安装 mcp 失败 ({e})。"))
                print(Color.yellow("     若本机存在 MCP 客户端配置，请手动执行: pip install mcp"))
                # 库缺失不阻断配置挂载：配置先写好，用户装好 mcp 库后重启 IDE 即生效

    # 2. 构造通用的 maya MCP server 配置块
    server_block = {
        "command": python_exe,
        "args": [mcp_script]
    }

    home = os.path.expanduser("~")
    appdata = os.environ.get("APPDATA", "")
    # Windows: VS Code / Trae / CodeBuddy 等派生 IDE 的配置根目录
    vscode_roots = [appdata] if appdata else []

    # Cline/Roo/Kilo 等插件的 globalStorage 路径按平台取正确的应用配置根
    # （历史 bug: 拼接 APPDATA 在 macOS/Linux 上为空，导致从未命中）
    if sys.platform == "darwin":
        app_support = os.path.join(home, "Library", "Application Support")
    elif appdata:
        app_support = appdata
    else:
        app_support = os.path.join(home, ".config")

    def _vscode_global_storage(ext_id):
        # 在所有 VS Code 系 IDE 根下探测该插件的 settings 目录（存在即挂载）
        roots = [app_support]
        if appdata and appdata != app_support:
            roots.append(appdata)
        found = []
        for root in roots:
            for ide_dir in ("Code", "Code - OSS", "VSCodium", "Trae", "Trae CN", "CodeBuddy"):
                settings_dir = os.path.join(root, ide_dir, "User", "globalStorage", ext_id, "settings")
                if os.path.isdir(settings_dir):
                    found.append((ide_dir, os.path.join(settings_dir, "cline_mcp_settings.json")))
        return found

    # 覆盖主流 AI IDE 与 MCP 客户端配置
    target_configs = [
        ("Google Antigravity / Gemini", os.path.join(home, ".gemini", "config", "mcp_config.json"), "mcpServers"),
        ("Claude Code (CLI)", os.path.join(home, ".claude", "mcp.json"), "mcpServers"),
        ("Claude Desktop (Win)", os.path.join(appdata, "Claude", "claude_desktop_config.json"), "mcpServers"),
        ("Claude Desktop (Mac)", os.path.join(home, "Library", "Application Support", "Claude", "claude_desktop_config.json"), "mcpServers"),
        ("Cursor", os.path.join(home, ".cursor", "mcp.json"), "mcpServers"),
        ("Windsurf", os.path.join(home, ".codeium", "windsurf", "mcp_config.json"), "mcpServers"),
        ("GitHub Copilot CLI", os.path.join(home, ".copilot", "mcp-config.json"), "mcpServers"),
        ("Amazon Q (CLI)", os.path.join(home, ".aws", "amazonq", "mcp.json"), "mcpServers"),
        ("JetBrains Junie", os.path.join(home, ".junie", "mcp", "mcp.json"), "mcpServers"),
        ("Qwen Code", os.path.join(home, ".qwen", "settings.json"), "mcpServers"),
        ("iFlow CLI", os.path.join(home, ".iflow", "settings.json"), "mcpServers"),
        ("Trae / Trae CN", os.path.join(home, "Library", "Application Support", "Trae CN", "User", "mcp.json"), "mcpServers"),
        ("Trae (Win)", os.path.join(appdata, "Trae", "User", "mcp.json"), "mcpServers"),
        ("Trae CN (Win)", os.path.join(appdata, "Trae CN", "User", "mcp.json"), "mcpServers"),
        ("CodeBuddy", os.path.join(home, ".codebuddy", "mcp.json"), "mcpServers"),
        ("Qoder", os.path.join(home, ".qoder", "mcp.json"), "mcpServers"),
        ("Kiro", os.path.join(home, ".kiro", "settings", "mcp.json"), "mcpServers"),
        ("Factory Droid", os.path.join(home, ".factory", "mcp.json"), "mcpServers"),
        ("Tabnine", os.path.join(home, ".tabnine", "agent", "settings.json"), "mcpServers"),
        ("Amp", os.path.join(home, ".config", "amp", "settings.json"), "amp.mcpServers"),
    ]
    for ide_dir, p in _vscode_global_storage("saoudrizwan.claude-dev"):
        target_configs.append((f"VS Code (Cline @{ide_dir})", p, "mcpServers"))
    for ide_dir, p in _vscode_global_storage("rooveterinaryinc.roo-cline"):
        target_configs.append((f"VS Code (Roo Code @{ide_dir})", p, "mcpServers"))
    for ide_dir, p in _vscode_global_storage("kilocode.kilo-code"):
        target_configs.append((f"VS Code (Kilo Code @{ide_dir})", p, "mcpServers"))

    installed_count = 0
    for name, path, key in target_configs:
        cfg_dir = os.path.dirname(path)
        if not os.path.isdir(cfg_dir) and "Antigravity" not in name:
            continue

        try:
            os.makedirs(cfg_dir, exist_ok=True)
            data = {}
            if os.path.isfile(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except Exception:
                    data = {}

            if key not in data or not isinstance(data[key], dict):
                data[key] = {}

            data[key]["maya"] = server_block

            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=4)

            print(f"  {Color.green('✔')} 成功挂载至 {Color.bold(name)}:")
            print(f"     -> {path}")
            installed_count += 1
        except Exception as e:
            print(f"  {Color.red('✘')} 写入 {name} 失败: {e}")

    # VS Code 原生 MCP (Copilot Chat): ~/.vscode/mcp.json 与 <AppSupport>/Code/User/mcp.json，键为 servers，字段名不同
    vscode_native = [("VS Code (native mcp.json)", os.path.join(home, ".vscode", "mcp.json"))]
    seen_vscode_dirs = set()
    for root in vscode_roots:
        for ide_dir in ("Code", "Code - OSS", "VSCodium", "Trae", "Trae CN", "CodeBuddy"):
            user_dir = os.path.join(root, ide_dir, "User")
            if os.path.isdir(user_dir):
                seen_vscode_dirs.add(user_dir)
    vscode_native += [
        (f"VS Code 派生 ({os.path.basename(os.path.dirname(ud))})", os.path.join(ud, "mcp.json"))
        for ud in sorted(seen_vscode_dirs)
    ]

    for name, path in vscode_native:
        if not os.path.isdir(os.path.dirname(path)) and not os.path.isfile(path):
            continue
        try:
            data = {}
            if os.path.isfile(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except Exception:
                    data = {}
            servers = data.get("servers")
            if not isinstance(servers, dict):
                servers = {}
            servers["maya"] = {"type": "stdio", "command": python_exe, "args": [mcp_script]}
            data["servers"] = servers
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=4)
            print(f"  {Color.green('✔')} 成功挂载至 {Color.bold(name)}:")
            print(f"     -> {path}")
            installed_count += 1
        except Exception as e:
            print(f"  {Color.red('✘')} 写入 {name} 失败: {e}")

    # Codex CLI: ~/.codex/config.toml 的 [mcp_servers.maya] TOML 段
    codex_toml = os.path.join(home, ".codex", "config.toml")
    if os.path.isfile(codex_toml):
        installed_count += _upsert_codex_toml(codex_toml, python_exe, mcp_script)

    # OpenCode: opencode.json 的 "mcp" 键（local 类型，command/args 为数组）
    opencode_cfg = os.path.join(home, ".config", "opencode", "opencode.json")
    if os.path.isdir(os.path.dirname(opencode_cfg)):
        try:
            data = {}
            if os.path.isfile(opencode_cfg):
                try:
                    with open(opencode_cfg, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except Exception:
                    data = {}
            mcp = data.get("mcp")
            if not isinstance(mcp, dict):
                mcp = {}
            mcp["maya"] = {
                "type": "local",
                "command": [python_exe, mcp_script],
                "enabled": True,
            }
            data["mcp"] = mcp
            with open(opencode_cfg, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print(f"  {Color.green('✔')} 成功挂载至 {Color.bold('OpenCode')}:")
            print(f"     -> {opencode_cfg}")
            installed_count += 1
        except Exception as e:
            print(f"  {Color.red('✘')} 写入 OpenCode 失败: {e}")

    # Zed: settings.json 的 "context_servers" 键
    zed_cfgs = [
        os.path.join(home, ".config", "zed", "settings.json"),
        os.path.join(appdata, "Zed", "settings.json"),
    ]
    for zed_cfg in zed_cfgs:
        if not os.path.isdir(os.path.dirname(zed_cfg)):
            continue
        try:
            data = {}
            if os.path.isfile(zed_cfg):
                try:
                    with open(zed_cfg, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except Exception:
                    data = {}
            ctx = data.get("context_servers")
            if not isinstance(ctx, dict):
                ctx = {}
            ctx["maya"] = {"source": "custom", "command": python_exe, "args": [mcp_script]}
            data["context_servers"] = ctx
            with open(zed_cfg, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print(f"  {Color.green('✔')} 成功挂载至 {Color.bold('Zed')}:")
            print(f"     -> {zed_cfg}")
            installed_count += 1
        except Exception as e:
            print(f"  {Color.red('✘')} 写入 Zed 失败: {e}")

    # Crush: crush.json 的 "mcp" 键（local 类型，数组 command）
    crush_cfgs = [
        os.path.join(home, ".config", "crush", "crush.json"),
        os.path.join(os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local")), "crush", "crush.json"),
    ]
    for crush_cfg in crush_cfgs:
        if not os.path.isdir(os.path.dirname(crush_cfg)) and not os.path.isfile(crush_cfg):
            continue
        try:
            data = {}
            if os.path.isfile(crush_cfg):
                try:
                    with open(crush_cfg, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except Exception:
                    data = {}
            mcp = data.get("mcp")
            if not isinstance(mcp, dict):
                mcp = {}
            mcp["maya"] = {"type": "local", "command": [python_exe, mcp_script], "enabled": True}
            data["mcp"] = mcp
            with open(crush_cfg, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print(f"  {Color.green('✔')} 成功挂载至 {Color.bold('Crush')}:")
            print(f"     -> {crush_cfg}")
            installed_count += 1
        except Exception as e:
            print(f"  {Color.red('✘')} 写入 Crush 失败: {e}")

    # Warp: ~/.warp/.mcp.json（macOS/Linux；Windows 版 Warp 暂无 MCP 配置文件）
    warp_cfg = os.path.join(home, ".warp", ".mcp.json")
    if os.path.isdir(os.path.dirname(warp_cfg)) or os.path.isfile(warp_cfg):
        try:
            data = {}
            if os.path.isfile(warp_cfg):
                try:
                    with open(warp_cfg, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except Exception:
                    data = {}
            mcp = data.get("mcpServers")
            if not isinstance(mcp, dict):
                mcp = {}
            mcp["maya"] = server_block
            data["mcpServers"] = mcp
            with open(warp_cfg, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print(f"  {Color.green('✔')} 成功挂载至 {Color.bold('Warp')}:")
            print(f"     -> {warp_cfg}")
            installed_count += 1
        except Exception as e:
            print(f"  {Color.red('✘')} 写入 Warp 失败: {e}")

    # Goose: config.yaml 的 extensions 段（cmd 字段，行级 YAML 编辑）
    goose_cfgs = [
        os.path.join(home, ".config", "goose", "config.yaml"),
        os.path.join(appdata, "Block", "goose", "config", "config.yaml"),
    ]
    for goose_cfg in goose_cfgs:
        if not os.path.isdir(os.path.dirname(goose_cfg)) and not os.path.isfile(goose_cfg):
            continue
        installed_count += _upsert_goose_yaml(goose_cfg, python_exe, mcp_script)

    # Continue: ~/.continue/mcpServers/*.yaml（YAML 列表项；仅当目录已存在时追加）
    continue_dir = os.path.join(home, ".continue", "mcpServers")
    if os.path.isdir(continue_dir):
        continue_yaml = os.path.join(continue_dir, "maya.yaml")
        if not os.path.isfile(continue_yaml):
            try:
                with open(continue_yaml, "w", encoding="utf-8") as f:
                    f.write(
                        "name: Local Mayabridge\n"
                        "version: 1\n"
                        "mcpServers:\n"
                        "  - name: maya\n"
                        f"    command: {_yaml_squote(python_exe)}\n"
                        f"    args:\n"
                        f"      - {_yaml_squote(mcp_script)}\n"
                    )
                print(f"  {Color.green('✔')} 成功挂载至 {Color.bold('Continue')}:")
                print(f"     -> {continue_yaml}")
                installed_count += 1
            except Exception as e:
                print(f"  {Color.red('✘')} 写入 Continue 失败: {e}")

    print(Color.cyan("--------------------------------------------------"))
    if installed_count > 0:
        print(Color.green(f"🎉 maya MCP 服务安装完成！已成功挂载至 {installed_count} 个客户端环境。"))
        # 联动安装安全规则，防止新机器上 Agent 自动执行
        install_rules(workspace=False)
        print(Color.yellow("💡 提示: 重启宿主 IDE 或重新连接 MCP 服务器即可立即生效。"))
        return True
    else:
        print(Color.yellow("⚠️ 未找到可挂载的 MCP 客户端配置文件目录。"))
        return False


def list_recipes():
    """列出 recipes 目录下的所有可用配方及简要说明。"""
    if not os.path.isdir(RECIPES_DIR):
        return []
    recipes = []
    for f in sorted(os.listdir(RECIPES_DIR)):
        if f.endswith(".py") and not f.startswith("__"):
            name = f[:-3]
            path = os.path.join(RECIPES_DIR, f)
            desc = ""
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    doc_lines = []
                    in_doc = False
                    for line in fh:
                        line_s = line.strip()
                        if '"""' in line_s or "'''" in line_s:
                            if in_doc:
                                break
                            in_doc = True
                            clean = line_s.replace('"""', '').replace("'''", '').strip()
                            if clean:
                                doc_lines.append(clean)
                                break
                        elif in_doc:
                            if line_s:
                                doc_lines.append(line_s)
                                break
                    if doc_lines:
                        desc = doc_lines[0]
            except Exception:
                pass
            recipes.append((name, desc or "配方脚本"))
    return recipes


def run_self_test(host=DEFAULT_HOST, port=DEFAULT_PORT):
    """自动化自检回归测试套件。"""
    print(Color.cyan("=================================================="))
    print(Color.cyan("🛠️  maya-bridge 自动化回归自检 (Self-Test)"))
    print(Color.cyan("=================================================="))
    passed = 0
    total = 5

    # 1. 本地 AST 语法预检
    t0 = time.perf_counter()
    v1, _ = check_local_syntax("import maya.cmds as c; c.ls(sl=True")
    v2, _ = check_local_syntax("import maya.cmds as c\nprint(c.ls())\n")
    dt1 = (time.perf_counter() - t0) * 1000
    if not v1 and v2:
        print(f"[{Color.green('PASS')}] 1. 本地 AST 语法预检拦截 ({dt1:.1f}ms)")
        passed += 1
    else:
        print(f"[{Color.red('FAIL')}] 1. 本地 AST 语法预检未生效")

    # 2. 毫秒级多实例快速探测
    t0 = time.perf_counter()
    instances = probe_instances(host=host)
    dt2 = (time.perf_counter() - t0) * 1000
    if instances is not None:
        inst_count = len(instances)
        print(f"[{Color.green('PASS')}] 2. Windows 内核级多实例探测 ({dt2:.1f}ms, 发现 {inst_count} 个实例)")
        passed += 1
    else:
        print(f"[{Color.red('FAIL')}] 2. 多实例探测失败")

    # 3. 目标 Maya Ping 连接与场景回显
    t0 = time.perf_counter()
    try:
        out = send(_ping_code(), host=host, port=port, first_timeout=5.0, exit_on_error=False)
    except Exception as e:
        out = None
    dt3 = (time.perf_counter() - t0) * 1000
    if out and "Maya Version" in out:
        print(f"[{Color.green('PASS')}] 3. Maya commandPort 状态诊断与 Ping ({dt3:.1f}ms, 端口: {port})")
        passed += 1
    else:
        sample = out[:80].replace('\n', ' ') if out else 'None'
        print(f"[{Color.red('FAIL')}] 3. Maya 端口 {port} 连接或回显失败: {sample}")

    # 4. 只读场景智能体检测试 (100% 无损，绝不修改用户当前打开的场景)
    t0 = time.perf_counter()
    try:
        p_out = send(_inspect_scene_code(), host=host, port=port, first_timeout=10.0, exit_on_error=False)
        parsed = json.loads(p_out) if p_out else None
    except Exception:
        parsed = None
    dt4 = (time.perf_counter() - t0) * 1000
    if isinstance(parsed, dict) and "maya_version" in parsed:
        print(f"[{Color.green('PASS')}] 4. 只读场景智能体检 inspect_scene ({dt4:.1f}ms, 骨骼: {parsed.get('joint_count', 0)}, 网格: {parsed.get('mesh_count', 0)})")
        passed += 1
    else:
        print(f"[{Color.red('FAIL')}] 4. 只读场景体检返回异常")

    # 5. Token 保护机制截断测试
    t0 = time.perf_counter()
    dummy = "\n".join(f"node_{i}" for i in range(150))
    t_out = truncate_output(dummy, max_lines=50)
    dt5 = (time.perf_counter() - t0) * 1000
    if "截断" in t_out and ("Token" in t_out or "--full" in t_out):
        print(f"[{Color.green('PASS')}] 5. 巨量输出截断与 Token 保护机制 ({dt5:.1f}ms)")
        passed += 1
    else:
        print(f"[{Color.red('FAIL')}] 5. 截断保护机制异常")

    print(Color.cyan("--------------------------------------------------"))
    if passed == total:
        print(Color.green(f"🎉 全部测试通过! ({passed}/{total} Passed)"))
        return True
    else:
        print(Color.yellow(f"⚠️  测试完成: {passed}/{total} 项通过"))
        return False


def sync_skills():
    """将当前技能目录的内容同步至所有已知 IDE 的 skills 目录 (~/.gemini, ~/.claude, ~/.cc-switch 等)。"""
    current_dir = os.path.dirname(os.path.abspath(__file__))
    home = os.path.expanduser("~")
    targets = [
        os.path.join(home, ".gemini", "config", "skills", "maya"),
        os.path.join(home, ".claude", "skills", "maya"),
        os.path.join(home, ".cc-switch", "skills", "maya"),
        # 通用 Agent Skills 目录规范 (~/.agents/skills) 与各 IDE 的技能目录
        os.path.join(home, ".agents", "skills", "maya"),
        os.path.join(home, ".cursor", "skills", "maya"),
        os.path.join(home, ".trae", "skills", "maya"),
        os.path.join(home, ".trae-cn", "skills", "maya"),
        os.path.join(home, ".zcodium", "skills", "maya"),
        os.path.join(home, ".config", "opencode", "skills", "maya"),
        os.path.join(home, ".qwen", "skills", "maya"),
        os.path.join(home, ".gemini", "skills", "maya"),
        os.path.join(home, ".cline", "skills", "maya"),
        os.path.join(home, ".kilocode", "skills", "maya"),
        os.path.join(home, ".junie", "skills", "maya"),
        os.path.join(home, ".copilot", "skills", "maya"),
        os.path.join(home, ".config", "amp", "skills", "maya"),
    ]
    print(Color.cyan("🔄 正在同步 maya 技能至所有 IDE 环境..."))
    synced = 0
    for target in targets:
        target_norm = os.path.abspath(target)
        if target_norm == os.path.abspath(current_dir):
            continue
        # 仅同步本机已安装的 IDE 根配置目录，避免在新机器凭空创建无关文件夹
        ide_root = os.path.dirname(os.path.dirname(target_norm))
        if not os.path.isdir(ide_root):
            continue
        try:
            # 检查是否已存在且为相同目录/文件 (NTFS Junction 或符号链接)
            if os.path.exists(target_norm) and os.path.samefile(current_dir, target_norm):
                print(f"  [{Color.green('LINK')}] {target_norm} (目录联接，已实时互通)")
                continue
            os.makedirs(target_norm, exist_ok=True)
            expected_files = set()
            for root, dirs, files in os.walk(current_dir):
                dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")]
                rel_dir = os.path.relpath(root, current_dir)
                dest_dir = os.path.join(target_norm, rel_dir) if rel_dir != "." else target_norm
                os.makedirs(dest_dir, exist_ok=True)
                for f in files:
                    if f.endswith(".pyc"):
                        continue
                    src_file = os.path.join(root, f)
                    dst_file = os.path.join(dest_dir, f)
                    shutil.copy2(src_file, dst_file)
                    expected_files.add(os.path.normcase(os.path.abspath(dst_file)))
            # 清理目标目录中已删除的陈旧文件与空目录
            for root, dirs, files in os.walk(target_norm, topdown=False):
                if "__pycache__" in root or ".git" in root:
                    continue
                for f in files:
                    if f.endswith(".pyc"):
                        continue
                    fp = os.path.join(root, f)
                    if os.path.normcase(os.path.abspath(fp)) not in expected_files:
                        os.remove(fp)
                if os.path.abspath(root) != target_norm and not os.listdir(root):
                    os.rmdir(root)
            print(f"  [{Color.green('SYNC')}] {target_norm} (镜像同步成功)")
            synced += 1
        except Exception as e:
            print(f"  [{Color.red('ERR')}] {target_norm}: {e}")
    print(Color.green(f"🎉 全 IDE 技能同步完成! (更新了 {synced} 个目标目录)"))

    # 跨环境同步时自动联动更新全局规则文件 (~/.gemini/GEMINI.md 等)
    install_rules(workspace=False)


def install_rules(workspace=False):
    """自动将本技能的安全规则安装到 IDE 全局规则 (如 ~/.gemini/GEMINI.md) 及当前工作区规则 (AGENTS.md)。"""
    current_dir = os.path.dirname(os.path.abspath(__file__))
    rules_dir = os.path.join(current_dir, "resources", "rules")
    gemini_rule_file = os.path.join(rules_dir, "GEMINI.md")
    gemini_content = read_file_safely(gemini_rule_file) if os.path.isfile(gemini_rule_file) else ""

    if not gemini_content:
        return False

    home = os.path.expanduser("~")
    # 全局规则目标列表
    global_targets = [
        ("Google Antigravity / Gemini", os.path.join(home, ".gemini", "GEMINI.md"), gemini_content),
        ("Claude Code Global", os.path.join(home, ".claude", "CLAUDE.md"), gemini_content),
    ]

    print(Color.cyan("🛡️ 正在安装与同步全局/工作区安全规则 (GEMINI.md / AGENTS.md)..."))
    count = 0
    for name, path, content in global_targets:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            print(f"  [{Color.green('GLOBAL')}] 已更新 {name} 规则: {path}")
            count += 1
        except Exception as e:
            print(f"  [{Color.red('ERR')}] 写入 {name} 规则失败: {e}")

    # 若指定或当前工作区需要，自动在当前工作区根目录生成规则
    if workspace:
        cwd = os.getcwd()
        ws_gemini = os.path.join(cwd, "GEMINI.md")
        ws_agents = os.path.join(cwd, "AGENTS.md")
        try:
            with open(ws_gemini, "w", encoding="utf-8") as f:
                f.write(gemini_content)
            with open(ws_agents, "w", encoding="utf-8") as f:
                f.write(gemini_content)
            print(f"  [{Color.green('WORKSPACE')}] 已在工作区生成项目规则: {ws_gemini} & {ws_agents}")
            count += 1
        except Exception as e:
            print(f"  [{Color.red('ERR')}] 写入工作区规则失败: {e}")

    return count > 0


def setup_vscode_tasks(port=None, target=None):
    """在当前目录生成 VS Code / Antigravity IDE 任务配置文件 (.vscode/tasks.json)。"""
    vscode_dir = os.path.join(os.getcwd(), ".vscode")
    os.makedirs(vscode_dir, exist_ok=True)
    task_file = os.path.join(vscode_dir, "tasks.json")

    py_exe = sys.executable.replace("\\", "/")
    script_path = os.path.abspath(__file__).replace("\\", "/")

    extra_args = []
    task_title_suffix = ""
    if target:
        extra_args = ["--target", str(target)]
        task_title_suffix = f" (Maya {target})"
    elif port and port != DEFAULT_PORT:
        extra_args = ["--port", str(port)]
        task_title_suffix = f" (Port {port})"

    default_run_args = [script_path] + extra_args + ["--file", "${file}"]
    default_ping_args = [script_path] + extra_args + ["--ping"]
    interactive_run_args = [script_path, "--port", "${input:mayaPort}", "--file", "${file}"]

    tasks_data = {
        "version": "2.0.0",
        "tasks": [
            {
                "label": f"Maya: Run Current Python File{task_title_suffix}",
                "type": "shell",
                "command": py_exe,
                "args": default_run_args,
                "group": {
                    "kind": "build",
                    "isDefault": True
                },
                "presentation": {
                    "reveal": "always",
                    "panel": "shared"
                },
                "problemMatcher": []
            },
            {
                "label": "Maya: Run in Selected Port...",
                "type": "shell",
                "command": py_exe,
                "args": interactive_run_args,
                "presentation": {
                    "reveal": "always",
                    "panel": "shared"
                },
                "problemMatcher": []
            },
            {
                "label": f"Maya: Ping Status{task_title_suffix}",
                "type": "shell",
                "command": py_exe,
                "args": default_ping_args,
                "presentation": {
                    "reveal": "always"
                },
                "problemMatcher": []
            }
        ],
        "inputs": [
            {
                "id": "mayaPort",
                "type": "pickString",
                "description": "选择目标 Maya 实例端口",
                "options": [str(p) for p in PORT_RANGE],
                "default": str(port) if (port and port != DEFAULT_PORT) else "7001"
            }
        ]
    }

    content = json.dumps(tasks_data, indent=2, ensure_ascii=False)
    with open(task_file, "w", encoding="utf-8") as f:
        f.write(content + "\n")
    print(Color.green(f"Successfully created IDE tasks configuration in:\n  {task_file}"))
    if task_title_suffix:
        print(Color.cyan(f"Target locked to:{Color.bold(task_title_suffix)}"))
    print(Color.cyan("Press 'Ctrl+Shift+B' in VS Code / Antigravity to run current Python file directly in Maya!"))
    print(Color.cyan("Or use 'Tasks: Run Task' -> 'Maya: Run in Selected Port...' to dynamically pick a target port."))


def main():
    p = argparse.ArgumentParser(description="向运行中的 Maya 发送命令(commandPort)")
    p.add_argument("code", nargs="?", help="要执行的 Python 代码; 省略则从 stdin 读")
    p.add_argument("--file", help="从文件读取要执行的 Python 代码")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help="Maya commandPort 端口 (默认 7001)")
    p.add_argument("--host", default=DEFAULT_HOST, help="Maya 主机地址 (默认 127.0.0.1)")
    p.add_argument("--target", help="目标 Maya 实例 (如 '2024' 或 '2022'，自动探测端口)")
    p.add_argument("--timeout", type=float, default=60.0, help="首包等待超时时间(秒)")
    p.add_argument("--list", "--instances", action="store_true", help="列出本机所有运行中且开启 commandPort 的 Maya 实例")
    p.add_argument("--ping", "--info", "--status", action="store_true", help="探测 Maya 连接与当前场景状态")
    p.add_argument("--inspect", nargs="?", const="", metavar="NODE", help="只读智能体检当前场景/选区或指定节点的拓扑、变形器历史栈与插件")
    p.add_argument("--capture", metavar="PNG_PATH", help="静默截取当前视口 PNG 图片到指定路径")
    p.add_argument("--reload", "--restart-plugin", dest="reload", metavar="PLUGIN", help="防崩溃热重载插件 (适用于 Python .py 与 C++ .mll)")
    p.add_argument("--load", metavar="PLUGIN", help="加载插件")
    p.add_argument("--unload", metavar="PLUGIN", help="卸载插件")
    p.add_argument("--reload-py", metavar="MODULE", help="热重载 Maya 内部的 Python 模块")
    p.add_argument("--open-scene", help="重启/重载插件后自动重新打开的测试场景路径")
    p.add_argument("--keep-scene", action="store_true", help="--reload/--restart-plugin 时保留当前场景 (注意: 若有节点或命令占用可能崩溃)")
    p.add_argument("--install-user-setup", action="store_true", help="一键将多实例自动递增端口的 commandPort 自启配置写入 userSetup.py")
    p.add_argument("--install-mcp", action="store_true", help="一键便携式自动挂载 maya MCP 服务至当前系统的 MCP 客户端配置")
    p.add_argument("--install-rules", action="store_true", help="一键同步/生成全局与本地 IDE 规则文件 (GEMINI.md / AGENTS.md)")
    p.add_argument("--workspace-rules", action="store_true", help="在当前工作区根目录生成 GEMINI.md 与通用 AGENTS.md 规范")
    p.add_argument("--setup-vscode", "--setup-ide", action="store_true", help="在当前工作区生成 .vscode/tasks.json 一键快捷运行配置")
    p.add_argument("--recipe", nargs="?", const="LIST", metavar="NAME", help="执行 recipes 目录下的预设配方 (不带参数列出所有可用配方)")
    p.add_argument("--payload", help="传递给 recipe 的 JSON 格式参数字典 (在配方中通过 PAYLOAD 全局字典读取)")
    p.add_argument("--sync", action="store_true", help="一键同步本技能至所有已知 IDE 技能目录 (~/.gemini, ~/.claude, ~/.cc-switch)")
    p.add_argument("--self-test", action="store_true", help="运行 maya-bridge 5项全功能自动化回归自检测试")
    p.add_argument("--max-lines", type=int, default=100, help="输出最大截断行数 (默认 100 行，防海量输出打爆 Token)")
    p.add_argument("--full", action="store_true", help="输出全部内容不截断")
    args = p.parse_args()

    # 处理跨 IDE 技能同步
    if args.sync:
        sync_skills()
        return

    # 一键便携式 MCP 挂载配置
    if args.install_mcp:
        install_mcp_server()
        return

    # 一键规则安装与生成 (GEMINI.md / AGENTS.md)
    if args.install_rules or args.workspace_rules:
        install_rules(workspace=args.workspace_rules)
        return

    # 处理 IDE 任务配置
    if args.setup_vscode:
        explicit_port = args.port if args.port != DEFAULT_PORT else None
        setup_vscode_tasks(port=explicit_port, target=args.target)
        return

    # 处理 userSetup.py 一键自启配置
    if args.install_user_setup:
        install_user_setup(port=args.port)
        return

    # 处理多实例列举
    if args.list:
        instances = probe_instances(host=args.host)
        if not instances:
            print(Color.yellow("未探测到任何正在运行且开启 commandPort 的 Maya 实例。"))
            return
        print(Color.cyan(f"发现 {len(instances)} 个运行中的 Maya 实例:"))
        for inst in instances:
            p_str = f"[{inst['port']}]"
            pid_str = f" (PID: {inst['pid']})" if inst.get('pid') else ""
            print(f"  {Color.green(p_str)} Maya {Color.bold(inst['version'])}{pid_str} | Scene: {inst['scene']}")
        return

    # 目标版本路由解析
    port = args.port
    if args.target:
        port = resolve_target_port(args.target, host=args.host)
    elif args.port == DEFAULT_PORT:
        # 当未显式指定端口时，根据活跃实例智能适配
        active = probe_instances(host=args.host)
        if active and not any(inst["port"] == port for inst in active):
            if len(active) == 1:
                port = active[0]["port"]
                print(Color.cyan(f"提示: 默认端口 {DEFAULT_PORT} 未开启，自动选择唯一在线实例端口 {port} (Maya {active[0]['version']})。"))
            elif args.self_test:
                port = active[0]["port"]
                print(Color.cyan(f"提示: 默认端口 {DEFAULT_PORT} 未开启，自检自动选择在线实例端口 {port} 进行回归验证。"))
            else:
                sys.stderr.write(Color.yellow(f"提示: 默认端口 {DEFAULT_PORT} 未开启，检测到 {len(active)} 个正在运行的 Maya 实例:\n"))
                for inst in active:
                    sys.stderr.write(f"  - [{inst['port']}] Maya {inst['version']} ({inst['scene']})\n")
                sys.stderr.write(Color.cyan("请使用 --port <PORT> 或 --target <VERSION> 指定目标 Maya 实例。\n"))
                sys.exit(1)

    # 自动化自检回归测试
    if args.self_test:
        test_port = port
        success = run_self_test(host=args.host, port=test_port)
        sys.exit(0 if success else 1)

    # 配方列表查询
    if args.recipe == "LIST":
        recipes = list_recipes()
        if not recipes:
            print(Color.yellow("当前 recipes 目录下尚无配方。"))
        else:
            print(Color.cyan(f"可用配方库 (共 {len(recipes)} 个配方):"))
            for r_name, r_desc in recipes:
                print(f"  - {Color.green(r_name)}: {r_desc}")
            print(Color.cyan("\n使用示例: python maya_send.py --recipe <NAME>"))
        return


    # 命令准备
    if args.ping:
        code = _ping_code()
    elif args.inspect is not None:
        code = _inspect_scene_code(target=args.inspect or None)
    elif args.capture:
        code = _capture_viewport_code(out_path=args.capture)

    elif args.recipe:
        recipe_file = os.path.join(RECIPES_DIR, f"{args.recipe}.py" if not args.recipe.endswith(".py") else args.recipe)
        if not os.path.isfile(recipe_file):
            sys.stderr.write(Color.red(f"错误: 未找到配方 '{args.recipe}'，路径: {recipe_file}\n"))
            recipes = list_recipes()
            if recipes:
                print("可用配方列表:")
                for r_name, r_desc in recipes:
                    print(f"  - {Color.green(r_name)}: {r_desc}")
            sys.exit(1)
        raw_code = read_file_safely(recipe_file)
        payload_json = args.payload or "{}"
        code = f"import json, os\nos.environ['MAYA_BRIDGE_PAYLOAD'] = {repr(payload_json)}\ntry:\n    PAYLOAD = json.loads({repr(payload_json)})\nexcept Exception:\n    PAYLOAD = {{}}\n" + raw_code
    elif args.reload:
        code = _restart_plugin_code(args.reload, open_scene=args.open_scene, keep_scene=args.keep_scene)
    elif args.unload:
        code = _unload_code(args.unload, keep_scene=args.keep_scene)
    elif args.load:
        code = _load_code(args.load)
    elif args.reload_py:
        code = _reload_py_code(args.reload_py)
    elif args.file:
        if not os.path.isfile(args.file):
            sys.stderr.write(Color.red(f"错误: 找不到脚本文件 '{args.file}'\n"))
            sys.exit(1)
        code = read_file_safely(args.file)
    elif args.code is None or args.code == "-":
        code = sys.stdin.read()
    else:
        code = args.code

    # 本地 AST 语法预检 (单行/多行代码通用)
    valid, syntax_err = check_local_syntax(code)
    if not valid:
        sys.stderr.write(Color.red(f"Local SyntaxError: {syntax_err.msg} (line {syntax_err.lineno}, col {syntax_err.offset})\n"))
        if syntax_err.text:
            sys.stderr.write(f"  {syntax_err.text.rstrip()}\n")
            sys.stderr.write(f"  {' ' * max(0, (syntax_err.offset or 1) - 1)}^\n")
        sys.exit(3)

    out = send(code, host=args.host, port=port, first_timeout=args.timeout)
    if out:
        out = truncate_output(out, max_lines=args.max_lines, full=args.full)
        markers = ("Traceback (most recent call", "# Error", "RuntimeError",
                   "NameError", "SyntaxError", "ValueError", "TypeError",
                   "[maya-bridge ERROR]")
        if any(m in out for m in markers):
            out = append_error_hint(out)
            sys.stdout.write(Color.red(out) + "\n")
            sys.exit(2)
        else:
            sys.stdout.write(out + "\n")


if __name__ == "__main__":
    main()
