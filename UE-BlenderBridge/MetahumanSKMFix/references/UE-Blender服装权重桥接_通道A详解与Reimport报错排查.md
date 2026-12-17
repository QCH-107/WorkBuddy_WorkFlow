# 通道 A 详解 + Reimport 报错排查（补充文档 v2.1）

> 日期：2026-12-17　|　配套主报告：`UE-Blender-MetaHuman骨骼桥接插件_调研报告.md`（v2.0）
> 回答三个问题：① 通道 A 具体导入步骤；② FBX 命名与 UE 资产名不同时如何覆盖原资产；③ 截图 reimport 报错根因。

---

## 一、先解决挡路的：reimport 报错根因

### 1.1 报错原文（截图放大后）
```
[D:/冬季期间计划/练习/练习23年人/服装/SKM 衣服包裹完成.fbx]' : 'Unknown'
使用所选的导入选项，模拟的数据流中没有导入的内容。
```
对应英文（UE 官方 Issue UE-307815）：
```
Interchange: Error: ['Path/To/File.fbx' : '', Unknown]
There was no data to import in the provided source data.
```

### 1.2 根因：UE 5.5+ 的 **Interchange 新导入管线**

- UE 5.5 起，FBX 默认改由 **Interchange** 框架导入（旧管线是 `UFbxFactory`）。日志标志是 `LogInterchangeEngine`。
- 你这条报错的 `': Unknown'` + "模拟的数据流（simulated dataflow）中没有内容" 是 Interchange **特有的签名**：Interchange 在真正导入前会先 **simulate（模拟）整个 pipeline**，如果按当前选项组合模拟后 **没有任何资产产出**，就抛这个错、且不创建任何资产。
- 触发它的常见原因（你这条大概率是叠加的）：
  1. **Import Content Type 与 FBX 实际内容不匹配**：例如你按"只导权重"的思路设置了选项，而 Interchange pipeline 对该组合模拟后无输出；
  2. **Reimport 沿用旧设置**：资产里存的 Import Content Type 与新 FBX 内容对不上；
  3. **路径/文件名含中文和空格**（`D:/.../练习23年人/服装/SKM 衣服包裹完成.fbx`）——Interchange 对非 ASCII 路径和空格的支持有已知坑；
  4. **Skeleton 选项**：选中了不匹配的骨架，或该管线分支不认当前 skeleton 设置。
- 官方论坛（Epic Staff）与多个_USER_案例一致确认：遇到这类"导入无数据/拆散/失败"，回退旧 FBX 管线可解。

### 1.3 解决方案（按顺序做）

**① 关闭 Interchange，回退旧 FBX 管线（首选，一次解决 reimport + 通道 A）**
在 UE 控制台（Output Log 底部命令行，或 `~` 键）执行：
```
Interchange.FeatureFlags.Import.FBX 0
```
（等价写法 `Interchange.FeatureFlags.Import.FBX=False`，二者都见过官方推荐。）

持久化：项目 `Config/DefaultEngine.ini` 加：
```ini
[ConsoleVariables]
Interchange.FeatureFlags.Import.FBX=0
```
重启编辑器。

> **关键串联**：通道 A 依赖的 `Import Content Type = Skinning and Weights Only` 是**旧 FBX 导入器**的选项；Interchange 管线没有这个选项，这正是它"模拟无数据"的原因之一。所以**关闭 Interchange 是通道 A 能用的前提**，不是可选项。

**② FBX 文件名与路径改纯英文无空格**
`SKM 衣服包裹完成.fbx` → `SKM_Suit_Weights.fbx`，放到纯英文路径如 `D:/UE_Work/weights/`。避开中文、空格、`#`、`&`。

**③ 导入设置 Reset to Default**
FBX Import Options 窗口右上角 `Reset to Default`，Skeleton 先留空（或明确选对目标骨架），不要带着上次残留的自定义设置。

**④ 若仍失败**：确认 FBX 里确实含骨骼 + 蒙皮（不是纯几何），FBX 版本用 2020.2 系列；Blender 导出时勾选 Mesh + Armature、Armature → Deform Only。

### 1.4 验证
导入成功后 Output Log 里应是 `LogFbx` 系列而非 `LogInterchangeEngine` 报错；内容浏览器出现/更新了 SKM 资产。

---

## 二、通道 A 完整操作步骤（`Skinning and Weights Only`）

