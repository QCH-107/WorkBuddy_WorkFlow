---
name: freecad-image-modeler
description: 当用户提供建筑图纸、平面/剖面示意图、带尺寸标注的图片，并要求在 FreeCAD 中建立三维模型时使用。从图片提取尺寸链、标高与分区，生成参数化建模脚本，执行并校验后交付 FCStd、STEP 与轴测/平面/剖面预览。适用于“根据这张图建模”“按标注生成 FreeCAD 模型”等请求。
agent_created: true
---

# FreeCAD 图片转参数化建模

将带标注的图片转换为可编辑的 FreeCAD 概念模型。核心原则：**先提取参数表，再生成脚本，最后校验与预览**；不要凭视觉猜测尺寸。

## 何时使用

- 用户提供图片/截图/图纸，要求建立 FreeCAD 三维模型
- 用户给出尺寸标注、标高、房间名称，要求按图建模
- 需要把概念图纸转成可继续深化的参数化概念模型

## 标准流程

1. **读取图片**：放大关键区域，逐项抄录尺寸链、标高、排数/排距、房间名称、轴线关系。分辨率不足时先裁剪放大再识别，不要猜测。
2. **建立参数表**：把提取结果写成结构化参数（`references/workflow.md` 给出建筑类图纸的提取清单与坐标约定）。
3. **生成建模脚本**：复制 `assets/model_template.py`，填入参数与几何。使用模板提供的 `group/box/feature/wire/ramp/row_top` 等辅助函数，按 00–08 分组组织对象。
4. **执行脚本**：调用 `scripts/run_build.py <脚本路径>`。该脚本自动把文件复制到纯 ASCII 临时路径后执行，规避部分 FreeCAD 版本中文路径崩溃问题。
5. **校验模型**：调用 `scripts/verify_model.py <FCStd路径>`。必须确认无效对象数为 0，并记录包围盒与体积。
6. **导出预览**：调用 `scripts/export_previews.py <FCStd路径> <输出目录>`，得到轴测、平面、剖面三张 PNG。
7. **交付**：用文件展示工具呈现 FCStd、三张预览、STEP 与脚本；文字总结关键参数、校验结果与未深化的预留项。

## 两种执行通道

- **MCP 通道（优先）**：若 FreeCAD MCP 已启用，可用 `create_document`、`execute_code`、`get_view` 在 GUI 中直接建模与截图。适合交互式微调。
- **脚本通道（保底）**：MCP 不可用时用 `freecadcmd` + Part 模块，稳定、可复现、无需 GUI。建筑/室内这类大批量规则几何优先用脚本通道，MCP 只用于查看与局部修改。

环境约定：FreeCAD 路径通过环境变量 `FREECAD_HOME` / `FREECAD_EXE` / `FREECADCMD` 提供；MCP 配置见 `references/pitfalls.md`。

## 关键规则

- 单位统一为 **米**；脚本内用 `Vector(x, y, z)`，长宽高对应 `Length/Width/Height = X/Y/Z`。
- 坐标约定写进脚本注释：X 横向、Y 纵深、Z 标高；明确前端/后端方向，避免与图纸上下颠倒。
- 每个对象必须有中文 `Label`；分组用 `App::DocumentObjectGroup`，便于用户在 GUI 中开关显示。
- 预留/未深化内容（结构转换层、未来连接体块、视线示意）单独成组，用半透明表示，并在交付说明中标注“待深化”。
- 重复几何用 `Part.makeCompound` 合并；需要外部单独修改的零件保持为独立 Part。
- 交付前必须跑校验；预览图首张可能空白，导出脚本已内置预热渲染，不要自行省略。
- 概念模型不等于施工图：视线、消防疏散、结构轴线需在交付说明中明确标注未校核。

## 资源

- `assets/model_template.py` — 建模脚本骨架（辅助函数、分组、参数表、保存/导出/统计）
- `references/workflow.md` — 图片参数提取清单、坐标与命名约定、几何构建模式
- `references/pitfalls.md` — FreeCAD 环境踩坑、MCP 配置与启用步骤
- `scripts/run_build.py` — 安全执行建模脚本（ASCII 路径包装）
- `scripts/verify_model.py` — 几何有效性校验与统计
- `scripts/export_previews.py` + `assets/export_previews.FCMacro` — 三视图预览导出
