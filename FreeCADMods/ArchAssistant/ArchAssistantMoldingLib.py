# -*- coding: utf-8 -*-
"""线脚草图库：读取随插件附带的 FCStd 草图集与用户扩展库。

库里的每个 Sketcher::SketchObject 是一条线脚截面：
  · 在草图本地 XY 平面上绘制（对应世界 XZ 平面：本地 x=水平，本地 y=竖直）；
  · 必须是单一闭合轮廓；
  · 原点为贴线锚点（工程里会把原点移动到引导线端头）。
本模块不依赖 GUI，可在 freecadcmd 中直接测试。
"""

import os

import FreeCAD as App
import Part

_HERE = os.path.dirname(os.path.abspath(__file__))
_SHIPPED = os.path.join(_HERE, "Resources", "Library", "Moldings.FCStd")


def library_paths():
    """返回 (随插件库, 用户库)；用户库存在时排在前面，可覆盖同名线脚。"""
    paths = []
    try:
        user = os.path.join(App.getUserAppDataDir(), "Mod", "ArchAssistant",
                            "Library", "Moldings.FCStd")
        if os.path.isfile(user):
            paths.append(user)
    except Exception:
        pass
    if os.path.isfile(_SHIPPED):
        paths.append(_SHIPPED)
    return paths


def _open(path):
    # hidden + temporary：读库时不切走当前文档、不在模型树里闪现
    return App.openDocument(path, True, True)


def _open_owned(path):
    """打开 FCStd 读取；若该文件已在 FreeCAD 里打开则直接复用、绝不关闭。

    返回 (doc, owned)。owned=True 表示是本函数打开的，用完必须关闭；
    owned=False 表示是用户自己打开的文档，只读不能关（否则会关掉用户项目）。
    """
    target = os.path.normcase(os.path.abspath(path))
    try:
        docs = App.listDocuments()
        if isinstance(docs, dict):
            docs = list(docs.values())
        for d in docs:
            try:
                fn = d.FileName
            except Exception:
                continue
            if fn and os.path.normcase(os.path.abspath(fn)) == target:
                return d, False
    except Exception:
        pass
    return _open(path), True


def _close_owned(doc, owned, prev):
    if doc is not None and owned:
        try:
            App.closeDocument(doc.Name)
        except Exception:
            pass
    _restore_active(prev)


def _active_name():
    return App.ActiveDocument.Name if App.ActiveDocument is not None else None


def _restore_active(name):
    """开关库文档后把用户当前文档恢复回去（GUI 下 ActiveDocument 会被清空）。"""
    if not name:
        return
    try:
        App.setActiveDocument(name)
    except Exception:
        pass
    try:
        import FreeCADGui as Gui
        if hasattr(Gui, "getDocument") and Gui.getDocument(name) is not None:
            Gui.getDocument(name).activeView()
    except Exception:
        pass


def list_profiles():
    """列出所有可用线脚，返回 [{id, name, category, note, path}]。"""
    result = []
    seen = set()
    prev = _active_name()
    for path in library_paths():
        doc = None
        owned = True
        try:
            doc, owned = _open_owned(path)
            for obj in doc.Objects:
                if obj.TypeId != "Sketcher::SketchObject":
                    continue
                name = obj.Label or obj.Name
                if name in seen:
                    continue
                seen.add(name)
                result.append({
                    "id": "%s::%s" % (path, obj.Name),
                    "name": name,
                    "category": str(getattr(obj, "Category", "线脚") or "线脚"),
                    "note": str(getattr(obj, "Note", "") or ""),
                    "path": path,
                    "object": obj.Name,
                })
        except Exception as exc:
            App.Console.PrintError("[线脚库] 读取失败 %s: %s\n" % (path, exc))
        finally:
            _close_owned(doc, owned, prev)
    return result


def detect_plane(obj):
    """识别库草图所在平面。

    返回 'XY' / 'XZ' / 'OTHER'。判据是草图法向（本地 Z）：
      · 法向 ≈ 世界 Z  → XY 平面绘制 → 使用时本地 Y 必须自动立起来变成世界 Z；
      · 法向 ≈ 世界 Y  → XZ 平面绘制 → 本地 Y 已是竖直方向；
      · 其余          → 统一按 XY 规则处理（本地 Y 立起来）。
    """
    try:
        normal = obj.Placement.Rotation.multVec(App.Vector(0, 0, 1))
    except Exception:
        return "XY"
    if abs(normal.z) >= 0.9:
        return "XY"
    if abs(normal.y) >= 0.9:
        return "XZ"
    return "OTHER"


