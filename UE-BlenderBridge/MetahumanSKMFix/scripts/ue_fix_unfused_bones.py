# -*- coding: utf-8 -*-
"""
fix_unfused_bones_ue.py  (UE 5.8 / PythonScriptPlugin)

目标资产: /Game/items/Meshs/服装/西服1/SKM_BusinessSuit (原名 SKM_衣服包裹完成)
作用: 只从该骨骼网格体自身的 RefSkeleton 中删除不属于 MetaHuman 骨架的多余骨骼
      (旧态: 223 根 Blender 末端骨 "*_end" + 1 根被当成骨骼的节点 "SKM_衣服包裹完成";
       现状: 只剩节点骨 "SKM_衣服包裹完成")，使其重新与 metahuman_base_skel 兼容。
      不重新导入 FBX、不改网格顶点/权重/材质、不写引擎插件里的共享骨架资产。

运行方式(任选其一):
  A) UE 编辑器已打开: Output Log 命令行输入
       py "D:/blender/_weightpaint_work/suit_armpit/fix_unfused_bones_ue.py"
  B) 菜单 Tools -> Execute Python Script... 选择本文件
  C) 编辑器关闭后命令行:
       UnrealEditor-Cmd.exe MetaHumanFactory.uproject -run=pythonscript -script="...本文件..." -unattended -nosplash

安全设计:
  - 网格体引用的骨架资产本来就是 metahuman_base_skel(引用没错)，缺的是网格体自身的 RefSkeleton。
    提交(USkeletonModifier::CommitSkeletonToSkeletalMesh)时对共享骨架走 SimpleMerge:
    所有网格骨都已在骨架中 -> 不改骨架 ReferenceSkeleton/BoneTree，只清缓存；
    引擎对骨架的 Modify/MarkPackageDirty 仅是内存标志，提交后立刻用 EditorAssetSubsystem.set_dirty_flag 清掉。
  - 所有校验在提交前完成；任一步不符会中止并保持资产原样。
"""

import unreal

MESH_PATH = "/Game/items/Meshs/服装/西服1/SKM_BusinessSuit"
MESH_PATH_ALIASES = [
    "/Game/items/Meshs/服装/西服1/SKM_衣服包裹完成",   # 改名前的旧路径
]
# 被旧 FBX 管线当成骨骼的空物体节点名（资产改名不会改 RefSkeleton 内的骨名，这里列兼容别名）
MESH_NODE_BONE = "SKM_衣服包裹完成"
NODE_BONE_CANDIDATES = ["SKM_衣服包裹完成", "SKM_BusinessSuit"]
SEARCH_ROOT = "/Game/items"
LEAF_SUFFIX = "_end"                    # Blender Add Leaf Bones 生成的末端骨
TMP_DIR = "/Game/_tmp_skel_fix"
TMP_SKEL_PATH = TMP_DIR + "/skel_dup"
EXPECT_TOTAL = 342                      # MetaHuman 骨架: root + 341 根真实骨
EXPECT_EXTRA = 224
EXPECT_FIRST = "root"

_log_lines = []


def info(msg):
    _log_lines.append(msg)
    unreal.log("[fix_unfused] " + msg)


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


def get_mesh_skel(mesh):
    return mesh.get_editor_property("skeleton")


def set_mesh_skel(mesh, skel):
    """SkeletalMesh 无 set_skeleton 方法；用 set_editor_property('skeleton', x) 并核对是否生效。"""
    try:
        mesh.set_editor_property("skeleton", skel)
    except Exception as e:  # noqa
        info("set_editor_property('skeleton') 异常: %s" % e)
        return False
    cur = mesh.get_editor_property("skeleton")
    ok = bool(cur) and cur.get_path_name() == skel.get_path_name()
    if not ok:
        info("set_editor_property('skeleton') 未生效, 当前=%s" % (cur.get_path_name() if cur else None))
    return ok


def bone_names(mod):
    return [str(n) for n in mod.get_all_bone_names()]


def resolve_mesh_path(ed):
    """资产可能被改名/移动: 依次尝试候选路径, 再按资产注册表模糊查找。"""
    candidates = [MESH_PATH] + MESH_PATH_ALIASES
    for p in candidates:
        if ed.does_asset_exist(p):
            return p
    found = []
    try:
        for asset_path in ed.list_assets(SEARCH_ROOT, True, False):
            name = asset_path.split("/")[-1].split(".")[0]
            if "BusinessSuit" in name or "衣服包裹" in name:
                if ed.find_asset_data(asset_path).asset_class_path.asset_name == "SkeletalMesh":
                    found.append(asset_path)
    except Exception as e:  # noqa
        unreal.log_warning("[fix_unfused] list_assets 搜索异常: %s" % e)
    if len(found) == 1:
        info("按资产注册表找到 SkeletalMesh: %s" % found[0])
        return found[0]
    fail("无法定位 SkeletalMesh 资产。候选路径都不存在，模糊搜索到: %s" % found)