### 2.1 适用前提（不满足就别用）
- 你只想改权重，**顶点数量、顺序、骨骼名一律不变**；
- FBX 必须是**从 UE 导出的那份原文件回改**——不能在 Blender 里重拓扑、删点、merge、改骨骼名；
- 已按 §1.3① 关闭 Interchange（否则选项不存在/报错）。

### 2.2 步骤

**Step 1 — UE 导出原始 FBX**
内容浏览器右键 `SKM_衣服包裹完成` → `Asset Actions → Export...` → 选 FBX 2020.2，导出到纯英文路径，例如 `D:/UE_Work/weights/SKM_Suit_Weights.fbx`。
> 记下这个路径：reimport 时靠它定位（见 §3）。

**Step 2 — Blender 导入并只改权重**
`File → Import → FBX`，默认参数（必要时开 Automatic Bone Orientation）。
在 Weight Paint / Vertex Groups 上调整权重。**不要动**：顶点、面、骨骼名、 Armature 层级、修改器应用状态。

**Step 3 — Blender 导出前整理（必须）**
- `Object Data Properties → Vertex Groups → Normalize All`（每顶点和 = 1）
- `Limit Total`（每顶点 ≤ 4 影响）
- seam 顶点：同坐标顶点权重手动或用插件同步（避免动画撕裂）
- FBX 导出参数：`Forward -Z / Up Y`、`global_scale 1.0`、`Apply Unit`、`Apply Modifiers`、`Deform Only`、`Add Leaf Bones 关`、只选 Mesh + Armature、文件名沿用 Step1 英文名。

**Step 4 — UE 里 Reimport**
右键原 `SKM_衣服包裹完成` → `Reimport`（若源文件路径变了选 `Reimport With New File` 指向 Step3 的 FBX）。

**Step 5 — FBX Import Options（关键设置）**
| 选项 | 值 | 原因 |
|------|-----|------|
| Import Content Type | **`Skinning and Weights Only`** | 只替换权重，几何不动 |
| Import Mesh | ✅ | 让导入器读取网格权重 |
| Skeleton | **保持原 MetaHuman 骨架**（不要留空、不要换） | 留空会新建骨架，权重挂错 |
| Update Skeleton Reference Pose | ❌ | 不改 ref pose |
| Use T0 As Ref Pose | ❌（除非你确定） | 防止 ref pose 漂移 |
| Import Materials / Textures | ❌ | 避免重建材质 |

**Step 6 — 验证**
打开 SKM → Skeletal Mesh Editor → `Skin` 模式，选几根关键骨骼看权重热图；拖到场景播一段动画看领口/袖口/肩部是否撕裂。不对就用备份回滚（见 §4）。

---

## 三、命名不同如何覆盖原有骨骼网格体（核心机制）

### 3.1 UE 靠什么"认"资产：不是靠名字，是靠 `AssetImportData`

- 每个从 FBX 导入的资产都有一个 **`AssetImportData`**，里面记录 `SourceFilePath`（源文件路径）+ 时间戳。
- **Reimport 认的是这条 SourceFilePath，不是 FBX 的文件名，也不是 FBX 内部 mesh 节点名。** 所以只要资产的 SourceFilePath 还指向那份 FBX，无论你把资产叫什么、FBX 里 mesh 叫什么，Reimport 都会更新**同一个资产对象**（GUID、引用、WI/mask 全部保留）。
- **Import（新建）才靠文件名**：新导入时 UE 用 **FBX 文件名**作资产名（除非勾 Override Full Name 用文件内名称）。若目标文件夹中已有同名资产，会弹警告"当前导入的资源将替代拥有相同命名的现有资源"，确认后覆盖；但若该资产**正被引用**，UE 无法删除旧对象，报 `Generic_CannotDeleteReferenced` 并失败——这就是为什么**覆盖已用于 MetaHuman 的资产必须走 Reimport，不能走普通 Import**。

### 3.2 三种"名字不一样"的情况与处理

| 情况 | 表现 | 正确做法 |
|------|------|---------|
| **FBX 文件名 ≠ UE 资产名**，但资产 SourceFilePath 仍指向该 FBX | Reimport 直接可用 | 右键资产 → **Reimport**。名字无关，照常覆盖原资产 |
| **FBX 被移动/改名**，SourceFilePath 失效 | Reimport 弹文件选择框 | **Reimport With New File** → 选新 FBX。资产名/引用不变，仅更新 AssetImportData 路径 |
| **想用一份新 FBX 作为全新资产导入**，且要让资产名 = 原资产名 | 想覆盖但名字对不上 | 把 FBX **文件名改成与原资产名完全一致**（如 `SKM_衣服包裹完成.fbx`），再 Import 到同一文件夹 → 弹覆盖警告 → 确认。⚠️ 若被引用会失败，优先改用前两种 |

