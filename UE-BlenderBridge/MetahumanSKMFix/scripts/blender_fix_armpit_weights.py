# -*- coding: utf-8 -*-
# Blender 4.2 后台脚本: 修复已缝合服装(西装等)腋下/肩部抬臂撕裂的顶点权重。
# 算法: 0.1mm 位置焊接建连通图 -> 种子(缝边重复点权重不一致 + 腋下"权重悬崖"短边端点)
#       -> 测地膨胀得到补丁(band) -> 补丁内图拉普拉斯调和插值(补丁外作 Dirichlet 边界, Jacobi-PCG)
#       -> 全模型同位置重复点强制同一权重 -> 改动点 prune<0.005 / top-K(maxinf) / 归一化。
# 用法:
#   blender -b -P blender_fix_armpit_weights.py -- <in.blend> <out.blend> \
#       [band=0.05] [maxinf=8] [cliffl1=0.45] [clifflen=0.02] \
#       [mesh=<网格对象名, 默认 SKM_衣服包裹完成.001>] [arm=<骨架对象名, 默认 root>] \
#       [scale=0.01] [bx0=0.10] [bx1=0.29] [bz0=1.20] [bz1=1.50] [byabs=0.18]
# 说明:
#   - scale 为对象缩放(UE 导出网格常见 0.01, 顶点单位 cm -> 米); 骨架/网格名务必按实际 blend 传入。
#   - 腋下盒 |x|∈(bx0,bx1), z∈(bz0,bz1), |y|<byabs (米) 用于限定悬崖种子与不一致种子;
#     不同体型/服装请实测后调整(可用 diag 脚本量出撕裂/悬崖位置)。
#   - 写回只动改动顶点的 Vertex Groups, 其余顶点保持原样。建议先备份原文件。
import bpy, sys, os, math, heapq, time
import numpy as np
from collections import defaultdict

argv = sys.argv[sys.argv.index("--") + 1:]
IN_BLEND, OUT_BLEND = argv[0], argv[1]
KW = {}
STRL = {}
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
BX0, BX1, BZ0, BZ1, BYABS = KW.get("bx0", 0.10), KW.get("bx1", 0.29), KW.get("bz0", 1.20), KW.get("bz1", 1.50), KW.get("byabs", 0.18)
BAND = KW.get("band", 0.05)
MAXINF = int(KW.get("maxinf", 8))
TOL = 1e-4  # 0.1 mm weld tolerance (world meters)
t0 = time.time()

bpy.ops.wm.open_mainfile(filepath=IN_BLEND)
rig = bpy.data.objects[ARM_OBJ]; mesh = bpy.data.objects[MESH_OBJ]; me = mesh.data
n = len(me.vertices)
gnames = [g.name for g in mesh.vertex_groups]
G = len(gnames)
co = np.array([v.co[:] for v in me.vertices], dtype=np.float64) * SCALE   # world meters (object scale)
W = np.zeros((n, G), dtype=np.float64)
for v in me.vertices:
    for g in v.groups: W[v.index, g.group] = g.weight
print(f"[fix] verts={n} groups={G}")

# ---------- weld ----------
key = np.round(co / TOL).astype(np.int64)
uniq, inv = np.unique(key, axis=0, return_inverse=True)
m = len(uniq); inv = inv.astype(np.int64)
cnt = np.bincount(inv, minlength=m).astype(np.float64)
Ww = np.zeros((m, G)); np.add.at(Ww, inv, W); Ww /= cnt[:, None]
Uw = np.zeros((m, 3)); np.add.at(Uw, inv, co); Uw /= cnt[:, None]
print(f"[fix] welded unique positions: {m}  (dups: {n-m})")

# original mismatch per welded node
order = np.argsort(inv, kind="stable")
# compute mismatch via sorting inv groups
mis0 = np.zeros(m)
start = 0
sorted_inv = inv[order]
bounds = np.searchsorted(sorted_inv, np.arange(m + 1))
for w in range(m):
    a, b = bounds[w], bounds[w + 1]
    if b - a > 1:
        vv = W[order[a:b]]
        mis0[w] = np.abs(vv[:, None, :] - vv[None, :, :]).sum(2).max()
print(f"[fix] dup nodes={int((cnt>1).sum())} mismatch>0.08: {(mis0>0.08).sum()}  >0.5: {(mis0>0.5).sum()}  max={mis0.max():.2f}")

# ---------- welded graph ----------
ed = np.array([e.vertices[:] for e in me.edges], dtype=np.int64)
a = inv[ed[:, 0]]; b = inv[ed[:, 1]]
keep = a != b
a, b = a[keep], b[keep]
E = np.unique(np.sort(np.stack([a, b], 1), 1), axis=0)
elen = np.linalg.norm(Uw[E[:, 0]] - Uw[E[:, 1]], axis=1)
ok = elen > 1e-7
E, elen = E[ok], elen[ok]
adj = [[] for _ in range(m)]
for (u, v), L in zip(E.tolist(), elen.tolist()):
    adj[u].append((v, L)); adj[v].append((u, L))
