# OpenEdgeChecker · 草图开放端点检查

FreeCAD 1.1.4 插件（本地 Mod 安装，非 Addon Manager）。

一键找出草图中**未闭合**的端点，在 3D 视口用红球标出，并列出「哪条线的哪个端点、离最近断口多远」，
点列表项即可选中并定位到该线段。

---

## 安装

```bat
rem 关掉 FreeCAD，然后在本目录执行（默认部署到 v1-1）
install.cmd
rem FreeCAD 1.0.x 用：
install.cmd 1-0
```

等价于把本目录整个复制到 `%APPDATA%\FreeCAD\v<版本>\Mod\OpenEdgeChecker\`
（排除 `__pycache__`、`*.pyc`、`load_log.txt`）。重启 FreeCAD 生效。

---

## 入口

| 方式 | 位置 |
|---|---|
| 工具条 | 顶部工具条**第三行右端**「开放端点检查」，按钮文字「检查开放端点」（故意做成常驻条，切工作台不消失） |
| 菜单 | `Tools`（工具）→ 最后一项「检查草图开放端点」 |
| 快捷键 | `Ctrl+Shift+O` |
| 脚本 | `FreeCADGui.runCommand("OpenEdgeChecker_Check")` |

**为什么入口做得这么绕**（都是实测结论）：
- `SketcherWorkbench` / `PartDesignWorkbench` 是 **C++ 工作台**，`Gui.activeWorkbench()` 拿到的是裸 `Gui.Workbench`，
  **没有** `appendToolbar` / `appendMenu`（BIM 那种纯 Python 工作台才有），所以按钮不能塞进 Sketcher 工具条。
- 切换工作台时 FreeCAD 会**整条重建菜单栏**，一次性 Qt 插入会变成「挂在菜单下、却不在 `actions()` 里」的孤儿，
  `findChild` 还会误判「已存在」——所以改用 2 秒一次的轻量守卫定时器，发现缺失就补（实测删掉后 5 秒内自动恢复）。

## 面板操作

- 打开时自动取「正在编辑的草图」或「当前选中的草图」，没有则提示先选。
- 「重新检查」重算；「清除标记」手动清；「编辑草图」进入 Sketcher 编辑。
- 列表项格式：`G15 · 终点 · (2900.00, 11000.00)　← 距 G17 起点 2.289 mm`
  - 单击 = 选中该边 + 该标记变黄放大
  - 双击 = 再缩放到该处（`ViewSelection`）
- 关闭面板自动摘除所有 Coin3D 标记，不残留节点。

## 检测原理（与 Pad 同源）

对 `sketch.Shape` 做**顶点—边度数统计**：

- 遍历每条 wire 的每条边，取两端点，在**草图局部坐标系**下归并（容差 1e-6）
- 度数 ≠ 2 的顶点即开放端点（度数 1 = 断头；≥3 = 非流形）
- 整圆等自闭合边（`edge.isClosed()`）跳过，避免把圆的接缝误判成断口

这与 PartDesign Pad 的判定链（`shape → wire → isClosed`）一致，所以「这里报红」= 「Pad 会报 Wire is not closed」。

**构造几何与外部几何不进 `sketch.Shape`，天然被排除**——这正是 Pad 的行为，不需要额外过滤开关。

## 与最初那份 AI 方案的差异（都是实测踩出来的）

| 原方案 | 实际 1.1.4 | 处理 |
|---|---|---|
| `sketch.getOpenVertices()` 作为唯一真相源 | **该方法不存在**（`AttributeError`） | 自实现等价拓扑分析 |
| `Sketcher.PointPos.start/end` | **枚举不存在** | 用整数 `1=起点 / 2=终点` 调 `getPoint(geo, pos)` |
| WorkbenchManipulator 键名 `toolbar` | 实际是 **`toolBar`**（驼峰 T） | 已改；且改为新建专用工具条，不依赖既有条名 |
| `init_gui.py` / `__init__.py` 作为入口 | FreeCAD 只认 **`Init.py` / `InitGui.py`** | 已改；并遵守 exec-无-globals 语义（模块级顺序执行，不在本文件定义普通函数） |
| 直接用 `getPoint` 的返回值做标记 | 那是**局部坐标**，草图带旋转时标记会飞 | 内部统一局部，标记前用 `getGlobalPlacement()` 转全局 |
| `GeoId+1` 当 Edge 名选中 | 草图含 Point 几何时边编号与 GeoId **错位** | `edge_index_for()` 反查真实边号 |

## 无头批量用法

```python
import os, sys
mod = os.path.join(os.environ["APPDATA"], "FreeCAD", "v1-1", "Mod", "OpenEdgeChecker")
sys.path.insert(0, mod)
import OpenEdgeCheckerAnalysis as A

for obj in FreeCAD.ActiveDocument.Objects:
    if A.is_sketch(obj):
        r = A.analyse(obj)
        if r["open"]:
            print(obj.Label, "开放端点", len(r["open"]), "疑似缺口", len(r["pairs"]))
            for o in r["open"]:
                print("   ", A.describe(o))
```

## 文件清单

```
OpenEdgeChecker/
├── Init.py                       # 无头侧：把目录挂上 sys.path
├── InitGui.py                    # GUI 入口（exec-无-globals 安全写法）
├── OpenEdgeCheckerAnalysis.py    # 检测核心（无 GUI 依赖，可 freecadcmd 跑）
├── OpenEdgeCheckerHighlight.py   # Coin3D 红球标记
├── OpenEdgeCheckerPanel.py       # 任务面板
├── OpenEdgeCheckerCommands.py    # 命令 + 工具条/菜单注入
├── Resources/icons/OpenEdgeChecker.svg
├── install.cmd                   # 部署到 FreeCAD Mod 目录
└── README.md
```

运行期会在 Mod 目录生成 `__pycache__/` 和 `load_log.txt`（加载排错先看它），两者都不进版本库。

## 已知边界

- 面板是任务面板：**若正在编辑草图，直接点命令会顶掉当前的 Sketcher 编辑面板**。
  建议先在树上选中草图再按快捷键，或编辑前使用。
- 非流形顶点（≥3 条边共用）用暗橙色列出，不会自动修——那是设计意图问题，不是约束能解决的。
- 插件只**报告**不断言「该用 Coincident 还是删线」：断头可能是缝隙，也可能是未标构造的基准线（见项目日志 2026-12-10）。
