# maya-bridge

**Let AI agents safely drive Maya: an all-in-one MCP Server + CLI + Agent Skill toolkit.**

[中文文档](./README.md)

## 🤖 Auto-install via any AI agent (Windows / macOS / Linux)

**Copy this message and send it to any AI agent** (Claude Code / Claude Desktop / Cursor / Gemini CLI / Windsurf / Cline...). It performs the full installation and auto-adapts to whichever IDEs are installed on your machine:

```text
Install maya-bridge (MCP server + agent skill for Maya). Follow these steps exactly:
1. I am on Windows. Run this in PowerShell:
   irm https://raw.githubusercontent.com/jonntd/maya-bridge/main/install.ps1 | iex
   (it clones the repo into ~/.maya-bridge, installs the mcp dependency, and does steps 2-4 below automatically)
2. If that fails, fall back to the pure-Python installer: download
   https://raw.githubusercontent.com/jonntd/maya-bridge/main/install.py and run: python install.py
3. When done, verify with: python ~/.maya-bridge/maya_send.py --list  (requires Maya running)
Tell me which IDEs it was installed into, and which step failed (if any).
```

After installation, **restart your IDE and Maya**, then ask the agent "list Maya instances" to verify.

**One-liner install (pick your OS):**

```powershell
# Windows (PowerShell) — finds python/py automatically; falls back to zip download without git
irm https://raw.githubusercontent.com/jonntd/maya-bridge/main/install.ps1 | iex
```

```bash
# macOS / Linux (bash)
curl -fsSL https://raw.githubusercontent.com/jonntd/maya-bridge/main/install.sh | bash
```

```bash
# Any OS (pure Python, no git required) — universal default for AI agents
python -c "import urllib.request;urllib.request.urlretrieve('https://raw.githubusercontent.com/jonntd/maya-bridge/main/install.py','install.py')" && python install.py
```

> Windows note: install Python 3 first (check **Add python.exe to PATH** during setup). If the PowerShell execution policy blocks the script, use the pure-Python one-liner instead.

**IDE coverage:** the installer auto-detects and mounts the MCP server into Claude Code, Claude Desktop, Cursor, Windsurf, Gemini (Antigravity), GitHub Copilot CLI, Amazon Q, JetBrains Junie, Qwen Code, iFlow, Trae / Trae CN, CodeBuddy, Qoder, Kiro, Factory Droid, Tabnine, Amp (`amp.mcpServers`), Cline, Roo Code, Kilo Code (incl. derived VS Code IDEs — `%APPDATA%` on Windows, `~/Library/Application Support` on macOS), native VS Code Copilot MCP, Warp (`~/.warp/.mcp.json`), Crush, OpenCode, Zed (`context_servers`), Codex CLI (`config.toml`), Goose (`config.yaml` extensions) and Continue (`mcpServers/*.yaml`) — only the ones present on your machine. The agent skill is synced into `~/.claude/skills`, `~/.gemini/config/skills`, `~/.cc-switch/skills`, `~/.agents/skills`, `~/.cursor/skills`, `~/.trae*/skills`, `~/.zcodium/skills`, `~/.config/opencode/skills`, `~/.qwen/skills`, `~/.gemini/skills`, `~/.cline/skills`, `~/.kilocode/skills`, `~/.junie/skills`, `~/.copilot/skills` and `~/.config/amp/skills` (existing dirs only).

## How it works

maya-bridge talks to a **running** Maya session through Maya's native `commandPort` (TCP 127.0.0.1:7001–7008), sending Python code and capturing full output. MCP tools pass code as structured parameters — completely immune to shell quoting/escaping problems. The CLI works standalone and also powers IDE hotkeys (VS Code / Cursor).

- ✅ **Full output capture** — stdout and complete Tracebacks from multi-line scripts
- ✅ **Local AST pre-check** — syntax errors caught locally before hitting Maya
- ✅ **Multi-instance smart routing** — probe all running Maya instances; route by port or year (2022/2024...)
- ✅ **Crash-safe plugin hot-reload** — unload → purge cache → reload → restore scene, for `.py` and `.mll`
- ✅ **Read-only scene inspection** — topology, full deformer stack, joint counts, custom plugins
- ✅ **Viewport capture** — silent PNG export (wireframe / fit-selection / camera switch) for visual self-checks
- ✅ **Recipe crystallization** — save frequent scripts as recipes; pitfalls auto-archived

## MCP tools

| Tool | What it does |
| :--- | :--- |
| `eval_python` | Execute Python (AST pre-check, single-step undo block, 150-line truncation) |
| `list_instances` | Probe all running Maya ports, versions, PIDs and scenes |
| `ping` | Check port liveness, version, current scene and selection |
| `inspect_scene` | Read-only scene health check |
| `capture_viewport` | Silent viewport screenshot |
| `reload_plugin` | Crash-safe plugin hot-reload (`.py` / `.mll`) |
| `reload_python_module` | Hot-reload a plain Python module |
| `run_recipe` | Dispatch a recipe from `recipes/` |
| `save_recipe` | Crystallize a new recipe |
| `record_pitfall` | Archive a pitfall into `references/pitfalls.md` |

## Security by design

Maya's `commandPort` executes **any** code it receives, unconditionally. maya-bridge enforces hard boundaries:

1. **Loopback only** — binds to `127.0.0.1` only; never `0.0.0.0`.
2. **No unsolicited push** — the agent must never auto-push code to Maya after editing; interaction only on explicit user instruction.
3. **No broadcast** — with multiple Maya instances, never blast all ports; confirm the target with `list_instances` first.
4. **Refuse to guess** — if the default port is offline and ≥2 instances are running, it errors out and lists ports instead of guessing.

These constraints are baked into `SKILL.md`, `resources/rules/GEMINI.md`, and every MCP tool docstring — constraining AI behavior at the mechanism level.

## Repository layout

```
├── SKILL.md                 # Agent skill body (safety rules + tool reference)
├── maya_send.py             # CLI core & shared library
├── maya_mcp.py              # MCP server entry
├── install.py / install.sh / install.ps1   # Cross-platform installers
├── recipes/                 # Dispatchable recipes
├── references/              # Pitfalls / setup / UI style guide
└── resources/rules/         # IDE global safety rules (GEMINI.md / AGENTS.md)
```

## Requirements

- Python 3 (CLI has no third-party deps; MCP server needs `pip install mcp`)
- Autodesk Maya (code runs inside Maya's own Python — no extra environment)

## License

[MIT](./LICENSE)
