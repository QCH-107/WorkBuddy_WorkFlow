# 04 · 固化流程 P-SKM-PURGE-EXTRA-BONES：MetaHuman SKM 原地剔除多余骨骼

> 流程编号 `P-SKM-PURGE-EXTRA-BONES` · 版本 `v1.0` · 首次实践 2026-12-17（UE 5.8 + `MetaHumanFactory`，资产 `SKM_BusinessSuit`，原名 `SKM_衣服包裹完成`）
> 配套脚本：`scripts/ue_fix_unfused_bones.py`（**附录 A 为该脚本全文快照**，改脚本请同步附录）· 命令行入口：`scripts/run_ue_fix_unfused_bones.bat`
> 一句话定位：**蒙皮已正确、不想重导**时，只从 SKM 自身的 `RefSkeleton` 精确删掉不属于 `metahuman_base_skel` 的多余骨（Blender `*_end` 末端骨 + 被旧 FBX 管线当骨骼的空物体节点骨），并保证共享骨架磁盘文件一字节不写。

---

## 0. 流程卡

| 项 | 内容 |
|---|---|
| 触发信号 | 保存 SKM 报 `此骨骼网格体资产拥有一个不兼容的骨架"…/metahuman_base_skel"`；每次打开刷几百条 `LoadErrors … is missing bones … They will be added now. Please save the Skeleton!`；`LogFbx: Bones digested - 566` 而骨架真实 342 骨 |
| 入口条件 | ① 网格顶点/权重/材质**已正确**，用户明确不重导；② `mesh.skeleton` 引用的是合法 MetaHuman 骨架（如 `/MetaHumanCharacter/Female/Medium/NormalWeight/Body/metahuman_base_skel`）；③ 当前 RefSkeleton 构成属于已知坏态（566 或 343 骨） |
| 输入 | 资产路径（含改名别名）、骨架目标骨数 `EXPECT_TOTAL=342`、首骨 `root`、多余骨定义（`_end` + 节点骨候选名） |
| 输出 | 原地保存后的 SKM（RefSkeleton = 342 骨，首骨 `root`）；共享骨架磁盘文件未写；临时目录 `/Game/_tmp_skel_fix` 不存在 |
| 影响面 | 仅该 `SkeletalMesh` 资产文件（`RefSkeleton` + 索引重映射 + LOD 重建）；**不**重导 FBX；**不**改顶点/权重/材质；**不**写 `metahuman_base_skel` |
| 回滚 | 提交前失败=资产零改动；保存后异常=用备份 `*.uasset` 覆盖还原（§8） |
| 自动化入口 | UE 内 `py "<绝对路径>/ue_fix_unfused_bones.py"`；或关编辑器跑 `run_ue_fix_unfused_bones.bat` |
| 先干跑 | `DRY_RUN = True` 只做到 S2 打印删除计划，不改不存 |

---

## 1. 适用范围

**必须同时满足**才允许走本流程：

- [ ] 骨架引用本身没错（`mesh.get_editor_property("skeleton")` 就是目标 `metahuman_base_skel`），错的是网格**自带的** `RefSkeleton`；
- [ ] 网格蒙皮权重没问题，重导反而有覆盖风险；
- [ ] 当前骨数属已知坏态：**566**（342 真实 + 223 `*_end` + 1 节点骨）或 **343**（342 真实 + 1 节点骨）；健康态 342 骨脚本会在 S2 直接拒绝（无需修复）。

**不适用，走别的路线**：

| 情况 | 改走 |
|---|---|
| 权重撕裂 / 腋下裂缝 | `docs/01` 流程 A（Blender 调和插值） |
| 愿意重导、蒙皮本来就不对 | `docs/02` §3 路线 A（无末端骨 FBX + Reimport） |
| FBX 导入报「骨骼合并失败 / 未能合并骨骼」弹窗 | 先 **取消** 弹窗（绝不点"重新生成"），核对 FBX 骨名 |
| 报 `不兼容的骨架` 但骨数是别的异常值 / 多根骨 / 节点骨挂着大量真实子骨 | 脚本 S2/S4 会拒绝；**停手**，按 `docs/02` §2 重新定位根因，不要硬改 |

**硬红线（任何阶段都适用）**：

1. 不得保存、另存、覆盖 `metahuman_base_skel.uasset`（插件目录与项目 `Content/MetaHumans` 拷贝都算）。
2. `mesh.skeleton` 是只读的——不要试图"临时把 mesh 指到骨架副本再指回来"（`set_editor_property` 报 read-only，无 `set_skeleton`）。
3. 任一步校验失败一律 `RuntimeError` 中止，**不保存**。
4. 执行前先备份 uasset；先干跑再真跑。

---

## 2. 流程总览

