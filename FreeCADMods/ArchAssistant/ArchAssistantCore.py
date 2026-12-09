# -*- coding: utf-8 -*-
"""
ArchAssistant 建筑助手 —— 核心几何算法层（纯计算，无 GUI 依赖）

设计原则
--------
1. 纯函数 + 纯 Python 数据结构，可脱离 FreeCAD GUI 单元测试。
2. 输入是 2D 平面图（单线中心线），输出是 3D 墙体实体。
3. 关键实现坑（已实测锁定，勿改）：
   - 放样必须用「多截面」，不能用「截面+引导线」（OCC 共享边报 BRep_API command not done）
   - Arch Component 必须用 Base 引用，直接赋 Shape 会在 recompute 后被清空
   - 材质颜色取自 Material 对象的 `Color` 属性（4 元组），不是 Material 字典 / DiffuseColor
   - FreeCAD Label 会自动去重加后缀，材质映射须用内部 Name 双保险

算法主链路
----------
    中心线段 → 交点打断 → 节点吸附 → 连通图 → 连续链 → 法向偏移(miter) → 闭合轮廓 → 拉伸实体
    交叉口处理：链条在度>=3 节点断开，端部沿轴向外延半个墙厚 → 布尔并集填补咬合

作者：小登 / FreeCAD 建筑助手插件项目
"""

import math

NODE_TOL = 1.0          # 节点吸附容差（mm）
PARAM_EPS = 1e-7        # 交点参数容差，避免切出零长段
MITER_LIMIT = 4.0       # 斜接长度上限（×半墙厚），超过则削角


# ----------------------------------------------------------------------------
# 基础工具
# ----------------------------------------------------------------------------

def _dist2(a, b):
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2


def _norm(dx, dy):
    L = math.hypot(dx, dy)
    if L < 1e-12:
        return (0.0, 0.0)
    return (dx / L, dy / L)


def signed_area(poly):
    """多边形有向面积（正 = 逆时针）。"""
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i][0], poly[i][1]
        x2, y2 = poly[(i + 1) % n][0], poly[(i + 1) % n][1]
        s += x1 * y2 - x2 * y1
    return s / 2.0


# ----------------------------------------------------------------------------
# 节点合并
# ----------------------------------------------------------------------------

def snap_nodes(points, tol=NODE_TOL):
    """把一组 2D 点合并为节点表。

    返回 (nodes, index)
      nodes : [(x, y), ...] 节点代表坐标
      index : [int, ...]   与输入点一一对应的节点编号
    """
    nodes = []
    index = []
    tol2 = tol * tol
    for p in points:
        px, py = float(p[0]), float(p[1])
        hit = -1
        for i, (nx, ny) in enumerate(nodes):
            if _dist2((px, py), (nx, ny)) <= tol2:
                hit = i
                break
        if hit < 0:
            nodes.append((px, py))
            hit = len(nodes) - 1
        index.append(hit)
    return nodes, index


# ----------------------------------------------------------------------------
# 2D 线段求交
# ----------------------------------------------------------------------------

def seg_intersect(a1, a2, b1, b2):
    """求两线段交点。返回 None 或 (t, u, (x, y))。平行/共线返回 None。"""
    r_x = a2[0] - a1[0]
    r_y = a2[1] - a1[1]
    s_x = b2[0] - b1[0]
    s_y = b2[1] - b1[1]
    denom = r_x * s_y - r_y * s_x
    if abs(denom) < 1e-12:
        return None
    qp_x = b1[0] - a1[0]
    qp_y = b1[1] - a1[1]
    t = (qp_x * s_y - qp_y * s_x) / denom
    u = (qp_x * r_y - qp_y * r_x) / denom
    return (t, u, (a1[0] + t * r_x, a1[1] + t * r_y))


# ----------------------------------------------------------------------------
# 第一步：把中心线打断为基本边
# ----------------------------------------------------------------------------

