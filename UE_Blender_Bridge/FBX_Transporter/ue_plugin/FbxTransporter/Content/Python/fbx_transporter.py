# -*- coding: utf-8 -*-
"""FbxTransporter —— 旧 FBX 管线一键修复（UE 编辑器插件，纯 Python 内容插件）

入口：内容浏览器右键 SkeletalMesh 资产 -> “骨骼 / Skeleton” 子菜单 -> “旧FBX管线一键修复”

修复流程（等价于 2026-12-18 手工验证过的旧管线回导脚本）：
  1. 读取资产当前 asset_import_data 中记录的源 FBX（extract_filenames 的第 0 个存在的文件）。
  2. 运行时关掉 Interchange 导入开关：
       Interchange.FeatureFlags.Import.Enable = 0
       Interchange.FeatureFlags.Import.FBX    = 0
     （否则 ConvertImportData 会把旧的 FbxSkeletalMeshImportData 强转成 InterchangeAssetImportData，
       FbxFactory 重导会报 “提供的源数据中没有要导入的内容”。）
  3. 以 mesh 为 outer 新建 FbxSkeletalMeshImportData（FBXICT_ALL），写回 0/1/2 三个源文件名，
     阈值清零（不焊接顶点）+ FBXNIM_IMPORT_NORMALS。
  4. FbxImportUI(skeleton=mesh.skeleton, import_as_skeletal=True, materials/textures/anim/physics=False)
     + AssetImportTask(factory=FbxFactory(), automated=True, replace_existing=True) 同步重导。
  5. 复核：顶点数 / LOD 数 / 骨架未变 / 材质槽与材质接口未变 / import_data 类为
     FbxSkeletalMeshImportData / RefSkeleton 与目标骨架骨数一致、首骨为 root、无 root_00x 与 *_end 多余骨。
  6. 全部通过才保存资产；最后恢复 Interchange 开关；清掉共享骨架的内存脏标记（避免误存共享骨架）。
  7. 结果写入 Saved/FbxTransporter/reports/repair_*.json 与 last_report.json。

可选配置：<Project>/Saved/FbxTransporter/config.json（不存在则用默认值）
  {
    "zero_thresholds": true,          // 是否把 4 个焊接阈值设为 0（默认 true）
    "verts_tolerance": 8,             // 顶点数允许漂移
    "require_root_bone": true,        // 是否要求首骨 == root_bone_name
    "root_bone_name": "root",
    "assets": {                       // 按资产覆盖（例如 asset_import_data 丢失时手工指定 FBX）
      "/Game/items/.../SKM_xxx": {"fbx": "D:/path/SKM_xxx.fbx", "zero_thresholds": false, "verts_tolerance": 600}
    }
  }
"""
import json
import os
import re
import time
import traceback

import unreal

PREFIX = "[FbxTransporter]"
PLUGIN_NAME = "FbxTransporter"
MENU_SUBMENU = "ContentBrowser.AssetContextMenu.SkeletalMesh.SkeletonSubmenu"
MENU_SECTION = "SkeletonMenu"
ENTRY_NAME = "FbxTransporter_LegacyRepair"
PYTHON_CMD = "import fbx_transporter; fbx_transporter.repair_from_menu()"
IC_CVARS = ("Interchange.FeatureFlags.Import.Enable", "Interchange.FeatureFlags.Import.FBX")

DEFAULT_CFG = {
    "zero_thresholds": True,
    "verts_tolerance": 8,
    "require_root_bone": True,
    "root_bone_name": "root",
    "assets": {},
}

_registered = False


# --------------------------------------------------------------------------
# logging / paths / config
# --------------------------------------------------------------------------
def log(msg):
    unreal.log("%s %s" % (PREFIX, msg))


def warn(msg):
    unreal.log_warning("%s %s" % (PREFIX, msg))


def err(msg):
    unreal.log_error("%s %s" % (PREFIX, msg))


def _saved_dir():
    try:
        base = str(unreal.Paths.project_saved_dir()).replace("\\", "/")
    except Exception:
        base = ""
    if not base:
        base = os.path.abspath("Saved").replace("\\", "/")
    d = base.rstrip("/") + "/" + PLUGIN_NAME
    os.makedirs(os.path.join(d, "reports"), exist_ok=True)
    return d


