# -*- coding: utf-8 -*-
"""楼梯栏杆扶手核心：引导线 → 立柱 + 多道横杆（纯几何，无 GUI 依赖）。

Boss 2026-12-09 任务书（手绘立面图，单位 mm）：
  · 总高 1100；竖直分带 200 / 700 / 200；
  · 4 道横杆（自下而上）：底部 100×100、次底 80×80、次顶 80×80、扶手 80×80；
  · 立柱 60×60，按间距布置，竖直（不受坡度影响）；
  · 横杆随引导线走（楼梯斜段自动跟随坡度）。

设计取舍：
  · **不用 Part::Sweep**，改为「逐段矩形梁 + 转角补块」——横杆在斜段上要跟随坡度、
    在转角处要严丝合缝，逐段实体比扫掠可控，也便于统计体积做自检；
  · 立柱一律世界竖直，从引导线（地面/梯级鼻线）向上长到总高；
  · 全部包在 openTransaction 里，Ctrl+Z 一次整体回退。
"""

import math
import traceback

import FreeCAD as App
import Part

# 手绘图默认值（Boss 2026-12-09 手绘立面，单位 mm）
#   总高 1100，竖向分带 200 / 700 / 200；
#   横杆 **3 道**：下 φ80（z=200）、中 φ60（z=900）、扶手 φ80（z=1060，顶面 1100）；
#   立柱 60×60，按间距竖直排布；
#   细竖挺只出现在**中、下两道横杆之间**（z=200~900，正好 700 区间，即红框处）。
DEFAULT_SPEC = {
    "height": 1100.0,      # 栏杆总高（mm，从引导线算起，到扶手顶面）
    "post": 60.0,          # 立柱截面（方）
    "post_spacing": 900.0,  # 立柱最大间距
    "slope_mode": "smooth",  # smooth=把阶梯折线合并成坡线；follow=严格贴着折线走
    "baluster": {
        "enabled": True,   # 是否生成细竖挺
        "size": 20.0,      # 竖挺截面（方）
        "spacing": 80.0,   # 竖挺间距（沿引导线弧长）
        "z0": 200.0,       # 竖挺下界（相对坡线）= 下横杆中心
        "z1": 900.0,       # 竖挺上界（相对坡线）= 中横杆中心
    },
    "rails": [
        {"name": "下横杆", "z": 200.0, "w": 80.0, "h": 80.0},
        {"name": "中横杆", "z": 900.0, "w": 60.0, "h": 60.0},
        {"name": "扶手", "z": 1060.0, "w": 80.0, "h": 80.0},
    ],
}

# 坡度处理方式（面板下拉）
SLOPE_MODES = [
    ("自动：阶梯折线→坡线（推荐）", "smooth"),
    ("严格：沿折线逐段走", "follow"),
]

# 预设（后续加样式往这里塞，面板下拉直接读）
PRESETS = [
    ("标准楼梯栏杆 1100（手绘）", dict(DEFAULT_SPEC)),
]


