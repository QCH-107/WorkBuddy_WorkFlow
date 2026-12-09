# -*- coding: utf-8 -*-
"""建筑助手 · 墙上开窗（官方 Arch Window + Hosts 机制）

官方链路（本模块只做胶水）：
| 环节 | 官方机制 | 出处 |
|---|---|---|
| 建窗 | ``Arch.makeWindowPreset(type, w, h, h1..w2, o1, o2, placement)`` | Mod/BIM/ArchWindowPresets.py:45 |
| 在墙上开洞 | 窗对象的 ``Hosts`` 属性 = [墙对象] | Mod/BIM/ArchWindow.py:139 |
| 洞随墙更新 | 官方 ``onChanged`` 自动 touch hosts | Mod/BIM/ArchWindow.py:348-375 |

官方 10 种预设（ArchWindowPresets.WindowPresets）：
    Fixed / Open 1-pane / Open 2-pane / Sash 2-pane / Sliding 2-pane /
    Simple door / Glass door / Sliding 4-pane / Awning / Opening only
"""

import json
import math
import traceback

import FreeCAD as App

try:
    import Part
except ImportError:                                    # pragma: no cover
    Part = None

try:
    import FreeCADGui as Gui
    HAS_GUI = hasattr(Gui, "Workbench")
except ImportError:                                    # pragma: no cover
    Gui = None
    HAS_GUI = False

try:
    import Arch
except ImportError:                                    # pragma: no cover
    Arch = None


WINDOW_TYPES = [
    ("Fixed", "固定窗"),
    ("Open 1-pane", "单扇开启窗"),
    ("Open 2-pane", "双扇开启窗"),
    ("Sash 2-pane", "双扇推拉窗"),
    ("Sliding 2-pane", "双扇平移窗"),
    ("Simple door", "单开门"),
    ("Glass door", "玻璃门"),
    ("Sliding 4-pane", "四扇平移窗"),
    ("Awning", "上悬窗"),
    ("Opening only", "仅洞口"),
]

DEFAULT_WINDOW = {
    "win_type": "Fixed",
    "win_width": 1200.0,
    "win_height": 1500.0,
    "win_sill": 900.0,
    "win_ratio": 50.0,          # 沿墙长的位置百分比
}


# ---------------------------------------------------------------------------
# 窗的放置：法向垂直墙面，窗底离地 sill
# ---------------------------------------------------------------------------

def _wall_frame(wall):
    """求墙的 (走向 xdir, 法向 zdir, 竖直 ydir)。

    走向取自墙 Shape 的第一条水平边；法向 = 走向 × Z。
    """
    xdir = App.Vector(1, 0, 0)
    try:
        for e in wall.Shape.Edges:
            vs = e.Vertexes
            if len(vs) != 2:
                continue
            v = vs[1].Point.sub(vs[0].Point)
            if v.Length < 1.0:
                continue
            v = App.Vector(v.x, v.y, 0)
            if v.Length > 1e-6:
                xdir = v
                break
    except Exception:
        pass
    xdir.normalize()
    up = App.Vector(0, 0, 1)
    zdir = xdir.cross(up)
    if zdir.Length < 1e-6:                      # 竖直墙
        zdir = App.Vector(-xdir.y, xdir.x, 0)
    zdir.normalize()
    ydir = zdir.cross(xdir)
    ydir.normalize()
    return xdir, ydir, zdir


def _wall_segments(wall):
    """取墙 Base（载体）里的中心线段。返回 [(p0, p1), ...]。"""
    segs = []
    try:
        base = wall.Base
        for e in base.Shape.Edges:
            vs = e.Vertexes
            if len(vs) != 2:
                continue
            p0 = (vs[0].X, vs[0].Y)
            p1 = (vs[1].X, vs[1].Y)
            if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < 1.0:
                continue
            segs.append((p0, p1))
    except Exception:
        pass
    return segs