```
S0 定位并载入资产 ──► S1 读 RefSkeleton 诊断 ──► S2 构成校验 + 生成删除计划 + 保存 root 本地姿态
   (只读)                  (只读)                        (只读；DRY_RUN=True 到此结束)
                                                              │
        ┌─────────────────────────────────────────────────────┘
        ▼
S3 删多余骨（只在 modifier 内存副本上）──► S4 删除后提交前校验 ──► S5 commit + 清共享骨架内存脏标记
                                                                         │
                                                                         ▼
                                                       S6 保存 SKM ──► 复核 342 骨 / 首骨 root
```

| 阶段 | 性质 | 日志前缀 | 关键动作 |
|---|---|---|---|
| S0 | 只读 | `S0` | 候选路径 → 资产注册表模糊搜索 → `load_asset` → 读 `skeleton` 引用 |
| S1 | 只读 | `S1` | `SkeletonModifier().set_skeletal_mesh` → 打印骨数/首骨 |
| S2 | 只读 | `S2` | 分类 `_end` 骨 / 节点骨 → 校验保留=342、节点骨=1、末端骨∈{0,223}、首骨 `root` → 保存 `root` 本地姿态 → 打印节点骨父子 |
| S3 | 改内存 | `S3` | 先删全部 `_end` → 节点骨若有真实子骨先 `parent_bone(child, 'None')` → 删节点骨 → `set_bone_transform('root', root_local, False)` 写回 |
| S4 | 只读 | `S4` | 删后骨数=342、无 `_end`/无节点骨、集合==保留集合、首骨 `root` |
| S5 | 写内存+提交 | `S5` | 清遗留 `_tmp_skel_fix` → `commit_skeleton_to_skeletal_mesh()` → `post_edit_change()` → `EditorAssetSubsystem.set_dirty_flag(orig_skel, False)` |
| S6 | 写盘+复核 | `S6` | `save_loaded_asset(mesh, False)` → 新 `SkeletonModifier` 复核 342 骨 → `=== DONE ===` |

---

## 3. 前置条件检查清单（执行前逐条打勾）

1. **日志定性**（UE 开着时日志在 `<项目>/Saved/Logs/<项目>.log`）：
   ```bash
   tail -n 4000 "D:/UE_Projects/MetaHumanFactory/Saved/Logs/MetaHumanFactory.log" | grep -nE "is missing bones|Bones digested|不兼容的骨架|合并骨骼"
   ```
   期望看到：`Bones digested - 566`（或 343 语义等价）、大量 `缺少骨骼名称：…_end`，以及保存时 `AssetCheck: Error … 不兼容的骨架`。
2. **记录原生骨架基线**（验收要对比，必须一字不差）：
   ```bash
   stat -c '%y %s %n' \
     "D:/Epic/UE_5.8/Engine/Plugins/MetaHuman/MetaHumanCharacter/Content/Female/Medium/NormalWeight/Body/metahuman_base_skel.uasset" \
     "D:/UE_Projects/MetaHumanFactory/Content/MetaHumans/Common/Female/Medium/NormalWeight/Body/metahuman_base_skel.uasset"
   ```
   本案例基线：插件 `2026-08-21 01:10 / 102666`，项目拷贝 `2026-12-15 10:50 / 75669`。
3. **备份 SKM**：
   ```bash
   cp -p "<…>/SKM_BusinessSuit.uasset" "<…>/SKM_BusinessSuit.uasset.bak-$(date +%Y%m%d-%H%M%S)"
   ```
4. **确认资产当前路径与改名**：改名后旧路径 `load_asset` 返回 None；把当前路径填 `MESH_PATH`，旧路径放 `MESH_PATH_ALIASES`。**RefSkeleton 里的骨名不随资产改名**，节点骨名仍是旧空物体名（`SKM_衣服包裹完成`）。
5. **确认编辑器加载的项目**就是目标项目（多开时看标题栏/`unreal.SystemLibrary.get_project_directory()`）。
6. **确认当前不是健康态**：若已是 342 骨且无 `_end`，无需执行（打开还报错则属另一类问题，见 `docs/02` §2）。

---

## 4. 参数配置（脚本顶部 `CONFIG` 区，迁移时只改这里）

| 变量 | 本案例值 | 含义 | 何时改 |
|---|---|---|---|
| `DRY_RUN` | `False` | `True` 时只做到 S2 并打印计划，不删、不提交、不保存 | 每次真跑前先设 `True` 跑一遍，再改回 `False` |
| `MESH_PATH` | `/Game/items/Meshs/服装/西服1/SKM_BusinessSuit` | 当前资产对象路径 | 换资产 / 改名后 |
| `MESH_PATH_ALIASES` | `["/Game/items/Meshs/服装/西服1/SKM_衣服包裹完成"]` | 旧路径兜底 | 改名历史 |
| `SEARCH_ROOT` | `/Game/items` | 模糊搜索根 | 资产不在该目录下时 |
| `SEARCH_KEYWORDS` | `["BusinessSuit", "衣服包裹"]` | 模糊匹配资产名关键字 | 资产名不含关键字时 |
| `NODE_BONE_CANDIDATES` | `["SKM_衣服包裹完成", "SKM_BusinessSuit"]` | 节点骨**骨名**候选（必须恰好命中 1 个） | 旧空物体名不同时 |
| `LEAF_SUFFIX` | `"_end"` | Blender Add Leaf Bones 末端骨后缀 | 一般不改 |
| `EXPECT_TOTAL` | `342` | 目标骨架总骨数（`root` + 341 真实骨） | 换骨架/体型时以目标骨架为准 |
| `EXPECT_FIRST` | `"root"` | 删除后骨架首骨名 | 同骨架名而定 |
| `EXPECT_LEAF_COUNTS` | `(0, 223)` | 允许的末端骨数：0=半修复态，223=旧坏态 | 换 FBX 若末端骨数不同才加 |
| `TMP_DIR` | `/Game/_tmp_skel_fix` | 历史遗留临时目录（提交前顺手清理） | 一般不改 |

