---
name: ue-blender-metahuman-skm-fix
description: 处理 UE 5.x（MetaHuman）与 Blender 之间服装 SKM 的权重/骨架问题。适用于：UE 报「此骨骼网格体资产拥有一个不兼容的骨架"metahuman_base_skel"」、打开/重建 SKM 时刷几百条 LoadErrors「is missing bones…Please save the Skeleton!」、Reimport/导入弹「骨骼合并失败 / 未能合并骨骼」、FBX 重导后权重正常但骨架不兼容、以及 Blender 里已缝合服装抬臂/摆姿势腋下撕裂缝合线分离（权重不一致 + 权重悬崖）需要自动重算权重。包含：调和插值权重修复脚本、无末端骨 FBX 导出、USkeletonModifier 原地删多余骨固化流程 P-SKM-PURGE-EXTRA-BONES（S0–S6 阶段校验+干跑+回滚，docs/04 含全文代码）与验收清单。
agent_created: true
---

# MetaHuman SKM Fix — UE ↔ Blender 服装骨骼网格体修复

先定性，再动脚本；**任何情况下不得保存/改写 `metahuman_base_skel` 等共享原生骨架**。

## 何时用

- 症状 A（权重）：Blender 中抬臂/摆动后，腋下到肩部撕开、缝线两边分离 10cm+、边被拉长数倍。
- 症状 B（骨架/Reimport）：UE 保存 SKM 时 AssetCheck 报"不兼容的骨架"；每次打开 SKM 有几百条 `LoadErrors … is missing bones`；Reimport 弹「骨骼合并失败」/"未能合并骨骼"；`LogFbx: Bones digested - N` 远大于骨架真实骨数。
- 症状 C：Interchange 导入报 `provided source data 没有内容`（按 `references/…通道A…md` §1 关闭 Interchange）。

## 快速决策

```
是"姿势下布料撕裂/缝口分离"？            → 走流程 A（docs/01）
是"打开报错/保存报不兼容/导入合并失败"？ → 先看 docs/02 §2 日志定位，再选：
   可以整只重导 / 蒙皮还不正确            → 路线 A：无末端骨 FBX 重导（docs/02 §3）
   蒙皮已经正确、不想重导                 → 路线 B：固化流程 P-SKM-PURGE-EXTRA-BONES（docs/04 全文 SOP+代码；原理解释 docs/02 §4）
只是 Interchange 导入失败/坏            → 关 Interchange 回退旧 FBX 管线（docs/03 §3.1）
```

## 流程 A：权重修复（Blender）

1. 备份：`cp -p in.blend in_backup.blend`。
2. 先确认对象：网格对象名（非固定 `SKM_….001`）、骨架对象名、对象 scale（UE 导出常为 0.01，顶点在 cm）。
3. 运行：`scripts/blender_fix_armpit_weights.py -- in.blend out.blend mesh=<obj> arm=root band=0.05 maxinf=8 [bx0= bx1= bz0= bz1= byabs= cliffl1= clifflen=]`。
4. 运行校验：`scripts/blender_verify_weight_fix.py -- in.blend out.blend mesh=<obj> arm=root`，要求：对象/拓扑/坐标不变；全局 sum=1、0 空权重、0 负权；缝重复点不一致=0；改动点影响 ≤8。
5. 姿态测试（抬臂 45°/前摆 55°）：缝点分离 0；边伸长明显回落且 >5cm 伸长边=0；袖子/衣身关键区域骨占比不被稀释。注意姿态矩阵写法与单位（见 docs/01 §5）。

## 流程 B：骨架兼容修复

