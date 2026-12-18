# FBX_Transporter

把 Blender 中改过权重的骨骼网格 FBX 自动回导、覆盖 UE 5.x 既有 SKM（MetaHuman 骨架）的权重数据——走**旧 FBX 管线**的 UE Python 自动化 + Blender 逐顶点核验。

## 目录

```
FBX_Transporter/
├─ SKILL.md                                # AI 执行入口（触发词、决策树、硬规则、文件导航）
├─ README.md
├─ docs/
│  ├─ 01_权重回导_全流程与管线选择.md
│  ├─ 02_排错_坑与引擎行为.md
│  ├─ 03_验证SOP_逐顶点权重核验.md
│  └─ 04_root骨名root_00x与FbxTransporter插件.md   # root_001/root_002 不兼容 + 一键修复插件
├─ scripts/
│  ├─ ue_apply_armor_weights.py            # 主脚本（UE 编辑器内 py 执行）
│  ├─ ue_export_verify.py                  # 重导后从 UE 导出 FBX 供核验
│  ├─ verify_ue_export_detail.py           # Blender: 逐顶点权重四档比对
│  ├─ clean_armor_fbx.py                   # 去 *_end 末端骨 + Armature 改名 root 重导 FBX
│  ├─ verify_rootfix_fbx.py                # 旧/新清洗 FBX 对比（只允许 Armature 名变化）
│  ├─ verify_clean_fbx.py                  # 清洗前后骨/网格/权重零差校验
│  ├─ ue_restore_flags.py                  # 恢复 Interchange 运行时 cvar
│  └─ run_ue.py / ue_ui.py / clip.py       # 通过 Cmd 框把 py 脚本送进运行中的 UE
├─ ue_plugin/
│  └─ FbxTransporter/                      # UE 编辑器插件（纯 Python，免编译）：右键 SKM → 骨骼 → 旧FBX管线一键修复
│     ├─ FbxTransporter.uplugin
│     ├─ README.md
│     └─ Content/Python/{init_unreal.py, fbx_transporter.py}
└─ references/
   ├─ 案例记录_三套铠甲权重回导_20261218.md
   ├─ evidence_20261218/                   # apply_report_all / verify_detail_* / verify_clean_report
   └─ evidence_20261219/                   # root 骨修复 + 插件实测：verify_rootfix / plugin_repair_test / last_report
```

## 一句话原理

Interchange 开启时，legacy `FbxSkeletalMeshImportData` 会被 `ConvertImportData` 强转成 Interchange 数据、重导失败且可能假成功保存；所以先用 UE Python 运行时关掉 `Interchange.FeatureFlags.Import.Enable/FBX`，再把挂到 mesh 下的 `FbxSkeletalMeshImportData`（`FBXICT_ALL` + 3 条来源）+ `FbxImportUI`（锁原骨架、不导材质）塞进 `AssetImportTask(factory=unreal.FbxFactory(), automated=True, replace_existing=True)` 调 `import_asset_tasks`，由 `UFbxFactory::FactoryCreateFile → FReimportManager → UReimportFbxSkeletalMeshFactory::Reimport` 完成整只重导，postcheck 全过才保存。

## 快速开始

```bash
# 0) 先备份原资产
cp -p "<UE>/Content/.../SKM_xxx.uasset" backup_uasset_YYYYMMDD/

# 1) 若 FBX 含 *_end 末端骨：清洗 + 校验（Blender 4.2）
"/d/blender/blender-4.2.22-windows-x64/blender.exe" -b --factory-startup \
  -P scripts/clean_armor_fbx.py -- in.fbx out/SKM_xxx_weights.fbx
"/d/blender/blender-4.2.22-windows-x64/blender.exe" -b --factory-startup \
  -P scripts/verify_clean_fbx.py -- in.fbx out/SKM_xxx_weights.fbx

# 2) 改 scripts/ue_apply_armor_weights.py 顶部 OUT_DIR / ASSETS；写 <OUT_DIR>/todo.json 如 ["chest"]
# 3) UE 已打开时，在 Output Log Cmd 框执行：
py "<本目录绝对路径>/scripts/ue_apply_armor_weights.py"
#    或由脚本代送（UE 窗口句柄/视口坐标可用 UE_HWND / UE_VIEWPORT 覆盖）：
python scripts/run_ue.py "<OUT_DIR>/ue_apply_armor_weights.py" 14

# 4) 核验：导出 → Blender 逐顶点比对
python scripts/run_ue.py "<本目录绝对路径>/scripts/ue_export_verify.py" 8
"/d/blender/blender-4.2.22-windows-x64/blender.exe" -b --factory-startup \
  -P scripts/verify_ue_export_detail.py -- "<用户编辑.fbx>" "<OUT_DIR>/verify/SKM_xxx_after.fbx" <tag>
```

## 适用范围与注意

- 脚本默认值/案例来自 2026-12-18：UE 5.8 工程 `MetaHumanFactory`，`/Game/items/Meshs/服装/铠甲1/{胸甲,裙甲,鞋裤}/SKM_*（带材质）`，骨架 `metahuman_base_skel`（341 骨）。迁到别的资产请改 `OUT_DIR`、`ASSETS`、`TARGETS`。
- 自动化路线是旧管线**整只重导**（ContentType=All），不是 `Skinning and Weights Only`；顶点数可能漂移（本例：胸甲 12971→12973、裙甲 29490→29490、鞋裤 19769→20273），三角面不变；权重经归一化/12 影响截断后与用户 FBX 逐顶点一致。
- 只动内存 cvar，不改工程 Config；脚本全成功后会恢复，也可用 `ue_restore_flags.py` 兜底。
- 若业务要求几何/顶点数 1:1 不变，只能手工 GUI Reimport 选择 `Skinning and Weights Only`（见 `docs/01 §7`）。