---

## 5. 分阶段执行步骤

### 5.1 执行命令

- **编辑器内（推荐）**：`Tools → Execute Python Script...` 选 `ue_fix_unfused_bones.py`；或 Output Log 命令行：`py "D:/…/MetahumanSKMFix/scripts/ue_fix_unfused_bones.py"`
- **关编辑器后**：双击 `run_ue_fix_unfused_bones.bat`（先改 bat 顶部 `UE` / `PROJ` 两行）：`UnrealEditor-Cmd.exe <proj>.uproject -run=pythonscript -script="<py>" -unattended -nosplash -nopause`

### 5.2 各阶段期望日志与失败处置

| 阶段 | 期望日志（`[fix_unfused]` 前缀后） | 不符时含义 / 处置 |
|---|---|---|
| S0 | `S0 mesh = /Game/…/SKM_BusinessSuit.SKM_BusinessSuit`、`S0 skeleton = /MetaHumanCharacter/…/metahuman_base_skel.metahuman_base_skel`、`S0 命中资产路径: …` | 资产没加载/路径没对上 → 改 `MESH_PATH`；骨架引用不是目标骨架 → 停手，这是另一类问题 |
| S1 | `S1 当前骨骼数 = 566`（或 343）、`S1 首骨 = SKM_衣服包裹完成` | `set_skeletal_mesh` 失败 → 资产未加载/类型不对；骨数不是 566/343（如 342）→ 到 S2 拒绝，属健康态或异常态 |
| S2 | `S2 待删除多余骨骼 = 224 (末端骨 223 + 节点骨 ['SKM_衣服包裹完成'])`、`S2 计划保留骨骼 = 342`、`S2 root 本地姿态(前) = T(…) S(…)`、`S2 节点骨 … 的父=None 直接子=['root', …]`；干跑末尾 `=== DRY RUN END === … 未改动、未提交、未保存。` | `S2 骨骼构成与预期不符` → 不硬改，回 `docs/02` §2 定位根因；节点骨候选命中 0 或 >1 → 核对 RefSkeleton 里真实骨名填 `NODE_BONE_CANDIDATES` |
| S3 | `S3 删末端骨后骨骼数 = 343`、`S3 解除父子: root 脱离 SKM_衣服包裹完成 -> True`、`S3 root 本地姿态(后) = T(…，与"前"一致)` | 末端骨没删干净 → 中止未提交；root 本地姿态"后"≠"前" → 立即停手排查（S4 之后不应继续） |
| S4 | `S4 删除后骨骼数 = 342, 首骨 = root`、`S4 校验通过: 新 RefSkeleton 与 MetaHuman 骨架骨名集合一致` | 任何 `S4 …` 失败 → `RuntimeError`，资产未提交；按报错回查 S3 动作与 `NODE_BONE_CANDIDATES` |
| S5 | `S5 commit_skeleton_to_skeletal_mesh() = True`、`S5 清除共享骨架内存脏标记: True`、`S5 mesh.skeleton = …（未改变: True）` | `commit 返回 False 或弹窗被取消` → 未保存；若弹了 Merge Options 对话框说明构成不属于兼容分支 → 取消并停手。**`清除…脏标记` 必须为 True**，否则不要保存任何东西直接关编辑器 |
| S6 | `S6 save_loaded_asset(mesh) = True`、`S6 保存后复核: 骨骼数=342 首骨=root skeleton=/MetaHumanCharacter/…/metahuman_base_skel`、`=== DONE ===` | 保存失败 → 资产未落盘，重开编辑器恢复；复核≠342 → 用备份还原 |

> 干跑（`DRY_RUN = True`）期望：S0–S2 全部通过并打印 `待删除多余骨骼 = 224`（旧坏态）或 `= 1`（半修复态），最后 `=== DRY RUN END ===`，**没有** `S3/S4/S5/S6` 行。

---

## 6. 状态判定与分支表