def normalize_spec(spec=None):
    """补齐缺省字段并做合法性检查，返回新 dict（不改入参）。"""
    src = dict(DEFAULT_SPEC)
    if spec:
        for k, v in spec.items():
            if k == "rails" and v:
                src["rails"] = [dict(r) for r in v]
            elif k == "baluster" and v is not None:
                merged = dict(DEFAULT_SPEC["baluster"])
                merged.update(v)
                src["baluster"] = merged
            elif k != "rails":
                src[k] = v
    out = {
        "height": float(src["height"]),
        "post": float(src["post"]),
        "post_spacing": float(src["post_spacing"]),
        "slope_mode": str(src.get("slope_mode") or "smooth"),
        "rails": [],
    }
    if out["height"] <= 0:
        raise ValueError("栏杆总高必须大于 0")
    if out["post"] <= 0:
        raise ValueError("立柱截面必须大于 0")
    if out["post_spacing"] < 50:
        raise ValueError("立柱间距不能小于 50mm")
    if out["slope_mode"] not in ("smooth", "follow"):
        raise ValueError("坡度处理方式只能是 smooth / follow")
    for r in src["rails"]:
        w = float(r.get("w", 80.0))
        h = float(r.get("h", 80.0))
        z = float(r.get("z", 0.0))
        if w <= 0 or h <= 0:
            raise ValueError("横杆截面必须大于 0")
        if z < 0 or z > out["height"] + 1e-6:
            raise ValueError("横杆高度 %.0f 超出栏杆总高 %.0f" % (z, out["height"]))
        out["rails"].append({"name": r.get("name") or "横杆", "z": z, "w": w, "h": h})
    out["rails"].sort(key=lambda r: r["z"])
    if not out["rails"]:
        raise ValueError("至少要有一道横杆")

    # 细竖挺：截面 / 间距必须为正，上下界要夹在总高内且 z0 < z1
    bal = src.get("baluster") or {}
    baluster = {
        "enabled": bool(bal.get("enabled", True)),
        "size": float(bal.get("size", 20.0)),
        "spacing": float(bal.get("spacing", 80.0)),
        "z0": float(bal.get("z0", 0.0)),
        "z1": float(bal.get("z1", 0.0)),
    }
    if baluster["enabled"]:
        if baluster["size"] <= 0:
            raise ValueError("细竖挺截面必须大于 0")
        if baluster["spacing"] < 10:
            raise ValueError("细竖挺间距不能小于 10mm")
        if baluster["z1"] <= baluster["z0"]:
            raise ValueError("细竖挺上界必须大于下界")
        if baluster["z0"] < 0 or baluster["z1"] > out["height"] + 1e-6:
            raise ValueError("细竖挺上下界必须落在 0~%.0f 之间" % out["height"])
    out["baluster"] = baluster
    return out


def frame_along(direction):
    """构造沿段方向的局部坐标系：局部 X = 段方向，局部 Z ≈ 世界竖直。

    注意与线脚插件的 frame_from_tangent 不同：那里截面草图在 XY 平面，
    需要局部 Z = 切线；这里做的是「矩形梁」，长度方向要落在局部 X 上。
    """
    t = App.Vector(direction)
    if t.Length < 1e-9:
        raise ValueError("段方向为零向量")
    t.normalize()
    up_ref = App.Vector(0, 0, 1)
    if abs(t.dot(up_ref)) > 0.999:      # 竖直段：换个参考轴
        up_ref = App.Vector(0, 1, 0)
    side = up_ref.cross(t)
    if side.Length < 1e-9:
        side = App.Vector(1, 0, 0)
    side.normalize()
    up = t.cross(side)
    up.normalize()
    return App.Rotation(t, side, up, "ZXY")


# ---------------------------------------------------------------------------
# 引导线解析
# ---------------------------------------------------------------------------
def collect_wires(objects):
    """从选中对象收集边并排成连续链；返回 [(wire, [edge, ...]), ...]。"""
    edges = []
    for obj in objects:
        shp = getattr(obj, "Shape", None)
        if shp is None or shp.isNull():
            continue
        edges.extend(shp.Edges)
    if not edges:
        raise ValueError("请先选择引导线（线条 / 草图 / 构件边）")
    try:
        clusters = Part.sortEdges(edges)
    except Exception:
        clusters = [edges]
    out = []
    for cluster in clusters:
        if not cluster:
            continue
        try:
            wire = Part.Wire(cluster)
        except Exception:
            continue
        if wire.isNull() or wire.Length < 1e-6:
            continue
        # 关键：用 Wire.OrderedEdges —— sortEdges 出来的边方向不一定首尾一致，
        # 直接按它取点会让横杆分段接成之字形。OrderedEdges 保证首尾相接。
        try:
            ordered = list(wire.OrderedEdges)
        except Exception:
            ordered = list(cluster)
        if not ordered:
            ordered = list(cluster)
        out.append((wire, ordered))
    if not out:
        raise ValueError("引导线无法组成有效连续链（是否有断开或重叠的边？）")
    return out