def main():
    ed = unreal.EditorAssetLibrary

    # ---------- 1. 载入资产 ----------
    mesh_path = resolve_mesh_path(ed)
    mesh = unreal.load_asset(mesh_path)
    if not mesh or not isinstance(mesh, unreal.SkeletalMesh):
        fail("无法加载 SkeletalMesh: %s" % mesh_path)
    orig_skel = mesh.get_editor_property("skeleton")
    if not orig_skel:
        fail("该网格体没有绑定骨架")
    info("mesh     = %s" % mesh.get_path_name())
    info("skeleton = %s" % orig_skel.get_path_name())

    # ---------- 2. 读出当前 RefSkeleton ----------
    mod = unreal.SkeletonModifier()
    if not mod.set_skeletal_mesh(mesh):
        fail("SkeletonModifier.set_skeletal_mesh 失败")
    names = bone_names(mod)
    info("当前骨骼数 = %d" % len(names))
    info("首骨 = %s" % (names[0] if names else "?"))

    leafs = [b for b in names if b.endswith(LEAF_SUFFIX)]
    node_bones = [b for b in NODE_BONE_CANDIDATES if b in names and not b.endswith(LEAF_SUFFIX)]
    extras = leafs + node_bones
    kept = [b for b in names if b not in extras]
    info("待删除多余骨骼 = %d (末端骨 %d + 节点骨 %s)"
         % (len(extras), len(leafs), node_bones))
    info("保留骨骼 = %d" % len(kept))
    # 兼容两种中间状态: 566 骨(223 末端骨 + 节点骨) 或已无末端骨只剩节点骨的 343 骨
    if len(kept) != EXPECT_TOTAL or len(node_bones) != 1 or len(leafs) not in (0, 223):
        fail("骨骼构成与预期不符(期望保留=%d、节点骨=1、末端骨=0或223；实际保留=%d 节点骨=%s 末端骨=%d)。"
             % (EXPECT_TOTAL, len(kept), node_bones, len(leafs)))
    node_bone = node_bones[0]
    if any(b.endswith(LEAF_SUFFIX) for b in kept):
        fail("保留列表里仍有 *_end 骨骼")
    if not kept or kept[0] != EXPECT_FIRST:
        fail("删除前保留列表首骨不是 %s (是 %s)" % (EXPECT_FIRST, kept[0] if kept else "?"))

    # 记住 root 的本地姿态(删除节点骨/解除父子后原样写回，保证 RefBonePose 不变)
    root_local = mod.get_bone_transform(EXPECT_FIRST, False)
    info("root 本地姿态(前) = %s" % fmt_tf(root_local))

    # 查看节点骨的结构
    node_parent = str(mod.get_parent_name(node_bone))
    node_children = [str(c) for c in mod.get_children_names(node_bone, False)]
    node_local = mod.get_bone_transform(node_bone, False)
    node_global = mod.get_bone_transform(node_bone, True)
    info("节点骨 %s 的父=%s 直接子=%s" % (node_bone, node_parent, node_children))
    info("节点骨 local: %s | global: %s" % (fmt_tf(node_local), fmt_tf(node_global)))

    # ---------- 3. 删除多余骨骼(只在 modifier 的副本上) ----------
    # 3.1 先删全部末端骨(均为叶子)
    if leafs:
        if not mod.remove_bones(leafs, False):
            fail("remove_bones(末端骨) 返回 false")
    names_after_leaf = bone_names(mod)
    info("删末端骨后骨骼数 = %d" % len(names_after_leaf))
    if any(b.endswith(LEAF_SUFFIX) for b in names_after_leaf):
        fail("仍有 *_end 骨骼未被删除")

    # 3.2 再处理节点骨: 若它还有非多余的子骨，先解除父子关系(避免"唯一根骨不能删"/误删子树)
    if node_bone in names_after_leaf:
        children = [str(c) for c in mod.get_children_names(node_bone, False)]
        real_children = [c for c in children if c != "" and c != "None" and not c.endswith(LEAF_SUFFIX)]
        if real_children:
            none_name = unreal.Name("None")
            for c in real_children:
                okp = mod.parent_bone(c, none_name)
                info("解除父子: %s 脱离 %s -> %s" % (c, node_bone, okp))
        if not mod.remove_bones([node_bone], False):
            info("remove_bones(节点骨) 返回 false，尝试重试...")

    # 3.3 root 本地姿态恢复为删除前的值(避免父链变化导致 RefBonePose['root'] 被改写)
    names_mid = bone_names(mod)
    if EXPECT_FIRST in names_mid:
        okst = mod.set_bone_transform(EXPECT_FIRST, root_local, False)
        root_local_now = mod.get_bone_transform(EXPECT_FIRST, False)
        info("root 本地姿态(后) = %s set=%s" % (fmt_tf(root_local_now), okst))

    # ---------- 4. 提交前校验 ----------
    names_new = bone_names(mod)
    info("删除后骨骼数 = %d, 首骨 = %s" % (len(names_new), names_new[0] if names_new else "?"))
    if len(names_new) != EXPECT_TOTAL:
        fail("删除后骨骼数 = %d，不是 %d" % (len(names_new), EXPECT_TOTAL))
    if node_bone in names_new or any(b.endswith(LEAF_SUFFIX) for b in names_new):
        fail("删除后仍存在多余骨骼: %s" % [b for b in names_new if b.endswith(LEAF_SUFFIX) or b == node_bone][:5])
    if set(names_new) != set(kept):
        fail("删除后骨骼集合与预期保留集合不一致")
    if names_new[0] != EXPECT_FIRST:
        fail("删除后首骨不是 %s (是 %s)" % (EXPECT_FIRST, names_new[0]))
    info("校验通过: 新 RefSkeleton 与 MetaHuman 骨架骨名集合一致")

    # ---------- 5. 直接提交 + 立即清除共享骨架的内存脏标记 ----------
    # 说明: 网格体引用的骨架资产本来就是 /MetaHumanCharacter/.../metahuman_base_skel(引用没指错, 无需换);
    #       不兼容的是网格体自带的 RefSkeleton(多 1 根节点骨)。commit 会:
    #         SetRefSkeleton(342 骨) -> 按索引追踪重映射权重 -> 重建 LOD -> PreCommitSkeleton 兼容检查 -> SimpleMerge
    #       SimpleMerge 对共享骨架只做"所有网格骨都已存在"的合并: 不改 ReferenceSkeleton/BoneTree, 仅清缓存;
    #       但引擎会把骨架对象标成 dirty(只是内存标志)。提交后立刻 set_dirty_flag(skel, False) 清掉, 不落盘。
    # 先清掉上一轮遗留的临时骨架副本(若存在)
    if ed.does_asset_exist(TMP_SKEL_PATH):
        try:
            ed.delete_asset(TMP_SKEL_PATH)
        except Exception as e:  # noqa
            info("清理遗留临时骨架提示: %s" % e)
    if ed.does_directory_exist(TMP_DIR):
        try:
            ed.delete_directory(TMP_DIR)
        except Exception as e:  # noqa
            info("清理遗留临时目录提示: %s" % e)

    skel_before = orig_skel.get_path_name()
    try:
        sub = unreal.get_editor_subsystem(unreal.EditorAssetSubsystem)
    except Exception as e:  # noqa
        sub = None
        info("获取 EditorAssetSubsystem 失败: %s" % e)

    commit_ok = False
    try:
        commit_ok = bool(mod.commit_skeleton_to_skeletal_mesh())
        info("commit_skeleton_to_skeletal_mesh() = %s" % commit_ok)
    finally:
        try:
            if hasattr(mesh, "post_edit_change"):
                mesh.post_edit_change()
        except Exception as e:  # noqa
            info("post_edit_change 调用提示: %s" % e)
        # 清除共享骨架仅内存的脏标记(避免它进入"保存全部/退出保存"提示)
        if sub is not None:
            try:
                cleared = sub.set_dirty_flag(orig_skel, False)
                info("清除共享骨架内存脏标记: %s" % cleared)
            except Exception as e:  # noqa
                info("清除骨架脏标记异常(仅内存标志, 请勿保存骨架): %s" % e)
        try:
            cur_skel = mesh.get_editor_property("skeleton")
            info("mesh.skeleton = %s (未改变: %s)"
                 % (cur_skel.get_path_name(), cur_skel.get_path_name() == skel_before))
        except Exception as e:  # noqa
            info("读取 mesh.skeleton 提示: %s" % e)

    if not commit_ok:
        fail("提交失败(commit 返回 false 或弹窗被取消)")

    # ---------- 6. 保存 mesh ----------
    saved = ed.save_loaded_asset(mesh, False)
    info("save_loaded_asset(mesh) = %s" % saved)
    if not saved:
        fail("保存网格体资产失败")

    # 复核: 重新用 modifier 读回骨架
    mod2 = unreal.SkeletonModifier()
    ok2 = mod2.set_skeletal_mesh(mesh)
    names_final = bone_names(mod2) if ok2 else []
    info("保存后复核: 骨骼数=%d 首骨=%s skeleton=%s"
         % (len(names_final), names_final[0] if names_final else "?",
            mesh.get_editor_property("skeleton").get_path_name()))
    if len(names_final) != EXPECT_TOTAL:
        fail("保存后复核骨骼数异常 = %d" % len(names_final))

    info("=== DONE ===")
    info("SKM RefSkeleton 已恢复为 %d 根骨，与 metahuman_base_skel 一致。" % EXPECT_TOTAL)
    info("注意: 共享骨架 metahuman_base_skel 数据未被修改(仅提交时清了缓存+脏标记已清除)；磁盘上该原生文件未被写入。")


main()
