# ArchAssistant · FreeCAD 建筑助手

面向**建筑方案建模**的 FreeCAD 插件集，全部命令注入官方 **BIM 工作台**（不新建独立工作台）。
实测环境：FreeCAD **1.1.4** / Windows / Python 3.11。

## 功能模块

| 模块 | 命令 | 说明 |
|---|---|---|
| 单线成墙 | `AA_WallWizard` / `AA_WallPreset` | 沿选中线条成墙，支持逐段墙厚 |
| 门窗 | `AA_OpenWindow` | 在墙上开洞并插入窗 |
| 材质 | `AA_AssignMaterial` | 按构件类型批量赋材质与颜色 |
| 导出 | `AA_ExportOBJ` / `AA_ExportFBX` | 带材质导出（FBX 走 Blender） |
| 线脚 | `AA_MoldingWizard` / `AA_MoldingOneClick` | 沿引导线扫掠线脚截面，内置截面库 + 自定义草图 |
| **栏杆** | `AA_RailingWizard` / `AA_RailingOneClick` | 沿引导线生成楼梯栏杆扶手（参数化多道横杆 + 立柱 + 细竖挺） |

## 安装

把整个目录复制到 FreeCAD 的 Mod 目录，重启 FreeCAD：

```
%APPDATA%\FreeCAD\v1-1\Mod\ArchAssistant\
```

启动后切到 **BIM** 工作台，菜单栏会多出「建筑助手」「线脚」「栏杆」三个菜单，工具条同步。

## 栏杆扶手

### 为什么需要它

FreeCAD 1.1 的 BIM 模块没有 `Railing` 命令。最接近的 `Arch_Fence` 是「单元段 + 立柱 + 路径」
阵列：段长固定、一个 Fence 只有一个截面、总高要回截面草图改、输出是 compound。
`Arch_Frame` / `Arch_Pipe` / `Draft_PathArray` 只能「排构件」，做不出参数化多道横杆 + 竖直立柱。
IFC 的 `IfcRailing` 只在旧版导入器里认，没有建模命令。

### 用法

1. 先准备**引导线**：直线、多段线、草图，或楼梯踏板的边；
2. 选中引导线 → BIM → **栏杆 → 栏杆扶手向导**（调参数）或 **一键生成栏杆**（用默认规格）。

### 默认规格（照手绘立面）

```
总高 1100，竖向分带 200 / 700 / 200
横杆 3 道：下 φ80 @200 · 中 φ60 @900 · 扶手 φ80 @1060（顶面 1100）
立柱 60×60，间距 ≤900（沿全长等分）
细竖挺 20×20，间距 80，只夹在中、下两道横杆之间（z 200~900）
```

### 引导线怎么给楼梯

楼梯的「踏面 + 踢面」折线直接喂进去即可，插件会自动处理：

- **坡度处理 = 自动**（默认）：把阶梯折线合并成坡线，横杆成为沿坡度的斜直线（真实栏杆做法），
  立柱仍落在真实踏步面上；
- **坡度处理 = 严格**：横杆逐段贴着折线走，会出现锯齿——只有特殊造型才需要。

一条连续的 U 形引导线（左跑 → 平台 → 右跑）会得到连通的整圈扶手。

### 参数

| 参数 | 默认 | 说明 |
|---|---|---|
| 总高 | 1100 | 从引导线算到扶手顶面 |
| 立柱截面 / 最大间距 | 60 / 900 | 实际按全长等分，间距恒 ≤ 上限 |
| 横杆表 | 3 行 | 名称 / 离地高度 / 宽 / 厚，可增删任意道 |
| 细竖挺 | 开 | 截面 / 间距 / 下界 / 上界；「按横杆自动取上下界」一键对齐 |
| 合并为单一实体 | 开 | 关闭则逐件生成，便于分件赋材质 |

参数会记住，下次打开面板自动恢复。

### 实现要点

- 直线边用「逐段矩形梁 + 转角补块」，**曲线边（圆弧/样条）逐条扫掠**，
  圆弧不会被拉成弦；扫掠失败才退回直梁并在诊断里报数；
- 立柱与细竖挺一律世界竖直，底部落踏步面、顶部沿坡线；
- 横杆基准（坡线）与立柱基准（原始折线）分离，立柱底部只在**水平边**上找最近点；
- 全流程包在 `openTransaction` 里，Ctrl+Z 一次整体回退。

## 文件结构

```
Init.py                         # 插件入口（exec 安全写法）
InitGui.py                      # 命令注册 + BIM 注入
ArchAssistant.py                # 命令表 / 图标映射 / register()
ArchAssistantBimIntegration.py  # 把命令挂进官方 BIM 工作台
ArchAssistantCore.py            # 墙体 / 材质 / 导出核心
ArchAssistantWall.py            # 单线成墙向导
ArchAssistantWindow.py          # 门窗
ArchAssistantExport.py          # OBJ / FBX 导出
ArchAssistantMolding*.py        # 线脚扫掠（核心 / 库 / UI）
ArchAssistantRailing.py         # 栏杆核心（纯几何，无 GUI 依赖）
ArchAssistantRailingUI.py       # 栏杆面板 + 命令
Resources/icons/                # 图标
Resources/Library/Moldings.FCStd# 线脚截面库
tests/test_railing.py           # 栏杆无头回归测试
```

## 测试

```bash
# 无头回归（不需要 GUI）
freecadcmd tests/test_railing.py
```

覆盖：直段 / 楼梯折线 / 多条独立链 / 分件模式 / 自定义横杆 / 非法参数拦截 / 空选择。

## 已知限制

- 栏杆只支持**方截面**构件（矩形梁），圆管扶手尚未支持；
- 阶梯识别依赖「水平边 ≤ 3×竖直边」的比值判断，踏面极长（>3 倍踢面高）的异形楼梯可能识别不到，
  此时请用「严格」模式或手工给坡线；
- 细竖挺按等间距均布，暂不支持按立柱分格对齐。

## 许可

内部项目代码，随仓库分发。