print(f"[fix] welded edges: {len(E)}  mean edge len={elen.mean()*100:.2f}cm")

# ---------- seeds: seam mismatches + weight "cliffs" in armpit box ----------
X = Uw[:, 0]; Y = Uw[:, 1]; Z = Uw[:, 2]
cliff_L1 = KW.get("cliffl1", 0.45)     # L1 jump on a short edge = cliff
cliff_len = KW.get("clifflen", 0.02)   # <= 2 cm
El1 = np.abs(Ww[E[:, 0]] - Ww[E[:, 1]]).sum(1)
emid = (Uw[E[:, 0]] + Uw[E[:, 1]]) / 2
ebox = (np.abs(emid[:, 0]) > BX0) & (np.abs(emid[:, 0]) < BX1) & (emid[:, 2] > BZ0) & (emid[:, 2] < BZ1) & (np.abs(emid[:, 1]) < BYABS)
is_cliff = ebox & (El1 > cliff_L1) & (elen < cliff_len)
print(f"[fix] cliff edges in armpit box: {int(is_cliff.sum())}  (L1>{cliff_L1}, len<{cliff_len*100:.1f}cm)")
cliff_nodes = np.unique(np.concatenate([E[is_cliff, 0], E[is_cliff, 1]]))
boxsel = (np.abs(X) > BX0) & (np.abs(X) < BX1) & (Z > BZ0) & (Z < BZ1) & (np.abs(Y) < BYABS)
seeds = {}
for s, sgn in (("l", 1.0), ("r", -1.0)):
    mis_s = boxsel & (X * sgn > 0) & (mis0 > 0.08)
    cliff_s = np.zeros(m, dtype=bool); cliff_s[cliff_nodes] = True
    cliff_s &= (X * sgn > 0)
    seeds[s] = np.where(mis_s | cliff_s)[0]
    print(f"[fix] side {s}: seeds={len(seeds[s])} (mismatch {int(mis_s.sum())}, cliff nodes {int((cliff_s & ~mis_s).sum())})")

# ---------- dilated patch per side (multi-source Dijkstra with cutoff) ----------
def geo_patch(side_seeds, radius):
    dist = {}
    pq = [(0.0, int(u)) for u in side_seeds]
    heapq.heapify(pq)
    for u in side_seeds: dist[int(u)] = 0.0
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist.get(u, 1e9) + 1e-12: continue
        if d >= radius: continue
        for v, L in adj[u]:
            nd = d + L
            if nd <= radius and nd < dist.get(v, 1e9) - 1e-12:
                dist[v] = nd
                heapq.heappush(pq, (nd, v))
    return np.array(sorted(dist.keys()), dtype=np.int64)

P_all = np.zeros(m, dtype=bool)
for s in ("l", "r"):
    P = geo_patch(seeds[s], BAND)
    P_all[P] = True
    print(f"[fix] side {s}: patch nodes={len(P)} x[{Uw[P,0].min():.3f},{Uw[P,0].max():.3f}] z[{Uw[P,2].min():.3f},{Uw[P,2].max():.3f}]")
print(f"[fix] total patch nodes: {P_all.sum()}")

# ---------- harmonic solve on patch ----------
p_idx = -np.ones(m, dtype=np.int64); p_idx[P_all] = np.arange(P_all.sum())
P = P_all.sum()
inP = P_all[E[:, 0]] | P_all[E[:, 1]]
Ea, Eb, El = E[inP, 0], E[inP, 1], elen[inP]
we = 1.0 / El
ia, ib = p_idx[Ea], p_idx[Eb]          # -1 if outside
# active columns: groups nonzero on patch or its boundary neighbors
nbr_out = np.unique(np.concatenate([Ea[ib < 0 & (ia >= 0)], Eb[ia < 0 & (ib >= 0)], Ea[ia < 0 & (ib >= 0)], Eb[ib < 0 & (ia >= 0)]]))
act_mask = (Ww[P_all].sum(0) > 1e-8)
act_mask |= (Ww[nbr_out].sum(0) > 1e-8)
cols = np.where(act_mask)[0]
print(f"[fix] active groups in zone: {len(cols)}: {[gnames[c] for c in cols]}")

X0 = Ww[P_all][:, cols].copy()   # (P, C)
diag = np.zeros(P)
bvec = np.zeros((P, len(cols)))
# accumulate
for e in range(len(Ea)):
    i, j, w = ia[e], ib[e], we[e]
    if i >= 0 and j >= 0:
        diag[i] += w; diag[j] += w
    elif i >= 0:
        diag[i] += w; bvec[i] += w * Ww[Eb[e]][cols]
    else:
        diag[j] += w; bvec[j] += w * Ww[Ea[e]][cols]

