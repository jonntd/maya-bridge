---
name: maya
description: 远程控制运行中的 Maya 会话。用于执行 Python 代码、查询节点/场景状态、热重载 Python/C++ 插件、多实例智能路由。严格遵循不自动推送、不擅自复制脚本、单实例精准路由安全准则。
---

# maya 动作速查 (Runbook)

向**运行中的** Maya 会话发送 Python 代码并获取完整回显（原生 TCP `commandPort` 7001~7008）。核心脚本：`maya_send.py`、`maya_mcp.py`（同目录）。

---

## ⚠️ 绝对安全红线 (Mandatory Safety Constraints)

在进行任何 Maya 脚本、工具、UI 或插件（Python / MEL / C++）的开发与修改时，**无条件严格遵守**：

1. **严禁自动推送与擅自执行**
   - 严禁将文件自动复制到 Maya 个人脚本目录（如 `Documents/maya/scripts`）。
   - 严禁修改代码后私自调用 `eval_python` / `reload_plugin` / `reload_python_module` / `run_recipe` 或 CLI 向 Maya 发送执行/重载指令。
   - **仅当用户在当前提示词中明确下达运行/测试/推送/热更指令时**，才允许与 Maya 交互；否则只做本地编辑、静态检查与汇报。
2. **严禁全量广播与多端口盲推**
   - 严禁向多个在线 Maya 端口群发或逐一自动重载；每次执行必须且只能作用于**单个明确指定的目标实例**。
   - 用户已指定端口/年份/场景 → 只发给该实例；用户未指定且本机存在 **≥2 个**在线实例 → 先用 `list_instances` 列出所有端口并询问用户确认后再执行。

---

## 改完后交互确认流 (Post-Edit Action Prompt)

在修改完 Maya 相关代码（Python / MEL / C++）并通过本地编译/静态检查与自动化测试后：
- 若用户在当前提示词中**已明确指定**同步或推送热重载的目标实例，按安全红线直接执行对应操作，无需额外弹窗。
- 否则在简短汇报改动与验证结果的同时，**直接调用 `ask_question` 弹出交互选项框**，供用户一键点选后续操作：
  1. `同步到 Documents/maya 用户目录（不操作 Maya 会话）`
  2. `同步并热重载指定 Maya 实例`（未指定端口时先调用 `list_instances` 探测，若仅 1 个或有明确唯一目标则确认后推送；若存在 ≥2 个实例则先让用户单选端口，严禁广播）
  3. `仅保留本地修改（暂不同步）`
- **严格按用户点选结果执行**；未获得用户点选/确认前，绝不自动复制或向任何 Maya 端口推送。

---

## MCP 原生工具速查（优先使用，免转义）

| 工具名称 | 功能描述 | 参数 |
| :--- | :--- | :--- |
| `eval_python` | 执行 Python 代码（内置 AST 预检、单步 `Ctrl+Z` 撤销块与 150 行截断） | `code, port=7001, target_year=None, full_output=False, undoable=True` |
| `list_instances` | 探测本机所有在线 Maya 端口、版本、PID 与场景 | 无 |
| `ping` | 诊断指定端口存活、版本、当前场景与选区 | `port=7001` |
| `inspect_scene` | **只读智能体检**：拓扑、完整变形器历史栈、骨骼数与自定义插件 | `port=7001, target=None` |
| `capture_viewport` | **一键视口截图**：静默导出 PNG（支持线框/自动聚焦）用于视觉自检 | `port=7001, width=960, height=720, wireframe=None, fit_selection=False` |
| `reload_plugin` | 防崩溃安全热重载插件（`.py` / `.mll`） | `plugin_path, port=7001, keep_scene=False, open_scene=None` |
| `reload_python_module` | 热重载普通 Python 模块（`importlib.reload`） | `module_name, port=7001` |
| `run_recipe` | 调度 `recipes/` 高频配方（传 `'LIST'` 列出全部） | `name, payload_json="{}", port=7001` |
| `save_recipe` | **一键沉淀新配方**：语法校验 + 写 `recipes/` + 日志 + 跨 IDE 同步 | `name, description, code, sync=True` |
| `record_pitfall` | **一键沉淀新坑**：自动归类去重写入 `pitfalls.md` + 日志 + 同步 | `title, detail, category, sync=True` |

---

## 常用 CLI 命令

- `python maya_send.py --list` / `--ping`：探测实例 / 状态诊断
- `python maya_send.py --inspect [NODE]` / `--capture out.png`：只读体检场景 / 视口截图
- `python maya_send.py --port 7001 "code"` / `--file a.py`：执行代码或脚本
- `python maya_send.py --reload path/to/plugin.py`：防崩溃插件热重载
- `python maya_send.py --install-user-setup` / `--install-mcp` / `--install-rules` / `--sync`：环境配置与同步

---

## 按需参考文档

- **UI 样式规范（Maya Clean Dark）**：[references/ui_design_guide.md](./references/ui_design_guide.md)（深灰 `#2b2b2b` + 翡翠绿 `#2d7d46` + 天蓝滑条 `#64b5f6`，**严禁覆盖 `QCheckBox::indicator` 破坏原生对勾**）
- **高频避坑速查（崩溃/重载/API/端口）**：[references/pitfalls.md](./references/pitfalls.md)
- **端口与 IDE 环境配置**：[references/setup.md](./references/setup.md)
- **演进日志**：[evolution.log](./evolution.log)


---

## 自动沉淀触发规则 (Auto-Crystallize)

以下场景在回复用户前直接调用本地沉淀工具完成（仅写技能库，不触碰 Maya）：
- **用户说“记一下 / 保存 / 沉淀 / 以后还要用”** 或 **同次对话重复同类 Maya 操作 ≥3 次** → 调用 `save_recipe(name, description, code)`（代码内用 `payload = globals().get("PAYLOAD", {})` 接参）。
- **经过 ≥2 轮排错才解决的新坑 / API 陷阱 / 崩溃原因** → 调用 `record_pitfall(title, detail, category)`。
