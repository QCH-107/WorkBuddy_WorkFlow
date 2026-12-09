# -*- coding: utf-8 -*-
"""栏杆扶手 GUI：Task panel + 一键命令。挂到官方 BIM 工作台。

面板结构（Boss 2026-12-09 任务书）：
  · 样式：预设下拉（手绘 1100 标准楼梯栏杆）；
  · 参数：总高 / 立柱截面 / 立柱最大间距 / 是否合并为单一实体；
  · 横杆：可增删行的表格（名称 / 离地高度 / 宽 / 厚），支持任意道数；
  · 引导线：读取当前选择，实时显示总长与预估立柱数。

与线脚插件的差异：线脚靠草图截面扫掠，栏杆是「横杆逐段梁 + 转角补块 +
世界竖直立柱」，因此面板里没有截面文件浏览，只有纯数值参数。
"""

import os
import traceback

import FreeCAD as App
import FreeCADGui as Gui

import ArchAssistantRailing as Railing

try:
    from PySide import QtCore, QtGui
except ImportError:  # 无 GUI 环境（freecadcmd）
    QtGui = None
    QtCore = None

_HERE = os.path.dirname(os.path.abspath(__file__))
_ICON_GUIDE = os.path.join(_HERE, "Resources", "icons", "AA_RailingGuide.png")
_ICON_ONECLICK = os.path.join(_HERE, "Resources", "icons", "AA_RailingOneClick.png")

# 横杆表格列：名称 / 离地高度 / 宽 / 厚
COL_NAME, COL_Z, COL_W, COL_H = range(4)
HEADERS = ["名称", "离地高度 mm", "宽 mm", "厚 mm"]

LAST_PANEL = None  # 供 GUI 自检宏访问当前面板


# ---------------------------------------------------------------------------
# 参数持久化
# ---------------------------------------------------------------------------
def _params():
    """插件参数节点（与线脚插件共用同一节点，键名加 Railing 前缀区分）。"""
    return App.ParamGet("User parameter:BaseApp/Preferences/Mod/ArchAssistant")


def _remember(key, value):
    try:
        _params().SetString(key, value)
    except Exception:
        pass


def _recall(key, default=""):
    try:
        return _params().GetString(key, default) or default
    except Exception:
        return default


def _remember_float(key, value):
    _remember(key, "%.3f" % float(value))


def _recall_float(key, default):
    try:
        return float(_recall(key, "%.3f" % float(default)))
    except Exception:
        return float(default)


def _selected_objects():
    """当前选择；无 GUI（freecadcmd）时安全返回空列表。"""
    try:
        return list(Gui.Selection.getSelection())
    except Exception:
        return []


def _preset_items():
    """预设下拉项：[(显示名, spec dict), ...]。"""
    return [(name, dict(spec)) for name, spec in Railing.PRESETS]


