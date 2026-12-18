# 04 · 根骨 `root_001/root_002` 不兼容问题 与 FbxTransporter 插件（旧 FBX 管线一键修复）

> 2026-12-19 · MetaHumanFactory（UE 5.8）· 铠甲1 三套 SKM（胸甲 / 裙甲 / 鞋裤）

## 1. 症状链（真实日志）

```
LoadErrors: 骨骼  metahuman_base_skel  is missing bones that SkeletalMesh  SKM_胸甲（带材质）   needs.
            They will be added now. Please save the Skeleton!  缺少骨骼名称：root_002
...
AssetCheck: Error: [AssetLog] D:\...\SKM_胸甲（带材质）.uasset:
            此骨骼网格体资产拥有一个不兼容的骨架“/MetaHumanCharacter/.../metahuman_base_skel”。
            为这个骨骼网格体资产分配一个兼容骨架。
...
消息: 骨骼合并失败：如果出现重大层级修改，便会出现这种情况，如在节点之间插入骨骼。
      是否要从此网格体重新生成骨骼？            （点“是”会让所有动画失效，一律点“否”）
消息: 合并骨骼到骨骼失败
```

**触发条件**：打开/保存 SKM。UE 发现 SKM 的 RefSkeleton 里有骨架没有的骨 → 内存里往骨架追加该骨并提示保存骨架；此时保存 SKM 会做 AssetCheck 报“不兼容的骨架”；在 SKM 编辑器里用“指定骨骼/合并骨骼”也会失败。

## 2. 根因：Blender 导出的 Armature 对象名带了 `.001/.002` 后缀

| FBX | Blender 里 Armature 对象名 | UE 旧 FBX 导入器生成的根骨 | 与骨架（首骨 `root`）兼容？ |
|---|---|---|---|
| 用户原始 `SKM_胸甲（带骨骼）.FBX` | `root.002` | `root_002` | ❌ |
| 用户原始 `SKM_裙甲（带骨骼）.FBX` | `root.001` | `root_001` | ❌ |
| 用户原始 `SKM_鞋裤（带骨骼）.FBX` | `root` | `root` | ✅ |
| 清洗后 `out/SKM_*_weights.fbx`（旧版 clean_armor_fbx.py） | 原样保留 `root.002/root.001/root` | 同上 | 胸甲/裙甲 ❌ |

- Blender 导入 FBX 时把 FBX 的根骨节点变成 **Armature 对象**（骨头从 `pelvis` 开始）。若场景里已有 `root` 对象（比如身体骨架），Blender 会把新 Armature 改名为 `root.001`/`root.002`。
- 导出 FBX 时 UE 的旧 FBX 导入器把这个父节点当成根骨，并把 `.` 清洗成 `_` → `root_002`。骨架 `metahuman_base_skel` 的 342 根骨里是 `root`（`bone_tree` 长度 342），于是 SKM 的 342 骨里首骨变成 `root_002` → 不兼容。
- 之前只核对了顶点/权重/骨数（都是 342）与 `*_end`，没核对**首骨名**，所以 12-18 回导时没发现；12-19 早上用户改权重→保存时爆出来。

## 3. 修复

### 3.1 FBX 侧（真正的根因修复）

`scripts/clean_armor_fbx.py` 在导出前加两行：

```python
arm.name = "root"
arm.data.name = "root"
```

重导 3 套 FBX 到 `out/`，`scripts/verify_rootfix_fbx.py` 新旧对比（旧版备份在 `out_pre_rootfix/`）：

| tag | 旧 Armature | 新 Armature | 骨 341 根/父子/头坐标 | 顶点/权重 | 面数/材质槽 | 文件大小 |
|---|---|---|---|---|---|---|
| chest | `root.002` | `root` | 完全一致 | 12971 完全一致 | 10747 / 一致 | 1585708（同） |
| skirt | `root.001` | `root` | 完全一致 | 29490 完全一致 | 21828 / 一致 | 2777388（同） |
| boots | `root` | `root` | 完全一致 | 19769 完全一致 | 9431 / 一致 | 1679196（同） |

> 只改了 Armature 对象/数据名，网格、骨骼、权重、UV、材质零改动。

### 3.2 UE 侧：FbxTransporter 插件（旧 FBX 管线一键修复）

- 位置：`<工程>/Plugins/FbxTransporter/`（纯 Python 内容插件，无 C++ 模块，不需编译；`EnabledByDefault: true`，`Content/Python/init_unreal.py` 在编辑器启动时自动注册菜单）。
- 菜单：内容浏览器右键 SkeletalMesh → **骨骼 / Skeleton** 子菜单 → **旧FBX管线一键修复**。
  - 实现：`UToolMenus.extend_menu("ContentBrowser.AssetContextMenu.SkeletalMesh.SkeletonSubmenu")`，
    在 section `SkeletonMenu` 追加 `ToolMenuEntry(name="FbxTransporter_LegacyRepair")`，`set_string_command(PYTHON, "", "import fbx_transporter; fbx_transporter.repair_from_menu()")`。
  - 该子菜单由引擎 `AssetDefinition_SkeletalMesh.cpp` 的 `FillSkeletonMenu` 动态生成（`AddSubMenu("SkeletonSubmenu")` → 菜单名 = 父菜单 + `.SkeletonSubmenu`），ToolMenus 在生成子菜单时会把数据库里同名扩展菜单合并进来。
  - 注意：`unreal.ToolMenuEntry(owner=...)` 的 `owner` 只能传 `ToolMenuOwner` 结构，传 str 会 `TypeError: Failed to convert type 'str' to property 'Owner'`——Python 里直接不传 `owner`。