| 当前 RefSkeleton | 首骨 | S2 判定 | 流程动作 |
|---|---|---|---|
| 566 骨 = 342 + 223 `*_end` + 节点骨（挂在 index 0，`root` 之父） | 节点骨 `SKM_衣服包裹完成` | 通过 | S3 删 223 末端骨 → 解除 `root` 父子 → 删节点骨 → 写回 `root` 本地姿态 → commit |
| 343 骨 = 342 + 节点骨（≥1 根 `*_end` 已被清掉） | 节点骨 `SKM_衣服包裹完成` | 通过（末端骨=0 分支） | 跳过末端骨删除，其余同上 |
| 342 骨、首骨 `root` | `root` | 拒绝（`len(kept)==342` 但 `node_bones` 为空 → 节点骨=1 不满足） | 已是健康态，不要再跑；报错另查 |
| 其他（多根骨 / 缺真实骨 / 末端骨数 ≠ 0,223 / 节点骨多个） | 任意 | 拒绝 | 停手，按 `docs/02` §2 重新定性 |

**为什么 `root` 父子要先解除再删节点骨**：节点骨若在 index 0 且还挂着真实子骨 `root`，`FReferenceSkeleton::Remove` 会按"唯一根骨/会破坏层级"拒绝；先 `parent_bone('root', 'None')` 让 `root` 独立成根，再删节点骨。`parent_bone` 会按**全局姿态**重算 `root` 的本地变换 → 所以删前保存 `get_bone_transform('root', False)`，删后原样 `set_bone_transform('root', root_local, False)` 写回，保证 `RefBonePose['root']` 不变。

**为什么 commit 后要 `set_dirty_flag(orig_skel, False)`**：`CommitSkeletonToSkeletalMesh` 的 `PreCommitSkeleton` 对共享骨架走 `SimpleMerge`（所有骨已在骨架中、父链同名）→ 不改 `ReferenceSkeleton/BoneTree`，只 `ClearCacheData()`；但引擎随后仍对骨架做 `Modify()` + `MarkPackageDirty()`（纯内存标志）。不等它被"保存全部/退出保存"带上盘，提交后立即清掉。**若该调用返回 False 或异常，不要保存任何资产，直接关编辑器重开。**

---

## 7. 验收（出口准则，全部满足才算完工）

- [ ] 输出 `=== DONE ===` 与 `S6 保存后复核: 骨骼数=342 首骨=root skeleton=/MetaHumanCharacter/Female/Medium/NormalWeight/Body/metahuman_base_skel`。
- [ ] 日志 `S5 清除共享骨架内存脏标记: True`。
- [ ] 重新 `AssetCheck` 该资产**无 Error**（对比改名保存那次仍报"不兼容的骨架"）。
- [ ] 骨架基线未变（重跑 §3 第 2 条 `stat`，与执行前一致）。
- [ ] 重新打开 SKM：日志 0 条 `is missing bones` / `缺少骨骼名称` / `They will be added now` / `Please save the Skeleton!`。
- [ ] `unreal.EditorAssetLibrary.does_asset_exist("/Game/_tmp_skel_fix")` 为 `False`。
- [ ] 资产内容文件时间更新（保存生效），顶点数/权重与执行前一致（流程本身不动权重）。

---

## 8. 回滚与中止

| 时点 | 状态 | 处置 |
|---|---|---|
| S0–S2 `fail()` | 只读操作，资产零改动 | 按报错改 CONFIG 或转路线 A |
| S3/S4 `fail()` | 只改了 `SkeletonModifier` 内存副本，未提交 | 不保存、关编辑器重开（或重新加载资产）即恢复 |
| S5 `commit` 返回 False / 弹窗取消 | 资产未提交、未保存 | 取消弹窗，不保存，关编辑器重开 |
| S5 commit 成功但清脏标记 False | 内存 mesh 已变、骨架被标脏 | **不要保存任何资产**，直接关编辑器重开，重新走流程并先干跑 |
| S6 保存后复核异常 | 已落盘 | 关编辑器后用备份覆盖还原：`cp -p "<…>.uasset.bak-YYYYMMDD-HHMMSS" "<…>.uasset"`，再打开验证 |
| 任何时点误保存了骨架 | 严重 | 用 UE 引擎/项目里该骨架的原始备份还原，绝不用改过的骨架继续生产 |

---

## 9. 变更记录

| 版本 | 日期 | 变更 |
|---|---|---|
| v1.0 | 2026-12-17 | 首次固化：将一次性修复脚本重构为阶段化流程 S0–S6；CONFIG 集中（干跑 `DRY_RUN`、搜索关键字、`EXPECT_LEAF_COUNTS`）；离线桩测试覆盖 566/343 两态 × 干跑/真跑并通过；全文代码收入附录 A |

## 附录 A：脚本全文快照 —— `scripts/ue_fix_unfused_bones.py`（v1.0）

