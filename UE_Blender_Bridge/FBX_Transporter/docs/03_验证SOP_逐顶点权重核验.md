# 03 验证 SOP：逐顶点权重核验（Export → Blender）

目的：证明"UE 资产里的权重 == 用户在 Blender 里编辑后导出的 FBX 权重（按引擎规则归一化/截断后）"，而不是只看顶点数/日志。

## 步骤

1. 在 UE 编辑器内执行 `scripts/ue_export_verify.py`（读同一个 `<OUT_DIR>/todo.json`，例如 `["chest"]`）：
   - `unreal.AssetExportTask()`：`object=load_asset(path)`、`filename=<OUT_DIR>/verify/SKM_<tag>_after.fbx`、`exporter=unreal.SkeletalMeshExporterFBX()`、`automated=True`、`prompt=False`、**`write_empty_files=False`**（否则 0 字节，见 docs/02 C5）。
   - `unreal.Exporter.run_asset_export_task(task)` → True 且 `size>0`。
   - 注意：若上一次 apply 失败未保存，导出的反映的是**内存里**的网格；核验先后顺序：apply 成功保存 → export → Blender 比对。
2. Blender 比对（4.2 实测）：
   ```bash
   "/d/blender/blender-4.2.22-windows-x64/blender.exe" -b --factory-startup \
     -P scripts/verify_ue_export_detail.py -- "<用户编辑FBX>" "<OUT_DIR>/verify/SKM_<tag>_after.fbx" <tag>
   ```
   脚本把 A（用户 FBX：可能含 `*_end` 骨，但权重不含它们）与 B（UE 导出 FBX：341 骨）都被 `bpy.ops.import_scene.fbx` 读入（自动 ×0.01 → 米），输出 `DETAIL_RESULT {...}` 并存 `<OUT_DIR>/verify_detail_<tag>.json`。

## 算法（`verify_ue_export_detail.py`）

1. 两边加载：顶点世界坐标、每顶点 `{顶点组名: 权重}`（仅 >0）。
2. KDTree(A 顶点) → 对每个 B 顶点 `kb.find_range(p_B, 2e-4 m)` 取位置候选（处理重导后楔形拆分/重复顶点：B 可能 1 对多）。
3. 候选打分：`l1(normalize(w_A), w_B)` 最小者（归一化后 L1 对各候选公平；不是简单取最近点，避免接缝处同位置不同 UV 的重顶点被错配）。
4. 对选中的 B 顶点算四档 L1 差：
   - `raw`：`w_A` 原样 vs `w_B`
   - `norm`：`w_A / Σw` vs `w_B`
   - `top12`：`w_A` 取最大 12 后归一 vs `w_B`
   - `top8`：取最大 8 后归一 vs `w_B`（只做"是否被截到 8"的反证）
   同时统计 `A_influences_hist`（每顶点影响数分布）、`A_sum_dev_avg`（平均 |Σw−1|）、`A_groups_not_in_B`、`B_bones_not_in_A_groups`。

## 判读标准（2026-12-18 三套铠甲实测）

| tag | A 顶点 | B 顶点 | matched | raw_ok | **norm_ok** | **top12_ok** | top8_ok | norm_max | top12_max | A_sum_dev_avg | 结论 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| chest | 12971 | 12973 | 12971 | 7421 | **12971** | **12971** | 12238 | 5.97e-5 | 5.97e-5 | 0.068 | 全顶点=归一化后的用户权重（最大 12 影响，无截断） |
| skirt | 29490 | 29490 | 29490 | 19387 | 29000 | **29490** | 21753 | 8.28e-2 | 9.70e-5 | 0.062 | 490 个顶点因 13–14 影响被截到 12 后归一化；`top12_ok` 全中 |
| boots | 19769 | 20273 | 19769 | 17135 | **19769** | **19769** | 17999 | 9.13e-5 | 9.13e-5 | 0.017 | 全顶点=归一化后的用户权重（最大 12 影响，无截断） |

判定：
- `matched == A_nv` 且 `no_candidate == 0`：每个用户 FBX 顶点都在 UE 重导后网格上找到位置匹配（本例最大位置距离 ≤2.1e-7 m）。
- 资产无 >12 影响：`norm_ok == matched` 且 `norm_max` 远小于 1e-4 → 通过。
- 资产有 >12 影响：`top12_ok == matched` 且 `top12_max` < 1e-4 → 通过（并记录多少顶点被截断：`matched - norm_ok_1e-4`）。
- `raw_ok` 大幅偏少、`top8_ok` 偏少都属正常，**不能**作为失败依据；若 `top12_ok < matched` 或 `top12_max > 1e-3` 才是真问题（先查：是否映射错位 → 看 `unmatched`/位置距离；是否导入了旧 FBX → 看 B 的顶点数/时间；是否阈值/骨骼不对 → 看 `B_bones_not_in_A_groups` 是否为空）。
- 补充旁证：`verify_clean_fbx.py`（清洗前后 FBX 零差：`max_weight_delta=0`、`max_vert_delta_m≈2e-7`）、`apply_report_<tag>.json` 的 `postcheck` 全 True、UE 日志 `LogFbx … imported successfully`。

## 证据文件

`references/evidence_20261218/`：`apply_report_all.json`、`verify_detail_chest.json`、`verify_detail_skirt.json`、`verify_detail_boots.json`、`verify_clean_report.json`。
