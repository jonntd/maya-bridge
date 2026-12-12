# maya-bridge

**让 AI Agent 安全地遥控 Maya：一套 MCP Server + CLI + Agent Skill 三合一工具包。**

[English documentation](./README.en.md)

## 🤖 让 AI 自动安装（复制一条消息即可，Windows / macOS / Linux 通用）

**复制下面这段消息，发给任意 AI agent**（Claude Code / Claude Desktop / Cursor / Gemini CLI / Windsurf / Cline 等均可），它会自动完成全部安装，并自动适配你机器上已有的 IDE：

```text
帮我安装 maya-bridge（Maya 的 MCP 服务 + Agent 技能）。请严格按以下步骤执行：
1. 我是 Windows 用户。请在 PowerShell 中执行：
   irm https://raw.githubusercontent.com/jonntd/maya-bridge/main/install.ps1 | iex
   （该脚本会自动克隆仓库到 ~/.maya-bridge、安装 mcp 依赖，并完成下面 3 步配置）
2. 若上面失败，改用纯 Python 方式：下载 https://raw.githubusercontent.com/jonntd/maya-bridge/main/install.py 后运行 python install.py
3. 全部完成后运行 python ~/.maya-bridge/maya_send.py --list 验证（需 Maya 正在运行）
完成后告诉我装到了哪些 IDE，以及哪一步失败了（如有）。
```

安装完成后**重启 IDE 与 Maya**，对 agent 说「列出 Maya 实例」即可验证。

**一行命令安装（按你的操作系统选一条）：**

```powershell
# Windows (PowerShell) — 自动找 python/py，无 git 时自动下载 zip
irm https://raw.githubusercontent.com/jonntd/maya-bridge/main/install.ps1 | iex
```

```bash
# macOS / Linux (bash)
curl -fsSL https://raw.githubusercontent.com/jonntd/maya-bridge/main/install.sh | bash
```

```bash
# 任意系统（纯 Python，无需 git）——AI agent 通用首选
python -c "import urllib.request;urllib.request.urlretrieve('https://raw.githubusercontent.com/jonntd/maya-bridge/main/install.py','install.py')" && python install.py
```

> Windows 提示：需要先安装 Python 3（安装时勾选 **Add python.exe to PATH**）。PowerShell 执行策略受限时，可用最后一条纯 Python 命令替代。

<details>
<summary>原理：为什么发一条消息就能装好？</summary>

- `--install-mcp` 会**自动探测**本机已安装的 MCP 客户端，只向检测到已存在的客户端写入配置，没有的自动跳过——所以同一条指令在任何机器上都能正确适配。已覆盖：Claude Code / Claude Desktop / Cursor / Windsurf / Gemini（Antigravity）/ GitHub Copilot CLI / Amazon Q / JetBrains Junie / Qwen Code / iFlow / Trae / Trae CN / CodeBuddy / Qoder / Kiro / Factory Droid / Tabnine / Amp（`amp.mcpServers`）/ Cline / Roo Code / Kilo Code（含 VS Code 派生 IDE，Windows 按 `%APPDATA%`，macOS 按 `~/Library/Application Support`）/ VS Code 原生 Copilot MCP / Warp（`~/.warp/.mcp.json`）/ Crush / OpenCode / Zed（`context_servers`）/ Codex CLI（`config.toml` TOML 段）/ Goose（`config.yaml` extensions，行级 YAML 编辑）/ Continue（`mcpServers/*.yaml`）。
- `--install-user-setup` 向 Maya 用户目录的 `scripts/userSetup.py` 写入多实例自动顺延端口的自启配置（Windows: `Documents\maya\scripts`，可通过 `MAYA_APP_DIR` 环境变量覆盖）。
- `--sync` 把技能本体同步到 `~/.claude/skills`、`~/.gemini/config/skills`、`~/.cc-switch/skills`、`~/.agents/skills`、`~/.cursor/skills`、`~/.trae*/skills`、`~/.zcodium/skills`、`~/.config/opencode/skills`、`~/.qwen/skills`、`~/.gemini/skills`、`~/.cline/skills`、`~/.kilocode/skills`、`~/.junie/skills`、`~/.copilot/skills`、`~/.config/amp/skills`（同样只写已存在的目录），并联动安装安全规则文件。
- `install.py` 是纯 Python 跨平台安装器：无 git 时自动下载仓库 zip 解压，是 AI agent 的通用首选入口；`install.sh` / `install.ps1` 分别是 bash 与 PowerShell 的等价封装。

</details>

maya-bridge 通过 Maya 原生 `commandPort`（TCP 127.0.0.1:7001~7008）向**运行中的** Maya 会话发送 Python 代码并获取完整回显。MCP 工具走结构化参数传输，彻底免疫终端引号与 Shell 转义问题；CLI 可独立使用，也支持 VS Code / Cursor 等 IDE 快捷键一键发送。

- ✅ **完整回显**：自动捕获多行脚本与 `print()` 的 stdout、完整报错堆栈 Traceback
- ✅ **本地 AST 预检**：发送前秒级拦截语法错误，不浪费 Maya 通信
- ✅ **多实例智能路由**：毫秒级探测本机所有 Maya 实例，按端口/年份（2022/2024…）精确路由
- ✅ **防崩溃插件热重载**：`.py` / `.mll` 一键卸载-清缓存-重载-恢复场景，消除野指针与视口崩溃
- ✅ **只读场景体检**：拓扑、变形器历史栈、骨骼数、自定义插件一键排查
- ✅ **视口截图**：静默导出 PNG（支持线框/自动聚焦/切换相机），供 AI 视觉自检
- ✅ **配方沉淀**：高频脚本一键固化为 recipe，坑点自动归档进避坑手册