def api_open_window(doc, wall, preset_type="Fixed", width=1200.0, height=1500.0,
                    sill=900.0, ratio=50.0, label=None):
    """在墙上开一个官方预设窗洞。返回窗对象或 None。"""
    if Arch is None:
        App.Console.PrintError("[建筑助手] 未找到官方 Arch 模块。\n")
        return None
    try:
        bb = wall.Shape.BoundBox

        # --- 定位：取墙 Base 里最长的一段中心线，在其 ratio% 处放窗 ---
        segs = _wall_segments(wall)
        if not segs:
            App.Console.PrintError("[建筑助手] 无法取得墙的中心线段。\n")
            return None
        segs.sort(key=lambda s: -math.hypot(s[1][0] - s[0][0], s[1][1] - s[0][1]))
        p0, p1 = segs[0]
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        length = math.hypot(dx, dy)
        ux, uy = dx / length, dy / length
        t = max(0.0, min(1.0, float(ratio) / 100.0))
        cx = p0[0] + dx * t
        cy = p0[1] + dy * t

        xdir = App.Vector(ux, uy, 0)
        up = App.Vector(0, 0, 1)
        zdir = xdir.cross(up)
        if zdir.Length < 1e-6:
            zdir = App.Vector(-uy, ux, 0)
        zdir.normalize()
        ydir = zdir.cross(xdir)
        ydir.normalize()

        base = App.Vector(cx, cy, bb.ZMin + float(sill))
        rot = App.Rotation(xdir, ydir, zdir)
        pl = App.Placement(base, rot)

        win = Arch.makeWindowPreset(preset_type, float(width), float(height),
                                    100, 100, 100, 100, 100, 0, 0, pl)
        if win is None:
            App.Console.PrintError("[建筑助手] 预设窗创建失败。\n")
            return None
        if label:
            win.Label = label

        # --- 官方挖洞：两条通道 ---
        # ① 官方 Hosts 机制（语义标准；但官方实现要求墙的 Base 是 Sketch，
        #    我们的墙 Base 是载体对象 → 这条通道不生效）
        try:
            win.Hosts = [wall]
        except Exception:
            pass
        # ② Subtractions + 洞块实体（与墙的 Base 类型无关，实测精确挖出）
        #    注意：Subtractions 里不能直接放 Window 对象 —— 官方对 Window 走
        #    Hosts 特殊通道、不进常规 boolean cut，必须放一个普通实体。
        try:
            depth = 0.0
            try:
                depth = float(wall.Width.Value) + 200.0
            except Exception:
                depth = 400.0
            box = Part.makeBox(float(width), float(height), depth,
                               App.Vector(-float(width) / 2.0, 0.0, -depth / 2.0))
            box.transformShape(win.Placement)
            cut = doc.addObject("Part::Feature", "洞块")
            cut.Shape = box
            cut.Label = "窗洞_" + (label or win.Label)
            try:
                cut.ViewObject.Visibility = False
            except Exception:
                pass
            subs = list(wall.Subtractions)
            if cut not in subs:
                subs.append(cut)
                wall.Subtractions = subs
        except Exception:
            App.Console.PrintError(
                "[建筑助手] 窗洞切割体创建失败：%s\n" % traceback.format_exc())

        doc.recompute()
        return win
    except Exception:
        App.Console.PrintError("[建筑助手] 开窗失败：%s\n" % traceback.format_exc())
        return None


def wall_volume_with_hole(doc, wall):
    """墙的体积（用于验证开洞前后差值）。"""
    try:
        return wall.Shape.Volume
    except Exception:
        return 0.0


# ---------------------------------------------------------------------------
# 预设读写（复用建筑助手的项目预设）
# ---------------------------------------------------------------------------

WINDOW_PRESET_KEY = "ArchAssistantWindow"


def get_window_preset(doc=None):
    doc = doc or App.ActiveDocument
    out = dict(DEFAULT_WINDOW)
    try:
        raw = dict(doc.Meta).get(WINDOW_PRESET_KEY)
        if raw:
            d = json.loads(raw)
            for k in DEFAULT_WINDOW:
                if k in d:
                    out[k] = d[k]
    except Exception:
        pass
    return out


def set_window_preset(doc, preset):
    try:
        flat = {}
        for k, v in preset.items():
            flat[k] = str(v)
        meta = dict(doc.Meta)
        meta[WINDOW_PRESET_KEY] = json.dumps(flat)
        doc.Meta = meta
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 命令
# ---------------------------------------------------------------------------

class AA_OpenWindow:
    """在选中的墙上开一个预设窗洞（官方 Hosts 机制）。"""

    def __init__(self):
        self.name = "建筑助手_墙上开窗"

    def GetLabel(self):
        return self.name

    def Activated(self):
        try:
            doc = App.ActiveDocument
            walls = []
            for o in Gui.Selection.getSelectionEx():
                if o.Object and o.Object.TypeId == "Part::FeaturePython":
                    walls.append(o.Object)
            if not walls:
                # 也接受已生成的 AAWall_ 对象
                walls = [o for o in doc.Objects
                         if o.Name.startswith("AAWall_") and hasattr(o, "Hosts")]
            if not walls:
                App.Console.PrintError(
                    "[建筑助手] 请先选中一个墙体对象（Arch Wall），再执行「墙上开窗」。\n")
                return
            p = get_window_preset(doc)
            made = 0
            for wall in walls:
                win = api_open_window(doc, wall,
                                      preset_type=p.get("win_type", "Fixed"),
                                      width=float(p.get("win_width", 1200)),
                                      height=float(p.get("win_height", 1500)),
                                      sill=float(p.get("win_sill", 900)),
                                      ratio=float(p.get("win_ratio", 50)),
                                      label="窗_%s" % wall.Label)
                if win is not None:
                    made += 1
            App.Console.PrintMessage(
                "[建筑助手] 已开窗 %d 个（%s %.0f×%.0f，窗台 %.0f）\n"
                % (made, p.get("win_type"), float(p.get("win_width", 1200)),
                   float(p.get("win_height", 1500)), float(p.get("win_sill", 900))))
        except Exception:
            App.Console.PrintError("[建筑助手] 开窗失败：%s\n" % traceback.format_exc())

    def IsActive(self):
        return True


COMMANDS = {
    "AA_OpenWindow": AA_OpenWindow(),
}

__all__ = ["COMMANDS", "AA_OpenWindow", "api_open_window", "WINDOW_TYPES",
           "DEFAULT_WINDOW", "get_window_preset", "set_window_preset"]
