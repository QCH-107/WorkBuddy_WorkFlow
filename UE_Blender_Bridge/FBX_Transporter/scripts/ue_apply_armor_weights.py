# -*- coding: utf-8 -*-
"""Reimport Blender-edited weight FBX back into existing UE SkeletalMesh (SKM) assets through the LEGACY FBX pipeline.

Run inside the running UE editor (Output Log Cmd box):
    py "<abs path>/ue_apply_armor_weights.py"

Flow (see ../docs/01): toggle Interchange FBX flags OFF (runtime cvars only, restored at the end)
  -> attach a mesh-outered FbxSkeletalMeshImportData (3 source files, FBXICT_ALL)
  -> FbxImportUI(skeleton = existing skeleton, no material/texture/anim import) + AssetImportTask(factory=FbxFactory)
  -> import_asset_tasks() -> UFbxFactory::FactoryCreateFile -> FrmReimportManager -> UReimportFbxSkeletalMeshFactory::Reimport
  -> post-check (verts / LOD / skeleton / materials / import-data class) -> save.

CONFIG (edit below before reuse):
  OUT_DIR : work dir holding todo.json, reports and out/<clean fbx>
  ASSETS  : tag -> {asset_path, dest_path, dest_name, fbx, expect_verts[, zero_thresholds][, verts_tolerance]}
  todo.json : JSON list of tags to process, e.g. ["chest"] or ["chest","skirt","boots"]
Reports: apply_report_<tag>.json / apply_report_all.json (in OUT_DIR).
"""
import json
import os
import traceback

import unreal

OUT_DIR = r"D:/blender/_weightpaint_work/armor_weights"   # <-- EDIT: work dir (todo.json / reports / out/)
PREFIX = "[armor]"
CLEAN_FBX_DIR = OUT_DIR.replace("\\", "/") + "/out"

ASSETS = {
    "chest": {
        "asset_path": "/Game/items/Meshs/服装/铠甲1/胸甲/SKM_胸甲（带材质）",
        "dest_path": "/Game/items/Meshs/服装/铠甲1/胸甲",
        "dest_name": "SKM_胸甲（带材质）",
        "fbx": CLEAN_FBX_DIR + "/SKM_chest_weights.fbx",
        "expect_verts": 12971,
    },
    "skirt": {
        "asset_path": "/Game/items/Meshs/服装/铠甲1/裙甲/SKM_裙甲（带材质）",
        "dest_path": "/Game/items/Meshs/服装/铠甲1/裙甲",
        "dest_name": "SKM_裙甲（带材质）",
        "fbx": CLEAN_FBX_DIR + "/SKM_skirt_weights.fbx",
        "expect_verts": 29490,
    },
    "boots": {
        "asset_path": "/Game/items/Meshs/服装/铠甲1/鞋裤/SKM_鞋裤（带材质）",
        "dest_path": "/Game/items/Meshs/服装/铠甲1/鞋裤",
        "dest_name": "SKM_鞋裤（带材质）",
        "fbx": CLEAN_FBX_DIR + "/SKM_boots_weights.fbx",
        "expect_verts": 19769,
        "zero_thresholds": False,  # keep default wedge-merge thresholds
        "verts_tolerance": 600,  # ImportNormals splits 504 hard-edge wedges on the legacy FBX path (19769 -> 20273)
    },
}
EXPECT_SKELETON = "/MetaHumanCharacter/Female/Medium/NormalWeight/Body/metahuman_base_skel.metahuman_base_skel"


def log(msg):
    unreal.log(f"{PREFIX} {msg}")