def _same_edge(s1, s2, tol=1e-3):
    """两条边是否几何重合（端点相同 + 形心相同）。

    只比端点不够：把圆分成上下两半的两段圆弧端点完全一样，
    但形心一上一下，必须保留两条。形心相同才算真重复。
    """
    a, b = s1.Vertexes[0].Point, s1.Vertexes[-1].Point
    c, d = s2.Vertexes[0].Point, s2.Vertexes[-1].Point
    ends_ok = (((a - c).Length < tol and (b - d).Length < tol)
               or ((a - d).Length < tol and (b - c).Length < tol))
    if not ends_ok:
        return False
    try:
        return (s1.CenterOfMass - s2.CenterOfMass).Length < tol
    except Exception:
        return False


def _outline_geometry(obj):
    """取草图里真正构成轮廓的几何副本。

    剔除三类不参与轮廓的东西：
      · 构造线（Construction=True）—— 辅助用，不是截面边界；
      · 散点（Part.Point → Vertex）—— Sketcher 里画的参考点，
        `toShape()` 得到 Vertex，喂给 `Part.Wire` 会报
        "shape is neither edge nor wire"；
      · 完全重合的重复边 —— 同一条线被画了两遍会让端点度数变 3，
        轮廓永远连不成闭合环。
    """
    shapes = []
    geom = []
    skipped = []
    dup = []
    for i, g in enumerate(obj.Geometry):
        try:
            if obj.getConstruction(i):
                skipped.append(i)
                continue
        except Exception:
            pass
        try:
            s = g.toShape()
        except Exception as exc:
            raise ValueError("第 %d 条几何无法转成边: %s" % (i + 1, exc))
        if s.isNull() or s.ShapeType != "Edge":
            skipped.append(i)
            continue
        if any(_same_edge(s, t) for t in shapes):
            dup.append(i)
            continue
        shapes.append(s)
        geom.append(g.copy())
    if not geom:
        raise ValueError("草图里没有可用的轮廓边（可能全是构造线或散点）")
    if skipped:
        App.Console.PrintMessage(
            "[线脚] 已忽略 %d 个非轮廓元素（构造线/散点）：%s\n"
            % (len(skipped), ", ".join(str(i + 1) for i in skipped)))
    if dup:
        App.Console.PrintMessage(
            "[线脚] 已忽略 %d 条完全重合的重复边：%s\n"
            % (len(dup), ", ".join(str(i + 1) for i in dup)))
    return geom


def get_profile(profile_id):
    """按 id 读取几何（Part.Geometry 副本）与元信息。"""
    if "::" not in profile_id:
        raise ValueError("无效的线脚 ID: %s" % profile_id)
    path, obj_name = profile_id.split("::", 1)
    doc = None
    owned = True
    prev = _active_name()
    try:
        doc, owned = _open_owned(path)
        obj = doc.getObject(obj_name)
        if obj is None or obj.TypeId != "Sketcher::SketchObject":
            raise ValueError("库里找不到草图: %s" % obj_name)
        geom = _outline_geometry(obj)
        plane = detect_plane(obj)
        info = {
            "id": profile_id,
            "name": obj.Label or obj.Name,
            "category": str(getattr(obj, "Category", "线脚") or "线脚"),
            "note": str(getattr(obj, "Note", "") or ""),
            "plane": plane,
            # XY 平面草图需要把本地 Y 转成世界 Z；该转换在核心摆位里完成
            "y_to_z": plane != "XZ",
        }
        return geom, info
    finally:
        _close_owned(doc, owned, prev)


def sketch_items(doc):
    """列出当前文档里可作为自定义线脚的草图。"""
    result = []
    if doc is None:
        return result
    for obj in doc.Objects:
        if obj.TypeId != "Sketcher::SketchObject":
            continue
        result.append((obj.Label or obj.Name, obj.Name))
    return result


def sketches_in_file(path):
    """列出磁盘草图文件（FCStd）里的全部草图；返回 [(label, name)]。"""
    if not path or not os.path.isfile(path):
        raise ValueError("草图文件不存在: %s" % path)
    doc = None
    owned = True
    prev = _active_name()
    try:
        doc, owned = _open_owned(path)
        result = []
        for obj in doc.Objects:
            if obj.TypeId == "Sketcher::SketchObject":
                result.append((obj.Label or obj.Name, obj.Name))
        if not result:
            raise ValueError("该文件里没有草图: %s" % os.path.basename(path))
        return result
    finally:
        _close_owned(doc, owned, prev)


