---
name: fbx-transporter
description: 把 Blender 里改过权重、再导出的服装/铠甲骨骼网格 FBX，自动回导覆盖 UE 5.x 既有 SKM 资产的权重数据（MetaHuman 骨架）。适用于：用户说"我在 Blender 改完权重导出 FBX 了，帮我导回 UE 覆盖原 SKM"；Reimport 报 LogInterchangeEngine「使用所选的管线选项，提供的源数据中没有要导入的内容」；导入走 Interchange 后 ImportData 被换成 InterchangeAssetImportData 而几何/权重没变；想自动化「Skinning and Weights Only」却只能手工点对话框；旧 FBX 重导报「骨骼合并失败 / 未能合并骨骼 / 不兼容的骨架」；打开/保存 SKM 报 LoadErrors「missing bones … root_002 / Please save the Skeleton」或 AssetCheck「不兼容的骨架」（源 FBX 的 Armature 对象名被 Blender 改成 root.001/root.002，UE 生成 root_001/root_002 根骨）；需要把旧 FBX 管线修复做成一键菜单插件（ue_plugin/FbxTransporter）；AssetExportTask 导出 FBX 为 0 字节；需要逐顶点证明 UE 里的权重=用户编辑版。含：关 Interchange 开关 + 注入 FbxSkeletalMeshImportData/FbxImportUI 走 UFbxFactory 旧管线的全套 UE Python 脚本、FBX 去 *_end 末端骨清洗、Export→Blender KDTree 逐顶点权重核验。
---

# FBX_Transporter — Blender 改权重后回导 UE 原 SKM 覆盖权重

先备份、再定性、再跑脚本。**绝不改写共享骨架 `metahuman_base_skel`；postcheck 不通过绝不保存。**

## 何时用

- 用户把 UE 导出的 SKM FBX 拿去 Blender 改权重后重新导出，要求"导回 UE 覆盖原网格体权重"。
- UE 里 Reimport / Import 时 `LogInterchangeEngine: Error … 使用所选的管线选项，提供的源数据中没有要导入的内容`。
- 资产 `asset_import_data` 变成 `InterchangeAssetImportData`（3 条同路径来源）而网格没更新，或保存后担心资产已被写坏。
- 需要无人值守（Python/命令行）完成回导，而不是手点 Reimport 对话框。

## 快速决策

```
先看资产 asset_import_data 是什么类型、顶点数/Skeleton/LOD 是否正常（ue_probe 或 apply 脚本 precheck）
├─ FBX 里骨骼数 > 目标骨架骨数（含 *_end 或空节点骨）
│     → 先用 scripts/clean_armor_fbx.py 去末端骨，verify_clean_fbx.py 验证零差，再往下
├─ 保存 SKM 报 AssetCheck「不兼容的骨架」/ 日志 missing bones root_002 / 合并骨骼失败
│     → 查 SKM 首骨（SkeletonModifier.get_all_bone_names()[0]）：是 root_001/root_002 而骨架是 root
│       → 源 FBX 的 Armature 对象名带 .00x；先 clean_armor_fbx.py（已内置改名为 root）重导 FBX
│       → 再在 UE 右键该 SKM → 骨骼 → 「旧FBX管线一键修复」（ue_plugin/FbxTransporter，见 docs/04）
├─ 只是想在 UE 里做一次"只换权重不动几何"的手工重导（顶点数 1:1 敏感）
│     → 关 Interchange 后右键 Reimport With New File → Content Type = Skinning and Weights Only
│       （自动化做不到这个选项，原因见 docs/01 §3；脚本走的是旧管线"整只重导"）
└─ 自动化/批处理/要有审计证据
      → 用 scripts/ue_apply_armor_weights.py（docs/01 全流程）
         → 结束后必须跑 scripts/ue_export_verify.py + verify_ue_export_detail.py 核验（docs/03）
```

## 全流程（TL;DR）

1. **备份**原 `.uasset`：`cp -p <asset>.uasset backup_uasset_YYYYMMDD/`；记大小 / mtime。
2. **FBX 清洗**（若含 `*_end` 末端骨）：
   `blender -b --factory-startup -P scripts/clean_armor_fbx.py -- <in.fbx> out/SKM_<tag>_weights.fbx`；再跑 `verify_clean_fbx.py` 核对骨数/顺序/坐标/权重零差。