def snapshot(mesh):
    s = {}
    s["object"] = str(mesh)
    s["num_verts_lod0"] = None
    try:
        s["num_verts_lod0"] = int(unreal.EditorSkeletalMeshLibrary.get_num_verts(mesh, 0))
    except Exception as exc:
        s["num_verts_lod0"] = f"<ERR {exc}>"
    try:
        s["lod_count"] = int(unreal.EditorSkeletalMeshLibrary.get_lod_count(mesh))
    except Exception as exc:
        s["lod_count"] = f"<ERR {exc}>"
    try:
        skel = mesh.get_editor_property("skeleton")
        s["skeleton"] = skel.get_path_name() if skel else None
    except Exception as exc:
        s["skeleton"] = f"<ERR {exc}>"
    try:
        mats = mesh.get_editor_property("materials")
        s["materials"] = []
        for m in mats:
            mi = m.get_editor_property("material_interface")
            s["materials"].append([
                str(m.get_editor_property("material_slot_name")),
                str(m.get_editor_property("imported_material_slot_name")),
                mi.get_path_name() if mi else None,
            ])
    except Exception as exc:
        s["materials"] = f"<ERR {exc}>"
    try:
        ad = mesh.get_editor_property("asset_import_data")
        s["import_data_class"] = ad.get_class().get_name() if ad else None
        s["import_data_files"] = [str(x) for x in ad.extract_filenames()] if ad else []
    except Exception as exc:
        s["import_data_class"] = f"<ERR {exc}>"
    return s


def dump(tag, rep):
    with open(os.path.join(OUT_DIR, f"apply_report_{tag}.json"), "w", encoding="utf-8") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=1)


def read_todo():
    with open(os.path.join(OUT_DIR, "todo.json"), "r", encoding="utf-8") as fh:
        return json.load(fh)


def process(tag):
    cfg = ASSETS[tag]
    rep = {"tag": tag, "cfg": cfg, "steps": []}

    def step(name, ok, **kw):
        rec = {"step": name, "ok": bool(ok)}
        rec.update(kw)
        rep["steps"].append(rec)
        log(f"{tag}: step {name} ok={ok} {json.dumps(kw, ensure_ascii=False)[:300]}")
        dump(tag, rep)
        return ok

    # ---- pre checks ----
    mesh = unreal.EditorAssetLibrary.load_asset(cfg["asset_path"])
    if not mesh:
        step("load_asset", False, error="asset not found")
        return rep
    before = snapshot(mesh)
    rep["before"] = before
    dump(tag, rep)
    if before.get("skeleton") != EXPECT_SKELETON:
        step("precheck_skeleton", False, skeleton=before.get("skeleton"))
        return rep
    if not os.path.isfile(cfg["fbx"]):
        step("precheck_fbx", False, fbx=cfg["fbx"])
        return rep
    step("precheck", True, verts=before["num_verts_lod0"], expect_verts=cfg["expect_verts"],
         lod_count=before.get("lod_count"), in_sync=(before.get("num_verts_lod0") == cfg["expect_verts"]))

    # ---- craft FbxSkeletalMeshImportData (outered to mesh so it serializes with the package) ----
    try:
        data = unreal.new_object(unreal.FbxSkeletalMeshImportData, outer=mesh)
        data.set_editor_property("import_content_type", unreal.FBXImportContentType.FBXICT_ALL)
        for idx, label in ((0, ""), (1, "Geometry"), (2, "Skinning")):
            data.scripted_add_filename(cfg["fbx"], idx, label)
        # keep vertex count identical: disable merge thresholds; keep FBX normals, recompute tangents (MikkTSpace)
        tuned = {}
        for prop in ("threshold_position", "threshold_tangent_normal", "threshold_uv", "morph_threshold_position"):
            try:
                tuned[prop] = str(data.get_editor_property(prop))
                if cfg.get("zero_thresholds", True):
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
        files = [str(x) for x in data.extract_filenames()]
        mesh.set_editor_property("asset_import_data", data)
        got = mesh.get_editor_property("asset_import_data")
        step("attach_import_data", got is not None and got.get_class().get_name() == "FbxSkeletalMeshImportData",
             data_name=data.get_name(), outer=data.get_outer().get_name(), files=files,
             content_type=str(data.get_editor_property("import_content_type")), tuned=tuned)
    except Exception:
        step("attach_import_data", False, exc=traceback.format_exc())
        return rep

    # ---- build FbxImportUI ----
    try:
        skel = mesh.get_editor_property("skeleton")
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

    # ---- build task ----
    try:
        task = unreal.AssetImportTask()
        task.set_editor_property("filename", cfg["fbx"])
        task.set_editor_property("destination_path", cfg["dest_path"])
        task.set_editor_property("destination_name", cfg["dest_name"])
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

    # ---- run import task (synchronous) ----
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
    mesh2 = unreal.EditorAssetLibrary.load_asset(cfg["asset_path"])
    after = snapshot(mesh2)
    rep["after"] = after
    dump(tag, rep)
    # legacy full reimport rebuilds the vertex buffer from the FBX (thresholds=0 -> no welding); allow tiny wedge-count drift
    av = after.get("num_verts_lod0")
    ok_verts = isinstance(av, int) and abs(av - cfg["expect_verts"]) <= cfg.get("verts_tolerance", 8)
    ok_lod = after.get("lod_count") == before.get("lod_count")
    ok_skel = after.get("skeleton") == before.get("skeleton")
    # full legacy reimport rebuilds material slots from the FBX: slot name + bound material interface must stay identical
    ok_mats = False
    try:
        bm, am = before.get("materials"), after.get("materials")
        ok_mats = isinstance(bm, list) and isinstance(am, list) and len(bm) == len(am) and all(
            b[0] == a[0] and b[2] == a[2] for b, a in zip(bm, am))
    except Exception:
        ok_mats = False
    ok_idata = after.get("import_data_class") == "FbxSkeletalMeshImportData"
    post_ok = ok_verts and ok_lod and ok_skel and ok_mats and ok_idata
    step("postcheck", post_ok,
         verts_ok=ok_verts, verts_after=av, verts_expect=cfg["expect_verts"], lod_ok=ok_lod, skel_ok=ok_skel,
         mats_ok=ok_mats, import_data_ok=ok_idata)
    if not post_ok:
        step("save", False, reason="post-check failed, not saving")
        return rep

    # ---- save ----
    try:
        saved = unreal.EditorAssetLibrary.save_loaded_asset(mesh2, False)
        step("save", bool(saved), saved=bool(saved))
    except Exception:
        step("save", False, exc=traceback.format_exc())
    return rep


