# MetahumanSKMFix

UE 5.x（MetaHuman）+ Blender 服装骨骼网格体（SKM）**权重撕裂**与**骨架不兼容 / 未融合骨骼**两类问题的经验包与可复用脚本。

## 目录

```
MetahumanSKMFix/
├─ SKILL.md                    # 给 AI 专家/助手的执行入口（触发词、决策树、硬规则、文件导航）
├─ README.md
├─ docs/
│  ├─ 01_权重修复_腋下撕裂.md
│  ├─ 02_骨架不兼容与未融合骨骼.md
│  ├─ 03_速查表_排错与操作.md
│  └─ 04_删骨固化流程_SOP.md              # 固化流程 P-SKM-PURGE-EXTRA-BONES v1.0（含脚本全文快照）
├─ scripts/
│  ├─ blender_fix_armpit_weights.py      # Blender 4.2 后台: 修复已缝合服装腋下权重撕裂
│  ├─ blender_verify_weight_fix.py       # 修复前后结构/权重质量校验
│  ├─ blender_export_fbx_no_leafbones.py # 导出与 MetaHuman 骨架匹配的无末端骨 FBX
│  ├─ ue_fix_unfused_bones.py            # UE Python: 原地剔除网格多余骨骼(不重导, 不写原生骨架)
│  └─ run_ue_fix_unfused_bones.bat       # 关 UE 后命令行运行上述脚本
└─ references/
   ├─ UE-Blender-MetaHuman骨骼桥接插件_调研报告.md
   └─ UE-Blender服装权重桥接_通道A详解与Reimport报错排查.md
```

## 两类问题一句话

1. **权重撕裂**：已缝合版片在缝边有重复顶点，权重不一致 + 腋下短边权重从 0 跳到 1（"权重悬崖"）→ 抬臂就裂。处理：0.1mm 焊接图 + 种子测地膨胀补丁 + 图拉普拉斯调和插值 + 强制缝一致 + prune/top-8/归一。
2. **骨架不兼容 / 未融合骨骼**：FBX 带 Blender 的 `*_end` 末端骨 + 空物体节点被当根骨（`Bones digested - 566` vs 骨架 342）→ 旧 FBX 管线合并失败后把多余骨塞进内存骨架 → 保存 SKM 时 AssetCheck 报"不兼容的骨架"，之后每次打开刷几百条 `LoadErrors … is missing bones`。处理：优选正确 FBX 重导；蒙皮已正确时用 `USkeletonModifier` 原地剔除多余骨并清骨架内存脏标记。

## 快速开始

```bash
# 1) 权重修复
"D:/blender/blender-4.2.22-windows-x64/blender.exe" -b --factory-startup \
  -P scripts/blender_fix_armpit_weights.py -- in.blend out.blend mesh=<网格对象名> arm=root band=0.05 maxinf=8
# 2) 校验
"D:/blender/blender-4.2.22-windows-x64/blender.exe" -b --factory-startup \
  -P scripts/blender_verify_weight_fix.py -- in.blend out.blend mesh=<网格对象名> arm=root
# 3) 无末端骨 FBX 导出
"D:/blender/blender-4.2.22-windows-x64/blender.exe" -b --factory-startup \
  -P scripts/blender_export_fbx_no_leafbones.py -- fixed.blend out.fbx mesh=<网格对象名> arm=root
# 4) UE 原地剔除多余骨骼（固化流程 P-SKM-PURGE-EXTRA-BONES，SOP 见 docs/04）
#    先改 scripts/ue_fix_unfused_bones.py 顶部 CONFIG（MESH_PATH / NODE_BONE_CANDIDATES 等）
#    干跑: DRY_RUN = True → Output Log: py "<本目录>/scripts/ue_fix_unfused_bones.py"（只做到 S2 打印计划）
#    真跑: DRY_RUN = False → 同上（或关编辑器跑 scripts/run_ue_fix_unfused_bones.bat）
```

## 适用范围与注意

- 脚本默认对象名/路径/腋下盒参数来自 2026-12-17 的西装实例（`SKM_BusinessSuit` / 原 `SKM_衣服包裹完成`、对象 scale 0.01、`root` 骨架 341 骨+root），迁移到其他服装/体型请按 docs 说明改参数并先备份。
- 绝不保存/改写 `metahuman_base_skel` 等共享原生骨架；验收时核对它的磁盘 mtime。
- 首次实践记录：`D:\冬眠期计划\练习\练习23数字人\服装\衣服\衣服权重修复.blend` 与 `D:\blender\_weightpaint_work\suit_armpit\`（诊断脚本 diag_*.py、metrics.py 等仍在工作目录）。
