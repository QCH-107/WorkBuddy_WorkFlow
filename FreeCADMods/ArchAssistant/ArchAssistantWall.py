# -*- coding: utf-8 -*-
"""建筑助手 · 单线成墙向导（P0）

官方架构优先，本模块只写"胶水层"：

| 环节 | 用的官方机制 | 出处 |
|---|---|---|
| 参数面板 | Task panel（``Gui.Control.showDialog``） | Mod/BIM/ArchMaterial.py:455 |
| 墙体生成 | ``Arch.makeWall(base)`` | Mod/BIM/ArchWall.py |
| 逐段厚度 | ``OverrideWidth`` / ``OverrideAlign`` | Mod/BIM/ArchWall.py:197-229 |
| 边序对齐 | ``Part.getSortedClusters`` + 几何匹配重排 | Mod/BIM/ArchWall.py:1215 |
| 材质标记 | ``Arch.makeMaterial`` + ``Material``/``IfcType`` | Mod/BIM/ArchMaterial.py |

自研部分仅两处：
  1) 载体对象（只含选中线段，天然排除圆/弧）
  2) 索引重排（官方按 getSortedClusters 顺序消费 OverrideWidth，不是我们的添加顺序）
"""

import json
import math
import traceback

import FreeCAD as App

try:
    import FreeCADGui as Gui
    HAS_GUI = hasattr(Gui, "Workbench")
except ImportError:                                    # pragma: no cover
    Gui = None
    HAS_GUI = False

try:
    from PySide import QtCore, QtGui
except ImportError:                                    # pragma: no cover
    QtCore = None
    QtGui = None

import ArchAssistantCore as Core

try:
    import ArchAssistantWindow as WinUI
except ImportError:                                    # pragma: no cover
    WinUI = None

try:
    import Arch
except ImportError:                                    # pragma: no cover
    Arch = None


# ---------------------------------------------------------------------------
# 项目预设（Revit 习惯：预设跟着项目走）
# ---------------------------------------------------------------------------

PRESET_KEY = "ArchAssistantPreset"

DEFAULT_PRESET = {
    "thickness": 200.0,
    "height": 3000.0,
    "align": "Center",
    "material": "Wall_Concrete",
    "color": (0.72, 0.70, 0.66),
    "ifc_type": "Wall",
}

ALIGN_ITEMS = [("Center", "居中"), ("Left", "左侧"), ("Right", "右侧")]


def get_preset(doc=None):
    """读项目预设：文档 Meta 优先，没有则用内置默认。

    文档 Meta 会随 .FCStd 保存 = 预设跟着项目走（Revit 习惯）。

    注意：FreeCAD 1.1.4 的 doc.Meta 是 PropertyMap，**值必须是字符串**，
    直接写 int 会抛异常（实测），所以整体序列化成 JSON 字符串存。
    """
    doc = doc or App.ActiveDocument
    try:
        raw = dict(doc.Meta).get(PRESET_KEY)
        if raw:
            d = dict(DEFAULT_PRESET)
            d.update(json.loads(raw))
            if isinstance(d.get("color"), (list, tuple)):
                d["color"] = tuple(d["color"])
            for k in ("thickness", "height"):
                try:
                    d[k] = float(d.get(k))
                except (TypeError, ValueError):
                    d[k] = DEFAULT_PRESET[k]
            return d
    except Exception:
        pass
    return dict(DEFAULT_PRESET)


def set_preset(doc, preset):
    """写项目预设到文档 Meta（JSON 字符串）。"""
    try:
        flat = {}
        for k, v in preset.items():
            if isinstance(v, (tuple, list)):
                flat[k] = json.dumps(list(v))
            elif isinstance(v, bool):
                flat[k] = "1" if v else "0"
            else:
                flat[k] = str(v)
        meta = dict(doc.Meta)
        meta[PRESET_KEY] = json.dumps(flat)
        doc.Meta = meta
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 几何工具
# ---------------------------------------------------------------------------

def target_sketch(doc=None):
    """取目标草图：优先当前选中，否则取文档里唯一的草图。"""
    doc = doc or App.ActiveDocument
    try:
        for o in Gui.Selection.getSelectionEx():
            if o.TypeId == "Sketcher::SketchObject":
                return o.Object
    except Exception:
        pass
    sketches = [o for o in doc.Objects if o.TypeId == "Sketcher::SketchObject"]
    if len(sketches) == 1:
        return sketches[0]
    if sketches:
        return sketches[0]
    return None