def _is_flat(edge, tol=1.0):
    """近似水平的边（两端 z 差 < tol）。"""
    a = edge.valueAt(edge.FirstParameter)
    b = edge.valueAt(edge.LastParameter)
    return abs(a.z - b.z) < tol


def _is_upright(edge, tol=1.0):
    """近似竖直的边（两端水平投影位移 < tol）。"""
    a = edge.valueAt(edge.FirstParameter)
    b = edge.valueAt(edge.LastParameter)
    return ((a.x - b.x) ** 2 + (a.y - b.y) ** 2) ** 0.5 < tol


def _is_straight_edge(edge):
    """是否直线边。曲线（圆弧/样条/椭圆）不能按「首末两点连弦」处理。"""
    try:
        return edge.Curve.TypeId in ("Part::GeomLine", "Part::GeomLineSegment")
    except Exception:
        return True


def _is_step_pair(e0, e1, ratio=3.0):
    """判断相邻两条边是否构成一级台阶（「踏面 + 踢面」对，顺序不限）。

    三个必要约束：
      0. 两条都必须是**直线边**——圆弧的「首末点 z 相同」也会被判成水平，
         若后面接一条竖直线就会被误合并成斜线，把弧拉直；
      1. 必须一平一竖；
      2. 水平边长度不能超过竖直边的 ratio 倍。

    第 2 条是关键：楼梯顶部的**休息平台**也是一条水平边，紧跟其后就是
    下一跑的踢面，只看「平+竖」会把平台和那个踢面当成一级台阶合并掉，
    于是平台栏杆被硬拉成斜线。平台一般 ≥900mm 而踢面仅 150~180mm，
    比值远超 3，加上这条约束就能正确排除；而正常踏面 250~320 对
    踢面 150~180，比值都在 1.4~2.1，不会被误伤。
    """
    if not (_is_straight_edge(e0) and _is_straight_edge(e1)):
        return False
    l0, l1 = e0.Length, e1.Length
    if _is_flat(e0) and _is_upright(e1):
        return l0 <= ratio * l1
    if _is_upright(e0) and _is_flat(e1):
        return l1 <= ratio * l0
    return False


def has_stairs(chain):
    """链上是否存在阶梯段（至少两组「水平+竖直」）。"""
    n = 0
    for i in range(len(chain) - 1):
        if _is_step_pair(chain[i], chain[i + 1]):
            n += 1
    return n >= 2


def flatten_stairs(chain):
    """把「踏面 + 踢面」交替的阶梯折线合并为一条坡线。

    为什么必须合并：真实楼梯栏杆的扶手是一条**斜直线**（沿踏步鼻线），
    只有立柱落在踏步上。若横杆严格贴着阶梯折线走，就会变成「一级一个
    水平段 + 一个竖直段」的锯齿状，完全不是栏杆。
    合并规则：从阶梯段起点直连到该段终点，中间台阶全部让位给斜线。
    返回新的边列表（LineSegment），非阶梯边原样保留。
    """
    out = []
    n = len(chain)
    i = 0
    while i < n:
        e = chain[i]
        if i + 1 < n and _is_step_pair(e, chain[i + 1]):
            # 向后连续吃掉所有「踏面+踢面」对
            j = i + 1
            while j + 2 < n and _is_step_pair(chain[j + 1], chain[j + 2]):
                j += 2
            p0 = e.valueAt(e.FirstParameter)
            p1 = chain[j].valueAt(chain[j].LastParameter)
            # 阶梯段末尾常紧跟一条「收尾踢面」（如左跑最后一级踢面就紧贴
            # 平台），一并吃掉，否则斜线与平台的转角处会留一小截竖茬
            nxt = j + 1
            if nxt < n and _is_upright(chain[nxt]) and \
                    chain[nxt].Length < 0.5 * (p1 - p0).Length:
                p1 = chain[nxt].valueAt(chain[nxt].LastParameter)
                j = nxt
            if (p1 - p0).Length > 1e-6:
                out.append(Part.LineSegment(p0, p1).toShape())
                i = j + 1
                continue
        out.append(e)
        i += 1
    return _absorb_orphan_risers(out)