3. **配脚本**：改 `ue_apply_armor_weights.py` 顶部 `OUT_DIR` 与 `ASSETS`（tag→asset_path/dest_path/dest_name/fbx/expect_verts，可选 `zero_thresholds`、`verts_tolerance`）；写 `todo.json`，如 `["chest"]`。
4. **在运行中的 UE 编辑器里执行**：Output Log 底部 Cmd 框 `py "<绝对路径>/ue_apply_armor_weights.py"`；或用 `scripts/run_ue.py` 把命令粘进 Cmd 框。
   脚本自己：关 Interchange 两个运行时 cvar → `new_object(FbxSkeletalMeshImportData, outer=mesh)` + 3 条文件名 → `FbxImportUI` → `AssetImportTask(factory=unreal.FbxFactory(), automated=True, replace_existing=True)` → `import_asset_tasks` → postcheck → `save_loaded_asset` → 恢复 cvar。
5. **看报告** `apply_report_<tag>.json`：`postcheck` 必须 `verts_ok/lod_ok/skel_ok/mats_ok/import_data_ok` 全 True 且 `save ok=True`；否则不保存、按 `docs/02` 排错、必要时回滚备份。
6. **核验权重**：`ue_export_verify.py`（用同一个 `todo.json`）从 UE 导出 FBX 到 `verify/` → Blender 跑
   `verify_ue_export_detail.py -- <用户编辑FBX> verify/SKM_<tag>_after.fbx <tag>` → 看 `norm_ok_1e-4`（无截断）/`top12_ok_1e-4`（有截断）是否等于顶点数。

## 硬规则（血泪）

- **必须关 Interchange**（`Interchange.FeatureFlags.Import.Enable 0` 且 `...Import.FBX 0`）。只要它开着，`InterchangeFbxAssetImportDataConverter::ConvertImportData` 就把 Fbx ImportData 强转成 `InterchangeAssetImportData`，重导被交给 Interchange 处理器并报"没有内容"，`import_asset_tasks` 仍返回成功路径（ExistingObject），**极易误判成功并 save 出坏资产**。两个 cvar 都是 `ECVF_Default` 运行时开关，只改内存，别写 Config；脚本结束（全成功时）恢复。
- **导入数据对象必须挂在 mesh 下**：`unreal.new_object(unreal.FbxSkeletalMeshImportData, outer=mesh)`；直接 `unreal.FbxSkeletalMeshImportData()` 的 outer 是 Transient 包，不能随资产保存。
- `postcheck` 必须检查 `asset_import_data` 类变成 `FbxSkeletalMeshImportData`；只查顶点/LOD/骨骼/材质会放过"ImportData 被换掉但网格没动"的假成功。
- 自动化重导内容类型恒为 `FBXICT_ALL`：`LastImportContentType` 不是 Python 可见属性（`set_editor_property("last_import_content_type", …)` 报 Failed to find property），`UFbxFactory::FactoryCreateFile` 调 `Reimport` 时 `SourceFileIndex=INDEX_NONE`，旧重导代码于是取 `LastImportContentType`（默认 All）。`Skinning and Weights Only` 只能手工 GUI 选。
- **回导后必须核对 SKM 的首骨名 == `root`**（不能只看骨数 342 / 顶点数 / 权重）：Blender 导出的 FBX 若 Armature 对象名是 `root.001`/`root.002`，UE 旧 FBX 导入器会生成 `root_001`/`root_002` 根骨 → 与 `metahuman_base_skel` 不兼容，保存 SKM 报 AssetCheck「不兼容的骨架」、打开报 `missing bones … root_002 / Please save the Skeleton!`。`clean_armor_fbx.py` 已强制 `arm.name = arm.data.name = "root"`（docs/04）。
- 看到「骨骼合并失败…是否要从此网格体重新生成骨骼？」弹窗一律点 **否**（重建骨骼会让该骨架所有动画失效）；看到「Please save the Skeleton!」不要保存骨架；共享骨架脏标记用 `set_dirty_flag(skel, False)` 清掉。
- **别把零阈值当普适**：胸甲/裙甲 `threshold_* = 0` 时顶点数才贴近原值（12973/29490）；鞋裤 `ImportNormals` 无论阈值都会把硬边拆成 20273。改完先看 `verts_after`，`verts_tolerance` 按资产给。
- `AssetExportTask` 导出 FBX：**`write_empty_files` 必须 False**（FBX 导出器绕开 `FBufferArchive` 直写文件，Buffer 为空时 True 会用 0 字节覆盖成品）；`replace_existing` 属性不存在，设置会抛异常。
- 核验比权重时**必须先归一化 / 截 top-12 再比**：用户 FBX 每顶点权重和常不等于 1（本例平均偏差 0.017~0.068），UE `ProcessImportMeshInfluences` 会归一化并截到 **12** 影响（不是 8）；直接 raw 比会看到 0.9+ 的假差。
- 失败运行不要 `save`；若上一次坏运行已经 save 过，先 `cp backup_uasset_YYYYMMDD/<asset>.uasset` 回滚；编辑器内存里仍是脏状态，但下次成功导入+保存会覆盖磁盘。

