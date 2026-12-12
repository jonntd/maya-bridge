# Maya commandPort 与环境配置参考

## 一键自动配置 userSetup.py

运行：
```bash
python maya_send.py --install-user-setup
```
脚本会自动向 `Documents/maya/scripts/userSetup.py` 写入以下防端口冲突的自启代码：

```python
# >>> Added by maya-bridge (Multi-Instance Dynamic Port) >>>
try:
    import maya.cmds as _cmds
    import maya.utils as _utils
    def _init_maya_bridge_port():
        # 优先尝试 7001，已被占用则自动顺延 (7001 -> 7008)
        for _p in range(7001, 7009):
            if not _cmds.commandPort(':' + str(_p), q=True):
                try:
                    _cmds.commandPort(name=':' + str(_p), sourceType='python')
                    print(f'[maya-bridge] commandPort :{_p} is ready (Maya {_cmds.about(v=True)})')
                    break
                except Exception:
                    pass
    _utils.executeDeferred(_init_maya_bridge_port)
except Exception as _mb_err:
    print('[maya-bridge] Failed to start commandPort:', _mb_err)
# <<< Added by maya-bridge <<<
```

## 为什么只绑定本机 `:7001`
Maya 的 `commandPort` 会无条件执行收到的任何代码。为了本地开发安全，严禁绑定 `0.0.0.0`，默认只允许 `127.0.0.1` 本机连接。

## IDE 快捷键任务生成
```bash
python maya_send.py --setup-vscode
```
在任意兼容 VS Code 配置的 IDE（VS Code、Cursor、Antigravity、Windsurf、Trae）中生成 `.vscode/tasks.json`，支持快捷键 `Ctrl+Shift+B` 直接将当前文件发往 Maya。

### 多开 Maya 时指定目标实例
如果本机同时开启了多个 Maya，可以通过以下方式指定发送目标：
1. **生成配置时指定目标**：
   ```bash
   python maya_send.py --setup-vscode --target 2024   # 指定版本年份
   python maya_send.py --setup-vscode --port 7002     # 指定端口
   ```
2. **交互式选端口**：按 `Ctrl+Shift+P` 运行任务 `Maya: Run in Selected Port...`，可从下拉列表中挑选目标端口。
3. **手动修改 `.vscode/tasks.json`**：在 `args` 中添加 `"--target", "2024"` 或 `"--port", "7002"`。

## MCP 服务器一键挂载

运行：
```bash
python maya_send.py --install-mcp
```

脚本会自动探测本机已安装的 MCP 客户端，只向检测到已存在的配置写入（缺失的自动跳过）。按各家格式分别处理：

- **标准 `mcpServers` JSON**：Gemini/Antigravity、Claude Code、Claude Desktop、Cursor、Windsurf、GitHub Copilot CLI、Amazon Q、JetBrains Junie、Qwen Code、iFlow、Trae/Trae CN、CodeBuddy、Qoder、Kiro、Factory Droid、Tabnine
- **VS Code 原生**：`servers` 键（`~/.vscode/mcp.json` 及派生 IDE 的 `User/mcp.json`）
- **插件类**：Cline / Roo Code / Kilo Code（VS Code 系 globalStorage 探测）
- **特殊格式**：Codex CLI（`config.toml` 的 `[mcp_servers.maya]` TOML 段）、OpenCode / Crush（`mcp` 键、`command` 为数组）、Zed（`context_servers`）、Goose（`config.yaml` 的 `extensions` 段，字段名 `cmd`）、Warp（`~/.warp/.mcp.json`）、Continue（`mcpServers/*.yaml`）、Amp（`settings.json` 扁平键 `amp.mcpServers`）

不覆盖（无法落盘或无 MCP）：Augment、JetBrains AI Assistant、Raycast、ChatWise、5ire、BoltAI、Aider。重复运行幂等，不会产生重复配置段。