def build_edges(segments, tol=NODE_TOL):
    """把线段列表切成互不重叠、端点对齐的基本边。

    返回 (edges, nodes)
      edges : [(node_a, node_b, pa, pb), ...]，pa 是 node_a 的坐标，pb 是 node_b 的坐标
      nodes : [(x, y), ...]
    """
    segs = []
    for s in segments:
        p, q = s[0], s[1]
        if math.hypot(q[0] - p[0], q[1] - p[1]) < 1e-6:
            continue
        segs.append(((float(p[0]), float(p[1])), (float(q[0]), float(q[1]))))
    if not segs:
        return ([], [])

    # 收集交点切分参数
    cuts = [set() for _ in segs]
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            r = seg_intersect(segs[i][0], segs[i][1], segs[j][0], segs[j][1])
            if r is None:
                continue
            t, u, _pt = r
            if PARAM_EPS < t < 1.0 - PARAM_EPS:
                cuts[i].add(t)
            if PARAM_EPS < u < 1.0 - PARAM_EPS:
                cuts[j].add(u)

    raw = []
    for i, (a, b) in enumerate(segs):
        pts = [a]
        for t in sorted(cuts[i]):
            pts.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
        pts.append(b)
        for k in range(len(pts) - 1):
            p, q = pts[k], pts[k + 1]
            if math.hypot(q[0] - p[0], q[1] - p[1]) > 1e-6:
                raw.append((p, q))

    # 节点吸附
    all_pts = []
    for p, q in raw:
        all_pts.append(p)
        all_pts.append(q)
    nodes, idx = snap_nodes(all_pts, tol)

    edges = []
    for i in range(len(raw)):
        na, nb = idx[2 * i], idx[2 * i + 1]
        if na == nb:
            continue
        p, q = raw[i]
        # 保证 pa 对应 na、pb 对应 nb
        if _dist2(p, nodes[na]) > _dist2(q, nodes[na]):
            p, q = q, p
            na, nb = nb, na
        edges.append((na, nb, p, q))
    return (edges, nodes)


def build_adjacency(edges, nodes):
    adj = {i: [] for i in range(len(nodes))}
    for eid, (na, nb, _pa, _pb) in enumerate(edges):
        adj[na].append(eid)
        adj[nb].append(eid)
    return adj


# ----------------------------------------------------------------------------
# 第二步：连通图 —— 提取连续链
# ----------------------------------------------------------------------------

def _extend_from(edges, adj, visited, eid, tail_node):
    """从 eid 的「非 tail_node 端」继续延伸，返回后续边列表。"""
    out = []
    e = edges[eid]
    cur_node = e[1] if e[0] == tail_node else e[0]
    while True:
        cand = [x for x in adj[cur_node] if x not in visited]
        if len(cand) != 1:
            break                      # 端点(0) 或 交叉口(>=2) → 停
        ne = cand[0]
        visited.add(ne)
        out.append(ne)
        ne_e = edges[ne]
        cur_node = ne_e[1] if ne_e[0] == cur_node else ne_e[0]
    return out


def extract_chains(edges, adj):
    """把基本边拆成若干连续链。

    节点度 = 2  → 链条贯通（直连或转角都继续走）
    节点度 = 1  → 自由端点
    节点度 >= 3 → 交叉口，链条在此断开（后续靠外延 + 布尔并集咬合）

    返回 chains: [[edge_id, ...], ...]，每条链的边有序且首尾相接。
    """
    visited = set()
    chains = []
    for eid in range(len(edges)):
        if eid in visited:
            continue
        visited.add(eid)
        e = edges[eid]
        fwd = _extend_from(edges, adj, visited, eid, e[0])   # 从 e[1] 端往后
        bwd = _extend_from(edges, adj, visited, eid, e[1])   # 从 e[0] 端往前
        chains.append(list(reversed(bwd)) + [eid] + fwd)
    return chains