## MCP 工具一览

| 工具 | 功能 |
| :--- | :--- |
| `eval_python` | 执行 Python 代码（AST 预检、单步撤销块、150 行截断） |
| `list_instances` | 探测本机所有在线 Maya 端口、版本、PID 与场景 |
| `ping` | 诊断指定端口存活、版本、当前场景与选区 |
| `inspect_scene` | 只读体检：拓扑、完整变形器历史栈、骨骼与自定义插件 |
| `capture_viewport` | 静默视口截图（线框/聚焦/相机切换） |
| `reload_plugin` | 防崩溃热重载插件（`.py` / `.mll`） |
| `reload_python_module` | 热重载普通 Python 模块 |
| `run_recipe` | 调度 `recipes/` 高频配方 |
| `save_recipe` | 一键沉淀新配方 |
| `record_pitfall` | 一键沉淀避坑条目到 `references/pitfalls.md` |

## 快速开始

### 1. 让 Maya 开启 commandPort

```bash
python maya_send.py --install-user-setup
```

会向 `Documents/maya/scripts/userSetup.py` 写入多实例自动顺延端口（7001→7008）的自启配置，重启 Maya 生效。

### 2. CLI 验证

```bash
python maya_send.py --list                 # 列出所有运行中的 Maya 实例
python maya_send.py --ping                 # 诊断端口/场景状态
python maya_send.py --port 7001 "import maya.cmds as c; print(c.about(v=True))"
python maya_send.py --inspect              # 只读场景体检
python maya_send.py --reload path/to/plugin.py   # 防崩溃插件热重载
python maya_send.py --self-test            # 5 项功能自动化回归
```

### 3. 挂载 MCP Server

```bash
pip install mcp
python maya_send.py --install-mcp
```

自动写入 Claude Code / Claude Desktop / Cursor / Windsurf / Gemini / Copilot CLI / Amazon Q / Junie / Qwen Code / iFlow / Kiro / Factory Droid / Tabnine / Amp / Cline / Roo Code / Kilo Code / Trae / Trae CN / CodeBuddy / Qoder / VS Code (Copilot MCP) / Warp / Crush / OpenCode / Zed / Codex CLI / Goose / Continue 等 25+ 主流客户端的 MCP 配置（自动探测，仅写入本机已存在的）。

### 4. 安装为 Agent Skill

`SKILL.md` 即技能本体，描述了安全红线、工具速查与沉淀规则。可直接把本仓库目录放入技能目录（如 `~/.claude/skills/maya`、`~/.gemini/config/skills/maya`），或克隆后执行：

```bash
python maya_send.py --sync
```

一键同步至所有已知 IDE 技能目录。

## CLI 参数速查

| 参数 | 功能 |
| :--- | :--- |
| `--list` / `--instances` | 列出本机所有在线 Maya 实例 |
| `--ping` | 探测连接与当前场景状态 |
| `--inspect [NODE]` | 只读体检场景/节点 |
| `--capture out.png` | 静默视口截图 |
| `--reload PLUGIN` | 防崩溃热重载插件 |
| `--reload-py MODULE` | 热重载 Python 模块 |
| `--recipe [NAME]` | 执行/列出 recipes 配方 |
| `--setup-vscode` | 生成 `.vscode/tasks.json`（快捷键发送当前文件到 Maya） |
| `--install-mcp` / `--install-user-setup` / `--install-rules` / `--sync` | 环境一键配置 |

## 安全设计

Maya 的 `commandPort` 会**无条件执行**收到的任何代码，因此 maya-bridge 内置了硬性安全边界：

1. **只绑定本机**：只允许 `127.0.0.1` 连接，严禁绑定 `0.0.0.0`。
2. **不自动推送**：Agent 严禁在修改代码后自动向 Maya 推送执行；仅当用户明确下达运行/测试指令时才交互。
3. **不广播**：多实例时严禁向多端口群发；目标不明确时先 `list_instances` 向用户确认。
4. **多实例拒绝盲猜**：默认端口不在线且存在 ≥2 个实例时直接报错列端口，拒绝猜测。

这些约束同时写入了 `SKILL.md`、`resources/rules/GEMINI.md` 与 MCP 工具的 docstring，从机制上约束 AI 行为。

## 目录结构

```
├── SKILL.md                 # Agent Skill 技能本体（安全红线 + 工具速查）
├── maya_send.py             # CLI 核心与工具函数库
├── maya_mcp.py              # MCP Server 入口
├── recipes/                 # 高频配方（run_recipe 可调度）
├── references/              # 避坑手册 / 环境配置 / UI 样式规范
│   ├── pitfalls.md
│   ├── setup.md
│   └── ui_design_guide.md
└── resources/rules/         # IDE 全局安全规则（GEMINI.md / AGENTS.md）
```

## 环境要求

- Python 3（CLI 无第三方依赖；MCP Server 需 `pip install mcp`）
- Autodesk Maya（在 Maya 内部 Python 中运行，无需额外环境）

## License

[MIT](./LICENSE)
