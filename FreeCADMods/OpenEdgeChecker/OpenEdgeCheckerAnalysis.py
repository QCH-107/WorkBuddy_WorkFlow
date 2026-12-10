# -*- coding: utf-8 -*-
"""OpenEdgeChecker —— 开放端点（未闭合）检测核心。

设计要点（2026-12-10 实测 FreeCAD 1.1.4 后定稿）：
  · 本版本 **没有** `SketchObject.getOpenVertices()`，也没有 `Sketcher.PointPos`；
    网上流传的那套写法在本机直接抛 AttributeError。
  · 因此改走「与 Pad 同源」的判定：对 sketch.Shape 做顶点-边度数统计，
    度数 != 2 的顶点即开放/非流形端点。Pad 用的也是 shape→wire→isClosed 这条链，
    所以本检测与「Wire is not closed」报错一一对应。
  · 构造几何、外部几何不进 sketch.Shape，天然被排除（与 Pad 一致，不需要额外过滤）。
  · sketch.Shape 已是 **全局坐标**（= getGlobalPlacement() * 局部），
    而 getPoint()/Geometry 是 **局部坐标**；本模块内部统一折算到局部再比对，
    避免草图带旋转（如 Yaw-Pitch-Roll=(0,0,90)）时匹配不上。
"""

import FreeCAD

TOL = 1e-5      # 局部坐标比对容差 (mm)
_RND = 6        # 顶点归并的取整位数


# ────────────────────────────────────────────────────────────── 基础工具
def is_sketch(obj):
    try:
        return bool(obj) and obj.isDerivedFrom("Sketcher::SketchObject")
    except Exception:
        return False


def _key(v):
    return (round(v.x, _RND), round(v.y, _RND), round(v.z, _RND))


def _inv(sketch):
    return sketch.getGlobalPlacement().inverse()


def _has_endpoints(g):
    return hasattr(g, "StartPoint") and hasattr(g, "EndPoint")


# ────────────────────────────────────────────────────────────── 主分析
def analyse(sketch, tol=TOL, gap_ratio=0.002, gap_floor=1.0):
    """分析草图闭合状态。

    返回 dict：
      wires       总 wire 数
      open_wires  未闭合 wire 数（Pad 会报错的那些）
      open        开放端列表，每项 {point(局部), degree, geo, pos, construction,
                                     nearest_dist, nearest_geo, nearest_pos}
      pairs       疑似缺口配对 [(dist, o, q), ...]，按距离升序
      diag        包围盒对角线长度（用于标记半径自适应）
      sketch      输入对象
    """
    inv = _inv(sketch)
    shape = sketch.Shape
    wires = list(shape.Wires)

    deg = {}
    order = []
    for w in wires:
        for e in w.Edges:
            if e.isClosed():          # 整圆等自闭合边不产生端点
                continue
            for p in (e.valueAt(e.FirstParameter), e.valueAt(e.LastParameter)):
                lp = inv.multVec(p)
                k = _key(lp)
                if k not in deg:
                    deg[k] = [0, lp]
                    order.append(k)
                deg[k][0] += 1

    opens = []
    for k in order:
        cnt, lp = deg[k]
        if cnt != 2:
            opens.append({"point": lp, "degree": cnt, "geo": None, "pos": None,
                          "construction": False, "nearest_dist": None,
                          "nearest_geo": None, "nearest_pos": None})

    # 反查 GeoId / PointPos（1=起点 2=终点，本版本用整数，无 PointPos 枚举）
    ends = []
    for gi, g in enumerate(sketch.Geometry):
        if not _has_endpoints(g):
            continue
        ends.append((gi, 1, g.StartPoint))
        ends.append((gi, 2, g.EndPoint))

    for o in opens:
        for gi, pos, p in ends:
            if (o["point"] - p).Length <= tol:
                o["geo"], o["pos"] = gi, pos
                break
        if o["geo"] is not None:
            try:
                o["construction"] = bool(sketch.getConstruction(o["geo"]))
            except Exception:
                o["construction"] = False

    # 最近邻 + 缺口配对
    for i, o in enumerate(opens):
        best = None
        for j, q in enumerate(opens):
            if i == j:
                continue
            d = (o["point"] - q["point"]).Length
            if best is None or d < best[0]:
                best = (d, q)
        if best:
            o["nearest_dist"] = best[0]
            o["nearest_geo"] = best[1]["geo"]
            o["nearest_pos"] = best[1]["pos"]

    try:
        diag = shape.BoundBox.DiagonalLength
    except Exception:
        diag = 0.0
    if not diag or diag <= 0:
        diag = 1.0

    gap_tol = max(gap_floor, diag * gap_ratio)
    pairs = []
    for i, o in enumerate(opens):
        for j in range(i + 1, len(opens)):
            d = (o["point"] - opens[j]["point"]).Length
            if d <= gap_tol:
                pairs.append((d, o, opens[j]))
    pairs.sort(key=lambda t: t[0])

    return {
        "sketch": sketch,
        "wires": len(wires),
        "open_wires": sum(1 for w in wires if not w.isClosed()),
        "open": opens,
        "pairs": pairs,
        "diag": diag,
        "gap_tol": gap_tol,
    }


# ────────────────────────────────────────────────────────────── 辅助
def edge_index_for(sketch, point, tol=TOL):
    """给定局部坐标点，返回 sketch.Shape 中落在该点的边序号（0 基）。

    注意：不能直接用 GeoId+1 当 Edge 名——草图里含 Point 几何时，
    Shape 的边编号与 GeoId 并不对齐。
    """
    inv = _inv(sketch)
    try:
        edges = sketch.Shape.Edges
    except Exception:
        return None
    for i, e in enumerate(edges):
        try:
            if e.isClosed():
                continue
            for p in (e.valueAt(e.FirstParameter), e.valueAt(e.LastParameter)):
                if (inv.multVec(p) - point).Length <= tol:
                    return i
        except Exception:
            continue
    return None


def marker_radius(diag, factor=0.0012, minimum=0.05):
    """标记半径：随模型尺度自适应，避免大模型上遮挡、小草图上消失。"""
    return max(diag * factor, minimum)


def describe(o):
    """把一个开放端点描述成人类可读文本。"""
    pos_name = {1: "起点", 2: "终点"}.get(o.get("pos"), "端点")
    geo = "G%s" % (o["geo"] + 1) if o.get("geo") is not None else "?"
    txt = "%s · %s · (%.2f, %.2f)" % (geo, pos_name, o["point"].x, o["point"].y)
    if o.get("construction"):
        txt += " · 构造线"
    if o.get("nearest_dist") is not None:
        ng = "G%s" % (o["nearest_geo"] + 1) if o.get("nearest_geo") is not None else "?"
        txt += "　← 距 %s %s %.3f mm" % (
            ng, {1: "起点", 2: "终点"}.get(o.get("nearest_pos"), "端"), o["nearest_dist"])
    return txt
