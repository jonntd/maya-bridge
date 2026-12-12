# Maya 极简深灰实用风 UI 设计规范 (Maya Clean Dark)

> **定位与原则**：
> 基于已实测验证的 `mos_ui.py` 沉淀，面向 **Maya 2022 ~ 2026 (PySide2 / PySide6)** 的原生融洽型深灰极简风设计规范。
> **自包含原则（Zero-Dependency）**：本文档仅作为 AI Agent 的本地设计规范。编写任何 Maya 工具 UI 时，**必须将 `_STYLESHEET` 常量直接内嵌在脚本中**，严禁外部路径动态读取。

---

## 1. ⚠️ Maya Qt / QSS 必避红线（血泪避坑）

1. **严禁覆盖 `QCheckBox::indicator` / `QRadioButton::indicator`（核心红线！）**
   - **原因**：在 Maya 的暗黑 Qt 主题下，原生 `QCheckBox` 自带高分屏清晰的勾选框与白色对勾（`✓`）。一旦在 QSS 里写了 `QCheckBox::indicator { border: ...; background: ...; }` 却没有提供外部 SVG/PNG 的 `image: url(...)`，**Qt 会直接抹除原生对勾图标**，导致勾选框变成实心方块、空框或错位畸形！
   - **正确做法**：**绝对不写 `QCheckBox::indicator` 与 `QRadioButton::indicator`**，只允许设置 `QCheckBox { background-color: transparent; color: #e0e0e0; spacing: 6px; }`（或不写），完全交由 Maya 原生样式绘制勾选框。
2. **严禁对全局 `QWidget` 设置 `background-color`**
   - **原因**：`QWidget { background-color: #2b2b2b; }` 会污染 `QCheckBox`、`QLabel`、`QGroupBox` 标题与自定义行容器的背景，造成色块割裂。
   - **正确做法**：仅对顶层窗口选择器 `QDialog, QMainWindow` 设置 `background-color: #2b2b2b;`。
3. **动态切换 `objectName`（如 `StatusOk` ↔ `StatusWarn`）必须刷新样式**
   - 修改 `objectName` 或动态属性后，必须调用 `w.style().unpolish(w); w.style().polish(w)` 才会立即变色。
4. **PySide2 / PySide6 枚举安全兼容**
   - 方向与窗口属性使用兼容读取：
     ```python
     _QT_H = getattr(getattr(QtCore.Qt, "Orientation", QtCore.Qt), "Horizontal")
     _WA_DEL = getattr(getattr(QtCore.Qt, "WidgetAttribute", QtCore.Qt), "WA_DeleteOnClose")
     _EXT_SEL = getattr(getattr(QtWidgets.QAbstractItemView, "SelectionMode", QtWidgets.QAbstractItemView), "ExtendedSelection")
     ```

---

## 2. 色彩体系 (Design Tokens)

| 角色 | 色值 | 用途 |
| :--- | :--- | :--- |
| **窗口底色 (`QDialog`)** | `#2b2b2b` | 与 Maya 原生深灰完全融洽，久看不累 |
| **输入 / 列表底色** | `#1f1f1f`（边框 `#4a4a4a`，圆角 `3px`） | `QLineEdit`、`QComboBox`、`QDoubleSpinBox`、`QListWidget` |
| **分组框 (`QGroupBox`)** | 边框 `#444444` / 标题 `#cfd8dc`（圆角 `4px`） | 编号分区（`1. xxx` / `2. xxx`） |
| **普通按钮** | `#3c3f41`（Hover `#4b5052` / Pressed `#2f3234`） | 边框 `#555555`，圆角 `3px`，文字 `#e6e6e6` |
| **主按钮 (`#PrimaryBtn`)** | `#2d7d46`（Hover `#369654`，边框 `#3c9b5a`） | 翡翠绿实心加粗白字，用于“创建 / 执行”核心操作 |
| **危险按钮 (`#DangerBtn`)** | `#7c3030`（Hover `#963b3b`，边框 `#9e4242`） | 暗红实心白字，用于“删除”操作 |
| **滑条 (`QSlider`)** | 手柄 `#64b5f6`（12px 圆） / 轨道 `#484848`（4px） | 轻快精准，搭配右侧 `QDoubleSpinBox` |
| **列表选中项** | `#355c7d` | 柔和钢蓝高亮 |
| **状态标签** | `#66bb6a` (`#StatusOk`) / `#ffa726` (`#StatusWarn`) / `#ef5350` (`#StatusError`) | 插件/运行状态提示 |

---

## 3. 布局节奏规范（沉淀自 `mos_ui.py`）

- **窗口尺寸**：`setMinimumWidth(470)`，`resize(495, ...)`，确保中文标签、下拉框和数值框不截断；
- **边距与间距**：根布局 `margins=(10, 10, 10, 10)`，`spacing=8`；`QGroupBox` 内 `spacing=6`；
- **信息分层**：
  1. 顶部一行紧凑状态栏（左侧 `#StatusOk` / `#StatusWarn` 状态标签 + 右侧快捷加载/刷新按钮）；
  2. `QGroupBox("1. ...")` 放对象拾取、列表、创建参数与底部「主按钮 (`#PrimaryBtn`, stretch=2) + 次按钮 (stretch=1)」；
  3. `QGroupBox("2. ...")` 放已有节点管理（下拉框 + 刷新/选中/`#DangerBtn`删除）、核心 `FloatSliderRow` 实时滑条、底部快捷操作行。

---

## 4. 完整自包含样式常量模板 (Ready-to-Embed QSS)

直接复制到工具脚本顶部并 `self.setStyleSheet(_STYLESHEET)`（**严禁添加 `QCheckBox::indicator` 规则**）：