```python
# -*- coding: utf-8 -*-
"""
流程: P-SKM-PURGE-EXTRA-BONES v1.0  (MetaHuman SKM 原地剔除多余骨骼 / 不重导)
配套文档: docs/04_删骨固化流程_SOP.md （含本文件全文快照与执行记录；改动代码后请同步该附录）

用途: 只从目标骨骼网格体自身的 RefSkeleton 中删除不属于 MetaHuman 骨架的多余骨骼
      (旧态: 223 根 Blender 末端骨 "*_end" + 1 根被当成骨骼的空物体节点 "SKM_衣服包裹完成";
       半修复态: 只剩节点骨 "SKM_衣服包裹完成" 排在首骨)，
      使其重新与 metahuman_base_skel 兼容。
      不重新导入 FBX、不改网格顶点/权重/材质、不写入引擎插件/项目里的共享骨架资产。

运行方式(任选其一):
  1) UE 编辑器已打开: Output Log 命令行输入
       py "<本文件绝对路径>"
  2) UE 菜单 Tools -> Execute Python Script... 选择本文件
  3) 编辑器关闭后运行同目录 run_ue_fix_unfused_bones.bat
     (UnrealEditor-Cmd.exe <proj>.uproject -run=pythonscript -script="<本文件>" -unattended -nosplash)

固化流程(详见 docs/04):
  S0 定位并载入资产 (含改名别名/注册表模糊搜索)
  S1 读取 RefSkeleton 诊断 (骨数/首骨/多余骨/节点骨拓扑)
  S2 构成校验 + 生成删除计划 + 保存 root 本地姿态
     -- DRY_RUN=True 时到此为止，不改动、不提交 (干跑验收用) --
  S3 删除多余骨 (先末端骨；节点骨有真实子骨先解除父子；删后原样写回 root 本地姿态)
  S4 删除后提交前校验 (342 骨 / 首骨 root / 集合等于保留集合)
  S5 提交 + 立即清除共享骨架的内存脏标记 (不落盘骨架)
  S6 保存 SKM + 重新读取复核

迁移到其他服装/项目: 只改下方 CONFIG 区。
"""

import unreal

# =====================================================================
# CONFIG —— 唯一需要按项目修改的区域
# =====================================================================
DRY_RUN = False                 # True: 只做到 S2 诊断并打印计划，不删骨/不提交/不保存

# S0: 资产路径(当前路径优先，改过名就把旧路径放别名里；再不行按 SEARCH_ROOT 模糊搜索)
MESH_PATH = "/Game/items/Meshs/服装/西服1/SKM_BusinessSuit"
MESH_PATH_ALIASES = [
    "/Game/items/Meshs/服装/西服1/SKM_衣服包裹完成",   # 改名前的旧路径
]
SEARCH_ROOT = "/Game/items"
SEARCH_KEYWORDS = ["BusinessSuit", "衣服包裹"]          # 模糊搜索匹配资产名包含的关键字

# S1/S2: 多余骨定义
#   节点骨名 = 旧 FBX 管线把骨骼的 Empty 父物体当成骨骼时的名字。
#   注意: 资产改名不会改 RefSkeleton 内的骨名，这里要写"骨名"而非资产名；列出常见的两种叫法。
NODE_BONE_CANDIDATES = ["SKM_衣服包裹完成", "SKM_BusinessSuit"]
LEAF_SUFFIX = "_end"            # Blender "Add Leaf Bones" 生成的末端骨后缀

# S2/S4: 目标骨架的骨骼构成 (本案例 MetaHuman 骨架 = root + 341 根真实骨)
EXPECT_TOTAL = 342
EXPECT_FIRST = "root"
EXPECT_LEAF_COUNTS = (0, 223)   # 允许的末端骨数量: 0=半修复态; 223=旧坏态
TMP_DIR = "/Game/_tmp_skel_fix"  # 历史遗留临时目录，提交前顺手清理(存在才清)

# =====================================================================
# 以下为流程实现，一般无需修改
# =====================================================================
FLOW = "P-SKM-PURGE-EXTRA-BONES"
_log_lines = []


def info(msg):
    _log_lines.append(msg)
    unreal.log("[fix_unfused] " + msg)


def stage(tag, msg):
    info("%s %s" % (tag, msg))


def fail(msg):
    unreal.log_error("[fix_unfused] FAILED: " + msg)
    unreal.log_error("[fix_unfused] 已中止，资产未提交任何改动。")
    raise RuntimeError("[fix_unfused] " + msg)


def fmt3(v):
    """unreal.Vector 不可迭代，按 x/y/z 取分量。"""
    try:
        return (round(v.x, 5), round(v.y, 5), round(v.z, 5))
    except Exception:  # noqa
        try:
            return tuple(round(float(c), 5) for c in v)
        except Exception:  # noqa
            return str(v)


def fmt_tf(t):
    return "T%s S%s" % (fmt3(getattr(t, "translation", None)), fmt3(getattr(t, "scale3d", None)))


def bone_names(mod):
    return [str(n) for n in mod.get_all_bone_names()]


# ---------- S0 定位并载入资产 ----------
def s0_load_mesh(ed):
    for p in [MESH_PATH] + list(MESH_PATH_ALIASES):
        if ed.does_asset_exist(p):
            info("S0 命中资产路径: %s" % p)
            mesh_path = p
            break
    else:
        found = []
        try:
            for asset_path in ed.list_assets(SEARCH_ROOT, True, False):
                name = asset_path.split("/")[-1].split(".")[0]
                if any(k in name for k in SEARCH_KEYWORDS):
                    if ed.find_asset_data(asset_path).asset_class_path.asset_name == "SkeletalMesh":
                        found.append(asset_path)
        except Exception as e:  # noqa
            unreal.log_warning("[fix_unfused] list_assets 搜索异常: %s" % e)
        if len(found) != 1:
            fail("S0 无法唯一确定 SkeletalMesh 资产(候选都不存在; 模糊搜索到 %s)；请更新 CONFIG.MESH_PATH" % found)
        mesh_path = found[0]
        info("S0 按资产注册表找到 SkeletalMesh: %s" % mesh_path)

    mesh = unreal.load_asset(mesh_path)
    if not mesh or not isinstance(mesh, unreal.SkeletalMesh):
        fail("S0 无法加载 SkeletalMesh: %s" % mesh_path)
    orig_skel = mesh.get_editor_property("skeleton")
    if not orig_skel:
        fail("S0 该网格体没有绑定骨架")
    info("S0 mesh     = %s" % mesh.get_path_name())
    info("S0 skeleton = %s" % orig_skel.get_path_name())
    return mesh, orig_skel


# ---------- S1 读取 RefSkeleton 诊断 ----------
def s1_inspect(mesh):
    mod = unreal.SkeletonModifier()
    if not mod.set_skeletal_mesh(mesh):
        fail("S1 SkeletonModifier.set_skeletal_mesh 失败")
    names = bone_names(mod)
    stage("S1", "当前骨骼数 = %d" % len(names))
    stage("S1", "首骨 = %s" % (names[0] if names else "?"))
    return mod, names


# ---------- S2 构成校验 + 删除计划 ----------
def s2_plan(mod, names):
    leafs = [b for b in names if b.endswith(LEAF_SUFFIX)]
    node_bones = [b for b in NODE_BONE_CANDIDATES if b in names and not b.endswith(LEAF_SUFFIX)]
    extras = leafs + node_bones
    kept = [b for b in names if b not in extras]
    stage("S2", "待删除多余骨骼 = %d (末端骨 %d + 节点骨 %s)" % (len(extras), len(leafs), node_bones))
    stage("S2", "计划保留骨骼 = %d" % len(kept))

    # 兼容两种中间状态: 566 骨(223 末端骨+节点骨) 或 343 骨(只剩节点骨)
    if len(kept) != EXPECT_TOTAL or len(node_bones) != 1 or len(leafs) not in EXPECT_LEAF_COUNTS:
        fail("S2 骨骼构成与预期不符(期望保留=%d、节点骨=1、末端骨∈%s；实际保留=%d 节点骨=%s 末端骨=%d)。"
             % (EXPECT_TOTAL, EXPECT_LEAF_COUNTS, len(kept), node_bones, len(leafs)))
    node_bone = node_bones[0]
    if any(b.endswith(LEAF_SUFFIX) for b in kept):
        fail("S2 保留列表里仍有 *_end 骨骼")
    if not kept or kept[0] != EXPECT_FIRST:
        fail("S2 删除前保留列表首骨不是 %s (是 %s)" % (EXPECT_FIRST, kept[0] if kept else "?"))

    # 记住 root 的本地姿态：删除节点骨/解除父子后原样写回，保证 RefBonePose 不变
    root_local = mod.get_bone_transform(EXPECT_FIRST, False)
    info("S2 root 本地姿态(前) = %s" % fmt_tf(root_local))

    # 节点骨拓扑信息(只读)
    node_parent = str(mod.get_parent_name(node_bone))
    node_children = [str(c) for c in mod.get_children_names(node_bone, False)]
    info("S2 节点骨 %s 的父=%s 直接子=%s" % (node_bone, node_parent, node_children))
    info("S2 节点骨 local=%s | global=%s"
         % (fmt_tf(mod.get_bone_transform(node_bone, False)), fmt_tf(mod.get_bone_transform(node_bone, True))))

    # 节点骨的"真实子骨"(非末端骨/非空名) —— 若存在，删节点骨前必须先解除父子
    real_children = [c for c in node_children if c not in ("", "None") and not c.endswith(LEAF_SUFFIX)]
    if real_children:
        info("S2 注意: 节点骨挂着真实子骨 %s，S3 将先解除父子" % real_children)
    return {
        "leafs": leafs, "node_bone": node_bone, "kept": kept,
        "root_local": root_local, "real_children": real_children,
    }


# ---------- S3 删除多余骨 ----------
def s3_remove(mod, plan):
    # 3.1 先删全部末端骨(均为叶子)
    leafs = plan["leafs"]
    if leafs:
        if not mod.remove_bones(leafs, False):
            fail("S3 remove_bones(末端骨) 返回 false")
    names_after_leaf = bone_names(mod)
    stage("S3", "删末端骨后骨骼数 = %d" % len(names_after_leaf))
    if any(b.endswith(LEAF_SUFFIX) for b in names_after_leaf):
        fail("S3 仍有 *_end 骨骼未被删除")

    # 3.2 再处理节点骨: 若它还有非多余的子骨，先解除父子(避免"唯一根骨不能删"/误删子树)
    node_bone = plan["node_bone"]
    if node_bone in names_after_leaf:
        children = [str(c) for c in mod.get_children_names(node_bone, False)]
        real_children = [c for c in children if c not in ("", "None") and not c.endswith(LEAF_SUFFIX)]
        none_name = unreal.Name("None")
        for c in real_children:
            okp = mod.parent_bone(c, none_name)
            info("S3 解除父子: %s 脱离 %s -> %s" % (c, node_bone, okp))
        if not mod.remove_bones([node_bone], False):
            info("S3 remove_bones(节点骨) 返回 false，稍后由 S4 校验兜底")

    # 3.3 root 本地姿态恢复为删除前的值(解除父子会按全局姿态重算本地变换)
    names_mid = bone_names(mod)
    if EXPECT_FIRST in names_mid:
        okst = mod.set_bone_transform(EXPECT_FIRST, plan["root_local"], False)
        root_now = mod.get_bone_transform(EXPECT_FIRST, False)
        info("S3 root 本地姿态(后) = %s set=%s" % (fmt_tf(root_now), okst))


# ---------- S4 提交前校验 ----------
def s4_validate(mod, plan):
    node_bone = plan["node_bone"]
    kept = plan["kept"]
    names_new = bone_names(mod)
    stage("S4", "删除后骨骼数 = %d, 首骨 = %s" % (len(names_new), names_new[0] if names_new else "?"))
    if len(names_new) != EXPECT_TOTAL:
        fail("S4 删除后骨骼数 = %d，不是 %d" % (len(names_new), EXPECT_TOTAL))
    if node_bone in names_new or any(b.endswith(LEAF_SUFFIX) for b in names_new):
        fail("S4 删除后仍存在多余骨骼: %s"
             % [b for b in names_new if b.endswith(LEAF_SUFFIX) or b == node_bone][:5])
    if set(names_new) != set(kept):
        fail("S4 删除后骨骼集合与预期保留集合不一致")
    if names_new[0] != EXPECT_FIRST:
        fail("S4 删除后首骨不是 %s (是 %s)" % (EXPECT_FIRST, names_new[0]))
    stage("S4", "校验通过: 新 RefSkeleton 与 MetaHuman 骨架骨名集合一致")


# ---------- S5 提交 + 清除共享骨架内存脏标记 ----------
def s5_commit(ed, mesh, orig_skel, mod):
    # 清理历史遗留的临时骨架副本/目录(若存在)
    if ed.does_asset_exist(TMP_DIR + "/skel_dup"):
        try:
            ed.delete_asset(TMP_DIR + "/skel_dup")
        except Exception as e:  # noqa
            info("S5 清理遗留临时骨架提示: %s" % e)
    if ed.does_directory_exist(TMP_DIR):
        try:
            ed.delete_directory(TMP_DIR)
        except Exception as e:  # noqa
            info("S5 清理遗留临时目录提示: %s" % e)

    skel_before = orig_skel.get_path_name()
    try:
        sub = unreal.get_editor_subsystem(unreal.EditorAssetSubsystem)
    except Exception as e:  # noqa
        sub = None
        info("S5 获取 EditorAssetSubsystem 失败: %s" % e)

    commit_ok = False
    try:
        commit_ok = bool(mod.commit_skeleton_to_skeletal_mesh())
        info("S5 commit_skeleton_to_skeletal_mesh() = %s" % commit_ok)
    finally:
        try:
            if hasattr(mesh, "post_edit_change"):
                mesh.post_edit_change()
        except Exception as e:  # noqa
            info("S5 post_edit_change 调用提示: %s" % e)
        # 共享骨架通过 SimpleMerge 只清缓存，但引擎会 Modify()+MarkPackageDirty() 仅供内存；
        # 这里立刻清除脏标记，避免它被"保存全部/退出保存"写盘。
        if sub is not None:
            try:
                cleared = sub.set_dirty_flag(orig_skel, False)
                info("S5 清除共享骨架内存脏标记: %s" % cleared)
            except Exception as e:  # noqa
                info("S5 清除骨架脏标记异常(仅内存标志, 请勿保存骨架): %s" % e)
        try:
            cur_skel = mesh.get_editor_property("skeleton")
            info("S5 mesh.skeleton = %s (未改变: %s)"
                 % (cur_skel.get_path_name(), cur_skel.get_path_name() == skel_before))
        except Exception as e:  # noqa
            info("S5 读取 mesh.skeleton 提示: %s" % e)

    if not commit_ok:
        fail("S5 提交失败(commit 返回 false 或弹窗被取消)")


# ---------- S6 保存 + 复核 ----------
def s6_save_and_verify(ed, mesh):
    saved = ed.save_loaded_asset(mesh, False)
    info("S6 save_loaded_asset(mesh) = %s" % saved)
    if not saved:
        fail("S6 保存网格体资产失败")

    mod2 = unreal.SkeletonModifier()
    ok2 = mod2.set_skeletal_mesh(mesh)
    names_final = bone_names(mod2) if ok2 else []
    info("S6 保存后复核: 骨骼数=%d 首骨=%s skeleton=%s"
         % (len(names_final), names_final[0] if names_final else "?",
            mesh.get_editor_property("skeleton").get_path_name()))
    if len(names_final) != EXPECT_TOTAL:
        fail("S6 保存后复核骨骼数异常 = %d" % len(names_final))
    info("=== DONE ===")
    info("SKM RefSkeleton 已恢复为 %d 根骨，与 metahuman_base_skel 一致。" % EXPECT_TOTAL)
    info("共享骨架 metahuman_base_skel 数据未被修改(仅提交时清缓存+脏标记已清除)；磁盘上该原生文件未被写入。")


def main():
    info("%s v1.0 START (DRY_RUN=%s)" % (FLOW, DRY_RUN))
    ed = unreal.EditorAssetLibrary
    mesh, orig_skel = s0_load_mesh(ed)
    mod, names = s1_inspect(mesh)
    plan = s2_plan(mod, names)

    if DRY_RUN:
        info("=== DRY RUN END === 计划删除 %d 根多余骨(末端骨 %d + 节点骨 1)，未改动、未提交、未保存。"
             % (len(plan["leafs"]) + 1, len(plan["leafs"])))
        return

    s3_remove(mod, plan)
    s4_validate(mod, plan)
    s5_commit(ed, mesh, orig_skel, mod)
    s6_save_and_verify(ed, mesh)


main()
```

