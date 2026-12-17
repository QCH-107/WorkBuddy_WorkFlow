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