### 3.3 骨骼名 vs 资产名要分清
- **资产名/网格节点名**：可以不同，Reimport 不影响；
- **骨骼（Bone）名**：必须与 UE 骨架里的骨骼名**完全一致**，否则权重按顶点组名匹配时会挂错骨或丢失。Blender 里绝不能重命名骨骼。
- **顶点组名** = 骨骼名，同理不能改。

### 3.4 对插件设计的含义
插件应显式记录并管理 `AssetImportData.SourceFilePath`：
- 导出时把 `source_asset_path` + `fbx_source_path` + `vertex_count_hash` 写进 manifest；
- 回填时优先调 **ReimportWithNewFile**（传新 FBX 路径），而不是新建 Import；
- 提供"校验骨骼名集合一致 + 顶点数 hash 一致"的前置检查，避免权重错位覆盖。

---

## 四、更新后的推荐工作流（整合）

```
[一次性] 控制台: Interchange.FeatureFlags.Import.FBX 0  → 重启 UE
   ↓
UE: 右键 SKM_衣服包裹完成 → Asset Actions → Export（FBX2020.2，纯英文路径）
   ↓
Blender: 导入 → 只调 Vertex Groups 权重 → Normalize All + Limit4 + seam 同步 → 导出同名 FBX
   ↓
UE: 右键原 SKM → Reimport With New File → 选新 FBX
   ↓
Import Options: Content Type = Skinning and Weights Only / Skeleton = 原骨架 / 不更新 ref pose
   ↓
验证 Skin 模式权重热图 + 播动画；出问题从备份 FBX 回滚
```

---

## 五、信源

1. UE 官方 Issue **UE-307815**：Interchange 导入 "['path' : '', Unknown] There was no data to import in the provided source data" — https://issues.unrealengine.com/issue/UE-307815
2. Epic 论坛 `Has the FBX importer changed?`：Epic 官方人员给 `Interchange.FeatureFlags.Import.FBX=False` 关闭方案 + Reset to Default — https://forums.unrealengine.com/t/find-origin-of-print-string/2481343
3. Epic 论坛（Epic Staff 回复）：`Interchange.FeatureFlags.Import.FBX 0` 解 FBX 导入拆散/失败 — https://forums.unrealengine.com/t/fbx-mesh-bs-ue/2695449
4. Epic 论坛（中文）：UE5.6 Blender FBX 导入失败，LogInterchangeEngine 报错，Use Default Values 解法 — https://forums.unrealengine.com/t/topic/2652784?lang=zh-Hans
5. UE 官方文档《FBX 导入选项参考》：Import Content Type / Skeleton / Update Skeleton Reference Pose / Use T0 As Ref Pose — https://docs.unrealengine.com/zh-CN/Engine/Content/FBX/ImportOptions/index.html
6. UE 官方文档《Skeletal Mesh Editor》：Import Content Type = Skinning and Weights Only / Reimport — https://docs.unrealengine.com/5.1/en-US/skeletal-mesh-editor-in-unreal-engine/
7. UE 官方文档《FBX 导入错误》：Generic_SameNameAssetOverriding / Generic_CannotDeleteReferenced — https://docs.unrealengine.com/5.0/zh-CN/fbx-import-errors-in-unreal-engine
8. 本地截图：`C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-12-17T02-08-01-625Z-50317396.png`（放大件 `D:\blender\.analysis\reimport_error_zoom2.png`）

---

> 结论置信度：Interchange 根因与关闭命令为**官方/官方人员**确认；通道 A 的"Skinning and Weights Only"来自**官方文档**；"命名不同靠 AssetImportData/ReimportWithNewFile 覆盖"来自**UE 资产机制 + 论坛实测**。建议先按 §1.3① 关 Interchange 再复现一次，若报错消失即可确认根因。

---

## 六、案例补充：关闭 Interchange 后 Reimport 报「此骨骼网格体资产拥有一个不兼容的骨架」（2026-12-17 实测）