## 附录 B：本次实例执行记录（2026-12-17，`SKM_BusinessSuit`）

- 资产：`/Game/items/Meshs/服装/西服1/SKM_BusinessSuit`（原 `SKM_衣服包裹完成`；权重已由 `docs/01` 修复并导出无末端骨 FBX）
- 起点态：343 骨 = 342 真实 + 节点骨 `SKM_衣服包裹完成`（index 0，`root` 之父）；更早的 566 骨坏态由旧 FBX 管线 Reimport 产生（`Bones digested - 566`，`缺少骨骼名称` ×224）
- 实际上一次成功执行使用的是该脚本的 v0（顺序式）版本；本 v1.0 为等价重构：日志加阶段前缀 `S0…S6`、逻辑拆为 `s0_load_mesh / s1_inspect / s2_plan / s3_remove / s4_validate / s5_commit / s6_save_and_verify`，并新增 `DRY_RUN`
- 实际结果：`commit_skeleton_to_skeletal_mesh() = True`、`set_dirty_flag= True`、`mesh.skeleton` 指向未变、`保存后复核: 骨骼数=342 首骨=root`、`save_loaded_asset(mesh) = True`、AssetCheck 无 Error
- 骨架基线未变：插件 `2026-08-21 01:10`（102666 字节）、项目拷贝 `2026-12-15 10:50`（75669 字节）
- 修复操作后日志 0 条 `is missing bones`；`/Game/_tmp_skel_fix` 已清