def _absorb_orphan_risers(chain):
    """把链首/链尾「落单的踢面」并入相邻坡线。

    以「踢面→踏面……」开头的楼梯折线，配对会从第一个踢面起算，于是最后
    一级踢面会单独剩下；以踏面开头、踢面收尾时，首尾同理。这些孤立的
    竖直小段（一般 150mm）如果留在链里，横杆末端就会冒出一小截竖茬，
    立柱基准也会错位。这里把它并进相邻坡线，让扶手一直走到地面。
    """
    if len(chain) < 2:
        return chain
    # 首段：孤立踢面 + 后面跟着更长的一段 → 延长到该踢面起点
    if _is_upright(chain[0]) and chain[0].Length < 0.5 * chain[1].Length:
        p0 = chain[0].valueAt(chain[0].FirstParameter)
        p1 = chain[1].valueAt(chain[1].LastParameter)
        if (p1 - p0).Length > 1e-6:
            chain = [Part.LineSegment(p0, p1).toShape()] + chain[2:]
    # 尾段：对称处理
    if len(chain) >= 2 and _is_upright(chain[-1]) and chain[-1].Length < 0.5 * chain[-2].Length:
        p0 = chain[-2].valueAt(chain[-2].FirstParameter)
        p1 = chain[-1].valueAt(chain[-1].LastParameter)
        if (p1 - p0).Length > 1e-6:
            chain = chain[:-2] + [Part.LineSegment(p0, p1).toShape()]
    return chain


def nearest_point(chain, point, flat_only=False):
    """求点在某条边链上的最近点（用于给立柱找踏步面高度）。

    flat_only=True 时只在**水平边**上找——立柱必须落在踏步面上，
    若允许落在踢面（竖直边）上，柱底会悬在台阶侧面中间。
    """
    pool = [e for e in chain if _is_flat(e)] if flat_only else list(chain)
    if not pool:
        pool = list(chain)
    best = None
    for e in pool:
        try:
            dist, pairs, _info = e.distToShape(Part.Vertex(point))
        except Exception:
            continue
        if not pairs:
            continue
        cand = pairs[0][0]
        if best is None or dist < best[0]:
            best = (dist, App.Vector(cand))
    return best[1] if best else App.Vector(point)


def walk_samples(cluster, spacing):
    """沿**整条边链**按弧长等分布置立柱，返回 [(point, tangent), ...]。

    两点关键：
      1. 间距必须在整链累计弧长上度量，不能每条边各自重新起算——
         楼梯引导线常由十几段 300mm 的短边（每级踏面）拼成，逐边重置会
         在每一级踏步上都立一根柱（15 级 = 15 根）。
      2. 用**等分**而不是「从起点每隔 spacing 递推」：后者总长不是间距整数
         倍时，最后一段会挤出一小截（如 3000 长会得到 0/900/1800/2700/3000，
         末端两根只隔 300）。等分后 n = ceil(总长/spacing)，实际间距
         总长/n 恒 ≤ 设定上限，柱子也均匀好看。
    """
    if not cluster:
        return []
    lengths = [e.Length for e in cluster]
    total = sum(lengths)
    if total < 1e-9:
        return []

    n = max(1, int(math.ceil(total / spacing - 1e-9)))
    step = total / n
    targets = [i * step for i in range(n)] + [total]

    out = []
    acc = 0.0     # 当前边之前的累计弧长
    idx = 0
    for s in targets:
        # 推进到包含弧长 s 的那条边
        while idx < len(cluster) - 1 and s > acc + lengths[idx] + 1e-9:
            acc += lengths[idx]
            idx += 1
        edge = cluster[idx]
        seg_len = lengths[idx]
        if seg_len < 1e-9:
            u = 0.0
        else:
            u = min(1.0, max(0.0, (s - acc) / seg_len))
        a = edge.FirstParameter
        b = edge.LastParameter
        par = a + (b - a) * u
        out.append((App.Vector(edge.valueAt(par)), App.Vector(edge.tangentAt(par))))
    return out


