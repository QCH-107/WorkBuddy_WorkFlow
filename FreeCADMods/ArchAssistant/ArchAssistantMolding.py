# -*- coding: utf-8 -*-
"""线脚扫掠核心：库草图 → 自动摆位 → 原生 Part::Sweep。

Boss 已定规则（2026-12-08）：
  · 草图在 XZ 平面绘制（本地 x=水平、本地 y=竖直），原点为锚点；
  · 使用时自动把草图原点移到引导线端头，草图法向对齐该端切线；
  · reverse 只翻转**复制出来**的草图，不碰库原件；
  · 尖角（Transition='Right corner'）为默认，失败时自动退回圆角；
  · 保留 Part::Sweep 参数对象；只做等截面扫掠。
"""

import os
import traceback

import FreeCAD as App
import Part

import ArchAssistantMoldingLib as Lib


def frame_from_tangent(tangent):
    """构造扫掠截面摆位：局部 Z=切线方向，局部 Y 尽量保持世界竖直（+Z）。

    这也完成了 XY 平面草图的自动转换：草图本地 Y 直接对齐世界 Z，
    无需修改库里的原始草图。
    """
    t = App.Vector(tangent)
    if t.Length < 1e-9:
        raise ValueError("引导线起端切线为零向量")
    t.normalize()
    up_ref = App.Vector(0, 0, 1)
    if abs(t.dot(up_ref)) > 0.99:
        up_ref = App.Vector(0, 1, 0)
    right = up_ref.cross(t)
    if right.Length < 1e-9:
        right = App.Vector(1, 0, 0)
    right.normalize()
    up = t.cross(right)
    up.normalize()
    return App.Rotation(right, up, t, "ZXY")


def collect_edge_clusters(objects):
    """从选中对象收集边并排成连续链；返回 [[Edge, ...], ...]。"""
    edges = []
    for obj in objects:
        try:
            shp = obj.Shape
        except Exception:
            continue
        if shp is None or shp.isNull():
            continue
        edges.extend(shp.Edges)
    if not edges:
        raise ValueError("请先选择引导线（含边的对象）")
    try:
        clusters = Part.sortEdges(edges)
    except Exception:
        clusters = [edges]
    result = []
    for cluster in clusters:
        if not cluster:
            continue
        try:
            wire = Part.Wire(cluster)
        except Exception:
            continue
        if wire.isNull() or wire.Length < 1e-6:
            continue
        result.append(list(cluster))
    if not result:
        raise ValueError("引导线无法组成有效连续链")
    return result


def _transform_geometry(geom, scale, mirror):
    """复制并做等比缩放 / 左右翻转；不修改库草图。"""
    m = App.Matrix()
    a11 = -scale if mirror else scale
    m.A11 = a11
    m.A22 = scale
    m.A33 = scale
    out = []
    for g in geom:
        c = g.copy()
        c.transform(m)
        out.append(c)
    # 翻转后轮廓方向会反，闭合性不受影响；这里用 Wire 再校验一次
    Lib.validate(out)
    return out


def _make_section(doc, geom, scale, mirror, name, y_to_z=False):
    transformed = _transform_geometry(geom, scale, mirror)
    sk = doc.addObject("Sketcher::SketchObject", "AA_MoldingSketch")
    sk.Label = name + " 截面" + ("（Y→Z）" if y_to_z else "")
    for g in transformed:
        sk.addGeometry(g, False)
    doc.recompute()
    return sk, transformed


def _hide(obj):
    try:
        if obj.ViewObject is not None:
            obj.ViewObject.Visibility = False
    except Exception:
        pass


def create_molding(doc, objects, profile, scale=1.0, mirror=False,
                   transition="Right corner", frenet=False):
    """生成一条或多条线脚。profile 可为库 ID 或自定义草图 spec 字典。

    spec 支持三种形式：
      · {"custom": True, "file": FCStd 路径, "object": 草图 Name}  ← 磁盘草图文件（主用法）
      · {"custom": True, "doc": 文档名, "object": 草图 Name}        ← 当前项目草图（兼容旧调用）
      · {"geom": [...], "info": {...}}                              ← 已读好的几何
    """
    if isinstance(profile, dict) and profile.get("file"):
        geom, info = Lib.get_profile_from_file(profile.get("file"), profile.get("object"))
    elif isinstance(profile, dict) and profile.get("custom"):
        geom, info = Lib.get_custom_profile(profile.get("doc"), profile.get("object"))
    elif isinstance(profile, dict) and "geom" in profile:
        geom, info = profile["geom"], profile["info"]
    else:
        geom, info = Lib.get_profile(profile)
    Lib.validate(geom)
    if scale <= 0:
        raise ValueError("缩放比例必须大于 0")
    if transition not in ("Transformed", "Right corner", "Round corner"):
        transition = "Right corner"

    clusters = collect_edge_clusters(objects)
    sweeps = []
    diag = {"profile": info.get("name", ""), "scale": scale, "mirror": mirror,
            "plane": info.get("plane", "XZ"),
            "y_to_z": bool(info.get("y_to_z", False)),
            "count": 0, "fallbacks": [], "volume_dev": []}

    doc.openTransaction("生成线脚 - " + info.get("name", ""))
    try:
        for idx, cluster in enumerate(clusters):
            wire = Part.Wire(cluster)
            first = cluster[0]
            start = first.Vertexes[0].Point
            tangent = first.tangentAt(first.FirstParameter)

            sk, transformed = _make_section(doc, geom, scale, mirror,
                                            info.get("name", "线脚"),
                                            y_to_z=diag["y_to_z"])
            sk.Placement = App.Placement(start, frame_from_tangent(tangent))
            doc.recompute()

            path = doc.addObject("Part::Feature", "AA_MoldingPath")
            path.Label = info.get("name", "线脚") + " 引导线"
            path.Shape = wire
            _hide(path)
            _hide(sk)

            sw = doc.addObject("Part::Sweep", "AA_MoldingSweep")
            sw.Label = info.get("name", "线脚") + " 线脚" + ("（翻转）" if mirror else "")
            sw.Sections = [sk]
            sw.Spine = (path, ["Edge%d" % i for i in range(1, len(cluster) + 1)])
            sw.Solid = True
            sw.Transition = transition
            sw.Frenet = bool(frenet)
            doc.recompute()

            if sw.Shape.isNull() or not sw.Shape.isValid() or not sw.Shape.Solids:
                if transition != "Round corner":
                    sw.Transition = "Round corner"
                    doc.recompute()
                    diag["fallbacks"].append(idx)
                if sw.Shape.isNull() or not sw.Shape.isValid() or not sw.Shape.Solids:
                    raise ValueError("第 %d 条引导线扫掠失败（请检查急转/自交）" % (idx + 1))

            _, area = Lib.validate(transformed)
            expected = area * wire.Length
            if expected > 0:
                dev = (sw.Shape.Volume / expected - 1.0) * 100.0
                diag["volume_dev"].append(round(dev, 2))
            sweeps.append(sw)
        doc.commitTransaction()
        diag["count"] = len(sweeps)
        return sweeps, diag
    except Exception:
        try:
            doc.abortTransaction()
        except Exception:
            pass
        raise
