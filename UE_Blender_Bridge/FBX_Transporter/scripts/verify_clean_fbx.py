"""Verify cleaned FBX vs original: bones (names/parents/world matrices), mesh verts/tris, weights per vertex.

Usage:
  blender -b --factory-startup -P verify_clean_fbx.py -- <orig> <clean> [<orig> <clean> ...]
"""
import bpy, sys, os, json, math
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
pairs = [(argv[i], argv[i + 1]) for i in range(0, len(argv), 2)]

def load(p):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=p)
    arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
    mesh = next(o for o in bpy.data.objects if o.type == 'MESH')
    d = {}
    d["arm_name"] = arm.name
    d["arm_scale"] = tuple(arm.matrix_world.to_scale())
    d["bones"] = {}
    for b in arm.data.bones:
        mw = arm.matrix_world @ b.matrix_local
        d["bones"][b.name] = {
            "parent": b.parent.name if b.parent else None,
            "head": tuple(mw.translation),
        }
    d["bone_order"] = [b.name for b in arm.data.bones]
    me = mesh.data
    mw = mesh.matrix_world
    d["nv"] = len(me.vertices)
    d["np"] = len(me.polygons)
    d["tris"] = sum(len(pl.vertices) - 2 for pl in me.polygons)
    d["pos"] = [tuple(mw @ v.co) for v in me.vertices]
    d["polys"] = [tuple(pl.vertices) for pl in me.polygons]
    gnames = {g.index: g.name for g in mesh.vertex_groups}
    d["vg_names"] = [g.name for g in mesh.vertex_groups]
    d["weights"] = []
    for v in me.vertices:
        d["weights"].append({gnames[ge.group]: ge.weight for ge in v.groups if ge.weight > 0.0})
    d["uv"] = [u.name for u in me.uv_layers]
    d["mats"] = [m.name if m else None for m in me.materials]
    return d

report = {}
for src, clean in pairs:
    a = load(src)
    b = load(clean)
    tag = os.path.basename(clean)
    r = {}
    r["orig_bones"] = len(a["bone_order"]); r["clean_bones"] = len(b["bone_order"])
    r["clean_ends"] = sum(1 for x in b["bone_order"] if x.endswith("_end"))
    real_a = [x for x in a["bone_order"] if not x.endswith("_end")]
    r["bone_order_equal"] = (real_a == b["bone_order"])
    r["parents_equal"] = all(a["bones"][k]["parent"] == b["bones"][k]["parent"] for k in b["bone_order"])
    maxdh = 0.0
    for k in b["bone_order"]:
        ha = Vector(a["bones"][k]["head"]); hb = Vector(b["bones"][k]["head"])
        maxdh = max(maxdh, (ha - hb).length)
    r["max_bone_head_delta_m"] = maxdh
    r["arm_scale"] = [list(a["arm_scale"]), list(b["arm_scale"])]
    r["nv"] = [a["nv"], b["nv"]]; r["np"] = [a["np"], b["np"]]; r["tris"] = [a["tris"], b["tris"]]
    r["polys_equal"] = (a["polys"] == b["polys"])
    maxdp = 0.0
    if a["nv"] == b["nv"]:
        for pa, pb in zip(a["pos"], b["pos"]):
            maxdp = max(maxdp, (Vector(pa) - Vector(pb)).length)
    r["max_vert_delta_m"] = maxdp
    r["vg_names_equal"] = (a["vg_names"] == b["vg_names"])
    maxdw = 0.0; nwdiff = 0
    if a["nv"] == b["nv"]:
        for wa, wb in zip(a["weights"], b["weights"]):
            keys = set(wa) | set(wb)
            if keys != set(wa) or keys != set(wb):
                nwdiff += 1
            for k in keys:
                maxdw = max(maxdw, abs(wa.get(k, 0.0) - wb.get(k, 0.0)))
    r["max_weight_delta"] = maxdw
    r["verts_weight_keyset_diff"] = nwdiff
    r["uv_equal"] = (a["uv"] == b["uv"]); r["mats_equal"] = (a["mats"] == b["mats"])
    # influence statistics (for UE MAX_TOTAL_INFLUENCES=12 truncation awareness)
    n_gt12 = 0; n_gt8 = 0; worst_lost = 0.0; max_inf = 0
    lost_sum = 0.0
    for w in b["weights"]:
        n = len(w); max_inf = max(max_inf, n)
        if n > 8: n_gt8 += 1
        s = sum(w.values())
        if n > 12:
            n_gt12 += 1
            top = sorted(w.values(), reverse=True)[:12]
            lost = (s - sum(top)) / s if s > 0 else 0.0
            worst_lost = max(worst_lost, lost); lost_sum += lost
    r["infl_max"] = max_inf; r["verts_gt8"] = n_gt8; r["verts_gt12"] = n_gt12
    r["worst_lost_norm_weight_gt12"] = worst_lost
    r["mean_lost_norm_weight_gt12"] = (lost_sum / n_gt12) if n_gt12 else 0.0
    report[tag] = r
    print(f"===== {tag}")
    for k, v in r.items():
        print(f"   {k}: {v}")

json.dump(report, open(os.path.join(os.path.dirname(__file__), "verify_clean_report.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("[verify] DONE")