def chain_polyline(edges, chain):
    """把一条链还原为有序折线点列（含首尾点）。"""
    if not chain:
        return []
    e0 = edges[chain[0]]
    if len(chain) == 1:
        return [e0[2], e0[3]]
    e1 = edges[chain[1]]
    shared = set((e0[0], e0[1])) & set((e1[0], e1[1]))
    # 链首边的「起点」= 不与下一条边共享的那个节点
    start_node = e0[0] if e0[1] in shared else e0[1]
    pts = []
    cur = start_node
    for eid in chain:
        e = edges[eid]
        # p = 靠近 cur 的端点，q = 另一端，nxt = q 所在的节点
        if e[0] == cur:
            p, q, nxt = e[2], e[3], e[1]
        else:
            p, q, nxt = e[3], e[2], e[0]
        if not pts:
            pts.append(p)
        # q 才是推进到的下一个节点端点；p 与上一条边的 q 重合，不能重复追加
        pts.append(q)
        cur = nxt
    # 兜底：去掉连续重复点（零长边会让法向退化成 (0,0)）
    out = []
    for p in pts:
        if not out or _dist2(out[-1], p) > 1e-9:
            out.append(p)
    return out


# ----------------------------------------------------------------------------
# 第三步：法向偏移（斜接 miter）
# ----------------------------------------------------------------------------

def offset_polyline(pts, half, side=1, closed=False):
    """折线法向偏移 half，角点做斜接。closed=True 时首尾也斜接（闭合环）。"""
    n = len(pts)
    if n < 2:
        return list(pts)

    def normal(i0, i1):
        ux, uy = _norm(pts[i1][0] - pts[i0][0], pts[i1][1] - pts[i0][1])
        return (-uy * side, ux * side)

    out = []
    for i in range(n):
        if not closed and i == 0:
            nx, ny = normal(0, 1)
        elif not closed and i == n - 1:
            nx, ny = normal(n - 2, n - 1)
        else:
            ip = (i - 1) % n if closed else (i - 1)
            inx = (i + 1) % n if closed else (i + 1)
            n1 = normal(ip, i)
            n2 = normal(i, inx)
            mx, my = n1[0] + n2[0], n1[1] + n2[1]
            ml = math.hypot(mx, my)
            if ml < 1e-6:
                out.append((pts[i][0] + n1[0] * half, pts[i][1] + n1[1] * half))
                continue
            mx /= ml
            my /= ml
            denom = mx * n1[0] + my * n1[1]
            if denom <= 1e-6:
                # 近乎 180° 折返：斜接无解，退化为单边法向
                out.append((pts[i][0] + n1[0] * half, pts[i][1] + n1[1] * half))
                continue
            scale = half / denom
            if scale > half * MITER_LIMIT:
                # 斜接过长（急转弯）→ 削角 bevel：改用两段偏移的端点，保持墙厚
                out.append((pts[i][0] + n1[0] * half, pts[i][1] + n1[1] * half))
                out.append((pts[i][0] + n2[0] * half, pts[i][1] + n2[1] * half))
                continue
            out.append((pts[i][0] + mx * scale, pts[i][1] + my * scale))
            continue
        out.append((pts[i][0] + nx * half, pts[i][1] + ny * half))
    return out


def extend_ends(pts, ext):
    """折线两端各向外延长 ext（用于交叉口咬合）。"""
    if len(pts) < 2 or ext <= 0:
        return list(pts)
    out = list(pts)
    ux, uy = _norm(pts[0][0] - pts[1][0], pts[0][1] - pts[1][1])
    out[0] = (pts[0][0] + ux * ext, pts[0][1] + uy * ext)
    ux, uy = _norm(pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1])
    out[-1] = (pts[-1][0] + ux * ext, pts[-1][1] + uy * ext)
    return out


# ----------------------------------------------------------------------------
# P4：自交链自动切分
#
# 背景：中心线「折返叠行」（两腿间距 < 墙厚）时，miter 偏移轮廓必然自交，
#       OCC 会段错误。此前只能走 per-edge box 兜底 → 转角处出现描边接缝。
# 方案：在中心线的自交点处把链切成互不重叠的子链，各自独立偏移成墙，
#       切口处两端各外延半个墙厚 → 相邻子链互相咬合，boolean 融合后无缝。
# ----------------------------------------------------------------------------

