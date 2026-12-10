# -*- coding: utf-8 -*-
"""OpenEdgeChecker —— Sketcher 任务面板。

交互：
  · 打开时自动取「正在编辑的草图」或「当前选中的草图」；
  · 「重新检查」重算开放端点，并在视口用红球标出；
  · 点列表项 → 选中对应边、把该标记变黄放大；
  · 双击 → 选中并缩放到该处；
  · 关闭面板 → 自动摘除所有临时标记（不残留 Coin3D 节点）。
"""

import FreeCAD
import FreeCADGui

from PySide import QtCore, QtGui, QtWidgets

import OpenEdgeCheckerAnalysis as A
import OpenEdgeCheckerHighlight as H


def _qlabel(text, bold=False, color=None):
    lb = QtWidgets.QLabel(text)
    f = lb.font()
    if bold:
        f.setBold(True)
    lb.setFont(f)
    if color:
        lb.setStyleSheet("color: %s;" % color)
    lb.setWordWrap(True)
    return lb


def current_sketch():
    """优先取正在编辑的草图，其次取选中的草图。"""
    try:
        doc = FreeCADGui.ActiveDocument
        if doc is not None:
            vp = doc.getInEdit()
            if vp is not None:
                obj = getattr(vp, "Object", None)
                if A.is_sketch(obj):
                    return obj
    except Exception:
        pass
    for obj in FreeCADGui.Selection.getSelection():
        if A.is_sketch(obj):
            return obj
    return None


