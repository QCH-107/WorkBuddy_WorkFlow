# -*- coding: utf-8 -*-
import json, os, traceback
import unreal

WORK_DIR = r"D:/blender/_weightpaint_work/armor_weights"   # <-- EDIT: same dir as ue_apply_armor_weights.OUT_DIR
OUT = WORK_DIR + "/verify"
REP = WORK_DIR + "/export_verify_report.json"
os.makedirs(OUT, exist_ok=True)
rep = {}
# tag -> asset path (keep tags in sync with ue_apply_armor_weights.ASSETS)
TARGETS = {
    "chest": "/Game/items/Meshs/服装/铠甲1/胸甲/SKM_胸甲（带材质）",
    "skirt": "/Game/items/Meshs/服装/铠甲1/裙甲/SKM_裙甲（带材质）",
    "boots": "/Game/items/Meshs/服装/铠甲1/鞋裤/SKM_鞋裤（带材质）",
}
try:
    with open(WORK_DIR + "/todo.json", "r", encoding="utf-8") as fh:
        todo = json.load(fh)
except Exception:
    todo = ["chest"]
try:
    rep["exporter_names"] = [n for n in dir(unreal) if "xport" in n][:20]
except Exception:
    pass
for tag in todo:
    path = TARGETS[tag]
    out = os.path.join(OUT, f"SKM_{tag}_after.fbx").replace("\\", "/")
    r = {}
    try:
        mesh = unreal.EditorAssetLibrary.load_asset(path)
        r["mesh"] = bool(mesh)
        task = unreal.AssetExportTask()
        r["has_exporter_class"] = hasattr(unreal, "SkeletalMeshExporterFBX")
        task.set_editor_property("object", mesh)
        task.set_editor_property("filename", out)
        task.set_editor_property("exporter", unreal.SkeletalMeshExporterFBX())
        for k, v in (("automated", True), ("prompt", False), ("write_empty_files", False)):
            try:
                task.set_editor_property(k, v)
            except Exception as exc:
                r["prop_" + k] = "<ERR %s>" % str(exc)[:60]
        r["has_run"] = hasattr(unreal.Exporter, "run_asset_export_task")
        ok = unreal.Exporter.run_asset_export_task(task)
        r["export_ok"] = bool(ok)
        r["exists"] = os.path.isfile(out)
        r["size"] = os.path.getsize(out) if r["exists"] else 0
    except Exception:
        r["fatal"] = traceback.format_exc()
    rep[tag] = r
    unreal.log("[armor] EXPORT %s %s" % (tag, json.dumps(r, ensure_ascii=False)[:400]))
with open(REP, "w", encoding="utf-8") as fh:
    json.dump(rep, fh, ensure_ascii=False, indent=1)
unreal.log("[armor] EXPORT DONE")