def _cross_point(a, b, c, d, eps=1e-9):
    """线段 ab 与 cd 的真交点。返回 (point, t, u) 或 None。

    只认「真穿过」：平行/共线、仅端点接触都不算自交。
    """
    rx, ry = b[0] - a[0], b[1] - a[1]
    sx, sy = d[0] - c[0], d[1] - c[1]
    denom = rx * sy - ry * sx
    if abs(denom) < eps:
        return None
    qpx, qpy = c[0] - a[0], c[1] - a[1]
    t = (qpx * sy - qpy * sx) / denom
    u = (qpx * ry - qpy * rx) / denom
    if t <= eps or t >= 1.0 - eps or u <= eps or u >= 1.0 - eps:
        return None
    return (a[0] + t * rx, a[1] + t * ry), t, u


def find_self_crossings(pts, eps=1e-9):
    """折线自交点：返回 [(seg_index, t, point), ...]。

    seg_index 是 pts[i] → pts[i+1] 的下标；t 是交点在该段上的参数。
    """
    out = []
    n = len(pts) - 1
    if n < 3:
        return out
    closed = _dist2(pts[0], pts[-1]) < NODE_TOL * NODE_TOL
    for i in range(n):
        for j in range(i + 2, n):
            if closed and i == 0 and j == n - 1:
                continue
            res = _cross_point(pts[i], pts[i + 1], pts[j], pts[j + 1], eps)
            if res:
                p, t, u = res
                out.append((i, t, p))
                out.append((j, u, p))
    return out


def split_polyline_at_crossings(pts, min_len=1.0):
    """在自交点处把折线切成互不重叠的子链。返回 [点列, ...]。"""
    cuts = find_self_crossings(pts)
    if not cuts:
        return [pts]
    by_seg = {}
    for seg_i, t, p in cuts:
        by_seg.setdefault(seg_i, []).append((t, p))
    subs = [[pts[0]]]
    for i in range(len(pts) - 1):
        for t, p in sorted(by_seg.get(i, []), key=lambda x: x[0]):
            subs[-1].append(p)
            subs.append([p])
        subs[-1].append(pts[i + 1])
    res = []
    for s in subs:
        if len(s) < 2:
            continue
        length = sum(math.hypot(s[k + 1][0] - s[k][0], s[k + 1][1] - s[k][1])
                     for k in range(len(s) - 1))
        if length < min_len:
            continue
        res.append(s)
    return res if res else [pts]


def find_closure_points(pts, tol=None):
    """链上「自己绕回来」的重合点（非相邻的两个点重合）。返回 [(i, j), ...]。

    这是折返叠行的典型形态：链从某点出发绕一圈又回到该点，
    于是偏移轮廓在回折处自交。chain 8 / chain 12 就是这种。
    """
    tol = NODE_TOL if tol is None else tol
    res = []
    n = len(pts)
    for i in range(n):
        for j in range(i + 2, n):
            if _dist2(pts[i], pts[j]) < tol * tol:
                res.append((i, j))
    return res


def split_polyline_at_closures(pts, depth=0):
    """在闭合点处把链切成互不重叠的子链。"""
    cps = find_closure_points(pts)
    if not cps or depth > 8:
        return [pts]
    i, j = cps[0]
    subs = []
    for s in (pts[:i + 1], pts[i + 1:j + 1], pts[j:]):
        if len(s) >= 2:
            subs.extend(split_polyline_at_closures(s, depth + 1))
    return subs if subs else [pts]


def _simple_poly(pts, half):
    """点列 → 闭合轮廓（不含交叉口外延）。"""
    left = offset_polyline(pts, half, side=1)
    right = offset_polyline(pts, half, side=-1)
    if len(pts) == 2:
        # 单条边：left/right 各 2 点 → 矩形，顺序 起点左,终点左,终点右,起点右
        poly = [left[0], left[1], right[1], right[0]]
    else:
        poly = left + list(reversed(right))
    return _close_and_dedupe(poly)


# ----------------------------------------------------------------------------
# 第四步：链条 → 闭合轮廓
# ----------------------------------------------------------------------------