class OpenEdgePanel(object):
    """Sketcher 任务面板（Gui.Control.showDialog 的宿主）。"""

    def __init__(self):
        self.markers = H.MarkerSet()
        self.result = None
        self.sketch = current_sketch()

        self.form = QtWidgets.QWidget()
        self.form.setWindowTitle("开放端点检查")
        lay = QtWidgets.QVBoxLayout(self.form)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        self.lb_title = _qlabel("未选择草图", bold=True)
        self.lb_info = _qlabel("")
        self.lb_info.setStyleSheet("color: #555555;")
        self.lb_status = _qlabel("")
        lay.addWidget(self.lb_title)
        lay.addWidget(self.lb_info)
        lay.addWidget(self.lb_status)

        btns = QtWidgets.QHBoxLayout()
        self.bt_check = QtWidgets.QPushButton("重新检查")
        self.bt_clear = QtWidgets.QPushButton("清除标记")
        self.bt_edit = QtWidgets.QPushButton("编辑草图")
        btns.addWidget(self.bt_check)
        btns.addWidget(self.bt_clear)
        btns.addWidget(self.bt_edit)
        lay.addLayout(btns)

        self.list = QtWidgets.QListWidget()
        self.list.setAlternatingRowColors(True)
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        lay.addWidget(self.list, 1)

        self.lb_hint = _qlabel(
            "点一项 = 选中该边并把标记高亮；双击 = 同时缩放到该处。\n"
            "构造几何与外部几何不进轮廓，故不参与检查（与 Pad 判定一致）。")
        self.lb_hint.setStyleSheet("color: #777777;")
        lay.addWidget(self.lb_hint)

        self.bt_check.clicked.connect(self.run_check)
        self.bt_clear.clicked.connect(self.clear_markers)
        self.bt_edit.clicked.connect(self.edit_sketch)
        self.list.itemClicked.connect(self.on_item_clicked)
        self.list.itemDoubleClicked.connect(self.on_item_activated)

        self.run_check()

    # ── FreeCAD 任务面板协议 ────────────────────────────────
    def getStandardButtons(self):
        return int(QtWidgets.QDialogButtonBox.Close)

    def reject(self):
        self.markers.clear()
        return True

    def accept(self):
        self.markers.clear()
        return True

    # ── 检查 ───────────────────────────────────────────────
    def run_check(self):
        self.list.clear()
        self.markers.clear()
        self.result = None

        if self.sketch is None:
            self.sketch = current_sketch()
        if self.sketch is None:
            self.lb_title.setText("未选择草图")
            self.lb_info.setText("")
            self.lb_status.setText("请先选中一个草图，或在 Sketcher 中进入草图编辑。")
            self.lb_status.setStyleSheet("color: #b06000;")
            return
        if not self.sketch.isValid():
            self.lb_status.setText("草图对象无效，无法检查。")
            self.lb_status.setStyleSheet("color: #c00000;")
            return

        self.lb_title.setText("草图：%s" % self.sketch.Label)

        try:
            res = A.analyse(self.sketch)
        except Exception as exc:
            self.lb_status.setText("检查失败：%s" % exc)
            self.lb_status.setStyleSheet("color: #c00000;")
            return
        self.result = res

        self.lb_info.setText("Wire %d 条，其中未闭合 %d 条　|　约束 %d 条　|　包围盒对角 %.1f mm"
                             % (res["wires"], res["open_wires"],
                                self.sketch.ConstraintCount, res["diag"]))

        opens = res["open"]
        if not opens:
            self.lb_status.setText("✓ 未发现开放端点：所有 wire 均已闭合，可直接 Pad/Pocket。")
            self.lb_status.setStyleSheet("color: #1a7a2e; font-weight: bold;")
            return

        nonman = [o for o in opens if o["degree"] > 2]
        txt = "发现 %d 个开放端点" % len(opens)
        if res["pairs"]:
            txt += "，其中 %d 处疑似缺口（间距 ≤ %.1f mm）" % (len(res["pairs"]), res["gap_tol"])
        if nonman:
            txt += "；另有 %d 个非流形顶点（≥3 条边共用）" % len(nonman)
        self.lb_status.setText(txt)
        self.lb_status.setStyleSheet("color: #c00000; font-weight: bold;")

        # 视口标记
        try:
            pts = [H.to_global(self.sketch, o["point"]) for o in opens]
            self.markers.show(pts, A.marker_radius(res["diag"]))
        except Exception:
            pass

        for i, o in enumerate(opens):
            item = QtWidgets.QListWidgetItem(A.describe(o))
            item.setData(QtCore.Qt.UserRole, i)
            if o["degree"] > 2:
                item.setForeground(QtGui.QBrush(QtGui.QColor("#8a4b00")))
            self.list.addItem(item)

        self.list.setCurrentRow(0)

    # ── 交互 ───────────────────────────────────────────────
    def _highlight(self, index):
        if not self.result:
            return
        try:
            pts = [H.to_global(self.sketch, o["point"]) for o in self.result["open"]]
            self.markers.show(pts, A.marker_radius(self.result["diag"]), active_index=index)
        except Exception:
            pass

    def _select_edge(self, index):
        if not self.result or index is None:
            return
        o = self.result["open"][index]
        try:
            eidx = A.edge_index_for(self.sketch, o["point"])
            FreeCADGui.Selection.clearSelection()
            if eidx is not None:
                FreeCADGui.Selection.addSelection(self.sketch, "Edge%d" % (eidx + 1))
            FreeCADGui.updateGui()
            return eidx
        except Exception:
            return None

    def on_item_clicked(self, item):
        idx = item.data(QtCore.Qt.UserRole)
        self._highlight(idx)
        self._select_edge(idx)

    def on_item_activated(self, item):
        idx = item.data(QtCore.Qt.UserRole)
        self._highlight(idx)
        eidx = self._select_edge(idx)
        if eidx is not None:
            try:
                FreeCADGui.SendMsgToActiveView("ViewSelection")
            except Exception:
                pass

    def clear_markers(self):
        self.markers.clear()

    def edit_sketch(self):
        if self.sketch is None:
            return
        try:
            doc = FreeCADGui.ActiveDocument
            vp = doc.getInEdit() if doc is not None else None
            if vp is not None and getattr(vp, "Object", None) is self.sketch:
                return
            FreeCADGui.activeDocument().setEdit(self.sketch.Name)
        except Exception as exc:
            FreeCAD.Console.PrintWarning("[开放端点检查] 进入编辑失败：%s\n" % exc)
