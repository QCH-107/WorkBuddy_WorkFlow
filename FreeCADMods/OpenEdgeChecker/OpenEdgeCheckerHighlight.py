# -*- coding: utf-8 -*-
"""OpenEdgeChecker —— Coin3D 视口标记（AutoCAD 风格红圈/红球标开放端点）。

实测要点：
  · pivy 可用，coin.SoSphere / SoBaseColor / SoTranslation 标准；
  · 用 SoBaseColor（不受光照影响）而不是 SoMaterial，暗背景下也不会发黑；
  · 场景图节点必须由 Python 侧持有引用，否则被 GC 掉 → 标记闪一下就消失；
  · ActiveView.getSceneGraph() 返回根 SoSeparator，removeChild 可安全摘除。
"""

import FreeCAD
import FreeCADGui


def _coin():
    from pivy import coin
    return coin


def make_marker(coin, pos, radius, rgb):
    """构造一个球标记节点。pos 为全局坐标。"""
    sep = coin.SoSeparator()
    tr = coin.SoTranslation()
    tr.translation.setValue(float(pos.x), float(pos.y), float(pos.z))
    col = coin.SoBaseColor()
    col.rgb.setValue(rgb[0], rgb[1], rgb[2])
    sph = coin.SoSphere()
    sph.radius.setValue(float(radius))
    sep.addChild(tr)
    sep.addChild(col)
    sep.addChild(sph)
    return sep


class MarkerSet(object):
    """一组视口标记，绑定在一个 View3DInventor 上。"""

    NORMAL = (1.0, 0.0, 0.0)      # 红
    ACTIVE = (1.0, 0.85, 0.0)     # 黄（当前点）

    def __init__(self):
        self.view = None
        self.nodes = []

    # ── 清理 ───────────────────────────────────────────────
    def clear(self):
        if self.view is not None:
            try:
                sg = self.view.getSceneGraph()
            except Exception:
                sg = None
            if sg is not None:
                for n in self.nodes:
                    try:
                        sg.removeChild(n)
                    except Exception:
                        pass
        self.nodes = []

    # ── 绘制 ───────────────────────────────────────────────
    def show(self, points, radius, active_index=None, view=None):
        """points 为全局坐标列表（Base.Vector）。"""
        if view is None:
            try:
                view = FreeCADGui.ActiveDocument.ActiveView
            except Exception:
                view = None
        self.clear()
        if view is None or not points:
            return 0
        try:
            sg = view.getSceneGraph()
        except Exception:
            return 0
        self.view = view
        coin = _coin()
        for i, p in enumerate(points):
            if i == active_index:
                node = make_marker(coin, p, radius * 1.8, self.ACTIVE)
            else:
                node = make_marker(coin, p, radius, self.NORMAL)
            try:
                sg.addChild(node)
            except Exception:
                continue
            self.nodes.append(node)
        return len(self.nodes)


def to_global(sketch, local_point):
    """局部坐标 → 全局坐标（标记必须用全局坐标）。"""
    return sketch.getGlobalPlacement().multVec(FreeCAD.Vector(local_point))