def chain_polygons(edges, adj, chains, thickness, junction_extend=True):
    """把每条链转成闭合轮廓。

    返回 list，每项为：
      ('simple', poly)          普通闭合轮廓
      ('ring', outer, inner)    闭合环（带洞）
    """
    half = thickness / 2.0
    specs = []
    for chain in chains:
        pts = chain_polyline(edges, chain)
        if len(pts) < 2:
            continue
        is_ring = len(chain) > 2 and _dist2(pts[0], pts[-1]) < NODE_TOL * NODE_TOL

        if is_ring:
            ring_pts = pts[:-1]
            if signed_area(ring_pts) > 0:      # 逆时针 → 右侧为外
                outer = offset_polyline(ring_pts, half, side=-1, closed=True)
                inner = offset_polyline(ring_pts, half, side=1, closed=True)
            else:
                outer = offset_polyline(ring_pts, half, side=1, closed=True)
                inner = offset_polyline(ring_pts, half, side=-1, closed=True)
            specs.append(("ring", _close_and_dedupe(outer), _close_and_dedupe(inner), chain))
            continue

        # 交叉口端部外延半个墙厚 → 与穿越墙咬合
        if junction_extend and len(chain) > 1:
            ext = 0.0
            n0 = _end_node(edges, chain[0], pts[0])
            n1 = _end_node(edges, chain[-1], pts[-1])
            if n0 is not None and len(adj[n0]) >= 3:
                ext += half
            if n1 is not None and len(adj[n1]) >= 3:
                ext += half
            if ext > 0:
                pts = extend_ends(pts, ext)

        poly = _simple_poly(pts, half)

        # ---- P4：轮廓自交 → 切链重生成 ----
        if len(poly) >= 3 and not poly_is_simple(poly)[0]:
            # 优先按「闭合点」切（折返叠行的典型形态），再按中心线真自交切
            subs = split_polyline_at_closures(pts)
            if len(subs) == 1:
                subs = split_polyline_at_crossings(pts)
            if len(subs) > 1:
                sub_polys = []
                ok_all = True
                for sp in subs:
                    # 切口两端各外延半个墙厚 → 与相邻子链互相咬合
                    spp = _simple_poly(extend_ends(sp, half), half)
                    if len(spp) < 3 or not poly_is_simple(spp)[0]:
                        ok_all = False
                        break
                    sub_polys.append(spp)
                if ok_all and sub_polys:
                    # chain=None：子链已无原始边号，不能走 per-edge 兜底
                    for spp in sub_polys:
                        specs.append(("simple", spp, None, None))
                    continue

        specs.append(("simple", poly, None, chain))
    return specs


def _close_and_dedupe(poly, eps=1e-6):
    """去掉连续重复点，并确保多边形首尾重合（闭合）。

    注：Part.makePolygon 对首尾不重合的点列只会生成开放 wire，
    必须显式补上闭合点，否则 Part.Face 会失败。
    """
    out = []
    for p in poly:
        if not out or _dist2(out[-1], p) > eps * eps:
            out.append(p)
    # 去掉与首点重合的末点
    if len(out) > 1 and _dist2(out[0], out[-1]) <= eps * eps:
        out.pop()
    if len(out) < 3:
        return out
    out.append(out[0])
    return out


def _end_node(edges, eid, point):
    e = edges[eid]
    return e[0] if _dist2(e[2], point) < 1e-4 else e[1]


# ----------------------------------------------------------------------------
# 第五步：轮廓 → 3D 实体
# ----------------------------------------------------------------------------

# ----------------------------------------------------------------------------
# 轮廓合法性检测
# ----------------------------------------------------------------------------

def poly_is_simple(poly):
    """检测闭合多边形是否自交。

    自交多边形喂给 OCC 会直接段错误（不可用 try/except 捕获），
    因此必须在 Part.Face 之前拦截。返回 (是否简单, 首个自交边对)。
    """
    n = len(poly)
    if n < 4:
        return (False, (-1, -1))
    # 相邻边共端点，跳过
    for i in range(n):
        a1, a2 = poly[i], poly[(i + 1) % n]
        for j in range(i + 1, n):
            if j == i or (j + 1) % n == i or (i + 1) % n == j:
                continue
            b1, b2 = poly[j], poly[(j + 1) % n]
            r = seg_intersect(a1, a2, b1, b2)
            if r is None:
                continue
            t, u, _p = r
            # 共线重叠也判为自交
            if -1e-9 <= t <= 1 + 1e-9 and -1e-9 <= u <= 1 + 1e-9:
                if abs(t) > 1e-9 and abs(t - 1) > 1e-9 and abs(u) > 1e-9 and abs(u - 1) > 1e-9:
                    return (False, (i, j))
    return (True, (-1, -1))