# ---------------------------------------------------------------------------
# 构件生成
# ---------------------------------------------------------------------------
def _rail_segment(p0, p1, w, h, ext0=0.0, ext1=0.0):
    """一段矩形梁：局部 X 沿 p0→p1，宽 w（水平法向），高 h（竖直向）。

    ext0 / ext1 分别是起点端、终点端的外延量。转角处需要外延半个截面宽
    才能填满缺口；**端头不能外延**，否则栏杆会伸出地面线以外（斜段上会
    直接扎到 z 负值里去）。
    """
    d = p1 - p0
    length = d.Length
    if length < 1e-6:
        return None
    rot = frame_along(d)
    box = Part.makeBox(length + ext0 + ext1, w, h,
                       App.Vector(-ext0, -w / 2.0, -h / 2.0))
    box.Placement = App.Placement(p0, rot)
    return box


def _corner_block(point, w, h):
    """转角补块：轴对齐的 w×w×h 立方体，保证任意角度转角不漏。"""
    return Part.makeBox(w, w, h,
                        App.Vector(point.x - w / 2.0, point.y - w / 2.0, point.z - h / 2.0))


def _sweep_edge_rail(edge, w, h, dz):
    """沿**单条曲线边**扫掠矩形横杆（圆弧 / 样条不会被拉成弦）。

    为什么只对曲线边扫掠、直线边仍走逐段梁：
      · 曲线边如果用「首末两点连直梁」，圆弧直接退化成一根弦——与沿弧排布的
        立柱、竖挺错位，就是最典型的错乱；
      · 整条链一次性扫掠虽然更"正统"，但楼梯那种「水平 + 15° 斜」的尖角在
        RightCorner 规则下容易自交或扭曲，直线段用逐段梁反而更可控。
    所以按边分治：直线 = 梁，曲线 = 扫掠，接缝处由转角补块填。
    """
    try:
        e = edge.copy()
        e.translate(App.Vector(0, 0, dz))          # 抬到该道横杆的高度
        path = Part.Wire([e])
        p0 = e.valueAt(e.FirstParameter)
        t0 = e.tangentAt(e.FirstParameter)
        rot = frame_along(t0)                       # 局部 X = 切线，局部 Z ≈ 竖直
        # 截面画在局部 YZ 平面（垂直于切线），宽 w 沿水平法向、高 h 沿竖直
        prof = Part.makePolygon([
            App.Vector(0, -w / 2.0, -h / 2.0),
            App.Vector(0, w / 2.0, -h / 2.0),
            App.Vector(0, w / 2.0, h / 2.0),
            App.Vector(0, -w / 2.0, h / 2.0),
            App.Vector(0, -w / 2.0, -h / 2.0),
        ])
        prof.Placement = App.Placement(p0, rot)
        # 注意：makePipeShell 的 transition 是**整数**（0 默认 / 1 尖角 / 2 圆角），
        # 不是 Part.TransitionRule 枚举——那一版根本没有这个类，写错会被 except
        # 吞掉变成「静默扫掠失败」，圆弧悄悄退回直梁。
        shell = None
        for rule in (1, 0):
            try:
                shell = path.makePipeShell([prof], True, False, rule)
                if shell is not None and not shell.isNull() and shell.isValid():
                    break
                shell = None
            except Exception:
                shell = None
        if shell is None:
            return None
        return shell
    except Exception:
        return None


def _post_box(point, size, height):
    """竖直立柱：从引导线点向上 height。"""
    return Part.makeBox(size, size, height,
                        App.Vector(point.x - size / 2.0, point.y - size / 2.0, point.z))


def _baluster_box(point, size, z0, z1):
    """竖直细竖挺：从坡线点 + z0 长到 + z1（中间 700 区间满布的那排细杆）。"""
    return Part.makeBox(size, size, z1 - z0,
                        App.Vector(point.x - size / 2.0, point.y - size / 2.0,
                                   point.z + z0))


def _group(doc, name="AA_Railings", label="栏杆"):
    g = doc.getObject(name)
    if g is None:
        g = doc.addObject("App::DocumentObjectGroup", name)
        g.Label = label
    return g