## 文件导航

| 路径 | 内容 |
|---|---|
| `docs/01_权重回导_全流程与管线选择.md` | 引擎源码级链路（AssetTools→FbxFactory→FReimportManager→ReimportFbxSkeletalMeshFactory→ConvertImportData）、为何拿不到 SkinningOnly、脚本 8 步与参数表、顶点漂移预期 |
| `docs/02_排错_坑与引擎行为.md` | 症状→根因→处置速查：Interchange 报错/假成功保存、new_object outer、属性不可写、脚本自身 bug、顶点漂移实测、材质导入槽名、12 影响上限、导出 0 字节、cvar 恢复 |
| `docs/03_验证SOP_逐顶点权重核验.md` | Export→Blender KDTree 候选匹配算法、四档 diff 判读标准、三套实测结果、失败排查 |
| `scripts/ue_apply_armor_weights.py` | **主脚本**：UE 内 `py` 执行，读 `todo.json`，关 cvar→注入 ImportData/UI→import task→postcheck→save→恢复 cvar |
| `scripts/ue_export_verify.py` | UE 内导出重导后 FBX 到 `verify/`（`write_empty_files=False`） |
| `scripts/verify_ue_export_detail.py` | Blender 侧逐顶点权重核验（raw / normalized / top12 / top8 四档） |
| `scripts/clean_armor_fbx.py` + `verify_clean_fbx.py` | 去 `*_end` 末端骨重导 FBX 并验证骨/网格/权重零差 |
| `scripts/ue_restore_flags.py` | 兜底把 Interchange 两个 cvar 恢复为开 |
| `scripts/run_ue.py` + `ue_ui.py` + `clip.py` | ctypes 驱动运行中的 UE 编辑器：置前、点视口、`~` 聚焦 Cmd 框、剪贴板粘贴 `py "…"` 回车（`UE_HWND`/`UE_VIEWPORT` 可用环境变量覆盖） |
| `docs/04_root骨名root_00x与FbxTransporter插件.md` | 根骨 `root_001/root_002` 不兼容（LoadErrors missing bones / AssetCheck 不兼容骨架 / 合并骨骼失败）根因与修复；FbxTransporter 插件设计、菜单挂载方式、实测数据 |
| `ue_plugin/FbxTransporter/` | **UE 编辑器插件（纯 Python 内容插件，免编译）**：右键 SkeletalMesh → 骨骼 → 旧FBX管线一键修复。`Content/Python/fbx_transporter.py`（repair_asset/repair_assets/register_menu/repair_from_menu）、`init_unreal.py`（启动自动注册）、`FbxTransporter.uplugin`、`README.md` |
| `scripts/verify_rootfix_fbx.py` | Blender 侧对比旧/新清洗 FBX：只允许 Armature 名变化，骨/顶点/权重/面/材质零差 |
| `references/案例记录_三套铠甲权重回导_20261218.md` | 2026-12-18 MetaHumanFactory 铠甲1（胸甲/裙甲/鞋裤）完整案例与数据 |
| `references/evidence_20261218/` | 该案例的 `apply_report_all.json`、`verify_detail_*.json`、`verify_clean_report.json` |
| `references/evidence_20261219/` | root 骨修复与插件实测证据：`verify_rootfix_report.json`、`plugin_repair_test.json`、`last_report.json`、`menu_reg_test.json` |
