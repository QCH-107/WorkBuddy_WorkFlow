# BetterOBJExporter

FreeCAD 增强 OBJ 导出器：**逐个对象、按颜色赋材质**，输出 OBJ + MTL。

Per-object OBJ exporter with materials derived from each object's display color — appears in the
export dialog right below the built-in OBJ entry.

![导出对话框](assets/export-dialog-entry.png)

## 特性

- 在「文件 → 导出」的文件类型列表里，紧跟 `Wavefront OBJ - Arch module (*.obj)` 下一栏
  （条目名 `Wavefront OBJ - betterOBJExporter (*.obj)`）
- **按 `ShapeColor` 归并材质**，颜色 → 材质名的映射可在「材质表」里改
- **按组覆盖材质**：同一颜色在不同组件组里可拆成不同材质槽（外观不变），
  典型用途——楼梯桁架不并进「围护墙」材质
- 每个对象单独 `tessellate`，顶点按 3 位小数去重，索引全局连续
- 导出前可调：细分精度、单位缩放（mm/cm/m）、仅导出可见对象、顶点去重、排序输出
- 标准 OBJ + MTL：`mtllib / newmtl / Ka / Kd / Ks / Ns / d / illum / usemtl / o / f`

## 安装

1. 把整个 `BetterOBJExporter` 目录复制到 FreeCAD 用户 Mod 目录：
   - Windows：`%APPDATA%\FreeCAD\v1-1\Mod\`（`v1-1` 随 FreeCAD 版本变）
   - Linux：`~/.local/share/FreeCAD/Mod/`
   - macOS：`~/Library/Application Support/FreeCAD/Mod/`
2. 重启 FreeCAD。
3. 验证：`文件 → 导出` 的文件类型里能看到 `Wavefront OBJ - betterOBJExporter (*.obj)`；
   工作台下拉框里多出 `betterOBJExporter`。

> 目录结构里的 `betterOBJExporter/betterOBJExporter/` 同名子目录**不要删**，
> FreeCAD 启动期会对它做 DLL 搜索路径注册，缺了整个插件会加载失败。

## 使用

两条入口，效果一致：

- **导出格式**：选中对象（不选则整份文档）→ `文件 → 导出` → 文件类型选
  `Wavefront OBJ - betterOBJExporter (*.obj)` → 填文件名 → 选项面板 → 导出 → 统计表
- **工作台命令**：切到 `betterOBJExporter` 工作台，工具栏「导出带材质 OBJ…」

其它命令：

| 命令 | 作用 |
|---|---|
| 材质表… | 颜色 ↔ 材质名、按组覆盖，保存后写入用户表，下次导出生效 |
| 恢复默认导出选项 | 清掉记住的导出参数 |

## 材质表

内置表：`materials.json`。用户改动写入：
`%APPDATA%\FreeCAD\v1-1\betterOBJExporter_materials.json`（优先于内置表）。

```json
{
  "materials": [
    {"rgb": [0.871, 0.839, 0.769], "name": "RakeDeck", "cn": "看台踏板", "ks": 0.05, "ns": 8.0, "illum": 2}
  ],
  "group_overrides": [
    {"group": "StairLanding", "rgb": [0.678, 0.71, 0.741], "name": "StairTruss", "cn": "楼梯桁架/支柱"},
    {"group": "Rake", "rgb": [0.678, 0.71, 0.741], "name": "RakeTruss", "cn": "看台桁架", "enabled": false}
  ]
}
```

- `rgb` 与对象 `ShapeColor` 按 3 位小数精确匹配；未登记的颜色自动生成 `Mat_RRGGBB`
- `group_overrides` 只在对象属于该组时生效；`"enabled": false` 是预置但暂不启用的开关

## 已知边界

- 会跳过无几何对象（草图、基准、空 Body、体积为 0）
- `PartDesign::Body` 保留、其 `Pad/Pocket` 跳过，几何只算一份
- `App::Link` 目前跳过（避免与源对象重复导出）
- 无 GUI 环境下 `ViewObject` 不可用，颜色需通过参数传入

## 环境

实测：FreeCAD 1.1.4 / Windows / Python 3.11。理论兼容 FreeCAD 1.0+。

## 许可

LGPL-2.1-or-later，见 `LICENSE`。