if __name__ == "__main__":
    overall = {}
    # Interchange FBX import must be OFF so the legacy UFbxFactory/ReimportFbxSkeletalMeshFactory path is used
    # (otherwise ConvertImportData turns the legacy Fbx import data into InterchangeAssetImportData and reimport fails).
    ic_cvars = ("Interchange.FeatureFlags.Import.Enable", "Interchange.FeatureFlags.Import.FBX")
    ic_orig = {}
    for cv in ic_cvars:
        try:
            ic_orig[cv] = bool(unreal.SystemLibrary.get_console_variable_bool_value(cv))
            unreal.SystemLibrary.execute_console_command(None, cv + " 0")
        except Exception:
            log("interchange toggle failed: " + traceback.format_exc())
    log("INTERCHANGE before=%s after=%s" % (json.dumps(ic_orig), json.dumps({cv: bool(unreal.SystemLibrary.get_console_variable_bool_value(cv)) for cv in ic_cvars})))
    try:
        todo = read_todo()
    except Exception:
        todo = []
        log("todo.json unreadable: " + traceback.format_exc())
    log("TODO " + json.dumps(todo))
    for tag in todo:
        try:
            overall[tag] = process(tag)
        except Exception:
            overall[tag] = {"fatal": traceback.format_exc()}
            dump(tag, overall[tag])
            log(f"{tag}: FATAL {traceback.format_exc()}")
    with open(os.path.join(OUT_DIR, "apply_report_all.json"), "w", encoding="utf-8") as fh:
        json.dump(overall, fh, ensure_ascii=False, indent=1)
    log("APPLY DONE " + json.dumps({k: [s["step"] + ("+OK" if s["ok"] else "-FAIL") for s in v.get("steps", [])] for k, v in overall.items()}, ensure_ascii=False))
    # restore interchange flags only when every processed asset succeeded
    all_ok = all(all(s.get("ok") for s in v.get("steps", [])) for v in overall.values()) if overall else False
    if all_ok:
        for cv, orig in ic_orig.items():
            try:
                if orig:
                    unreal.SystemLibrary.execute_console_command(None, cv + " 1")
            except Exception:
                pass
        log("INTERCHANGE restored " + json.dumps({cv: bool(unreal.SystemLibrary.get_console_variable_bool_value(cv)) for cv in ic_cvars}))