def sketch_segments(sketch):
    """提取草图里的直线段（只取真线段，圆/弧不进墙体）。

    返回 (segments, circles)，segment = ((x1,y1),(x2,y2))
    """
    import Part
    segs, circles = [], []
    for geo in sketch.Geometry:
        if isinstance(geo, Part.LineSegment):
            segs.append(((geo.StartPoint.x, geo.StartPoint.y),
                         (geo.EndPoint.x, geo.EndPoint.y)))
        elif isinstance(geo, Part.Circle):
            circles.append((geo.Center.x, geo.Center.y, geo.Radius))
        elif isinstance(geo, Part.ArcOfCircle):
            c, r = geo.Center, geo.Radius
            a0 = math.atan2(geo.StartPoint.y - c.y, geo.StartPoint.x - c.x)
            a1 = math.atan2(geo.EndPoint.y - c.y, geo.EndPoint.x - c.x)
            pts = Core.tessellate_arc((c.x, c.y), r, a0, a1, 24)
            for i in range(len(pts) - 1):
                segs.append((pts[i], pts[i + 1]))
    return segs, circles


def seg_length(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1])


def seg_angle(a, b):
    """角度（度，0=+X 方向，逆时针为正）。"""
    return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 360.0


# ---------------------------------------------------------------------------
# 高亮：官方 Selection 机制
#   Gui.Selection.addSelection(doc, obj, "EdgeN")  → 3D 视图该边高亮
#   出处：Mod/Draft/draftutils/gui_utils.py:749（官方 draftutils.select）
# ---------------------------------------------------------------------------

def find_edge_index(sketch, seg):
    """在草图 Shape 里找与线段 seg 匹配的那条边的序号（0 基）。

    不用「Geometry 索引 == Shape.Edges 索引」的假设（约束/构造几何会打乱），
    而是按端点几何匹配，最稳。
    """
    try:
        edges = sketch.Shape.Edges
    except Exception:
        return -1
    a, b = seg
    best, best_d = -1, None
    for i, e in enumerate(edges):
        try:
            vs = e.Vertexes
            if len(vs) != 2:
                continue
            p = ((vs[0].X, vs[0].Y), (vs[1].X, vs[1].Y))
        except Exception:
            continue
        for (pa, pb) in ((p[0], p[1]), (p[1], p[0])):
            d = (pa[0] - a[0]) ** 2 + (pa[1] - a[1]) ** 2 \
                + (pb[0] - b[0]) ** 2 + (pb[1] - b[1]) ** 2
            if best_d is None or d < best_d:
                best, best_d = i, d
    if best_d is None or best_d > 1.0:          # 1mm² 容差
        return -1
    return best


def highlight_segments(sketch, segs, indices, doc=None):
    """高亮草图里指定序号的线段（官方 Selection 机制）。

    返回成功高亮的条数。
    """
    if not HAS_GUI or sketch is None:
        return 0
    doc = doc or App.ActiveDocument
    try:
        Gui.Selection.clearSelection()
    except Exception:
        return 0
    n = 0
    for i in indices:
        if i < 0 or i >= len(segs):
            continue
        ei = find_edge_index(sketch, segs[i])
        if ei < 0:
            continue
        try:
            Gui.Selection.addSelection(doc.Name, sketch.Name, "Edge%d" % (ei + 1))
            n += 1
        except Exception:
            pass
    return n


def clear_highlight():
    if not HAS_GUI:
        return
    try:
        Gui.Selection.clearSelection()
    except Exception:
        pass


def build_edge_map(sketch, segs):
    """建立 {Edge编号(1基) -> 线段索引} 的映射（几何匹配，不靠索引假设）。"""
    m = {}
    for i, s in enumerate(segs):
        ei = find_edge_index(sketch, s)
        if ei >= 0:
            m[ei + 1] = i
    return m


# ---------------------------------------------------------------------------
# P1：3D 视图点选（官方 pivy 鼠标回调，同 BIM 的 CyclicObjectSelector）
#   出处：Mod/BIM/BimSelect.py:119
#     view.addEventCallbackPivy(coin.SoMouseButtonEvent.getClassTypeId(), cb)
#     view.getObjectsInfo((x, y)) → [{"Object":..., "Component":"Edge3"}, ...]
# ---------------------------------------------------------------------------

