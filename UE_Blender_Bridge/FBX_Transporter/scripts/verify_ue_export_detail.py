"""Detailed weight comparison: A = user-edited FBX, B = FBX exported from UE asset after reimport.
Matches each A vertex to the best B vertex among positional candidates, then checks whether B == f(A)
for f in {identity, normalized, top12+norm, top8+norm}.

Usage: blender -b --factory-startup -P verify_ue_export_detail.py -- <A> <B> <label>
"""
import bpy, sys, json, os
from mathutils.kdtree import KDTree

argv = sys.argv[sys.argv.index("--") + 1:]
A_path, B_path, label = argv[0], argv[1], argv[2]


def load(p):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=p)
    arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
    mesh = next(o for o in bpy.data.objects if o.type == 'MESH')
    me = mesh.data
    mw = mesh.matrix_world
    gnames = {g.index: g.name for g in mesh.vertex_groups}
    pos = [mw @ v.co for v in me.vertices]
    weights = []
    for v in me.vertices:
        weights.append({gnames[ge.group]: float(ge.weight) for ge in v.groups if ge.weight > 0.0})
    return {"bones": [b.name for b in arm.data.bones], "pos": pos, "weights": weights, "nv": len(me.vertices)}


A = load(A_path)
B = load(B_path)


def l1(wa, wb):
    return sum(abs(wa.get(k, 0.0) - wb.get(k, 0.0)) for k in set(wa) | set(wb))


def norm(w):
    s = sum(w.values())
    return {k: v / s for k, v in w.items()} if s > 1e-9 else dict(w)


def topk_norm(w, k):
    items = sorted(w.items(), key=lambda kv: -kv[1])[:k]
    s = sum(v for _, v in items)
    return {n: v / s for n, v in items} if s > 1e-9 else {}


kb = KDTree(B["nv"])
for i, p in enumerate(B["pos"]):
    kb.insert(p, i)
kb.balance()

b_bone_set = set(B["bones"])
a_group_names = set()
for w in A["weights"]:
    a_group_names |= set(w)

stat = {
    "matched": 0, "no_candidate": 0,
    "raw_ok_1e-4": 0, "norm_ok_1e-4": 0, "top12_ok_1e-4": 0, "top8_ok_1e-4": 0,
    "raw_max": 0.0, "norm_max": 0.0, "top12_max": 0.0, "top8_max": 0.0,
    "A_influences_hist": {},
    "A_sum_dev_avg": 0.0,
}
sum_dev = 0.0
for i, p in enumerate(A["pos"]):
    wa = A["weights"][i]
    cands = kb.find_range(p, 2e-4)
    if not cands:
        stat["no_candidate"] += 1
        continue
    stat["matched"] += 1
    ninf = len(wa)
    stat["A_influences_hist"][str(ninf)] = stat["A_influences_hist"].get(str(ninf), 0) + 1
    sA = sum(wa.values())
    sum_dev += abs(sA - 1.0)
    # score candidates by normalized diff (immune to normalization), tie-break by raw diff
    wa_n = norm(wa)
    best = None
    for co, idx, dist in cands:
        wb = B["weights"][idx]
        d = l1(wa_n, wb)
        if best is None or d < best[0]:
            best = (d, idx)
    wb = B["weights"][best[1]]
    dr = l1(wa, wb)
    dn = l1(wa_n, wb)
    d12 = l1(topk_norm(wa, 12), wb)
    d8 = l1(topk_norm(wa, 8), wb)
    stat["raw_max"] = max(stat["raw_max"], dr)
    stat["norm_max"] = max(stat["norm_max"], dn)
    stat["top12_max"] = max(stat["top12_max"], d12)
    stat["top8_max"] = max(stat["top8_max"], d8)
    if dr < 1e-4: stat["raw_ok_1e-4"] += 1
    if dn < 1e-4: stat["norm_ok_1e-4"] += 1
    if d12 < 1e-4: stat["top12_ok_1e-4"] += 1
    if d8 < 1e-4: stat["top8_ok_1e-4"] += 1

stat["A_sum_dev_avg"] = sum_dev / max(1, stat["matched"])
stat["label"] = label
stat["A_nv"] = A["nv"]; stat["B_nv"] = B["nv"]
stat["A_groups"] = len(a_group_names); stat["B_bones"] = len(B["bones"])
stat["A_groups_not_in_B"] = sorted(a_group_names - b_bone_set)[:20]
stat["B_bones_not_in_A_groups"] = sorted(b_bone_set - a_group_names)[:20]
out = os.path.join(os.path.dirname(os.path.dirname(B_path)), "verify_detail_" + label + ".json")
with open(out, "w", encoding="utf-8") as fh:
    json.dump(stat, fh, ensure_ascii=False, indent=1)
print("DETAIL_RESULT " + json.dumps(stat, ensure_ascii=False))