# ---------------------------------------------------------------------------
# Task panel
# ---------------------------------------------------------------------------
class RailingTaskPanel(object):
    """栏杆参数面板：预设 + 数值参数 + 横杆表 + 引导线。"""

    def __init__(self):
        global LAST_PANEL
        LAST_PANEL = self
        self.form = QtGui.QWidget()
        self.result = None
        self.doc = App.ActiveDocument
        self._objects = _selected_objects()
        self._build()

    # ---------- 构建界面 ----------
    def _build(self):
        lay = QtGui.QVBoxLayout(self.form)
        lay.setContentsMargins(6, 6, 6, 6)

        # --- 样式 ---
        grp_style = QtGui.QGroupBox("样式")
        sl = QtGui.QFormLayout(grp_style)
        self.cb_preset = QtGui.QComboBox()
        for name, spec in _preset_items():
            self.cb_preset.addItem(name, spec)
        sl.addRow("预设", self.cb_preset)
        self.lbl_preset = QtGui.QLabel("-")
        self.lbl_preset.setWordWrap(True)
        sl.addRow("说明", self.lbl_preset)
        lay.addWidget(grp_style)

        # --- 参数 ---
        grp_par = QtGui.QGroupBox("参数")
        pl = QtGui.QFormLayout(grp_par)
        self.sp_height = QtGui.QDoubleSpinBox()
        self.sp_height.setRange(100.0, 5000.0)
        self.sp_height.setDecimals(1)
        self.sp_height.setSingleStep(50.0)
        self.sp_height.setSuffix(" mm")
        pl.addRow("总高", self.sp_height)

        self.sp_post = QtGui.QDoubleSpinBox()
        self.sp_post.setRange(10.0, 500.0)
        self.sp_post.setDecimals(1)
        self.sp_post.setSingleStep(5.0)
        self.sp_post.setSuffix(" mm")
        pl.addRow("立柱截面", self.sp_post)

        self.sp_spacing = QtGui.QDoubleSpinBox()
        self.sp_spacing.setRange(100.0, 5000.0)
        self.sp_spacing.setDecimals(1)
        self.sp_spacing.setSingleStep(50.0)
        self.sp_spacing.setSuffix(" mm")
        pl.addRow("立柱最大间距", self.sp_spacing)

        self.ck_merge = QtGui.QCheckBox("合并为单一实体（关闭则逐件生成，便于分件赋材质）")
        self.ck_merge.setChecked(True)
        pl.addRow("", self.ck_merge)

        self.cb_slope = QtGui.QComboBox()
        for label, value in Railing.SLOPE_MODES:
            self.cb_slope.addItem(label, value)
        self.cb_slope.setToolTip(
            "楼梯引导线是「踏面+踢面」的阶梯折线。\n"
            "自动：合并成坡线，横杆成为斜直线（真实栏杆做法），立柱仍落在踏步上；\n"
            "严格：横杆逐段贴着折线走，会出现锯齿。")
        pl.addRow("坡度处理", self.cb_slope)
        lay.addWidget(grp_par)

        # --- 横杆表 ---
        grp_rail = QtGui.QGroupBox("横杆（自下而上，高度为离引导线）")
        rl = QtGui.QVBoxLayout(grp_rail)
        self.tbl = QtGui.QTableWidget(0, len(HEADERS))
        self.tbl.setHorizontalHeaderLabels(HEADERS)
        self.tbl.setSelectionBehavior(QtGui.QAbstractItemView.SelectRows)
        self.tbl.setEditTriggers(
            QtGui.QAbstractItemView.DoubleClicked | QtGui.QAbstractItemView.AnyKeyPressed)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setMinimumHeight(120)
        hh = self.tbl.horizontalHeader()
        hh.setSectionResizeMode(COL_NAME, QtGui.QHeaderView.Stretch)
        for c in (COL_Z, COL_W, COL_H):
            hh.setSectionResizeMode(c, QtGui.QHeaderView.ResizeToContents)
        rl.addWidget(self.tbl)

        row_btn = QtGui.QWidget()
        hb = QtGui.QHBoxLayout(row_btn)
        hb.setContentsMargins(0, 0, 0, 0)
        hb.setSpacing(4)
        btn_add = QtGui.QPushButton("＋ 添加横杆")
        btn_add.clicked.connect(self._on_add_row)
        btn_del = QtGui.QPushButton("－ 删除选中")
        btn_del.clicked.connect(self._on_del_row)
        btn_reset = QtGui.QPushButton("恢复手绘默认")
        btn_reset.clicked.connect(self._on_reset_rows)
        hb.addWidget(btn_add)
        hb.addWidget(btn_del)
        hb.addWidget(btn_reset)
        rl.addWidget(row_btn)
        lay.addWidget(grp_rail)

        # --- 细竖挺（中、下两道横杆之间那一排细杆） ---
        grp_bal = QtGui.QGroupBox("细竖挺（夹在两道横杆之间）")
        bl = QtGui.QFormLayout(grp_bal)
        self.ck_bal = QtGui.QCheckBox("生成细竖挺")
        self.ck_bal.setChecked(True)
        bl.addRow("", self.ck_bal)

        self.sp_bal_size = QtGui.QDoubleSpinBox()
        self.sp_bal_size.setRange(4.0, 200.0)
        self.sp_bal_size.setDecimals(1)
        self.sp_bal_size.setSingleStep(2.0)
        self.sp_bal_size.setSuffix(" mm")
        bl.addRow("截面", self.sp_bal_size)

        self.sp_bal_gap = QtGui.QDoubleSpinBox()
        self.sp_bal_gap.setRange(10.0, 1000.0)
        self.sp_bal_gap.setDecimals(1)
        self.sp_bal_gap.setSingleStep(10.0)
        self.sp_bal_gap.setSuffix(" mm")
        bl.addRow("间距", self.sp_bal_gap)

        self.sp_bal_z0 = QtGui.QDoubleSpinBox()
        self.sp_bal_z0.setRange(0.0, 5000.0)
        self.sp_bal_z0.setDecimals(1)
        self.sp_bal_z0.setSingleStep(10.0)
        self.sp_bal_z0.setSuffix(" mm")
        bl.addRow("下界", self.sp_bal_z0)

        self.sp_bal_z1 = QtGui.QDoubleSpinBox()
        self.sp_bal_z1.setRange(0.0, 5000.0)
        self.sp_bal_z1.setDecimals(1)
        self.sp_bal_z1.setSingleStep(10.0)
        self.sp_bal_z1.setSuffix(" mm")
        bl.addRow("上界", self.sp_bal_z1)

        self.btn_bal_from_rails = QtGui.QPushButton("按横杆自动取上下界")
        self.btn_bal_from_rails.setToolTip(
            "下界取最下面那道横杆的中心，上界取中间那道横杆的中心——\n"
            "也就是让竖挺正好夹在中、下两道横杆之间。")
        self.btn_bal_from_rails.clicked.connect(self._on_bal_from_rails)
        bl.addRow("", self.btn_bal_from_rails)
        lay.addWidget(grp_bal)

        # --- 引导线 ---
        grp_sel = QtGui.QGroupBox("引导线")
        el = QtGui.QVBoxLayout(grp_sel)
        self.lbl_sel = QtGui.QLabel("-")
        self.lbl_sel.setWordWrap(True)
        el.addWidget(self.lbl_sel)
        btn_pick = QtGui.QPushButton("重新读取当前选择")
        btn_pick.clicked.connect(self._on_pick)
        el.addWidget(btn_pick)
        lay.addWidget(grp_sel)

        # --- 联动 ---
        self.cb_preset.currentIndexChanged.connect(self._on_preset_changed)
        for sp in (self.sp_height, self.sp_post, self.sp_spacing):
            sp.valueChanged.connect(self._refresh_summary)
        self.ck_bal.toggled.connect(self._on_bal_toggled)

        self._apply_spec(Railing.DEFAULT_SPEC)     # 先铺手绘默认，再叠上次的参数
        self._restore_params()
        self._on_preset_changed()
        self._update_sel()

    # ---------- 横杆表读写 ----------
    def _set_row(self, row, rail):
        def _num(v):
            it = QtGui.QTableWidgetItem("%.1f" % float(v))
            it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            return it
        self.tbl.setItem(row, COL_NAME, QtGui.QTableWidgetItem(str(rail.get("name", "横杆"))))
        self.tbl.setItem(row, COL_Z, _num(rail.get("z", 0.0)))
        self.tbl.setItem(row, COL_W, _num(rail.get("w", 80.0)))
        self.tbl.setItem(row, COL_H, _num(rail.get("h", 80.0)))

    def _apply_spec(self, spec):
        """把 spec 填进界面控件与表格。"""
        spec = Railing.normalize_spec(spec)
        self.sp_height.setValue(spec["height"])
        self.sp_post.setValue(spec["post"])
        self.sp_spacing.setValue(spec["post_spacing"])
        idx = self.cb_slope.findData(spec["slope_mode"])
        if idx >= 0:
            self.cb_slope.setCurrentIndex(idx)
        bal = spec["baluster"]
        self.ck_bal.setChecked(bal["enabled"])
        self.sp_bal_size.setValue(bal["size"])
        self.sp_bal_gap.setValue(bal["spacing"])
        self.sp_bal_z0.setValue(bal["z0"])
        self.sp_bal_z1.setValue(bal["z1"])
        self._on_bal_toggled(bal["enabled"])
        self.tbl.setRowCount(0)
        for rail in spec["rails"]:
            row = self.tbl.rowCount()
            self.tbl.insertRow(row)
            self._set_row(row, rail)
        self._refresh_summary()

    def _on_bal_toggled(self, checked):
        """关掉细竖挺时把相关输入框灰掉，避免误以为还在生效。"""
        for w in (self.sp_bal_size, self.sp_bal_gap, self.sp_bal_z0, self.sp_bal_z1,
                  self.btn_bal_from_rails):
            w.setEnabled(bool(checked))

    def _on_bal_from_rails(self):
        """按当前横杆表自动取细竖挺上下界：最下面那道 → 中间那道。

        手绘图里竖挺就是夹在中、下两道横杆之间的，用横杆表反推最省事，
        改横杆高度后点一下即可同步。
        """
        try:
            spec = self._spec_from_ui()
        except Exception as exc:
            QtGui.QMessageBox.warning(self.form, "无法读取横杆", str(exc))
            return
        rails = spec["rails"]
        if len(rails) < 2:
            QtGui.QMessageBox.information(
                self.form, "横杆不足", "至少需要两道横杆才能确定竖挺的上下界。")
            return
        self.sp_bal_z0.setValue(rails[0]["z"])            # 最下面那道
        self.sp_bal_z1.setValue(rails[len(rails) // 2]["z"])  # 中间那道
        App.Console.PrintMessage("[栏杆] 竖挺上下界已按横杆设为 %.0f ~ %.0f\n" % (
            self.sp_bal_z0.value(), self.sp_bal_z1.value()))

    def _on_add_row(self):
        row = self.tbl.rowCount()
        self.tbl.insertRow(row)
        base_z = 0.0
        if row > 0:
            try:
                base_z = float(self.tbl.item(row - 1, COL_Z).text())
            except Exception:
                base_z = 0.0
        self._set_row(row, {"name": "横杆%d" % (row + 1),
                            "z": min(base_z + 200.0, self.sp_height.value()),
                            "w": 80.0, "h": 80.0})
        self.tbl.setCurrentCell(row, COL_NAME)
        self._refresh_summary()

    def _on_del_row(self):
        rows = sorted({i.row() for i in self.tbl.selectedIndexes()}, reverse=True)
        if not rows:
            rows = [self.tbl.rowCount() - 1]
        for r in rows:
            if 0 <= r < self.tbl.rowCount():
                self.tbl.removeRow(r)
        self._refresh_summary()

    def _on_reset_rows(self):
        self._apply_spec(Railing.DEFAULT_SPEC)
        self._remember_spec()
        self._refresh_summary()

    def _spec_from_ui(self):
        """从界面读出 spec；数值非法直接抛 ValueError 给面板弹提示。"""
        rails = []
        for row in range(self.tbl.rowCount()):
            name_it = self.tbl.item(row, COL_NAME)
            name = (name_it.text() if name_it else "").strip() or "横杆"

            def _val(col, default):
                it = self.tbl.item(row, col)
                if it is None:
                    return default
                txt = (it.text() or "").strip()
                if not txt:
                    return default
                try:
                    return float(txt)
                except ValueError:
                    # 表格里手输的脏数据：报中文，指明是哪一行哪一列
                    raise ValueError("第 %d 行「%s」的「%s」不是数字：%s" % (
                        row + 1, name, HEADERS[col].replace(" mm", ""), txt))

            rails.append({
                "name": name,
                "z": _val(COL_Z, 0.0),
                "w": _val(COL_W, 80.0),
                "h": _val(COL_H, 80.0),
            })
        return Railing.normalize_spec({
            "height": float(self.sp_height.value()),
            "post": float(self.sp_post.value()),
            "post_spacing": float(self.sp_spacing.value()),
            "slope_mode": self.cb_slope.currentData() or "smooth",
            "baluster": {
                "enabled": bool(self.ck_bal.isChecked()),
                "size": float(self.sp_bal_size.value()),
                "spacing": float(self.sp_bal_gap.value()),
                "z0": float(self.sp_bal_z0.value()),
                "z1": float(self.sp_bal_z1.value()),
            },
            "rails": rails,
        })

    # ---------- 预设 ----------
    def _on_preset_changed(self):
        spec = self.cb_preset.currentData()
        if not isinstance(spec, dict):
            self.lbl_preset.setText("-")
            return
        try:
            norm = Railing.normalize_spec(spec)
        except Exception as exc:
            self.lbl_preset.setText(str(exc))
            return
        self._apply_spec(norm)
        self.lbl_preset.setText(
            "总高 %.0f · 立柱 %.0f · 间距 ≤%.0f · 横杆 %d 道（%s）" % (
                norm["height"], norm["post"], norm["post_spacing"], len(norm["rails"]),
                " / ".join("%s@%.0f" % (r["name"], r["z"]) for r in norm["rails"])))
        self._remember_spec()

    # ---------- 选择 ----------
    def _on_pick(self):
        self._objects = _selected_objects()
        self._update_sel()

    def _update_sel(self):
        self.lbl_sel.setText("已选 %d 个对象（线条 / 草图 / 构件边）" % len(self._objects))
        self._refresh_summary()

    def _guide_stats(self):
        """只读统计引导线：返回 (链数, 总长)。失败返回 (0, 0.0)。"""
        if not self._objects:
            return 0, 0.0
        try:
            wires = Railing.collect_wires(self._objects)
        except Exception:
            return 0, 0.0
        return len(wires), sum(w.Length for w, _c in wires)

    def _refresh_summary(self):
        """实时提示：预估立柱数，帮 Boss 一眼看出间距是否合理。"""
        n_chain, total = self._guide_stats()
        if n_chain == 0:
            self.lbl_sel.setToolTip("")
            return
        spacing = max(1.0, float(self.sp_spacing.value()))
        est = int(sum(max(1, int(-(-w.Length // spacing))) for w, _c in
                      Railing.collect_wires(self._objects))) + n_chain
        self.lbl_sel.setToolTip(
            "引导线 %d 条链 / 总长 %.0f mm；预估立柱 %d 根" % (n_chain, total, est))

    # ---------- 参数记忆 ----------
    def _remember_spec(self):
        try:
            spec = self._spec_from_ui()
        except Exception:
            return
        _remember_float("RailingHeight", spec["height"])
        _remember_float("RailingPost", spec["post"])
        _remember_float("RailingSpacing", spec["post_spacing"])
        _remember("RailingSlopeMode", spec["slope_mode"])
        bal = spec["baluster"]
        _remember("RailingBalEnabled", "1" if bal["enabled"] else "0")
        _remember_float("RailingBalSize", bal["size"])
        _remember_float("RailingBalGap", bal["spacing"])
        _remember_float("RailingBalZ0", bal["z0"])
        _remember_float("RailingBalZ1", bal["z1"])
        _remember("RailingRails", ";".join(
            "%s,%.3f,%.3f,%.3f" % (r["name"], r["z"], r["w"], r["h"])
            for r in spec["rails"]))

    def _restore_params(self):
        """恢复上次参数；解析失败就保持手绘默认，不打扰 Boss。"""
        h = _recall_float("RailingHeight", 0.0)
        if h <= 0:
            return
        rails = []
        raw = _recall("RailingRails", "")
        for line in raw.split(";"):
            parts = line.split(",")
            if len(parts) != 4:
                continue
            try:
                rails.append({"name": parts[0] or "横杆", "z": float(parts[1]),
                              "w": float(parts[2]), "h": float(parts[3])})
            except Exception:
                continue
        spec = {
            "height": h,
            "post": _recall_float("RailingPost", 60.0),
            "post_spacing": _recall_float("RailingSpacing", 900.0),
            "slope_mode": _recall("RailingSlopeMode", "smooth"),
            "baluster": {
                "enabled": _recall("RailingBalEnabled", "1") != "0",
                "size": _recall_float("RailingBalSize", 20.0),
                "spacing": _recall_float("RailingBalGap", 80.0),
                "z0": _recall_float("RailingBalZ0", 200.0),
                "z1": _recall_float("RailingBalZ1", 900.0),
            },
            "rails": rails or [dict(r) for r in Railing.DEFAULT_SPEC["rails"]],
        }
        try:
            self._apply_spec(spec)
        except Exception:
            self._apply_spec(Railing.DEFAULT_SPEC)

    # ---------- 确定 / 取消 ----------
    def accept(self):
        try:
            if self.doc is None:
                raise ValueError("请先打开一个项目文档")
            spec = self._spec_from_ui()
            if not self._objects:
                raise ValueError("请先在 3D 视图选择引导线（线条 / 草图 / 构件边）")
            objs, diag = Railing.create_railing(
                self.doc, self._objects, spec,
                merge=bool(self.ck_merge.isChecked()))
            self._remember_spec()
            msg = "已生成栏杆：%s" % Railing.describe(diag)
            App.Console.PrintMessage("[栏杆] %s\n" % msg)
            self.result = objs
            Gui.Control.closeDialog()
        except Exception as exc:
            QtGui.QMessageBox.warning(self.form, "栏杆生成失败", str(exc))
            App.Console.PrintError("[栏杆] 生成失败：%s\n" % traceback.format_exc())

    def reject(self):
        Gui.Control.closeDialog()


# ---------------------------------------------------------------------------
# 命令
# ---------------------------------------------------------------------------
class AA_RailingWizard:
    """打开栏杆参数面板。"""

    def __init__(self):
        self.name = "栏杆扶手向导"

    def GetLabel(self):
        return self.name

    def GetResources(self):
        return {"MenuText": self.name,
                "ToolTip": "沿引导线生成楼梯栏杆扶手（参数化，可增删横杆）",
                "Pixmap": _ICON_GUIDE}

    def IsActive(self):
        return True

    def Activated(self):
        if QtGui is None or App.ActiveDocument is None:
            App.Console.PrintError("[栏杆] 请先打开一个项目文档。\n")
            return
        Gui.Control.showDialog(RailingTaskPanel())


class AA_RailingOneClick:
    """一键：按手绘默认规格（1100 / 4 道横杆 / 立柱 60）直接生成。"""

    def __init__(self):
        self.name = "一键生成栏杆"

    def GetLabel(self):
        return self.name

    def GetResources(self):
        return {"MenuText": self.name,
                "ToolTip": "按手绘标准（总高 1100、4 道横杆、立柱 60）一键生成栏杆",
                "Pixmap": _ICON_ONECLICK}

    def IsActive(self):
        return True

    def Activated(self):
        try:
            if App.ActiveDocument is None:
                raise ValueError("请先打开一个项目文档")
            doc = App.ActiveDocument
            objects = _selected_objects()
            if not objects:
                raise ValueError("请先选择引导线")
            objs, diag = Railing.create_railing(doc, objects, Railing.DEFAULT_SPEC, merge=True)
            App.Console.PrintMessage(
                "[栏杆] 一键生成 %d 件：%s\n" % (len(objs), Railing.describe(diag)))
        except Exception:
            App.Console.PrintError("[栏杆] 一键生成失败：%s\n" % traceback.format_exc())


COMMANDS = {
    "AA_RailingWizard": AA_RailingWizard(),
    "AA_RailingOneClick": AA_RailingOneClick(),
}