def chain_edge_boxes(edges, chain, thickness, height, Part, App):
    """降级路径：把一条链拆成逐边矩形（带 miter 端头）逐个拉伸。

    逐边矩形一定简单（凸四边形），因此绝对不会触发 OCC 段错误。
    用于 miter 轮廓自交时的兜底。
    """
    half = thickness / 2.0
    out = []
    pts = chain_polyline(edges, chain)
    for i in range(len(chain) - 1):
        p, q = pts[i], pts[i + 1]
        dx, dy = q[0] - p[0], q[1] - p[1]
        L = math.hypot(dx, dy)
        if L < 1e-6:
            continue
        ux, uy = dx / L, dy / L
        nx, ny = -uy * half, ux * half
        # 端头各外延半个墙厚，让相邻边互相咬合
        ex, ey = ux * half, uy * half
        poly = [
            (p[0] - ex + nx, p[1] - ey + ny),
            (q[0] + ex + nx, q[1] + ey + ny),
            (q[0] + ex - nx, q[1] + ey - ny),
            (p[0] - ex - nx, p[1] - ey - ny),
        ]
        poly.append(poly[0])
        s = polygon_to_solid(poly, height, Part, App)
        if s is not None:
            out.append(s)
    return out


def polygon_to_solid(poly, height, Part, App):
    """闭合轮廓拉伸成实体。先查自交再交给 OCC。失败返回 None。"""
    try:
        if len(poly) < 3:
            return None
        # 补齐闭合（Part.makePolygon 对首尾不重合的点列只生成开放 wire）
        poly = list(poly)
        if poly[0] != poly[-1]:
            poly.append(poly[0])
        ok, _pair = poly_is_simple(poly)
        if not ok:
            return None
        vecs = [App.Vector(float(p[0]), float(p[1]), 0.0) for p in poly]
        wire = Part.makePolygon(vecs)
        if not wire.isClosed():
            return None
        face = Part.Face(wire)
        if face.Area <= 1e-6:
            return None
        solid = face.extrude(App.Vector(0, 0, height))
        if solid.isNull() or not solid.isValid():
            return None
        return solid
    except Exception:
        return None


def ring_to_solid(outer, inner, height, Part, App):
    """闭合环（外轮廓 + 内洞）拉伸成实体。"""
    try:
        ow = Part.makePolygon([App.Vector(p[0], p[1], 0.0) for p in outer])
        iw = Part.makePolygon([App.Vector(p[0], p[1], 0.0) for p in inner])
        if not ow.isClosed() or not iw.isClosed():
            return None
        face = Part.makeFilledFace([Part.Wire(ow.Edges), Part.Wire(iw.Edges)])
        if face.Area <= 1e-6:
            return None
        solid = face.extrude(App.Vector(0, 0, height))
        if solid.isNull() or not solid.isValid():
            return None
        return solid
    except Exception:
        return None


def spec_to_solid(spec, height, Part, App):
    if spec[0] == "simple":
        return polygon_to_solid(spec[1], height, Part, App)
    return ring_to_solid(spec[1], spec[2], height, Part, App)


def chain_polygons_debug(edges, adj, chains, thickness):
    """诊断用：返回每条链的多边形自交情况。"""
    out = []
    for idx, chain in enumerate(chains):
        specs = chain_polygons(edges, adj, [chain], thickness)
        for spec in specs:
            if spec[0] == "simple":
                ok, pair = poly_is_simple(spec[1])
            else:
                ok, pair = poly_is_simple(spec[1]), (poly_is_simple(spec[2])[0], -2)
            out.append({"chain": idx, "edges": chain, "simple": ok, "bad_pair": pair})
    return out


# ----------------------------------------------------------------------------
# 主入口
# ----------------------------------------------------------------------------