both = (ia >= 0) & (ib >= 0)
rows_e = np.concatenate([ia[both], ib[both]]).astype(np.int64)
cols_e = np.concatenate([ib[both], ia[both]]).astype(np.int64)
w_e = np.concatenate([we[both], we[both]])
C = len(cols)
def matvec(x):
    y = diag[:, None] * x
    for c in range(C):
        y[:, c] -= np.bincount(rows_e, weights=w_e * x[cols_e, c], minlength=P)
    return y

# Jacobi-preconditioned CG, all columns simultaneously
x = X0.copy()
r = bvec - matvec(x)
z = r / diag[:, None]
p = z.copy()
rz = (r * z).sum(0)
for it in range(2000):
    Ap = matvec(p)
    alpha = rz / np.maximum((p * Ap).sum(0), 1e-30)
    x += p * alpha[None, :]
    r -= Ap * alpha[None, :]
    if np.abs(r).max() < 1e-9: break
    z = r / diag[:, None]
    rz_new = (r * z).sum(0)
    beta = rz_new / np.maximum(rz, 1e-30)
    p = z + p * beta[None, :]
    rz = rz_new
print(f"[fix] CG iterations: {it+1}  max residual={np.abs(r).max():.2e}")

Wnew = Ww.copy()
tmp = np.zeros((P, G)); tmp[:, cols] = x
Wnew[P_all] = tmp
np.clip(Wnew, 0.0, None, out=Wnew)

# ---------- prune & normalize ----------
mod_nodes = P_all | (mis0 > 1e-6)
Wout = Ww.copy()
Wout[mod_nodes] = Wnew[mod_nodes]
# top-K prune on modified nodes
idx_mod = np.where(mod_nodes)[0]
sub = Wout[idx_mod]
# zero tiny
sub[sub < 0.005] = 0.0
# keep top MAXINF
if MAXINF < G:
    part = np.argpartition(-sub, MAXINF, axis=1)[:, MAXINF:]
    rows = np.arange(len(idx_mod))[:, None]
    sub[rows, part] = 0.0
s = sub.sum(1, keepdims=True)
bad = s[:, 0] < 1e-9
if bad.any():
    print("[fix] WARNING zero-sum nodes:", bad.sum())
    sub[bad] = 0; 
sub /= np.maximum(s, 1e-12)
Wout[idx_mod] = sub
Wout /= np.maximum(Wout.sum(1, keepdims=True), 1e-12)

# final mismatch after fix (verify on welded)
print(f"[fix] modified welded nodes: {len(idx_mod)} ({(cnt[idx_mod]).sum():.0f} mesh verts)")

# ---------- write back to mesh ----------
newW_v = Wout[inv]     # (n, G)
diff = np.abs(newW_v - W).sum(1) > 1e-6
chg = np.where(diff)[0]
print(f"[fix] verts to update: {len(chg)}")
vgs = mesh.vertex_groups
# build current per-vertex dict for changed verts
for vi in chg.tolist():
    cur = {g.group: g.weight for g in me.vertices[vi].groups}
    newrow = newW_v[vi]
    nz = np.where(newrow > 1e-7)[0]
    newset = set(nz.tolist())
    for g in cur:
        if g not in newset:
            vgs[g].remove([vi])
    for g in nz.tolist():
        w = float(newrow[g])
        if abs(cur.get(g, 0.0) - w) > 1e-7 or g not in cur:
            vgs[g].add([vi], w, 'REPLACE')
me.update()

# ---------- stats ----------
ninfs = np.array([sum(1 for g in v.groups if g.weight > 1e-6) for v in me.vertices])
sums = np.array([sum(g.weight for g in v.groups) for v in me.vertices])
print(f"[fix] final: verts with 0 groups={int((ninfs==0).sum())}  max infl={ninfs.max()}  hist={dict(zip(*np.unique(ninfs, return_counts=True)))}")
print(f"[fix] sum range: {sums.min():.6f} .. {sums.max():.6f}")
# mismatch check on final
mis1 = np.zeros(m)
for w in range(m):
    a_, b_ = bounds[w], bounds[w + 1]
    if b_ - a_ > 1:
        vv = newW_v[order[a_:b_]]
        mis1[w] = np.abs(vv[:, None, :] - vv[None, :, :]).sum(2).max()
print(f"[fix] final dup mismatch: >0.01: {(mis1>0.01).sum()} max={mis1.max():.2e}")

# report key armpit weights sample
os.makedirs(os.path.dirname(OUT_BLEND) or ".", exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND, copy=True)
print(f"[fix] saved -> {OUT_BLEND}  ({time.time()-t0:.1f}s)")