class _ViewPicker(object):
    """3D 视图点选器：点草图边 → 勾选对应行 + 高亮。"""

    def __init__(self, on_pick=None, on_state=None):
        self.on_pick = on_pick
        self.on_state = on_state
        self.active = False
        self._cb = None
        self._view = None

    # -- 状态 ---------------------------------------------------------
    def _notify(self, msg):
        if self.on_state:
            try:
                self.on_state(msg)
            except Exception:
                pass

    def is_available(self):
        if not HAS_GUI:
            return False
        try:
            from pivy import coin  # noqa: F401
        except Exception:
            return False
        try:
            return Gui.ActiveDocument.ActiveView is not None
        except Exception:
            return False

    # -- 开关 ---------------------------------------------------------
    def enable(self):
        if self.active:
            return True
        try:
            from pivy import coin
            view = Gui.ActiveDocument.ActiveView
            self._cb = view.addEventCallbackPivy(
                coin.SoMouseButtonEvent.getClassTypeId(), self._on_button)
            self._view = view
            self.active = True
            self._notify("3D 点选已开启：在 3D 视图里点击草图线段即可勾选。")
            return True
        except Exception:
            self._cb = None
            self.active = False
            self._notify("3D 点选开启失败（当前环境不支持）。")
            return False

    def disable(self):
        if not self.active:
            return
        try:
            if self._view is not None and self._cb is not None:
                try:
                    self._view.removeEventCallbackPivy(self._cb)
                except Exception:
                    pass
        except Exception:
            pass
        self._cb = None
        self.active = False
        self._notify("3D 点选已关闭。")

    def toggle(self):
        if self.active:
            self.disable()
            return False
        return self.enable()

    # -- 鼠标回调 -----------------------------------------------------
    def _on_button(self, event_callback):
        """pivy 鼠标按钮事件（官方 BIM 同款）。"""
        try:
            from pivy import coin
        except Exception:
            return coin.SoEventBubbleEvent.TAKE_EVENT
        try:
            ev = event_callback.getEvent()
        except Exception:
            return coin.SoEventBubbleEvent.TAKE_EVENT
        try:
            if ev.getState() != coin.SoMouseButtonEvent.DOWN:
                return coin.SoEventBubbleEvent.PASS_EVENT
            if ev.getButton() != coin.SoMouseButtonEvent.BUTTON1:
                return coin.SoEventBubbleEvent.PASS_EVENT
            pos = ev.getPosition().getValue()
        except Exception:
            return coin.SoEventBubbleEvent.PASS_EVENT

        picked = None
        try:
            view = Gui.ActiveDocument.ActiveView
            info = view.getObjectsInfo((int(pos[0]), int(pos[1])))
        except Exception:
            info = []
        for it in (info or []):
            try:
                if it.get("Component", "").startswith("Edge"):
                    picked = it
                    break
            except Exception:
                continue

        if picked and self.on_pick:
            try:
                self.on_pick(picked)
            except Exception:
                pass
        # 拾取模式下拦截默认选择，避免误改用户选择
        return coin.SoEventBubbleEvent.TAKE_EVENT


# ---------------------------------------------------------------------------
# 撤销：官方事务 + 自有历史栈（双保险）
# ---------------------------------------------------------------------------

WALL_HISTORY = []          # [(wall_obj, carrier_obj), ...] 本文档会话内的成墙记录


def _push_history(wall, carrier):
    WALL_HISTORY.append((wall, carrier))
    del WALL_HISTORY[:-20]                    # 只留最近 20 次


def undo_last_wall(doc=None):
    """撤销最近一次成墙：优先走官方 undo 事务，其次直接删对象。

    返回 (True/False, 说明文字)。
    """
    doc = doc or App.ActiveDocument
    # 1) 优先用官方 undo（能同时回滚属性修改）
    try:
        if hasattr(doc, "undo"):
            doc.undo()
            if WALL_HISTORY:
                WALL_HISTORY.pop()
            return True, "已通过官方 Undo 事务撤销。"
    except Exception:
        pass
    # 2) 兜底：直接删掉最近一次的墙 + 载体
    if not WALL_HISTORY:
        return False, "没有可撤销的成墙记录。"
    wall, carrier = WALL_HISTORY.pop()
    try:
        for o in (wall, carrier):
            if o is not None:
                try:
                    doc.removeObject(o.Name)
                except Exception:
                    pass
        doc.recompute()
        return True, "已删除最近一次成墙（墙 + 载体）。"
    except Exception:
        return False, "撤销失败：%s" % traceback.format_exc()


# ---------------------------------------------------------------------------
# 官方主链路：生成墙
# ---------------------------------------------------------------------------

def build_official_wall(doc, segs, widths, aligns, preset,
                        label="墙体", name_prefix="AAWall_"):
    """用官方 Arch Wall 生成墙体（Base=载体 + OverrideWidth 逐段覆盖）。

    整段包在官方 undo 事务里 → Ctrl+Z 一次整墙回退（实测见 undo_test.FCMacro）。

    返回 dict：wall / carrier / order / diag
    """
    import Part

    # --- 官方 undo 事务：让 Ctrl+Z 能整墙撤销 ---
    tx = False
    try:
        doc.openTransaction("建筑助手_单线成墙")
        tx = True
    except Exception:
        tx = False

    try:
        carrier = Core.create_carrier(doc, segs, name_prefix + "Lines", Part, App)
        doc.recompute()

        wall = Arch.makeWall(carrier)
        wall.Label = label
        wall.Width = float(preset.get("thickness") or 200.0)
        wall.Height = float(preset.get("height") or 3000.0)
        if preset.get("align") in ("Left", "Right", "Center"):
            wall.Align = preset["align"]
        if preset.get("ifc_type"):
            wall.IfcType = preset["ifc_type"]

        order = Core.cluster_consume_order(carrier.Shape, segs, Part)
        ow = Core.apply_segment_overrides(wall, segs, widths, aligns, order)
        doc.recompute()

        # 材质标记（官方 Arch Material）
        mat_name = preset.get("material") or "Wall_Concrete"
        color = preset.get("color") or (0.72, 0.70, 0.66)
        try:
            mat = None
            for o in doc.Objects:
                if o.Name.startswith("ArchMaterial") and getattr(o, "Label", "") == mat_name:
                    mat = o
                    break
            if mat is None:
                mat = Arch.makeMaterial(name=mat_name, color=color)
            wall.Material = mat
        except Exception:
            pass

        _push_history(wall, carrier)
    except Exception:
        if tx:
            try:
                doc.abortTransaction()
            except Exception:
                pass
        raise

    if tx:
        try:
            doc.commitTransaction()
        except Exception:
            try:
                doc.abortTransaction()
            except Exception:
                pass

    return {"wall": wall, "carrier": carrier, "order": order,
            "override": ow, "segments": len(segs)}