```python
_STYLESHEET = """
QDialog, QMainWindow {
    background-color: #2b2b2b;
    color: #e0e0e0;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 12px;
}
QGroupBox {
    border: 1px solid #444444;
    border-radius: 4px;
    margin-top: 10px;
    padding-top: 8px;
    font-weight: bold;
    color: #cfd8dc;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QPushButton {
    background-color: #3c3f41;
    border: 1px solid #555555;
    border-radius: 3px;
    padding: 5px 10px;
    color: #e6e6e6;
}
QPushButton:hover {
    background-color: #4b5052;
    border-color: #6c7275;
}
QPushButton:pressed {
    background-color: #2f3234;
}
QPushButton:disabled {
    background-color: #323436;
    border-color: #424446;
    color: #777777;
}
QPushButton#PrimaryBtn {
    background-color: #2d7d46;
    border: 1px solid #3c9b5a;
    color: #ffffff;
    font-weight: bold;
    padding: 7px 14px;
}
QPushButton#PrimaryBtn:hover {
    background-color: #369654;
}
QPushButton#DangerBtn {
    background-color: #7c3030;
    border: 1px solid #9e4242;
    color: #ffffff;
}
QPushButton#DangerBtn:hover {
    background-color: #963b3b;
}
QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox, QListWidget {
    background-color: #1f1f1f;
    border: 1px solid #4a4a4a;
    border-radius: 3px;
    padding: 3px 6px;
    color: #e8e8e8;
}
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QSpinBox:focus {
    border-color: #64b5f6;
}
QListWidget::item:selected {
    background-color: #355c7d;
    color: #ffffff;
}
QCheckBox {
    background-color: transparent;
    color: #e0e0e0;
    spacing: 6px;
}
QCheckBox:disabled {
    color: #777777;
}
QSlider::groove:horizontal {
    height: 4px;
    background: #484848;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #64b5f6;
    width: 12px;
    margin: -4px 0;
    border-radius: 6px;
}
QLabel#StatusOk {
    color: #66bb6a;
    font-weight: bold;
}
QLabel#StatusWarn {
    color: #ffa726;
    font-weight: bold;
}
QLabel#StatusError {
    color: #ef5350;
    font-weight: bold;
}
"""
```

---

## 5. 标准复用组件：`FloatSliderRow` + 单例窗口启动

```python
import maya.OpenMayaUI as omui
try:
    from PySide6 import QtCore, QtWidgets
    from shiboken6 import wrapInstance
except ImportError:
    from PySide2 import QtCore, QtWidgets
    from shiboken2 import wrapInstance

_QT_H = getattr(getattr(QtCore.Qt, "Orientation", QtCore.Qt), "Horizontal")
_WA_DEL = getattr(getattr(QtCore.Qt, "WidgetAttribute", QtCore.Qt), "WA_DeleteOnClose")


class FloatSliderRow(QtWidgets.QWidget):
    """左侧固定标签 + 中间弹性滑条 + 右侧 3 位小数 SpinBox 双向联动。"""
    valueChanged = QtCore.Signal(float)

    def __init__(self, label: str, min_val: float, max_val: float, default_val: float,
                 step: float = 0.01, tooltip: str = "", parent=None):
        super().__init__(parent)
        self._min, self._max, self._scale, self._blocking = float(min_val), float(max_val), 1000, False
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 1, 0, 1)
        lay.setSpacing(6)
        self.label = QtWidgets.QLabel(label)
        self.label.setFixedWidth(138)
        self.slider = QtWidgets.QSlider(_QT_H)
        self.slider.setRange(0, self._scale)
        self.spin = QtWidgets.QDoubleSpinBox()
        self.spin.setRange(self._min, self._max)
        self.spin.setSingleStep(step)
        self.spin.setDecimals(3)
        self.spin.setFixedWidth(70)
        if tooltip:
            for w in (self.label, self.slider, self.spin):
                w.setToolTip(tooltip)
        lay.addWidget(self.label)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.spin)
        self.set_value(default_val, emit=False)
        self.slider.valueChanged.connect(self._on_slider)
        self.spin.valueChanged.connect(self._on_spin)

    def set_value(self, val: float, emit: bool = False):
        self._blocking = True
        try:
            c = max(self._min, min(self._max, float(val)))
            self.spin.setValue(c)
            self.slider.setValue(int(round(((c - self._min) / max(self._max - self._min, 1e-8)) * self._scale)))
        finally:
            self._blocking = False
        if emit:
            self.valueChanged.emit(self.spin.value())

    def _on_slider(self, iv: int):
        if self._blocking:
            return
        val = self._min + (iv / float(self._scale)) * (self._max - self._min)
        self._blocking = True
        try:
            self.spin.setValue(val)
        finally:
            self._blocking = False
        self.valueChanged.emit(val)

    def _on_spin(self, val: float):
        if self._blocking:
            return
        self._blocking = True
        try:
            self.slider.setValue(int(round(((val - self._min) / max(self._max - self._min, 1e-8)) * self._scale)))
        finally:
            self._blocking = False
        self.valueChanged.emit(float(val))


def show_singleton(cls, obj_name: str):
    existing = omui.MQtUtil.findControl(obj_name)
    if existing is not None:
        try:
            old = wrapInstance(int(existing), QtWidgets.QWidget)
            old.close()
            old.deleteLater()
        except Exception:
            pass
    ptr = omui.MQtUtil.mainWindow()
    parent = wrapInstance(int(ptr), QtWidgets.QWidget) if ptr else None
    dlg = cls(parent)
    dlg.setObjectName(obj_name)
    dlg.setAttribute(_WA_DEL, True)
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    return dlg
```
