# UE_Blender_Bridge

UE 与 Blender 之间的 FBX 资产往返搬运经验（UE 5.x + Blender 4.2/5.x，脚本化、可核验）。

> 姊妹目录：仓库内另有一个 [`UE-BlenderBridge/`](../UE-BlenderBridge/README.md)（注意是连字符命名），记录的是较早的 MetaHuman 西服 SKM 案例（腋下权重撕裂修复、骨架不兼容/未融合骨骼原地剔骨）。两者互不依赖；本目录按 `UE_Blender_Bridge/<子包>/` 组织，每个子包同构：`SKILL.md` + `README.md` + `docs/` + `scripts/` + `references/`。

## 子包

| 目录 | 内容 |
|---|---|
| [`FBX_Transporter/`](FBX_Transporter/README.md) | **Blender 改权重后回导 UE 原 SKM 覆盖权重**：关 Interchange 运行时 cvar → 注入挂到 mesh 的 `FbxSkeletalMeshImportData` + `FbxImportUI` + `AssetImportTask(factory=FbxFactory)` 走旧 FBX 管线整只重导 → postcheck 才保存 → UE 导出 FBX + Blender 逐顶点四档权重核验；含 `*_end` 末端骨清洗、GUI 驱动脚本、三套铠甲（胸甲/裙甲/鞋裤）2026-12-18 实测证据 |

> 后续可在本目录下追加子包（如几何/UV 回传、材质槽映射、动画重导等），保持同构。