def load_config():
    cfg = dict(DEFAULT_CFG)
    cfg["assets"] = {}
    p = os.path.join(_saved_dir(), "config.json")
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as fh:
                user = json.load(fh)
            if isinstance(user, dict):
                for k in ("zero_thresholds", "verts_tolerance", "require_root_bone", "root_bone_name"):
                    if k in user:
                        cfg[k] = user[k]
                if isinstance(user.get("assets"), dict):
                    cfg["assets"] = user["assets"]
        except Exception:
            warn("config.json 读取失败，使用默认配置: " + traceback.format_exc())
    return cfg


def _write_json(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
    except Exception:
        warn("写报告失败 %s: %s" % (path, traceback.format_exc()))


# --------------------------------------------------------------------------
# unreal helpers
# --------------------------------------------------------------------------
def _asset_identity(mesh):
    """返回 (package_path, dest_path, dest_name, object_name)"""
    full = str(mesh.get_path_name())            # /Game/a/b/SKM_x.SKM_x
    pkg = full.rsplit(".", 1)[0]                # /Game/a/b/SKM_x
    dest_path, dest_name = pkg.rsplit("/", 1)   # /Game/a/b , SKM_x
    obj_name = full.rsplit(".", 1)[1] if "." in full else dest_name
    return pkg, dest_path, dest_name, obj_name


def _bone_names(mesh):
    try:
        mod = unreal.SkeletonModifier()
        if not mod.set_skeletal_mesh(mesh):
            return None, "SkeletonModifier.set_skeletal_mesh 返回 False"
        return [str(n) for n in mod.get_all_bone_names()], None
    except Exception:
        return None, traceback.format_exc()


def _snapshot(mesh):
    s = {}
    try:
        s["verts"] = int(unreal.EditorSkeletalMeshLibrary.get_num_verts(mesh, 0))
    except Exception as exc:
        s["verts"] = "<ERR %s>" % exc
    try:
        s["lod_count"] = int(unreal.EditorSkeletalMeshLibrary.get_lod_count(mesh))
    except Exception as exc:
        s["lod_count"] = "<ERR %s>" % exc
    try:
        skel = mesh.get_editor_property("skeleton")
        s["skeleton"] = skel.get_path_name() if skel else None
    except Exception as exc:
        s["skeleton"] = "<ERR %s>" % exc
    try:
        mats = mesh.get_editor_property("materials")
        s["materials"] = []
        for m in mats:
            mi = m.get_editor_property("material_interface")
            s["materials"].append([
                str(m.get_editor_property("material_slot_name")),
                mi.get_path_name() if mi else None,
            ])
    except Exception as exc:
        s["materials"] = "<ERR %s>" % exc
    try:
        ad = mesh.get_editor_property("asset_import_data")
        s["import_data_class"] = ad.get_class().get_name() if ad else None
        s["import_data_files"] = [str(x) for x in ad.extract_filenames()] if ad else []
    except Exception as exc:
        s["import_data_class"] = "<ERR %s>" % exc
        s["import_data_files"] = []
    names, e = _bone_names(mesh)
    if names is None:
        s["bone_count"] = None
        s["first_bone"] = None
        s["root_like"] = None
        s["bone_err"] = e
    else:
        s["bone_count"] = len(names)
        s["first_bone"] = names[0] if names else None
        s["root_like"] = [n for n in names if re.match(r"^root(_\d+)?$", n, re.I)]
        s["leaf_bones"] = [n for n in names if n.endswith("_end")]
    return s


def _cvar_bool(name):
    return bool(unreal.SystemLibrary.get_console_variable_bool_value(name))


def _set_cvar_bool(name, val):
    unreal.SystemLibrary.execute_console_command(None, "%s %d" % (name, 1 if val else 0))


def _interchange_off():
    orig = {}
    for cv in IC_CVARS:
        try:
            orig[cv] = _cvar_bool(cv)
            _set_cvar_bool(cv, False)
        except Exception:
            warn("关闭 cvar 失败 %s: %s" % (cv, traceback.format_exc()))
    return orig


def _interchange_restore(orig):
    for cv, val in orig.items():
        try:
            _set_cvar_bool(cv, bool(val))
        except Exception:
            warn("恢复 cvar 失败 %s: %s" % (cv, traceback.format_exc()))


def _clear_skeleton_dirty(skel):
    if skel is None:
        return None
    try:
        sub = unreal.get_editor_subsystem(unreal.EditorAssetSubsystem)
        if sub is not None:
            return bool(sub.set_dirty_flag(skel, False))
    except Exception:
        warn("清除骨架脏标记失败(仅内存标志): " + traceback.format_exc()[-300:])
    return None


def _reload_package_best_effort(mesh):
    """失败时尽量丢弃内存里的半成品改动（重新从磁盘载入包）。"""
    try:
        pkg = mesh.get_outermost()
        if hasattr(unreal, "EditorLoadingAndSavingUtils") and hasattr(unreal.EditorLoadingAndSavingUtils, "reload_packages"):
            unreal.EditorLoadingAndSavingUtils.reload_packages([pkg])
            return True
    except Exception:
        warn("reload_packages 回滚失败: " + traceback.format_exc()[-300:])
    return False


# --------------------------------------------------------------------------
# core repair
# --------------------------------------------------------------------------
def repair_asset(asset, cfg=None):
    """对单个 SkeletalMesh 资产执行旧 FBX 管线重导修复。返回 report dict。"""
    cfg = cfg or load_config()
    if isinstance(asset, str):
        mesh = unreal.EditorAssetLibrary.load_asset(asset)
    else:
        mesh = asset
    rep = {"tag": "FbxTransporter", "steps": [], "ok": False,
           "started": time.strftime("%Y-%m-%d %H:%M:%S")}

    def step(name, ok, **kw):
        rec = {"step": name, "ok": bool(ok)}
        rec.update(kw)
        rep["steps"].append(rec)
        (log if ok else err)("%s: step %s ok=%s %s" % (rep.get("asset_name", "?"), name, ok,
                                                       json.dumps(kw, ensure_ascii=False)[:400]))
        return ok

    if not mesh or not isinstance(mesh, unreal.SkeletalMesh):
        step("load_asset", False, error="不是 SkeletalMesh 或资产不存在: %s" % str(asset)[:200])
        return rep

    pkg, dest_path, dest_name, _ = _asset_identity(mesh)
    rep["asset_path"] = pkg
    rep["asset_name"] = dest_name
    acfg = dict(cfg.get("assets", {}).get(pkg, {}) or {})
    zero_thr = bool(acfg.get("zero_thresholds", cfg.get("zero_thresholds", True)))
    v_tol = int(acfg.get("verts_tolerance", cfg.get("verts_tolerance", 8)))
    root_name = str(acfg.get("root_bone_name", cfg.get("root_bone_name", "root")))
    require_root = bool(acfg.get("require_root_bone", cfg.get("require_root_bone", True)))

    before = _snapshot(mesh)
    rep["before"] = before

    # ---- pick source FBX ----
    files = before.get("import_data_files") or []
    fbx = str(acfg.get("fbx") or "").replace("\\", "/")
    if not fbx or not os.path.isfile(fbx):
        fbx = ""
        for f in files:
            f = str(f).replace("\\", "/")
            if f and os.path.isfile(f):
                fbx = f
                break
    if not fbx:
        step("source_fbx", False, files=files, error="找不到可用的源 FBX（asset_import_data 无记录且 config.assets 未指定）")
        return rep
    step("source_fbx", True, fbx=fbx, size=os.path.getsize(fbx))

    skel = mesh.get_editor_property("skeleton")
    if skel is None:
        step("skeleton", False, error="资产没有绑定骨架")
        return rep
    expect_skel = str(skel.get_path_name())

    # ---- turn Interchange off ----
    orig_ic = _interchange_off()
    step("interchange_off", True, orig=orig_ic,
         now={cv: _cvar_bool(cv) for cv in IC_CVARS})
    saved = False
    try:
        # ---- craft FbxSkeletalMeshImportData (outer = mesh so it serializes with the package) ----
        try:
            data = unreal.new_object(unreal.FbxSkeletalMeshImportData, outer=mesh)
            data.set_editor_property("import_content_type", unreal.FBXImportContentType.FBXICT_ALL)
            for idx, label in ((0, ""), (1, "Geometry"), (2, "Skinning")):
                data.scripted_add_filename(fbx, idx, label)
            tuned = {}
            for prop in ("threshold_position", "threshold_tangent_normal", "threshold_uv", "morph_threshold_position"):
                try:
                    tuned[prop] = str(data.get_editor_property(prop))
                    if zero_thr:
                        data.set_editor_property(prop, 0.0)
                        tuned[prop] += " -> " + str(data.get_editor_property(prop))
                except Exception as exc:
                    tuned[prop] = "<ERR %s>" % str(exc)[:80]
            try:
                nim = getattr(unreal.FBXNormalImportMethod, "FBXNIM_IMPORT_NORMALS", None)
                if nim is not None:
                    data.set_editor_property("normal_import_method", nim)
                tuned["normal_import_method"] = str(data.get_editor_property("normal_import_method"))
            except Exception as exc:
                tuned["normal_import_method"] = "<ERR %s>" % str(exc)[:80]
            got_files = [str(x) for x in data.extract_filenames()]
            mesh.set_editor_property("asset_import_data", data)
            got = mesh.get_editor_property("asset_import_data")
            step("attach_import_data",
                 got is not None and got.get_class().get_name() == "FbxSkeletalMeshImportData",
                 data_name=data.get_name(), files=got_files, tuned=tuned)
        except Exception:
            step("attach_import_data", False, exc=traceback.format_exc())
            return rep

        # ---- FbxImportUI ----
        try:
            ui = unreal.FbxImportUI()
            ui.set_editor_property("mesh_type_to_import", unreal.FBXImportType.FBXIT_SKELETAL_MESH)
            ui.set_editor_property("skeleton", skel)
            ui.set_editor_property("automated_import_should_detect_type", False)
            ui.set_editor_property("import_as_skeletal", True)
            ui.set_editor_property("import_mesh", True)
            ui.set_editor_property("import_materials", False)
            ui.set_editor_property("import_textures", False)
            ui.set_editor_property("import_animations", False)
            ui.set_editor_property("create_physics_asset", False)
            ui.set_editor_property("skeletal_mesh_import_data", data)
            step("build_import_ui", True)
        except Exception:
            step("build_import_ui", False, exc=traceback.format_exc())
            return rep

        # ---- AssetImportTask (legacy FbxFactory, synchronous) ----
        try:
            task = unreal.AssetImportTask()
            task.set_editor_property("filename", fbx)
            task.set_editor_property("destination_path", dest_path)
            task.set_editor_property("destination_name", dest_name)
            task.set_editor_property("factory", unreal.FbxFactory())
            task.set_editor_property("options", ui)
            task.set_editor_property("automated", True)
            task.set_editor_property("replace_existing", True)
            task.set_editor_property("replace_existing_settings", False)
            task.set_editor_property("save", False)
            try:
                task.set_editor_property("async", False)
            except Exception:
                pass
            step("build_task", True)
        except Exception:
            step("build_task", False, exc=traceback.format_exc())
            return rep

        try:
            tools = unreal.AssetToolsHelpers.get_asset_tools()
            tools.import_asset_tasks([task])
            paths = [str(x) for x in task.get_editor_property("imported_object_paths")]
            step("import_asset_tasks", True, imported_object_paths=paths)
        except Exception:
            step("import_asset_tasks", False, exc=traceback.format_exc())
            return rep

        # ---- post checks ----
        try:
            unreal.SystemLibrary.collect_garbage()
        except Exception:
            pass
        mesh2 = unreal.EditorAssetLibrary.load_asset(pkg)
        after = _snapshot(mesh2)
        rep["after"] = after

        bv, av = before.get("verts"), after.get("verts")
        ok_verts = isinstance(av, int) and isinstance(bv, int) and abs(av - bv) <= v_tol
        ok_lod = after.get("lod_count") == before.get("lod_count")
        ok_skel = after.get("skeleton") == expect_skel
        bm, am = before.get("materials"), after.get("materials")
        ok_mats = (isinstance(bm, list) and isinstance(am, list) and len(bm) == len(am)
                   and all(b[0] == a[0] and b[1] == a[1] for b, a in zip(bm, am)))
        ok_idata = after.get("import_data_class") == "FbxSkeletalMeshImportData"

        # skeleton/bone checks: RefSkeleton must match target skeleton (count / root bone / no leftovers)
        bone_issues = []
        try:
            expect_total = int(len(skel.get_editor_property("bone_tree")))
        except Exception as exc:
            expect_total = None
            bone_issues.append("读取 bone_tree 失败: %s" % str(exc)[:100])
        bc = after.get("bone_count")
        if bc is None:
            bone_issues.append("读取 RefSkeleton 失败: %s" % str(after.get("bone_err"))[:200])
        else:
            if expect_total is not None and bc != expect_total:
                bone_issues.append("骨数 %d != 骨架 %d" % (bc, expect_total))
            if require_root and after.get("first_bone") != root_name:
                bone_issues.append("首骨为 %r，应为 %r" % (after.get("first_bone"), root_name))
            extra_roots = [n for n in (after.get("root_like") or []) if n.lower() != root_name.lower()]
            if extra_roots:
                bone_issues.append("存在多余根骨 %s" % extra_roots[:5])
            leafs = after.get("leaf_bones") or []
            if leafs:
                bone_issues.append("存在末端骨 %d 根(如 %s)" % (len(leafs), leafs[:3]))
        ok_bones = len(bone_issues) == 0 and bc is not None

        post_ok = ok_verts and ok_lod and ok_skel and ok_mats and ok_idata and ok_bones
        step("postcheck", post_ok,
             verts_ok=ok_verts, verts_before=bv, verts_after=av, verts_tolerance=v_tol,
             lod_ok=ok_lod, skel_ok=ok_skel, mats_ok=ok_mats, import_data_ok=ok_idata,
             bones_ok=ok_bones, bone_count=bc, expect_bone_count=expect_total,
             first_bone=after.get("first_bone"), root_like=after.get("root_like"),
             bone_issues=bone_issues)
        if not post_ok:
            step("save", False, reason="post-check failed, not saving")
            _reload_package_best_effort(mesh2)
            return rep

        # ---- save ----
        try:
            saved = bool(unreal.EditorAssetLibrary.save_loaded_asset(mesh2, False))
            step("save", saved, saved=saved)
        except Exception:
            step("save", False, exc=traceback.format_exc())
            return rep

        # shared skeleton must stay untouched: drop its in-memory dirty flag so "Save All" cannot write it
        cleared = _clear_skeleton_dirty(skel)
        step("clear_skeleton_dirty", True, cleared=cleared)

        return rep
    finally:
        _interchange_restore(orig_ic)
        rep["interchange_restored"] = {cv: _cvar_bool(cv) for cv in IC_CVARS}
        rep["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
        # ok 只有当 postcheck 通过且 save 成功时才为 True（saved 只在两者都成功后才会被置 True）
        rep["ok"] = bool(saved)
        tag = re.sub(r"[^0-9A-Za-z_\-]+", "_", str(rep.get("asset_name") or "asset"))[:60]
        name = "%s_%s.json" % (time.strftime("%Y%m%d_%H%M%S"), tag)
        _write_json(os.path.join(_saved_dir(), "reports", name), rep)


def repair_assets(assets, cfg=None):
    """批量修复；assets 可为资产路径字符串列表或 SkeletalMesh 对象列表。返回 report 列表。"""
    cfg = cfg or load_config()
    out = []
    for a in assets:
        try:
            r = repair_asset(a, cfg)
        except Exception:
            r = {"asset_name": str(a), "steps": [{"step": "fatal", "ok": False, "exc": traceback.format_exc()}], "ok": False}
        out.append(r)
    try:
        _write_json(os.path.join(_saved_dir(), "last_report.json"),
                    {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "results": out})
    except Exception:
        pass
    return out


# --------------------------------------------------------------------------
# menu entry
# --------------------------------------------------------------------------
def register_menu():
    """把“旧FBX管线一键修复”挂到 SKM 资产右键菜单 -> 骨骼(Skeleton) 子菜单。可重复调用（幂等）。"""
    global _registered
    try:
        menus = unreal.ToolMenus.get()
        menu = menus.extend_menu(MENU_SUBMENU)
        if menu is None:
            # 子菜单只有在资产右键时才由引擎创建；先注册一个同名扩展菜单也能在生成时被合并
            warn("extend_menu 返回 None: %s" % MENU_SUBMENU)
            return False
        entry = unreal.ToolMenuEntry(name=ENTRY_NAME, type=unreal.MultiBlockType.MENU_ENTRY)
        entry.set_label("旧FBX管线一键修复")
        entry.set_tool_tip("关闭 Interchange 开关，用旧 FbxFactory 管线重建 FbxSkeletalMeshImportData 并同步重导该骨骼网格体的源 FBX，"
                           "修复骨架不兼容(root_00x/*_end 等多余骨)与 ImportData 被接管的问题；复核通过才保存。")
        try:
            entry.set_icon(unreal.ScriptSlateIcon("EditorStyle", "Icons.Refresh"))
        except Exception:
            pass
        entry.set_string_command(unreal.ToolMenuStringCommandType.PYTHON, "", PYTHON_CMD)
        menu.add_menu_entry(MENU_SECTION, entry)
        menus.refresh_all_widgets()
        _registered = True
        log("menu entry registered: %s -> [%s]" % (MENU_SUBMENU, ENTRY_NAME))
        return True
    except Exception:
        err("register_menu failed: " + traceback.format_exc())
        return False


def _dialog(title, text, ok=True):
    unreal.log("%s %s: %s" % (PREFIX, title, text.replace("\n", " | ")))
    try:
        unreal.EditorDialog.show_message(title, text, unreal.AppMsgType.OK)
    except Exception:
        warn("EditorDialog.show_message 失败: " + traceback.format_exc()[-200:])


def repair_from_menu():
    """菜单点击入口：对内容浏览器当前选中的 SkeletalMesh 执行一键修复，并弹窗汇总结果。"""
    try:
        assets = []
        try:
            assets = [a for a in unreal.EditorUtilityLibrary.get_selected_assets() if isinstance(a, unreal.SkeletalMesh)]
        except Exception:
            warn("读取选中资产失败: " + traceback.format_exc()[-200:])
        if not assets:
            _dialog("旧FBX管线一键修复", "请先在内容浏览器中选中至少一个骨骼网格体(SkeletalMesh)资产。", ok=False)
            return []
        results = repair_assets(assets)
        lines = []
        all_ok = True
        for r in results:
            name = r.get("asset_name") or r.get("asset_path") or "?"
            if r.get("ok"):
                a = r.get("after") or {}
                lines.append("[成功] %s\n    顶点 %s → %s | 骨数 %s (首骨 %s) | 已保存" % (
                    name, (r.get("before") or {}).get("verts"), a.get("verts"),
                    a.get("bone_count"), a.get("first_bone")))
            else:
                all_ok = False
                bad = [s["step"] for s in r.get("steps", []) if not s.get("ok")]
                detail = ""
                for s in r.get("steps", []):
                    if s["step"] == "postcheck" and not s.get("ok"):
                        detail = "; ".join(
                            [k for k in ("verts_ok", "lod_ok", "skel_ok", "mats_ok", "import_data_ok", "bones_ok")
                             if not s.get(k)] + (s.get("bone_issues") or []))
                lines.append("[失败] %s\n    失败步骤: %s%s\n    资产未保存(已尽量回滚内存改动)" % (
                    name, ", ".join(bad), ("\n    " + detail) if detail else ""))
        title = "旧FBX管线一键修复 - %s" % ("全部成功" if all_ok else "存在失败")
        _dialog(title, "\n\n".join(lines), ok=all_ok)
        return results
    except Exception:
        err("repair_from_menu fatal: " + traceback.format_exc())
        _dialog("旧FBX管线一键修复", "发生未预期异常，详见输出日志:\n" + traceback.format_exc()[-500:], ok=False)
        return []