def _hide(obj):
    try:
        if obj.ViewObject is not None:
            obj.ViewObject.Visibility = False
    except Exception:
        pass


def create_railing(doc, objects, spec=None, merge=True, group_name="AA_Railings"):
    """沿引导线生成栏杆。返回 (objs, diag)。

    两条基准线各司其职：
      · **rail_chain**（横杆基准）——smooth 模式下把阶梯折线合并成坡线，
        横杆沿它走，于是扶手是一条与楼梯坡度平行的斜直线；
      · **ground_chain**（立柱基准）——始终是原始引导线，立柱底部落在
        真实踏步面上，顶部到「坡线 + 总高」。
    非阶梯引导线（直段 / 平台）两者完全相同，行为与 follow 模式一致。
    """
    spec = normalize_spec(spec)
    wires = collect_wires(objects)
    smooth = spec["slope_mode"] == "smooth"

    diag = {
        "height": spec["height"], "post": spec["post"], "spacing": spec["post_spacing"],
        "rails": len(spec["rails"]), "wires": len(wires),
        "mode": spec["slope_mode"], "stair_wires": 0, "max_rise": 0.0,
        "path_len": 0.0, "spacing_real": 0.0,
        "posts": 0, "balusters": 0, "rail_segments": 0, "volume": 0.0,
        "swept": 0, "sweep_fallback": 0,
        "merged": bool(merge),
        "bbox": None,
    }
    made = []

    doc.openTransaction("生成楼梯栏杆")
    try:
        grp = _group(doc, group_name)
        for wi, (wire, cluster) in enumerate(wires):
            shapes = []

            # 阶梯识别：只有 smooth 模式才合并，且记录有几条链带台阶
            stair = smooth and has_stairs(cluster)
            rail_chain = flatten_stairs(cluster) if stair else cluster
            if stair:
                diag["stair_wires"] += 1
            diag["path_len"] += sum(e.Length for e in rail_chain)

            try:
                closed = bool(wire.isClosed())
            except Exception:
                closed = False

            # ---- 横杆：逐段梁 + 转角补块（沿 rail_chain） ----
            for rail in spec["rails"]:
                dz = rail["z"]
                w, h = rail["w"], rail["h"]
                pts = [App.Vector(p.x, p.y, p.z + dz) for p in
                       [e.valueAt(e.FirstParameter) for e in rail_chain]]
                last = rail_chain[-1]
                end = last.valueAt(last.LastParameter)
                pts.append(App.Vector(end.x, end.y, end.z + dz))
                n_seg = len(rail_chain)
                for i in range(n_seg):
                    e = rail_chain[i]
                    if _is_straight_edge(e):
                        # 中间转角两侧各外延半个截面；首尾端头不外延
                        ext0 = 0.0 if (i == 0 and not closed) else w / 2.0
                        ext1 = 0.0 if (i == n_seg - 1 and not closed) else w / 2.0
                        seg = _rail_segment(pts[i], pts[i + 1], w, h, ext0, ext1)
                    else:
                        # 曲线边：严格沿弧扫掠；失败才退回弦（宁可歪也不漏件）
                        seg = _sweep_edge_rail(e, w, h, dz)
                        if seg is None:
                            seg = _rail_segment(pts[i], pts[i + 1], w, h, 0.0, 0.0)
                            diag["sweep_fallback"] += 1
                        else:
                            diag["swept"] += 1
                    if seg is not None:
                        shapes.append(seg)
                        diag["rail_segments"] += 1
                # 转角补块：闭合链每点都补，开链跳过首尾（端面本身就是平口）
                for i, p in enumerate(pts):
                    if not closed and i in (0, len(pts) - 1):
                        continue
                    shapes.append(_corner_block(p, w, h))

            # ---- 立柱：沿坡线等分取位，底部落到真实踏步面 ----
            samples = walk_samples(rail_chain, spec["post_spacing"])
            if len(samples) > 1:
                chain_len = sum(e.Length for e in rail_chain)
                diag["spacing_real"] = max(diag["spacing_real"],
                                           chain_len / (len(samples) - 1))
            for p, _t in samples:
                ground = nearest_point(cluster, p, flat_only=stair)
                bottom = min(p.z, ground.z)      # 极少数情况下坡线低于踏步
                top = p.z + spec["height"]
                height = top - bottom
                if height <= 1e-6:
                    continue
                shapes.append(_post_box(App.Vector(p.x, p.y, bottom),
                                        spec["post"], height))
                diag["posts"] += 1
                diag["max_rise"] = max(diag["max_rise"], top - bottom)

            # ---- 细竖挺：中间 700 区间满布，竖直，间距沿引导线 ----
            bal = spec["baluster"]
            if bal["enabled"]:
                for p, _t in walk_samples(rail_chain, bal["spacing"]):
                    shapes.append(_baluster_box(p, bal["size"], bal["z0"], bal["z1"]))
                    diag["balusters"] += 1

            if not shapes:
                continue

            if merge:
                try:
                    solid = shapes[0].multiFuse(shapes[1:]) if len(shapes) > 1 else shapes[0]
                    solid = solid.removeSplitter()
                    if solid.isNull() or not solid.isValid():
                        raise ValueError("合并后实体无效")
                except Exception:
                    solid = Part.makeCompound(shapes)
                obj = doc.addObject("Part::Feature", "AA_Railing")
                obj.Label = "楼梯栏杆" if wi == 0 else "楼梯栏杆%03d" % wi
                obj.Shape = solid
                made.append(obj)
            else:
                for i, sh in enumerate(shapes):
                    obj = doc.addObject("Part::Feature", "AA_RailingPart")
                    obj.Label = "栏杆构件 %03d" % (i + 1)
                    obj.Shape = sh
                    made.append(obj)

            for obj in made:
                try:
                    grp.addObject(obj)
                except Exception:
                    pass
            doc.recompute()
    except Exception:
        try:
            doc.abortTransaction()
        except Exception:
            pass
        raise
    doc.commitTransaction()

    # 统计
    vol = 0.0
    bb = None
    for obj in made:
        sh = obj.Shape
        if sh.isNull():
            continue
        vol += sh.Volume
        b = sh.BoundBox
        if bb is None:
            bb = [b.XMin, b.XMax, b.YMin, b.YMax, b.ZMin, b.ZMax]
        else:
            bb[0] = min(bb[0], b.XMin); bb[1] = max(bb[1], b.XMax)
            bb[2] = min(bb[2], b.YMin); bb[3] = max(bb[3], b.YMax)
            bb[4] = min(bb[4], b.ZMin); bb[5] = max(bb[5], b.ZMax)
    diag["volume"] = vol
    diag["bbox"] = bb
    return made, diag