def lines_to_walls(segments, thickness, height, Part, App, extend_junction=True):
    """核心：单线中心线 → 墙体实体列表。

    返回 (solids, diagnostics)
    """
    edges, nodes = build_edges(segments)
    adj = build_adjacency(edges, nodes)
    chains = extract_chains(edges, adj)
    specs = chain_polygons(edges, adj, chains, thickness, extend_junction)

    solids = []
    failed = 0
    fallback_used = 0
    for spec in specs:
        s = spec_to_solid(spec, height, Part, App)
        if s is None:
            failed += 1
            chain = spec[3] if len(spec) > 3 else None

            # ---- P4 第一优先：闭合点切链重生成（折返叠行的根治）----
            if chain is not None:
                pts = chain_polyline(edges, chain)
                subs = split_polyline_at_closures(pts)
                if len(subs) == 1:
                    subs = split_polyline_at_crossings(pts)
                if len(subs) > 1:
                    half = thickness / 2.0
                    sub_solids = []
                    ok_all = True
                    for sp in subs:
                        spoly = _simple_poly(extend_ends(sp, half), half)
                        if len(spoly) < 3:
                            ok_all = False
                            break
                        ss = polygon_to_solid(spoly, height, Part, App)
                        if ss is None:
                            ok_all = False
                            break
                        sub_solids.append(ss)
                    if ok_all and sub_solids:
                        fused = fuse_solids(sub_solids, Part)
                        if fused is not None:
                            solids.append(fused)
                            failed -= 1
                            continue

            # 降级：自交 → 逐边矩形重建，绝不丢墙
            if chain is not None:
                boxes = chain_edge_boxes(edges, chain, thickness, height, Part, App)
                if boxes:
                    # 融合回单一实体，保持「一条链 = 一段墙」的语义
                    fused = fuse_solids(boxes, Part)
                    if fused is not None:
                        solids.append(fused)
                    else:
                        solids.extend(boxes)
                    fallback_used += 1
                    failed -= 1
        else:
            solids.append(s)

    junction_nodes = [i for i in adj if len(adj[i]) >= 3]
    free_nodes = [i for i in adj if len(adj[i]) == 1]
    diag = {
        "input_segments": len(segments),
        "edges_after_split": len(edges),
        "nodes": len(nodes),
        "chains": len(chains),
        "specs": len(specs),
        "solids": len(solids),
        "failed": failed,
        "fallback_used": fallback_used,
        "junctions": len(junction_nodes),
        "free_ends": len(free_nodes),
        "ring_count": sum(1 for s in specs if s[0] == "ring"),
        "junction_points": [(round(nodes[i][0], 1), round(nodes[i][1], 1)) for i in junction_nodes],
        "free_end_points": [(round(nodes[i][0], 1), round(nodes[i][1], 1)) for i in free_nodes],
    }
    return (solids, diag)


def circles_to_columns(circles, height, Part, App, radius=None):
    """圆 → 圆柱。circles: [(cx, cy, r), ...]"""
    out = []
    for c in circles:
        try:
            cx, cy = float(c[0]), float(c[1])
            r = float(c[2]) if (len(c) > 2 and c[2]) else radius
            if r is None:
                continue
            cyl = Part.makeCylinder(r, height, App.Vector(cx, cy, 0))
            if cyl.isValid():
                out.append(cyl)
        except Exception:
            continue
    return out


def tessellate_arc(center, radius, start_angle, end_angle, segments=24):
    """圆弧离散成折线点列。"""
    pts = []
    a0, a1 = start_angle, end_angle
    if a1 < a0:
        a1 += 2 * math.pi
    for i in range(segments + 1):
        a = a0 + (a1 - a0) * i / segments
        pts.append((center[0] + radius * math.cos(a), center[1] + radius * math.sin(a)))
    return pts


def fuse_solids(solids, Part):
    """多实体布尔并集。失败返回 None。"""
    if not solids:
        return None
    if len(solids) == 1:
        return solids[0]
    try:
        fused = solids[0].multiFuse(solids[1:])
        if fused.isNull():
            return None
        return fused
    except Exception:
        return None


