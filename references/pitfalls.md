# Maya 开发高频避坑速查 (Pitfalls)

## 1. 插件重载与崩溃防护 (`0xC0000005` / `LNK1104`)

- **`sys.modules` 缓存导致 `.py` 插件重载无效**：`unloadPlugin` 不会清除 Python 缓存。卸载后必须 `del sys.modules[base_name]`（`maya_send.py --reload` 已内置）。
- **撤销栈野指针崩溃 (`0xC0000005`)**：插件注册的 `MPxCommand` 指针驻留在撤销栈中，卸载前必须 `cmds.flushUndo()`。
- **工具上下文锁定崩溃**：卸载前必须 `cmds.setToolTo('selectSuperContext')` 切回基础选择工具。
- **VP2 视口渲染句柄悬空崩溃**：含自定义 Locator / `GeometryOverride` 的插件卸载前必须 `cmds.file(new=True, force=True)` 清空节点实例。
- **多开 Maya 时 Windows `.mll` 链接报 `LNK1104`**：另一未关闭的 Maya 实例也加载了同一路径 `.mll` 导致 DLL 文件锁未释放；按安全红线严禁私自操作其他端口，先提示用户确认再卸载。

## 2. OpenMaya API 与变形器陷阱

- **OpenMaya 1.0 vs 2.0 不可混用**：`maya.OpenMaya` 与 `maya.api.OpenMaya` 的 `MObject` 不互通；新代码统一用 2.0 (`maya.api.OpenMaya`)。
- **MObject 悬空引用**：场景修改（撤销/删除节点）后缓存的 `MObject` 会失效，需用 `MObjectHandle` 校验或重新获取。
- **`cmds.ls()` 返回 `None` 防御**：始终写成 `cmds.ls(...) or []`。
- **`MPxDeformerNode` 弯曲姿势保存重开错乱**：不要仅在内存缓存首次 `deform()` 读到的输入顶点；需在节点定义 `storable=True, hidden=True` 的 `MFnData.kPointArray` 属性（如 `bindPoints`）持久化 Rest Pose，重开文件时优先读取。
- **多骨骼矩阵混合 $180^\circ$ Joint Orient 奇异点爆炸**：左右对称骨常带 $180^\circ$ 翻转，线性混合绝对矩阵会产生奇异矩阵；统一改为相对增量旋转 $\Delta\mathbf{R}_c = \mathbf{R}_{\text{eval},c}\mathbf{R}_{\text{bind},c}^T$，并在四元数混合（QLERP）前做半球对齐（`dot < 0` 取反）。

## 3. 视口、UI 与并行评估

- **重载插件后播放动画随机崩溃**：Maya Parallel Evaluation 缓存了旧节点评估图；重载后执行 `cmds.evaluationManager(mode="off"); cmds.evaluationManager(mode="parallel")` 强制重建评估图。
- **Maya PySide UI 中 `QCheckBox` 勾选框丢失对勾或变形**：在 QSS 中手写 `QCheckBox::indicator` 却未提供外部勾选图标 `image: url(...)`，会导致 Qt 覆盖掉 Maya 原生暗黑勾选框的白色对勾，或对全局 `QWidget` 设置 `background-color` 造成色块污染。**解法**：严禁覆盖 `QCheckBox::indicator` / `QRadioButton::indicator`，仅对顶层 `QDialog` 设底色，对 `QCheckBox` 仅写 `background-color: transparent; color: #e0e0e0; spacing: 6px;`（完整规范见 `references/ui_design_guide.md`）。

## 4. 连接与环境配置

- **`cannot connect to Maya commandPort`**：Maya 默认未开启端口；运行 `python maya_send.py --install-user-setup` 写入多实例自动顺延端口（7001→7008）的 `userSetup.py`。
- **多开端口发错实例**：用 `list_instances` / `--list` 查明端口后显式传 `port=...` 或 `--target 2024`。
- **`sys.path` 缺失导致 `ImportError`**：通过 `commandPort` 执行的脚本继承 Maya 启动时的 `sys.path`，需在脚本开头显式 `sys.path.insert(0, ...)`。