# ---------------------------------------------------------------------------
# Task panel
# ---------------------------------------------------------------------------

if HAS_GUI and QtGui is not None:

    class _SegmentTable(QtGui.QWidget):
        """线段清单：勾选 + 逐段厚度 + 逐段对齐 + 行选高亮。"""

        COL_CHECK, COL_NO, COL_LEN, COL_ANG, COL_W, COL_ALIGN = range(6)

        def __init__(self, rows, parent=None, on_select=None, on_undo=None):
            super(_SegmentTable, self).__init__(parent)
            self.rows = rows
            self.on_select = on_select
            self.on_undo_cb = on_undo
            self._build()

        def _build(self):
            lay = QtGui.QVBoxLayout(self)
            lay.setContentsMargins(4, 4, 4, 4)

            self.table = QtGui.QTableWidget(len(self.rows), 6)
            self.table.setHorizontalHeaderLabels(
                ["成墙", "#", "长度", "角度", "厚度", "对齐"])
            self.table.verticalHeader().setVisible(False)
            self.table.setSelectionMode(
                QtGui.QAbstractItemView.SelectionMode.ExtendedSelection)
            hdr = self.table.horizontalHeader()
            try:
                hdr.setSectionResizeMode(1, QtGui.QHeaderView.ResizeMode.ResizeToContents)
                hdr.setSectionResizeMode(2, QtGui.QHeaderView.ResizeMode.ResizeToContents)
                hdr.setSectionResizeMode(3, QtGui.QHeaderView.ResizeMode.ResizeToContents)
                hdr.setSectionResizeMode(4, QtGui.QHeaderView.ResizeMode.ResizeToContents)
            except Exception:
                pass

            for i, r in enumerate(self.rows):
                it = QtGui.QTableWidgetItem("")
                it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(QtCore.Qt.CheckState.Checked if r["sel"]
                                 else QtCore.Qt.CheckState.Unchecked)
                it.setData(QtCore.Qt.ItemDataRole.UserRole, i)
                self.table.setItem(i, self.COL_CHECK, it)

                for col, txt in ((self.COL_NO, str(r["no"])),
                                 (self.COL_LEN, "%.0f" % r["len"]),
                                 (self.COL_ANG, "%.1f" % r["ang"])):
                    ci = QtGui.QTableWidgetItem(txt)
                    ci.setFlags(QtCore.Qt.ItemFlag.ItemIsEnabled
                                | QtCore.Qt.ItemFlag.ItemIsSelectable)
                    self.table.setItem(i, col, ci)

                wi = QtGui.QTableWidgetItem("%.0f" % r["w"])
                wi.setData(QtCore.Qt.ItemDataRole.UserRole, i)
                self.table.setItem(i, self.COL_W, wi)

                ai = QtGui.QTableWidgetItem(r["align"])
                ai.setData(QtCore.Qt.ItemDataRole.UserRole, i)
                self.table.setItem(i, self.COL_ALIGN, ai)

            self.table.itemChanged.connect(self._on_changed)
            self.table.itemSelectionChanged.connect(self._on_row_selected)

            btnrow = QtGui.QHBoxLayout()
            self.btn_all = QtGui.QPushButton("全选")
            self.btn_none = QtGui.QPushButton("全不选")
            self.btn_same = QtGui.QPushButton("统一厚度")
            self.btn_undo = QtGui.QPushButton("撤销上次成墙")
            btnrow.addWidget(self.btn_all)
            btnrow.addWidget(self.btn_none)
            btnrow.addWidget(self.btn_same)
            btnrow.addWidget(self.btn_undo)
            lay.addLayout(btnrow)

            self.btn_all.clicked.connect(lambda: self._set_all(True))
            self.btn_none.clicked.connect(lambda: self._set_all(False))
            self.btn_same.clicked.connect(self._apply_same)
            self.btn_undo.clicked.connect(self._on_undo)

            lay.addWidget(self.table)

            self._same_dialog = None

        # -- 交互 ---------------------------------------------------------
        def _on_row_selected(self):
            """行选中 → 通知外部（高亮对应线段）。"""
            idxs = sorted({i.row() for i in self.table.selectedIndexes()})
            if self.on_select:
                try:
                    self.on_select(idxs)
                except Exception:
                    pass

        def select_row(self, idx):
            """外部（如 3D 视图点选）反向选中某行。"""
            try:
                self.table.blockSignals(True)
                self.table.clearSelection()
                self.table.selectRow(int(idx))
                self.table.blockSignals(False)
            except Exception:
                pass
            self._on_row_selected()

        def _on_changed(self, item):
            col = item.column()
            i = item.row()
            if col == self.COL_CHECK:
                self.rows[i]["sel"] = (item.checkState()
                                       == QtCore.Qt.CheckState.Checked)
            elif col == self.COL_W:
                try:
                    self.rows[i]["w"] = float(item.text())
                except ValueError:
                    item.setText("%.0f" % self.rows[i]["w"])
            elif col == self.COL_ALIGN:
                v = item.text().strip()
                self.rows[i]["align"] = v if v in ("Left", "Right", "Center") else ""

        def _set_all(self, flag):
            self.table.blockSignals(True)
            for i in range(self.table.rowCount()):
                it = self.table.item(i, self.COL_CHECK)
                it.setCheckState(QtCore.Qt.CheckState.Checked if flag
                                 else QtCore.Qt.CheckState.Unchecked)
                self.rows[i]["sel"] = flag
            self.table.blockSignals(False)

        def _on_undo(self):
            """撤销上一次成墙（官方 undo 事务优先，兜底删对象）。"""
            if self.on_undo_cb:
                try:
                    self.on_undo_cb()
                except Exception:
                    pass

        def _apply_same(self):
            """把第一行选中的厚度/对齐套用到所有勾选行。"""
            sel = [i for i in range(self.table.rowCount())
                   if self.rows[i]["sel"]]
            if not sel:
                return
            src = sel[0]
            w = self.rows[src]["w"]
            al = self.rows[src]["align"]
            self.table.blockSignals(True)
            for i in sel:
                self.table.item(i, self.COL_W).setText("%.0f" % w)
                self.rows[i]["w"] = w
                self.table.item(i, self.COL_ALIGN).setText(al)
                self.rows[i]["align"] = al
            self.table.blockSignals(False)

        def selected_rows(self):
            return [r for r in self.rows if r["sel"]]

        def refresh(self):
            self.table.blockSignals(True)
            for i, r in enumerate(self.rows):
                it = self.table.item(i, self.COL_CHECK)
                it.setCheckState(QtCore.Qt.CheckState.Checked if r["sel"]
                                 else QtCore.Qt.CheckState.Unchecked)
                self.table.item(i, self.COL_W).setText("%.0f" % r["w"])
                self.table.item(i, self.COL_ALIGN).setText(r["align"])
            self.table.blockSignals(False)


    class WallTaskPanel:
        """官方 Task panel：参数区 + 线段清单 + 确认/取消。

        FreeCAD 的 Task panel 是 duck-typing 的 Python 类，只要实现
        accept() / reject() 即可（见 Mod/BIM/ArchMaterial.py:505-620）。
        """

        def __init__(self, doc, sketch, preset, rows=None):
            self.doc = doc
            self.sketch = sketch
            self.preset = dict(preset)
            self.rows = rows if rows is not None else []
            self.result = None
            self.form = QtGui.QWidget()
            self.picker = _ViewPicker(on_pick=self._on_view_pick,
                                      on_state=self._on_picker_state)
            self._build()

        # -- 界面 ---------------------------------------------------------
        def _build(self):
            lay = QtGui.QVBoxLayout(self.form)
            lay.setContentsMargins(6, 6, 6, 6)

            # --- 源信息 ---
            src = QtGui.QGroupBox("源草图")
            sl = QtGui.QFormLayout(src)
            self.lbl_src = QtGui.QLabel("-")
            sl.addRow("草图", self.lbl_src)
            self.lbl_count = QtGui.QLabel("-")
            sl.addRow("几何", self.lbl_count)
            lay.addWidget(src)

            # --- 参数 ---
            grp = QtGui.QGroupBox("参数")
            gl = QtGui.QFormLayout(grp)

            self.sp_thick = QtGui.QDoubleSpinBox()
            self.sp_thick.setRange(1.0, 10000.0)
            self.sp_thick.setDecimals(0)
            self.sp_thick.setSuffix(" mm")
            self.sp_thick.setValue(float(self.preset.get("thickness") or 200.0))
            self.sp_thick.valueChanged.connect(self._on_thick)
            gl.addRow("墙厚", self.sp_thick)

            self.sp_height = QtGui.QDoubleSpinBox()
            self.sp_height.setRange(1.0, 100000.0)
            self.sp_height.setDecimals(0)
            self.sp_height.setSuffix(" mm")
            self.sp_height.setValue(float(self.preset.get("height") or 3000.0))
            gl.addRow("墙高", self.sp_height)

            self.cb_align = QtGui.QComboBox()
            for k, label in ALIGN_ITEMS:
                self.cb_align.addItem(label, k)
            cur = self.preset.get("align") or "Center"
            idx = self.cb_align.findData(cur)
            self.cb_align.setCurrentIndex(idx if idx >= 0 else 0)
            gl.addRow("对齐", self.cb_align)

            self.ed_material = QtGui.QLineEdit(str(self.preset.get("material")
                                                  or "Wall_Concrete"))
            gl.addRow("材质名", self.ed_material)

            lay.addWidget(grp)

            # --- 门窗（官方预设窗 + Hosts 机制）---
            if WinUI is not None:
                wgrp = QtGui.QGroupBox("门窗")
                wl = QtGui.QFormLayout(wgrp)
                wp = WinUI.get_window_preset(self.doc)

                self.cb_win = QtGui.QComboBox()
                for k, label in WinUI.WINDOW_TYPES:
                    self.cb_win.addItem(label, k)
                idx = self.cb_win.findData(wp.get("win_type", "Fixed"))
                self.cb_win.setCurrentIndex(idx if idx >= 0 else 0)
                wl.addRow("窗型", self.cb_win)

                self.sp_win_w = QtGui.QDoubleSpinBox()
                self.sp_win_w.setRange(100.0, 10000.0)
                self.sp_win_w.setDecimals(0)
                self.sp_win_w.setSuffix(" mm")
                self.sp_win_w.setValue(float(wp.get("win_width", 1200)))
                wl.addRow("窗宽", self.sp_win_w)

                self.sp_win_h = QtGui.QDoubleSpinBox()
                self.sp_win_h.setRange(100.0, 10000.0)
                self.sp_win_h.setDecimals(0)
                self.sp_win_h.setSuffix(" mm")
                self.sp_win_h.setValue(float(wp.get("win_height", 1500)))
                wl.addRow("窗高", self.sp_win_h)

                self.sp_win_sill = QtGui.QDoubleSpinBox()
                self.sp_win_sill.setRange(0.0, 5000.0)
                self.sp_win_sill.setDecimals(0)
                self.sp_win_sill.setSuffix(" mm")
                self.sp_win_sill.setValue(float(wp.get("win_sill", 900)))
                wl.addRow("窗台高", self.sp_win_sill)

                self.chk_auto_win = QtGui.QCheckBox("成墙后自动开窗")
                self.chk_auto_win.setChecked(False)
                wl.addRow("", self.chk_auto_win)
                lay.addWidget(wgrp)
            else:
                self.cb_win = None
                self.chk_auto_win = None

            # --- 预设按钮 ---
            prow = QtGui.QHBoxLayout()
            self.btn_save_preset = QtGui.QPushButton("存为项目预设")
            self.btn_load_preset = QtGui.QPushButton("读取项目预设")
            self.btn_pick = QtGui.QPushButton("3D 点选")
            self.btn_pick.setCheckable(True)
            self.btn_pick.setToolTip("开启后可在 3D 视图里直接点草图线段，自动勾选对应行")
            prow.addWidget(self.btn_save_preset)
            prow.addWidget(self.btn_load_preset)
            prow.addWidget(self.btn_pick)
            lay.addLayout(prow)
            self.btn_save_preset.clicked.connect(self._save_preset)
            self.btn_load_preset.clicked.connect(self._load_preset)
            self.btn_pick.clicked.connect(self._toggle_pick)

            self.lbl_msg = QtGui.QLabel("勾选要成墙的线段，逐段可改厚度。")
            self.lbl_msg.setWordWrap(True)
            lay.addWidget(self.lbl_msg)

            # --- 线段清单 ---
            self.seg_table = _SegmentTable(self.rows,
                                           on_select=self._on_row_selected,
                                           on_undo=self._on_undo)
            lay.addWidget(self.seg_table)

            self._refresh_src_label()

        # -- 行选高亮 -----------------------------------------------------
        def _on_row_selected(self, idxs):
            """清单里选中某几行 → 3D 视图高亮对应草图线段（官方 Selection）。"""
            try:
                segs = sketch_segments(self.sketch)[0]
                highlight_segments(self.sketch, segs, idxs, self.doc)
                if idxs:
                    r = self.rows[idxs[-1]]
                    self.lbl_msg.setText(
                        "已选 #%d ｜ 长 %.0fmm ｜ 角 %.1f° ｜ 厚 %.0fmm ｜ %s"
                        % (r["no"], r["len"], r["ang"], r["w"],
                           r["align"] or "默认对齐"))
                else:
                    self.lbl_msg.setText("勾选要成墙的线段，逐段可改厚度。")
            except Exception:
                pass

        def _on_undo(self):
            ok, msg = undo_last_wall(self.doc)
            self.lbl_msg.setText(("✔ " if ok else "✘ ") + msg)

        # -- P1：3D 视图点选 ---------------------------------------------
        def _toggle_pick(self):
            try:
                if self.picker.active:
                    self.picker.disable()
                    self.btn_pick.setChecked(False)
                else:
                    ok = self.picker.enable()
                    self.btn_pick.setChecked(bool(ok))
                    if not ok:
                        self.lbl_msg.setText("3D 点选开启失败。")
            except Exception:
                self.lbl_msg.setText("3D 点选异常。")

        def _on_picker_state(self, msg):
            try:
                self.lbl_msg.setText(msg)
            except Exception:
                pass

        def _on_view_pick(self, picked):
            """3D 视图点到草图边 → 勾选对应行 + 高亮。"""
            try:
                obj_name = picked.get("Object")
                comp = picked.get("Component", "")
                if not comp.startswith("Edge"):
                    return
                edge_no = int(comp[4:])
                segs = sketch_segments(self.sketch)[0]
                emap = build_edge_map(self.sketch, segs)
                idx = emap.get(edge_no)
                if idx is None:
                    return
                # 勾选该行
                it = self.seg_table.table.item(idx, _SegmentTable.COL_CHECK)
                if it is not None:
                    it.setCheckState(QtCore.Qt.CheckState.Checked)
                    self.rows[idx]["sel"] = True
                self.seg_table.select_row(idx)
                r = self.rows[idx]
                self.lbl_msg.setText(
                    "3D 点选 → #%d ｜ 长 %.0fmm ｜ 厚 %.0fmm（已勾选）"
                    % (r["no"], r["len"], r["w"]))
            except Exception:
                pass

        def _refresh_src_label(self):
            try:
                self.lbl_src.setText("%s (%s)" % (self.sketch.Label, self.sketch.Name))
                segs, circles = sketch_segments(self.sketch)
                self.lbl_count.setText("%d 线段 / %d 圆"
                                       % (len(segs), len(circles)))
            except Exception:
                pass

        # -- 预设 ---------------------------------------------------------
        def _collect_preset(self):
            self.preset["thickness"] = self.sp_thick.value()
            self.preset["height"] = self.sp_height.value()
            self.preset["align"] = self.cb_align.currentData()
            self.preset["material"] = self.ed_material.text().strip()
            return self.preset

        def _save_preset(self):
            if set_preset(self.doc, self._collect_preset()):
                self.lbl_msg.setText("已存为项目预设（随文档保存）。")
            else:
                self.lbl_msg.setText("预设保存失败。")

        def _load_preset(self):
            p = get_preset(self.doc)
            self.preset.update(p)
            self.sp_thick.setValue(float(p.get("thickness") or 200.0))
            self.sp_height.setValue(float(p.get("height") or 3000.0))
            idx = self.cb_align.findData(p.get("align") or "Center")
            if idx >= 0:
                self.cb_align.setCurrentIndex(idx)
            self.ed_material.setText(str(p.get("material") or "Wall_Concrete"))
            self.lbl_msg.setText("已读取项目预设。")

        def _on_thick(self, v):
            """改默认墙厚时，未单独改过厚度的行跟着走。"""
            for r in self.rows:
                if not r.get("custom"):
                    r["w"] = v
            try:
                self.seg_table.refresh()
            except Exception:
                pass

        # -- 官方 Task panel 接口 ----------------------------------------
        def accept(self):
            try:
                self._collect_preset()
                rows = self.seg_table.selected_rows()
                if not rows:
                    self.lbl_msg.setText("请至少勾选一条线段。")
                    return False
                segs = sketch_segments(self.sketch)[0]
                picked = [segs[r["idx"]] for r in rows]
                widths = [r["w"] for r in rows]
                aligns = [r["align"] for r in rows]
                res = build_official_wall(self.doc, picked, widths, aligns,
                                          self.preset,
                                          label="墙体_%s" % self.sketch.Label)
                self.result = res
                App.Console.PrintMessage(
                    "[建筑助手] 成墙完成：%d 段，OverrideWidth=%s\n"
                    % (len(picked), res["override"]))

                # 自动开窗（官方预设窗 + Hosts/Subtractions 挖洞）
                if (WinUI is not None and self.chk_auto_win is not None
                        and self.chk_auto_win.isChecked()):
                    wp = {
                        "win_type": self.cb_win.currentData() or "Fixed",
                        "win_width": float(self.sp_win_w.value()),
                        "win_height": float(self.sp_win_h.value()),
                        "win_sill": float(self.sp_win_sill.value()),
                        "win_ratio": 50.0,
                    }
                    WinUI.set_window_preset(self.doc, wp)
                    win = WinUI.api_open_window(
                        self.doc, res["wall"], wp["win_type"], wp["win_width"],
                        wp["win_height"], wp["win_sill"], wp["win_ratio"],
                        label="窗_%s" % res["wall"].Label)
                    if win is not None:
                        App.Console.PrintMessage(
                            "[建筑助手] 已开窗：%s\n" % win.Label)
                set_preset(self.doc, self.preset)
                try:
                    self.picker.disable()
                except Exception:
                    pass
                try:
                    Gui.ActiveDocument.resetEdit()
                except Exception:
                    pass
                Gui.Control.closeDialog()
                return True
            except Exception:
                App.Console.PrintError(
                    "[建筑助手] 成墙失败：%s\n" % traceback.format_exc())
                self.lbl_msg.setText("成墙失败，详见报告视图。")
                return False

        def reject(self):
            try:
                self.picker.disable()
            except Exception:
                pass
            try:
                Gui.Control.closeDialog()
            except Exception:
                pass
            return True

        def setTitle(self, title):
            try:
                Gui.Control.showDialog(self)
            except Exception:
                pass

        def setInfoText(self, text):
            try:
                self.lbl_msg.setText(text)
            except Exception:
                pass

        def getWidget(self):
            return self.form

