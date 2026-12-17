# -*- coding: utf-8 -*-
# 对比修复前后 .blend: 对象/顶点组/坐标/拓扑未变 + 权重和=1、影响数、缝边重复点一致性。
# 用法:
#   blender -b -P blender_verify_weight_fix.py -- <orig.blend> <fixed.blend> \
#       [mesh=<网格对象名, 默认 SKM_衣服包裹完成.001>] [arm=<骨架对象名, 默认 root>] [scale=0.01]
import bpy, sys, numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
A, B = argv[0], argv[1]
STRL = {}
KW = {}
for a in argv[2:]:
    if "=" in a:
        k, v = a.split("=", 1)
        try:
            KW[k] = float(v)
        except ValueError:
            STRL[k] = v
MESH_OBJ = STRL.get("mesh", "SKM_衣服包裹完成.001")
ARM_OBJ = STRL.get("arm", "root")
SCALE = KW.get("scale", 0.01)


def load(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    objs = {o.name: o for o in bpy.data.objects}
    mesh = bpy.data.objects[MESH_OBJ]; me = mesh.data
    n = len(me.vertices); gn = [g.name for g in mesh.vertex_groups]
    co = np.array([v.co[:] for v in me.vertices])
    W = np.zeros((n, len(gn)), dtype=np.float64)
    for v in me.vertices:
        for g in v.groups:
            W[v.index, g.group] = g.weight
    return dict(names=list(objs.keys()), gn=gn, co=co, W=W, n=n,
                ntri=len(me.polygons), nedge=len(me.edges),
                mods=[(m.name, m.type) for m in mesh.modifiers],
                arm=len(bpy.data.objects[ARM_OBJ].data.bones),
                rigmat=[list(r) for r in bpy.data.objects[ARM_OBJ].matrix_world])


a = load(A); b = load(B)
print("[verify] object names same:", a["names"] == b["names"], b["names"])
print("[verify] vertex groups same order:", a["gn"] == b["gn"], "count", len(b["gn"]))
print("[verify] vertex count same:", a["n"] == b["n"], b["n"], " coords identical max diff:", np.abs(a["co"] - b["co"]).max())
print("[verify] topology same (tris/edges):", a["ntri"] == b["ntri"], a["nedge"] == b["nedge"], b["ntri"], b["nedge"])
print("[verify] modifiers:", b["mods"], " armature bones:", b["arm"], " rig matrix same:", a["rigmat"] == b["rigmat"])
W = b["W"]; n = len(W)
s = W.sum(1); ninf = (W > 1e-6).sum(1)
print(f"[verify] weight sums: min={s.min():.6f} max={s.max():.6f}  verts with 0 influence: {(ninf==0).sum()}")
print(f"[verify] influences: max={ninf.max()}  >8: {(ninf>8).sum()}  hist={dict(zip(*np.unique(ninf, return_counts=True)))}")
D = np.abs(b["W"] - a["W"]).sum(1)
chg = np.where(D > 1e-4)[0]
print(f"[verify] changed verts: {len(chg)}  their max influences: {ninf[chg].max() if len(chg) else 0}  their sum range: {s[chg].min() if len(chg) else 0:.5f}..{s[chg].max() if len(chg) else 0:.5f}")
print(f"[verify] unchanged verts: {(D<=1e-4).sum()}  max influences among them: {ninf[D<=1e-4].max() if (D<=1e-4).any() else 0}")
# final welded mismatch
co = b["co"] * SCALE
key = np.round(co / 0.0001).astype(np.int64)
uniq, inv = np.unique(key, axis=0, return_inverse=True)
order = np.argsort(inv, kind="stable"); si = inv[order]; bounds = np.searchsorted(si, np.arange(len(uniq) + 1))
mmax = 0.0; nbad = 0
for w in range(len(uniq)):
    x, y = bounds[w], bounds[w + 1]
    if y - x > 1:
        vv = W[order[x:y]]
        d = np.abs(vv[:, None, :] - vv[None, :, :]).sum(2).max()
        mmax = max(mmax, d); nbad += d > 1e-4
print(f"[verify] seam duplicates inconsistent: {nbad}  max L1 diff: {mmax:.2e}")
neg = (W < -1e-9).sum(); tiny = ((W > 0) & (W < 1e-4)).sum()
print(f"[verify] negative weights: {neg}  tiny(<1e-4): {tiny}")