def describe(diag):
    """一行摘要，控制台/面板共用。"""
    bb = diag.get("bbox")
    bb_txt = ("X[%.0f,%.0f] Y[%.0f,%.0f] Z[%.0f,%.0f]" % tuple(bb)) if bb else "-"
    mode_txt = "坡线" if diag.get("mode") == "smooth" else "折线"
    stair_txt = "，%d 条链含阶梯" % diag["stair_wires"] if diag.get("stair_wires") else ""
    real = diag.get("spacing_real") or 0.0
    gap_txt = "（实排 %.0f）" % real if real > 0 else ""
    bal_txt = " · 竖挺 %d 根" % diag["balusters"] if diag.get("balusters") else ""
    arc_txt = " · 曲线扫掠 %d 段" % diag["swept"] if diag.get("swept") else ""
    if diag.get("sweep_fallback"):
        arc_txt += "（%d 段扫掠失败已退回直梁）" % diag["sweep_fallback"]
    return ("高 %.0f · 立柱 %d 根（截面 %.0f，间距 ≤%.0f%s）· 横杆 %d 道 / %d 段%s%s · "
            "%s%s · 体积 %.3f m3 · %s" % (
                diag["height"], diag["posts"], diag["post"], diag["spacing"], gap_txt,
                diag["rails"], diag["rail_segments"], bal_txt, arc_txt,
                mode_txt, stair_txt,
                diag["volume"] / 1e9, bb_txt))