else:                                                  # pragma: no cover

    class WallTaskPanel(object):
        def __init__(self, *a, **kw):
            raise RuntimeError("WallTaskPanel 需要 GUI 环境")


# ---------------------------------------------------------------------------
# 行数据构造
# ---------------------------------------------------------------------------

def build_rows(sketch, preset, preselect=True):
    """从草图生成清单行。默认全部勾选，厚度取预设默认。"""
    segs, _circles = sketch_segments(sketch)
    rows = []
    for i, (a, b) in enumerate(segs):
        rows.append({
            "idx": i,
            "no": i + 1,
            "len": seg_length(a, b),
            "ang": seg_angle(a, b),
            "sel": preselect,
            "w": float(preset.get("thickness") or 200.0),
            "align": "",
            "custom": False,
        })
    return rows


# ---------------------------------------------------------------------------
# 命令
# ---------------------------------------------------------------------------

class AA_WallWizard:
    """单线成墙向导：Task panel 参数 + 线段清单勾选 + 逐段厚度。"""

    def __init__(self):
        self.name = "建筑助手_单线成墙向导"

    def GetLabel(self):
        return self.name

    def Activated(self):
        try:
            doc = App.ActiveDocument
            sk = target_sketch(doc)
            if sk is None:
                App.Console.PrintError("[建筑助手] 没有找到草图。\n")
                return
            preset = get_preset(doc)
            panel = WallTaskPanel(doc, sk, preset, build_rows(sk, preset))
            Gui.Control.showDialog(panel)
        except Exception:
            App.Console.PrintError(
                "[建筑助手] 向导启动失败：%s\n" % traceback.format_exc())

    def IsActive(self):
        return True