1. 读日志（`Saved/Logs/<Project>.log`）：`Bones digested - N`、`缺少骨骼名称` 列表、`AssetCheck: Error`；确认骨架文件 mtime 未被改。
2. 路线 A（重导）：`scripts/blender_export_fbx_no_leafbones.py -- fixed.blend out.fbx mesh=<obj> arm=root`（add_leaf_bones=False、只选 Armature+Mesh），校验重导入 FBX 骨数=骨架骨数、骨名相等、权重零差 → UE `Reimport With New File`（Content Type=Skeletal Mesh、Skeleton 明确选 `metahuman_base_skel`、不勾 Update Skeleton Reference Pose）；成功标志 `Bones digested - 342` 且无缺骨/合并提示。
3. 路线 B（原地，固化流程 `P-SKM-PURGE-EXTRA-BONES` v1.0，严格按 `docs/04` 执行）：先备份 SKM + 记骨架 `stat` 基线 → 改 `scripts/ue_fix_unfused_bones.py` 顶部 CONFIG（`MESH_PATH`/`MESH_PATH_ALIASES`/`NODE_BONE_CANDIDATES`/`EXPECT_*`）→ **设 `DRY_RUN=True` 干跑**，日志应 `S2 待删除多余骨骼 = 224`（或半修复态 `= 1`）并止于 `=== DRY RUN END ===` → 改回 `DRY_RUN=False` 真跑（编辑器内 `py "<绝对路径>"` 或关编辑器跑 `run_ue_fix_unfused_bones.bat`）。脚本阶段：S0 定位载入（别名+注册表搜索）→ S1 诊断 → S2 校验构成+计划+存 `root` 本地姿态 → S3 删末端骨 → 节点骨有真实子骨先解除父子 → 删节点骨 → 写回 `root_local` → S4 提交前校验 → S5 直接 commit（SimpleMerge 仅清缓存）+ `EditorAssetSubsystem.set_dirty_flag(orig_skel, False)` → S6 保存 mesh + 复核 342/首骨 root。任一步 `fail()` 即中止、未提交无副作用。
4. 验收：见 `docs/04` §7 清单（`=== DONE ===`、AssetCheck 无 Error、骨架 uasset mtime 不变、日志 `is missing bones` 0 条、`/Game/_tmp_skel_fix` 不存在）。

## 硬规则（血泪）

- FBX 导出 `add_leaf_bones=False`；不导出 Empty 父物体；FBX 骨骼集合 ⊆ 目标骨架。
- 看到「骨骼合并失败 / 未能合并骨骼」弹窗一律**取消**，绝不点"重新生成"。
- `mesh.skeleton` 在 UE Python 里**只读**（无 `set_skeleton`）；不要试图把 mesh 临时指到骨架副本。用"直接 commit + `set_dirty_flag(orig_skel, False)`"。
- `unreal.Vector` 不可迭代，取 `.x/.y/.z`；`unreal.Transform` 有 `.translation/.scale3d`。
- 节点骨若排在 index 0 且挂着 `root`，不能直接删（`FReferenceSkeleton::Remove` 以"唯一根骨"拒绝）；先 `parent_bone('root', 'None')` 解除父子，删完用删除前保存的 `get_bone_transform('root', False)` 写回 `set_bone_transform`。
- 资产被改名时：`load_asset(旧路径)` 返回 None（报"未找到Object"）；改 `MESH_PATH`，或按 `EditorAssetLibrary.list_assets` 搜；RefSkeleton 里的骨名**不随资产改名**。
- Blender 4.2 节点名本地化：按 `node.type` 找 `BSDF_PRINCIPLED`/`OUTPUT_MATERIAL`。
- 姿态测试矩阵必须 `T@R@T(-piv) @ pb.matrix`（漏了 `@ M` 会飞）；坐标先 ×0.01。

## 文件导航

| 路径 | 内容 |
|---|---|
| `docs/01_权重修复_腋下撕裂.md` | 根因两层模型、调和插值算法、参数、前后指标、踩坑、迁移步骤 |
| `docs/02_骨架不兼容与未融合骨骼.md` | 三条报错根因链、路线 A/B、引擎源码级提交行为、中间态兼容、验收清单 |
| `docs/03_速查表_排错与操作.md` | 日志关键字表、导出/导入参数表、命令模板、安全检查 |
| `docs/04_删骨固化流程_SOP.md` | **删骨固化流程 P-SKM-PURGE-EXTRA-BONES v1.0**：流程卡、适用/红线、S0–S6 阶段表与期望日志、状态分支表、验收、回滚、**附录 A 脚本全文快照**、附录 B 执行记录、附录 C 离线桩测试 |
| `scripts/blender_fix_armpit_weights.py` | 权重修复（焊接图/种子/测地补丁/图拉普拉斯 CG/缝一致/top-K/归一） |
| `scripts/blender_verify_weight_fix.py` | 修复前后不变性与权重质量校验 |
| `scripts/blender_export_fbx_no_leafbones.py` | 无末端骨蒙皮 FBX 导出（校验要点见输出骨数） |
| `scripts/ue_fix_unfused_bones.py` | 固化流程脚本 v1.0：CONFIG 集中 + `DRY_RUN` 干跑 + S0–S6 阶段函数（兼容 566/343 两态；只读保护；清 dirty） |
| `scripts/run_ue_fix_unfused_bones.bat` | 关编辑器后的命令行运行器（改 UE/PROJ 两行） |
| `references/UE-Blender-MetaHuman骨骼桥接插件_调研报告.md` | UE-Blender MetaHuman 骨骼桥接调研（v2.0） |
| `references/UE-Blender服装权重桥接_通道A详解与Reimport报错排查.md` | 通道 A 操作、AssetImportData 机制、Interchange 报错排查、§6 本次案例全记录 |