### 6.1 现象
关掉 Interchange、用旧 FBX 管线把 Blender 重导出的 `businessSuitFix.fbx` 对 `SKM_衣服包裹完成` 做 Reimport 后，保存资产时弹：
```
[AssetLog] .../SKM_衣服包裹完成.uasset: 此骨骼网格体资产拥有一个不兼容的骨架
“/MetaHumanCharacter/Female/Medium/NormalWeight/Body/metahuman_base_skel.metahuman_base_skel”。为这个骨骼网格体资产分配一个兼容骨架。
```

### 6.2 根因链（日志实证，`Saved/Logs/MetaHumanFactory.log` 11:02）
1. Blender 导出勾了 **Add Leaf Bones（添加末端骨）**：FBX 含 564 根骨骼 = 真实 341 根 + Blender 自动生成的 223 根 `*_end`；外加空物体节点 `SKM_衣服包裹完成` 也被旧管线当成骨骼 → 日志 `Bones digested - 566`。
2. 目标骨架 `metahuman_base_skel` 只有 341 根真实骨 + `root`（二进制校验：341 根全部命中，`_end` 0 根），于是旧管线发现缺 224 根骨，弹 **「骨骼合并失败…是否要从此网格体重新生成骨骼？」**，点了 `No`。
3. 导入仍继续：`LoadErrors: 骨骼 metahuman_base_skel is missing bones ... They will be added now. Please save the Skeleton!`——**224 根多余骨骼被塞进内存里的骨架**（骨架资产未保存，磁盘上 `metahuman_base_skel.uasset` 时间仍是 2026-08-21，原生组件未被改动）。
4. 随后只保存了 `SKM_衣服包裹完成.uasset`（565 根骨），它与磁盘上 341 根骨的骨架对不上 → 保存时资产校验报「不兼容的骨架」。也就是说**报错是结果，不是原因**；真正坏的是那次 Reimport 用的 FBX 带了末端骨。

### 6.3 修复（不动任何原生组件）
**① Blender 重新导出（关键参数）**：只选 `root`(Armature) + 网格，不选 Empty 父物体；`Add Leaf Bones = 关`；其余默认（`-Z Forward / Y Up`、`Apply Unit`、`global_scale=1`、`mesh_smooth_type='OFF'`、`use_mesh_modifiers=False`、`bake_anim=False`）。
- 已产出并验证：`D:/blender/_weightpaint_work/suit_armpit/businessSuitFix_v2.fbx`
  重导入核对：**341 根骨（0 根 `_end`）**、骨名与 `root` 骨架逐一相等、骨骼世界坐标差 ≤1e-4、60548 顶点/75595 面、bbox 与权重和 blend **逐顶点零差**（max L1 diff 0）。

**② UE 侧**：
1. 重启 UE 编辑器（丢弃内存里被塞骨的骨架状态；**不要保存骨架**；不要再打开旧资产后点任何"保存骨架"）。
2. 右键 `SKM_衣服包裹完成` → `Reimport With New File` → 选 `businessSuitFix_v2.fbx`（Interchange 保持关闭）。
3. Import Options：Content Type = `Skeletal Mesh`（整只重导，因为当前资产已带着坏骨架引用）；Skeleton 明确选 `metahuman_base_skel`；`Update Skeleton Reference Pose` 不勾。
4. 成功标志：日志 `LogFbx: Bones digested - 342`（341 骨 + root 节点）、**不再出现「骨骼合并失败」弹窗 / `缺少骨骼名称` / `Please save the Skeleton!` / `LoadErrors`**；保存后 `AssetCheck` 无 Error。
5. 核对 `metahuman_base_skel.uasset` 修改时间未变。

### 6.4 防复发
- 导出模板固定写死 `add_leaf_bones=False`；FBX 里骨骼集合必须是 `metahuman_base_skel` 的**子集**，多一根都会触发"自动向共享骨架加骨"。
- 导入时若再看到「骨骼合并失败」弹窗：**直接取消**，不要点"是/重新生成"，否则会新建/污染骨架；回去检查 FBX 骨骼清单。
- Blender 场景里骨架别挂在同名 Empty 下；导出只选 Armature + Mesh，避免空节点被当成根骨。

### 6.5 不重导的原地修复：只从网格资产里剔除多余骨骼（2026-12-17 11:39）

