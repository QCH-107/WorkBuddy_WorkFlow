# FreeCADToolKit

WorkBuddy 操作 FreeCAD 的通用工作流工具包：给一张带尺寸标注的图纸，按固定流程生成参数化概念模型，并完成几何校验与三视图预览。

## 组成

```text
FreeCADToolKit/
├── SKILL.md                        # WorkBuddy Skill：图片 → FreeCAD 模型标准流程
├── assets/
│   ├── model_template.py           # 参数化建模脚本模板
│   └── export_previews.FCMacro     # GUI 预览导出宏
├── references/
│   ├── workflow.md                 # 参数提取清单、坐标约定、几何构建模式
│   └── pitfalls.md                 # 环境踩坑、MCP 配置与启用步骤
├── scripts/
│   ├── run_build.py                # 安全执行建模脚本（ASCII 路径包装）
│   ├── verify_model.py             # 几何有效性校验与统计
│   └── export_previews.py          # 轴测/平面/剖面预览导出
└── mcp-config.example.json         # MCP 客户端配置模板（占位符）
```

## 快速开始

1. 安装 FreeCAD，并确保 `freecad` / `freecadcmd` 可用，或设置环境变量 `FREECAD_EXE` / `FREECADCMD` 指向可执行文件。
2. 将 `SKILL.md` 及子目录安装为 WorkBuddy 用户级 Skill（目录名建议 `freecad-image-modeler`）。
3. 需要交互式操作时，按 `references/pitfalls.md` 配置 MCP 桥接器并在 FreeCAD 中开启 RPC 服务；修改配置后需在 WorkBuddy 中信任该 MCP。
4. 使用时直接给 WorkBuddy 发图纸并要求建模。Skill 会按“提取参数 → 生成脚本 → 执行 → 校验 → 预览 → 交付”执行。

## 设计原则

- 单位统一为米；先抄图上的尺寸链和标高，再写参数表。
- 重复几何用 `Part.makeCompound` 合并；需要单独修改的零件保持独立 Part。
- 未确定的结构、预留体块、视线示意单独分组并用半透明表示。
- 交付前必须做几何有效性校验，并明确标注“概念模型，非施工图”。

## 脱敏说明

本仓库只包含自建工作流文件，不含第三方插件源码。配置模板中的路径、命令、账号、令牌均为占位符，请按本机环境填写。