# ----------------------------------------------------------------------------
# 官方主链路：载体对象（Base）+ 逐段覆盖（OverrideWidth）
#
# 官方机制出处（Mod/BIM/ArchWall.py）：
#   L943-952    Base 若提供 Proxy.getWidths()，官方优先用它
#   L970-974    Base 不是 Sketch 时，OverrideWidth 直接按"边的顺序"消费
#               （跳过 sortSketchWidth）
#   L1215       非 Sketch Base 用 Part.getSortedClusters(Shape.Edges) 分组
#   L1248-1256  逐组逐边消费 widths（L1487 每组结束后 del widths[0:edgeNum]）
#
# => 结论：OverrideWidth 的索引 = getSortedClusters 结果的"摊平顺序"，
#    **不是我们添加线段的顺序**。cluster_consume_order() 负责重排，
#    把每条边几何匹配回我们的线段，从而让"第 N 段厚度"精确落到第 N 条线。
# ----------------------------------------------------------------------------


def build_carrier_shape(segs, Part, App):
    """把线段列表做成 compound（只含线段，天然排除圆/弧）。

    官方 Arch Wall 会把 Base 的所有边都偏移成墙，所以必须先把圆等
    非线段几何过滤掉 —— 载体对象就是干这个的。
    """
    edges = []
    for (a, b) in segs:
        v1 = App.Vector(a[0], a[1], 0.0)
        v2 = App.Vector(b[0], b[1], 0.0)
        edges.append(Part.LineSegment(v1, v2).toShape())
    return Part.makeCompound(edges)


def create_carrier(doc, segs, name, Part, App):
    """在文档里创建载体对象（Part::Feature），供 Arch Wall 当 Base 用。"""
    shape = build_carrier_shape(segs, Part, App)
    obj = doc.addObject("Part::Feature", name)
    obj.Label = "AA_线段载体"
    obj.Shape = shape
    return obj


def _dist2(a, b):
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2


def _edge_endpoints(edge):
    """取一条边的两个端点（2D）。取不到返回 None。"""
    try:
        vs = edge.Vertexes
    except Exception:
        return None
    if not vs:
        return None
    return ((vs[0].X, vs[0].Y), (vs[-1].X, vs[-1].Y))


def _match_edge_to_seg(edge, segs, tol=1.0):
    """把一条边匹配回我们的线段索引；匹配不上返回 -1。"""
    ep = _edge_endpoints(edge)
    if ep is None:
        return -1
    (p, q) = ep
    best, bestd = -1, None
    for i, (a, b) in enumerate(segs):
        d = min(_dist2(p, a), _dist2(p, b)) + min(_dist2(q, a), _dist2(q, b))
        if bestd is None or d < bestd:
            best, bestd = i, d
    if bestd is not None and bestd <= tol * tol:
        return best
    return -1


def cluster_consume_order(shape, segs, Part):
    """复刻 ArchWall 消费 OverrideWidth 的边顺序 -> 我们的线段索引列表。

    返回的 order[i] 是"官方第 i 个被消费的边"对应我们的第几条线。
    若某条边匹配不上（-1），调用方应保持它的宽度为 0（=跟随默认）。
    """
    order = []
    try:
        clusters = Part.getSortedClusters(shape.Edges)
    except Exception:
        clusters = [[e] for e in shape.Edges]
    for cl in clusters:
        edges = cl.Edges if hasattr(cl, "Edges") else cl
        for e in edges:
            order.append(_match_edge_to_seg(e, segs))
    return order


def apply_segment_overrides(wall, segs, widths, aligns, order):
    """按官方消费顺序写入 OverrideWidth / OverrideAlign。返回实际写入的宽度表。"""
    ow, oa = [], []
    for idx in order:
        if idx < 0 or idx >= len(widths):
            ow.append(0.0)
            oa.append("")
            continue
        w = widths[idx] or 0.0
        ow.append(float(w))
        a = ""
        if aligns and idx < len(aligns):
            a = aligns[idx]
        oa.append(a if a in ("Left", "Right", "Center") else "")
    wall.OverrideWidth = ow
    if any(oa):
        wall.OverrideAlign = oa
    return ow