- 点击后的流程与 12-18 的 `ue_apply_armor_weights.py` 相同（见 docs/01），额外增加：
  - 自动从 `asset_import_data.extract_filenames()` 取源 FBX，无需 `todo.json`；
  - 骨相关 postcheck：`SkeletonModifier` 读 RefSkeleton，要求 **骨数 == `skeleton.bone_tree` 长度（342）**、**首骨 == root**、**无 `root_\d+` 多余根骨**、**无 `*_end` 末端骨**；
  - 成功后清共享骨架 `metahuman_base_skel` 的内存脏标记（防止“保存全部”把内存里临时合并出的 `root_002` 写进共享骨架）；
  - 结果写 `Saved/FbxTransporter/reports/repair_*.json` 与 `last_report.json`；菜单入口弹汇总对话框。
  - 配置覆盖：`<工程>/Saved/FbxTransporter/config.json`（`zero_thresholds`、`verts_tolerance`、`require_root_bone`、`root_bone_name`、按资产 `assets` 指定 `fbx` 等）。

### 3.3 实测结果（2026-12-19 07:51，运行中的 UE 5.8 编辑器）

先备份本轮 uasset 到 `_weightpaint_work/armor_weights/backup_uasset_20261219/`；骨架 `metahuman_base_skel.uasset`（`Content/MetaHumans/Common/Female/Medium/NormalWeight/Body/`，75669 B，mtime 12-15 10:50）全程未变。

| 资产 | 修复前首骨/骨数 | 修复后首骨/骨数 | 顶点 before→after | import_data | 保存 | 本轮 AssetCheck |
|---|---|---|---|---|---|---|
| SKM_胸甲（带材质） | `root_002` / 342 | `root` / 342 | 12973 → 12973 | FbxSkeletalMeshImportData | ✅ | 通过（无 Error） |
| SKM_裙甲（带材质） | `root_001` / 342 | `root` / 342 | 29490 → 29490 | FbxSkeletalMeshImportData | ✅ | 通过（无 Error） |
| SKM_鞋裤（带材质） | `root` / 342（原本正常） | `root` / 342 | 20273（未动） | FbxSkeletalMeshImportData | 未重导 | — |

- 两次修复共用 1.94 s；Interchange 两个 cvar 原为 True → 修复时关 → 结束恢复 True。
- 菜单验证：右键 `SKM_胸甲（带材质）` 截图可见“骨骼”子菜单内新增 **旧FBX管线一键修复**（`创建骨骼 / 指定骨骼 / 查找骨骼 / 旧FBX管线一键修复`）。
- 证据：`references/evidence_20261219/`（`verify_rootfix_report.json`、`plugin_repair_test.json`、`last_report.json`、`menu_reg_test.json`）。

## 4. 排错与注意

| 现象 | 说明 / 处理 |
|---|---|
| `bones_ok=False`，`bone_issues: 首骨为 'root_002'` | 源 FBX 的 Armature 名不是 `root`，插件不会保存；先按 §3.1 在 Blender 改名 `root` 重导 FBX 再点一键修复 |
| 修复后仍弹出 `missing bones ... root_002` | 当前编辑器内存里的共享骨架可能已被旧状态污染（脏但未落盘）。先不要保存骨架；`clear_skeleton_dirty` 会清脏标记；最干净是重启编辑器（磁盘骨架是干净的） |
| `AssetCheck` 报“不兼容的骨架”仍出现 | 看报告 `bone_issues`；确认 FBX 根骨名和骨架 `bone_tree` 长度；确认没有在修复后点过“合并骨骼” |
| Python 控制台手动注册菜单（不重启编辑器） | `import sys; sys.path.insert(0, r"<工程>/Plugins/FbxTransporter/Content/Python"); import fbx_transporter; fbx_transporter.register_menu()` |
| 新编辑器启动后菜单没出现 | 看 `LogPython` 是否有 `[FbxTransporter] init_unreal failed` / `register_menu failed`；确认 `.uplugin` 在工程 `Plugins/` 下且工程未禁用该插件 |
| 误输入进其他窗口 | `run_ue.py` 在 `SetForegroundWindow` 后必须校验 `GetForegroundWindow()==UE_HWND` 再发键；窗口句柄会随编辑器重启变化，用 `ue_ui.find_ue_window()` 重新查（本轮新增的防呆） |

## 5. 结论 / 硬规则补充

- **回导旧 FBX 管线后必须核对首骨名 == `root`**（不只是骨数 342、顶点数、权重）。`clean_armor_fbx.py` 已固化 `arm.name = arm.data.name = "root"`。
- 保存 SKM 报“不兼容的骨架”/日志 `missing bones ... Please save the Skeleton!` 时：**不要点“合并骨骼→是（从此网格体重新生成骨骼）”**（会清空动画绑定数据），也不要点保存骨架；先查 SKM RefSkeleton 首骨/多余骨，再用本插件旧管线重导。
- 共享骨架 `metahuman_base_skel` 永远不落盘：修复/删骨提交后立刻 `set_dirty_flag(skel, False)`。