适用：`SKM_衣服包裹完成.uasset` 已保存成 566 根骨(RefSkeleton 自带 223 根 `*_end` + 节点骨 `SKM_衣服包裹完成`)，蒙皮正确但每次打开触发数百条
`LoadErrors: 骨骼 metahuman_base_skel is missing bones ...`，任何导入都弹「未能合并骨骼 / 骨骼合并失败」·当前这时**不要重导**，改网格资产的骨骼表即可：

- 引擎能力：`USkeletonModifier`（模块 `SkeletalMeshModifiers`，已随编辑器加载）暴露 `SetSkeletalMesh / GetAllBoneNames / RemoveBones / CommitSkeletonToSkeletalMesh`。
  `CommitSkeletonToSkeletalMesh` 会：`SetRefSkeleton`(新) → 按 `BoneIndexTracker` 重映射所有顶点权重索引 → 重建 LOD MeshDescription；
  `PreCommitSkeleton` 用 `IsCompatibleReferenceSkeleton` 判兼容(新骨骼全部在骨架里且父链同名) → 走 `SimpleMerge`，**不会增删骨架骨骼**。
  删除的 `*_end` 无权重，权重不受影响（万一有会按引擎逻辑并入 root，脚本会打印）。
- 脚本：`_weightpaint_work/suit_armpit/fix_unfused_bones_ue.py`
  1. `SkeletonModifier().set_skeletal_mesh(mesh)` 读出现有骨骼；删除集 = 名称以 `_end` 结尾的全部骨 + 节点骨 `SKM_衣服包裹完成`；校验 多余=224 / 保留=342(首骨 `root`) 不符即中止。
  2. 先删 223 根末端骨（叶子）；再处理节点骨：若有非多余子骨先 `parent_bone(child, "None")` 解除父子（否则 `FReferenceSkeleton::Remove` 因"唯一根骨"拒绝删除），再删节点骨。
  3. 提交前**把 mesh 临时指向骨架的临时副本**（`/Game/_tmp_skel_fix/skel_dup`），提交后立刻指回原 `metahuman_base_skel`、`post_edit_change()`、保存 mesh、GC 后删副本与目录。原生骨架文件全程不被写。
- 运行（UE 开着时）：Output Log 命令行 `py "D:/blender/_weightpaint_work/suit_armpit/fix_unfused_bones_ue.py"`；
  或关掉 UE 后跑 `run_fix_unfused_bones.bat`（`UnrealEditor-Cmd -run=pythonscript -script=... -unattended`）。
- 验收：Output Log 出现 `[fix_unfused] === DONE ===`、`保存后复核: 骨骼数=342 首骨=root`；重新打开 mesh 不再刷 LoadErrors；`metahuman_base_skel.uasset` 时间戳不变。
- 备注：11:21/11:24 两次导入仍弹「未能合并骨骼」是因为选的还是旧 `businessSuitFix.fbx`（含末端骨），不是 v2。
- 11:43 实测资产已改名为 `SKM_BusinessSuit`，且内存中网格已变为 **343 骨（342 正确 + 节点骨 `SKM_衣服包裹完成` 仍是首骨/root 的父）**，223 根 `_end` 已不在——脚本已兼容 566/343 两种中间态：
  删节点骨前先 `parent_bone('root', "None")` 解除父子（否则"唯一根骨"删不掉），删完用 `set_bone_transform('root', 删除前保存的 root 本地姿态, False)` 把 RefBonePose 原样写回，避免解除父子时按全局姿态重算导致 root 变换漂移；最终校验 342 骨且首骨=`root` 才提交。
- 提交方式（11:50 修正）：`SkeletalMesh.skeleton` 在 Python 里是**只读属性**（`set_editor_property('skeleton')` 报 read-only），无法把 mesh 临时指向骨架副本来保护。改为直接 `commit_skeleton_to_skeletal_mesh()`：因提交后骨骼集合 ⊆ 骨架且父链同名，`PreCommitSkeleton` 判兼容走 `SimpleMerge` → `MergeBonesToBoneTree` 兼容分支不做任何 add/SetParent/BoneTree 变更（只 `ClearCacheData`）；引擎对骨架的 `Modify()/MarkPackageDirty()` 只是内存标志，提交后 `unreal.get_editor_subsystem(unreal.EditorAssetSubsystem).set_dirty_flag(orig_skel, False)` 立即清除，磁盘原生骨架文件不被写。另：网格体的 Skeleton 引用本来就是 `metahuman_base_skel`（没指错），错的只是网格自身的 RefSkeleton 多一根骨。