def get_profile_from_file(path, obj_name):
    """从磁盘草图文件读取指定草图作为线脚截面（只读，不修改文件）。"""
    if not path or not os.path.isfile(path):
        raise ValueError("草图文件不存在: %s" % path)
    doc = None
    owned = True
    prev = _active_name()
    try:
        doc, owned = _open_owned(path)
        obj = doc.getObject(obj_name)
        if obj is None or obj.TypeId != "Sketcher::SketchObject":
            raise ValueError("文件里找不到草图: %s" % obj_name)
        geom = _outline_geometry(obj)
        plane = detect_plane(obj)
        info = {
            "id": "FILE::%s::%s" % (path, obj_name),
            "name": obj.Label or obj.Name,
            "category": "自定义线脚",
            "note": os.path.basename(path),
            "plane": plane,
            "y_to_z": plane != "XZ",
            "custom": True,
            "file": path,
        }
        return geom, info
    finally:
        _close_owned(doc, owned, prev)


def get_custom_profile(doc_name, obj_name):
    """从当前项目的草图读取截面（不复制、不修改原草图）。"""
    doc = App.getDocument(doc_name) if doc_name else App.ActiveDocument
    if doc is None:
        raise ValueError("找不到自定义草图所在文档")
    obj = doc.getObject(obj_name)
    if obj is None or obj.TypeId != "Sketcher::SketchObject":
        raise ValueError("找不到自定义线脚草图: %s" % obj_name)
    geom = _outline_geometry(obj)
    plane = detect_plane(obj)
    info = {
        "id": "CUSTOM::%s::%s" % (doc.Name, obj_name),
        "name": obj.Label or obj.Name,
        "category": "自定义线脚",
        "note": "当前项目草图",
        "plane": plane,
        "y_to_z": plane != "XZ",
        "custom": True,
    }
    return geom, info


def is_x_symmetric(geom):
    """轮廓是否左右居中（此时左右镜像视觉上可能看不出差别）。"""
    try:
        wire, _ = validate(geom)
        bb = wire.BoundBox
        if bb.XLength < 1e-6:
            return True
        return abs(bb.XMin + bb.XMax) < 0.05 * bb.XLength
    except Exception:
        return False


def _build_wire(shapes):
    """把边连成一条闭合 wire。

    `Part.Wire(list)` 是**按给定顺序**首尾相接的：手绘草图里边的添加顺序
    往往跟轮廓走向不一致，直接连会得到 closed=False（拓扑明明闭合）。
    所以先试直连，不行就交给 `Part.sortEdges` 重排 + 定向再成线。
    """
    try:
        w = Part.Wire(shapes)
        if w.isClosed() and w.isValid():
            return w
    except Exception:
        pass
    try:
        clusters = Part.sortEdges(shapes)
    except Exception:
        clusters = []
    wires = []
    for cluster in clusters:
        try:
            w = Part.Wire(cluster)
        except Exception:
            continue
        if not w.isNull() and w.isClosed():
            wires.append(w)
    if len(wires) == 1:
        return wires[0]
    if len(wires) > 1:
        raise ValueError(
            "草图里有 %d 条互相独立的闭合轮廓（%s），线脚截面只能是一条"
            % (len(wires), "、".join("面积 %.1f" % w.Length for w in wires)))
    raise ValueError("线脚轮廓未闭合（首尾点必须重合）")


def validate(geom):
    """校验单一闭合轮廓；返回 (wire, area) 或抛 ValueError。

    容忍散点（Vertex）混入并自动跳过；构造线与重复边需由调用方先用
    `_outline_geometry()` 剔除（几何副本不带 Construction 标记）。
    """
    if not geom:
        raise ValueError("线脚轮廓为空")
    shapes = []
    for g in geom:
        try:
            s = g.toShape()
        except Exception as exc:
            raise ValueError("线脚几何无法转成边: %s" % exc)
        if s.isNull():
            continue
        # 点（Vertex）不构成轮廓，跳过而不是让 Part.Wire 抛英文异常
        if s.ShapeType == "Wire":
            shapes.extend(s.Edges)
            continue
        if s.ShapeType != "Edge":
            continue
        shapes.append(s)
    if not shapes:
        raise ValueError("线脚轮廓为空（草图中没有可用的边，可能全是散点或构造线）")
    wire = _build_wire(shapes)
    if not wire.isValid():
        raise ValueError("线脚轮廓无效（可能自交）")
    try:
        face = Part.Face(wire)
    except Exception as exc:
        raise ValueError("线脚轮廓无法生成面（%s），请检查是否自交" % exc)
    if face.Area <= 1e-6:
        raise ValueError("线脚轮廓面积为 0")
    return wire, face.Area