class AA_WallPreset:
    """把当前参数存为项目预设 / 读取项目预设。"""

    def __init__(self):
        self.name = "建筑助手_项目预设"

    def GetLabel(self):
        return self.name

    def Activated(self):
        try:
            doc = App.ActiveDocument
            sk = target_sketch(doc)
            preset = get_preset(doc)
            panel = WallTaskPanel(doc, sk, preset, [])
            Gui.Control.showDialog(panel)
        except Exception:
            App.Console.PrintError(
                "[建筑助手] 预设面板失败：%s\n" % traceback.format_exc())


class AA_UndoWall:
    """撤销最近一次成墙（菜单直达）。"""

    def __init__(self):
        self.name = "建筑助手_撤销上次成墙"

    def GetLabel(self):
        return self.name

    def Activated(self):
        try:
            ok, msg = undo_last_wall(App.ActiveDocument)
            if ok:
                App.Console.PrintMessage("[建筑助手] %s\n" % msg)
            else:
                App.Console.PrintError("[建筑助手] %s\n" % msg)
        except Exception:
            App.Console.PrintError("[建筑助手] 撤销失败：%s\n" % traceback.format_exc())

    def IsActive(self):
        return True


COMMANDS = {
    "AA_WallWizard": AA_WallWizard(),
    "AA_WallPreset": AA_WallPreset(),
    "AA_UndoWall": AA_UndoWall(),
}

__all__ = ["COMMANDS", "AA_WallWizard", "AA_WallPreset", "AA_UndoWall",
           "WallTaskPanel", "build_official_wall", "build_rows", "get_preset",
           "set_preset", "sketch_segments", "target_sketch",
           "highlight_segments", "clear_highlight", "find_edge_index",
           "build_edge_map", "undo_last_wall", "WALL_HISTORY"]
