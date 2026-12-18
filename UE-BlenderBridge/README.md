# UE-BlenderBridge

UE 与 Blender 之间的资产桥接经验大类（MetaHuman 骨架 / 蒙皮权重 / 服装 SKM / 导入导出管线）。

## 子目录

| 目录 | 内容 |
|---|---|
| [`MetahumanSKMFix/`](MetahumanSKMFix/README.md) | MetaHuman 服装 SKM 的权重撕裂修复（Blender 调和插值）与骨架不兼容 / 未融合骨骼修复（FBX 导出参数 + UE `USkeletonModifier` 原地剔骨）；含 SKILL.md、docs、scripts、references |

> 后续可继续在此大类下追加子目录（如骨架重定向、动画重采样、其他服装部件的权重工具），每个子目录遵循同构：`SKILL.md` + `README.md` + `docs/` + `scripts/` + `references/`。

> 另见仓库兄弟目录 [`UE_Blender_Bridge/`](../UE_Blender_Bridge/README.md)：其子包 `FBX_Transporter` 收录 2026-12-18「Blender 改权重后自动回导 UE 原 SKM 覆盖权重」（旧 FBX 管线自动化 + 逐顶点核验）。
