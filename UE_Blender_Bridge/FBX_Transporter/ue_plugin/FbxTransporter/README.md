# FbxTransporter —— 旧 FBX 管线一键修复（UE 编辑器插件）

> 位置：`<UE 工程>/Plugins/FbxTransporter/`（纯 Python 内容插件，无需编译 C++）
> 入口：内容浏览器右键 **骨骼网格体 (SkeletalMesh)** 资产 → **骨骼 / Skeleton** 子菜单 → **旧FBX管线一键修复**

## 它解决什么

| 症状 | 原因 | 本插件的处理 |
|---|---|---|
| 打开 SKM 时 `LoadErrors: 骨骼 metahuman_base_skel is missing bones that SkeletalMesh SKM_xxx needs. They will be added now. Please save the Skeleton! 缺少骨骼名称：root_002` | 源 FBX 的 Armature 对象名不是 `root`（Blender 里被重命名为 `root.001` / `root.002`），UE 旧 FBX 导入器把它当成根骨并清洗成 `root_001` / `root_002`，与骨架的 `root` 不一致 | 用旧 FbxFactory 管线把该 SKM 的源 FBX 重导一遍（先确保 FBX 的 Armature 对象名已是 `root`，见下） |
| 保存 SKM 时 `AssetCheck: … 此骨骼网格体资产拥有一个不兼容的骨架 …` / `骨骼合并失败：如果出现重大层级修改…` / `合并骨骼到骨骼失败` | 同上（SKM 的 RefSkeleton 首骨与骨架不同） | 重导后复核骨数=骨架 `bone_tree` 数、首骨 `root`、无 `root_00x`、无 `*_end` 末端骨，通过才保存 |
| 重导/导入走 Interchange，`asset_import_data` 变成 `InterchangeAssetImportData`，日志报 `提供的源数据中没有要导入的内容` | `Interchange.FeatureFlags.Import.Enable/FBX` 开着，旧 FbxImportData 被强转 | 运行时关掉这两个 cvar（结束后恢复原值），重建挂在 mesh 下的 `FbxSkeletalMeshImportData` |

## 用法

1. 确认工程已启用插件：`Plugins/FbxTransporter/FbxTransporter.uplugin` 放在工程 `Plugins/` 下；`EnabledByDefault: true`，重启编辑器即自动加载（`Content/Python/init_unreal.py` 自动注册菜单）。
   **已经打开的编辑器**里要立即生效，可在 Output Log 的 Python 命令行执行一次：
   ```python
   import sys; sys.path.insert(0, r"<工程>/Plugins/FbxTransporter/Content/Python"); import fbx_transporter; fbx_transporter.register_menu()
   ```
   （或直接重启编辑器。）
2. 内容浏览器里选中一个或多个骨骼网格体 → 右键 → **骨骼** → **旧FBX管线一键修复**。
3. 弹窗汇总每个资产的结果：
   - `[成功] SKM_xxx  顶点 a → b | 骨数 N (首骨 root) | 已保存`
   - `[失败] SKM_xxx  失败步骤: … / 未保存(已尽量回滚内存改动)`

## 修复流程（`repair_asset`）

1. 读 `asset_import_data.extract_filenames()` 取第一个存在的 FBX；取不到时可用 `Saved/FbxTransporter/config.json` 的 `assets` 覆盖指定。
2. 关 `Interchange.FeatureFlags.Import.Enable`、`Interchange.FeatureFlags.Import.FBX`（记录原值，`finally` 恢复）。
3. `unreal.new_object(unreal.FbxSkeletalMeshImportData, outer=mesh)`：`FBXICT_ALL`、写入 0/1/2 三个源文件名、4 个阈值清零（不焊接顶点）、`normal_import_method = FBXNIM_IMPORT_NORMALS`；写回 `mesh.asset_import_data`。
4. `FbxImportUI(skeleton=mesh.skeleton, import_as_skeletal=True, import_mesh=True, import_materials/textures/animations/physics=False, skeletal_mesh_import_data=data)`
   + `AssetImportTask(factory=unreal.FbxFactory(), automated=True, replace_existing=True, replace_existing_settings=False, save=False, async=False)` → `import_asset_tasks`。
5. 复核（全过才保存）：
   - 顶点数在容差内（默认 ±8）、LOD 数不变、骨架路径不变
   - 材质槽名与材质接口不变、`asset_import_data` 类为 `FbxSkeletalMeshImportData`
   - `SkeletonModifier` 读 RefSkeleton：骨数 == `skeleton.bone_tree` 长度（MetaHuman 此处为 342）、首骨 == `root`、无 `root_\d+`、无 `*_end`
6. `save_loaded_asset(mesh, False)`；清共享骨架 `metahuman_base_skel` 的内存脏标记（防止“保存全部”把临时合并出来的多余骨写进共享骨架）。
7. 报告写入 `Saved/FbxTransporter/reports/repair_<时间>_<资产名>.json` 和 `Saved/FbxTransporter/last_report.json`。

## 配置（可选）

`<工程>/Saved/FbxTransporter/config.json`：

```json
{
  "zero_thresholds": true,
  "verts_tolerance": 8,
  "require_root_bone": true,
  "root_bone_name": "root",
  "assets": {
    "/Game/items/Meshs/服装/铠甲1/鞋裤/SKM_鞋裤（带材质）": {
      "fbx": "D:/path/out/SKM_boots_weights.fbx",
      "verts_tolerance": 600
    }
  }
}
```

## 重要前提：源 FBX 的根骨名必须是 `root`

插件只负责“用旧管线把源 FBX 重导并重建 ImportData”。**如果源 FBX 本身把 Armature 对象导出成 `root.001`/`root.002`，重导只会重新得到 `root_001`/`root_002`**，此时 postcheck 的 `bones_ok` 会失败并且不保存。

在 Blender 里导出前把 Armature 对象（以及 Armature 数据）改名为 `root` 再导出即可。`FBX_Transporter/scripts/clean_armor_fbx.py` 已内置这一步：

```python
arm.name = "root"
arm.data.name = "root"
```

（本案例 3 套铠甲：胸甲原为 `root.002`、裙甲原为 `root.001`、鞋裤本来就是 `root`；修复后三套均为 342 骨 / 首骨 `root`。）

## 排错

| 现象 | 处理 |
|---|---|
| `source_fbx` 失败：找不到源 FBX | 在 `Saved/FbxTransporter/config.json` 的 `assets` 里给该资产指定 `fbx` 绝对路径 |
| `bones_ok=False`，`bone_issues` 含 `首骨为 'root_002'` 等 | 源 FBX 的 Armature 名不对，Blender 改名 `root` 重导后再执行本插件 |
| `verts_ok=False` | 该资产需要非零阈值或 `ImportNormals` 拆分硬边（如鞋裤 19769→20273），在 `assets` 里放宽 `verts_tolerance` 或设 `zero_thresholds:false` |
| 菜单里没有入口 | 确认插件已加载（重启或按“用法 1”手动注册）；右键对象必须是 SkeletalMesh |
| 想看上次结果 | `Saved/FbxTransporter/last_report.json` / `reports/` 目录 |