## 附录 C：离线桩测试（无需 UE，改脚本后先跑它）

用一个假的 `unreal` 模块（`SkeletonModifier` / `EditorAssetLibrary` / `EditorAssetSubsystem` / `SkeletalMesh` / `Name` / `Transform`）构造两种场景：

- **566 态**：`SKM_衣服包裹完成`(index0) → `root` → 340 真实骨 + 223 根 `_end`
- **343 态**：`SKM_衣服包裹完成`(index0) → `root` → 340 真实骨

桩的 `parent_bone` 故意按全局姿态重算本地变换（复现 `root` 本地姿态被改写的坑），`remove_bones` 故意在"index0 仍有子骨"时返回 False（复现唯一根骨删不掉的坑）。断言：

1. `DRY_RUN=True`（临时副本把 `DRY_RUN = False` 改为 `True`）：不调用 commit、场景骨数不变；
2. 真跑：结果 342 骨、首骨 `root`、`root` 本地姿态仍为 `(1,2,3)`。

本次重构后的桩测试输出：

```
state=566 dry-run OK, scene untouched (566 bones)
state=566 full run OK: 342 bones, first=root, root_local=(1,2,3) preserved
state=343 dry-run OK, scene untouched (343 bones)
state=343 full run OK: 342 bones, first=root, root_local=(1,2,3) preserved
ALL STUB TESTS PASSED
```
