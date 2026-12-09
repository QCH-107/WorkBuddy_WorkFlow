# -*- coding: utf-8 -*-
"""线脚扫掠 GUI：Task panel + 一键命令。挂到官方 BIM 工作台。"""

import os
import traceback

import FreeCAD as App
import FreeCADGui as Gui

import ArchAssistantMoldingLib as Lib
import ArchAssistantMolding as Molding

try:
    from PySide import QtCore, QtGui
except ImportError:
    QtGui = None
    QtCore = None

_HERE = os.path.dirname(os.path.abspath(__file__))
_ICON_GUIDE = os.path.join(_HERE, "Resources", "icons", "AA_MoldingGuide.png")
_ICON_ONECLICK = os.path.join(_HERE, "Resources", "icons", "AA_MoldingOneClick.png")

TRANSITIONS = [
    ("尖角（默认）", "Right corner"),
    ("圆角过渡", "Round corner"),
    ("平滑变换", "Transformed"),
]

LAST_PANEL = None  # 供 GUI 自检宏访问当前面板


def _unit_label():
    try:
        schemas = App.Units.listSchemas()
        idx = App.Units.getSchema()
        name = schemas[idx] if 0 <= idx < len(schemas) else str(idx)
        return "项目单位：%s（几何内部按 mm 计算）" % name
    except Exception:
        return "项目单位：mm"


def _profile_items():
    items = [("自定义线脚（从磁盘加载草图文件）", {"custom": True})]
    for p in Lib.list_profiles():
        label = "%s / %s" % (p["category"], p["name"])
        items.append((label, p["id"]))
    return items


def _params():
    return App.ParamGet("User parameter:BaseApp/Preferences/Mod/ArchAssistant")


def _last_dir():
    """上次浏览草图文件的目录；没有则退回当前文档目录 / 用户主目录。"""
    try:
        d = _params().GetString("MoldingLastDir", "")
    except Exception:
        d = ""
    if d and os.path.isdir(d):
        return d
    try:
        cur = App.ActiveDocument.FileName if App.ActiveDocument else ""
        if cur and os.path.isdir(os.path.dirname(cur)):
            return os.path.dirname(cur)
    except Exception:
        pass
    return os.path.expanduser("~")


def _remember(key, value):
    try:
        _params().SetString(key, value)
    except Exception:
        pass


def _recall(key):
    try:
        return _params().GetString(key, "") or ""
    except Exception:
        return ""


def _selected_objects():
    """当前选择；无 GUI（freecadcmd）时安全返回空列表。"""
    try:
        return list(Gui.Selection.getSelection())
    except Exception:
        return []


class MoldingTaskPanel(object):
    """FreeCAD Task panel：库选择 + 参数 + 生成。"""

    def __init__(self):
        global LAST_PANEL
        LAST_PANEL = self
        self.form = QtGui.QWidget()
        self.result = None
        self.doc = App.ActiveDocument  # 读库会开关临时文档，必须提前锁定目标文档
        self._objects = _selected_objects()
        self._cache = {}          # (path, sketchName) -> (geom, info)
        self._custom_index = 0    # 「自定义线脚」在库下拉里的索引
        self._build()

    def _build(self):
        lay = QtGui.QVBoxLayout(self.form)
        lay.setContentsMargins(6, 6, 6, 6)

        grp = QtGui.QGroupBox("线脚")
        gl = QtGui.QFormLayout(grp)
        self.cb_profile = QtGui.QComboBox()
        for label, pid in _profile_items():
            self.cb_profile.addItem(label, pid)
        self._custom_index = 0
        gl.addRow("线脚库", self.cb_profile)

        # 自定义线脚：从磁盘加载草图文件（.FCStd），而不是用当前项目里已打开的草图
        self.ed_file = QtGui.QLineEdit()
        self.ed_file.setReadOnly(True)
        self.ed_file.setPlaceholderText("选择一个包含线脚截面的 .FCStd 文件")
        self.btn_browse = QtGui.QPushButton("浏览…")
        self.btn_browse.setFixedWidth(70)
        self.btn_browse.clicked.connect(self._on_browse)
        self.btn_clear = QtGui.QPushButton("×")
        self.btn_clear.setFixedWidth(24)
        self.btn_clear.setToolTip("清空已选草图文件")
        self.btn_clear.clicked.connect(self._on_clear_file)
        row_file = QtGui.QWidget()
        hb = QtGui.QHBoxLayout(row_file)
        hb.setContentsMargins(0, 0, 0, 0)
        hb.setSpacing(4)
        hb.addWidget(self.ed_file)
        hb.addWidget(self.btn_browse)
        hb.addWidget(self.btn_clear)
        self.row_file = row_file
        gl.addRow("草图文件", row_file)

        self.cb_file_sketch = QtGui.QComboBox()
        self.cb_file_sketch.setEnabled(False)
        gl.addRow("文件内草图", self.cb_file_sketch)

        self.lbl_note = QtGui.QLabel("-")
        self.lbl_note.setWordWrap(True)
        gl.addRow("说明", self.lbl_note)
        lay.addWidget(grp)

        par = QtGui.QGroupBox("参数")
        pl = QtGui.QFormLayout(par)
        self.sp_scale = QtGui.QDoubleSpinBox()
        self.sp_scale.setRange(0.01, 100.0)
        self.sp_scale.setDecimals(3)
        self.sp_scale.setValue(1.0)
        self.sp_scale.setSuffix(" ×")
        pl.addRow("等比缩放", self.sp_scale)
        self.lbl_unit = QtGui.QLabel(_unit_label())
        pl.addRow("", self.lbl_unit)
        self.ck_mirror = QtGui.QCheckBox("翻转草图（reverse，不修改库原件）")
        pl.addRow("", self.ck_mirror)
        self.cb_transition = QtGui.QComboBox()
        for label, value in TRANSITIONS:
            self.cb_transition.addItem(label, value)
        pl.addRow("拐角", self.cb_transition)
        lay.addWidget(par)

        sel = QtGui.QGroupBox("引导线")
        sl = QtGui.QVBoxLayout(sel)
        self.lbl_sel = QtGui.QLabel("-")
        sl.addWidget(self.lbl_sel)
        btn = QtGui.QPushButton("重新读取当前选择")
        btn.clicked.connect(self._on_pick)
        sl.addWidget(btn)
        lay.addWidget(sel)

        self.cb_profile.currentIndexChanged.connect(self._on_profile_changed)
        self.cb_file_sketch.currentIndexChanged.connect(self._update_note)
        self._update_sel()

        # 恢复上次用过的草图文件（存在才恢复，避免报错打扰）
        last = _recall("MoldingLastFile")
        if last and os.path.isfile(last):
            self._load_file(last, silent=True)
        self._on_profile_changed()
        self._update_note()

    # ---------- 自定义草图文件 ----------

    def _on_browse(self):
        start = self.ed_file.text().strip() or _last_dir()
        try:
            path, _f = QtGui.QFileDialog.getOpenFileName(
                self.form, "选择线脚草图文件", start,
                "FreeCAD 文档 (*.FCStd);;所有文件 (*)")
        except Exception as exc:
            QtGui.QMessageBox.warning(self.form, "打开失败", str(exc))
            return
        if path:
            self._load_file(path)

    def _on_clear_file(self):
        self.ed_file.clear()
        self.ed_file.setToolTip("")
        self.cb_file_sketch.clear()
        self.cb_file_sketch.setEnabled(False)
        _remember("MoldingLastFile", "")
        self._update_note()

    def _load_file(self, path, silent=False):
        """读取磁盘 FCStd 里的草图清单并填进下拉。返回是否成功。"""
        try:
            items = Lib.sketches_in_file(path)
        except Exception as exc:
            if not silent:
                QtGui.QMessageBox.warning(self.form, "读取草图文件失败", str(exc))
            else:
                App.Console.PrintWarning("[线脚] 上次的草图文件不可用：%s\n" % exc)
            return False
        self.ed_file.setText(path)
        self.ed_file.setToolTip(path)
        self.cb_file_sketch.clear()
        for label, name in items:
            self.cb_file_sketch.addItem(label, name)
        self.cb_file_sketch.setEnabled(True)
        self.cb_profile.setCurrentIndex(self._custom_index)
        _remember("MoldingLastFile", path)
        _remember("MoldingLastDir", os.path.dirname(path))
        self._update_note()
        return True

    def _file_profile(self):
        """当前选中的磁盘草图 (geom, info)；带缓存，避免反复开关文档。"""
        path = self.ed_file.text().strip()
        name = self.cb_file_sketch.currentData()
        if not path:
            raise ValueError("请先选择一个包含线脚截面的草图文件（.FCStd）")
        if not name:
            raise ValueError("该文件里没有可用草图，请换一个文件")
        key = (path, name)
        if key not in self._cache:
            self._cache[key] = Lib.get_profile_from_file(path, name)
        return self._cache[key]

    # ---------- 状态 ----------

    def _is_custom(self):
        data = self.cb_profile.currentData()
        return isinstance(data, dict) and bool(data.get("custom"))

    def _on_profile_changed(self):
        custom = self._is_custom()
        self.row_file.setEnabled(custom)
        self.cb_file_sketch.setEnabled(custom and self.cb_file_sketch.count() > 0)
        self._update_note()

    def _current_profile(self):
        if self._is_custom():
            path = self.ed_file.text().strip()
            name = self.cb_file_sketch.currentData()
            if not path:
                raise ValueError("请先选择一个包含线脚截面的草图文件（.FCStd）")
            if not name:
                raise ValueError("该文件里没有可用草图，请换一个文件")
            return {"custom": True, "file": path, "object": name}
        return self.cb_profile.currentData()

    def _update_note(self):
        if not self._is_custom():
            data = self.cb_profile.currentData()
            if not data:
                self.lbl_note.setText("-")
                return
            try:
                geom, info = Lib.get_profile(data)
                plane = info.get("plane", "XZ")
                extra = "（XY→Z 自动转换）" if info.get("y_to_z") else ""
                sym = " · 左右居中：翻转可能看不出变化" if Lib.is_x_symmetric(geom) else ""
                self.lbl_note.setText("%s · %s平面%s%s" % (
                    info.get("note", "") or info.get("name", ""), plane, extra, sym))
            except Exception as exc:
                self.lbl_note.setText(str(exc))
            return
        try:
            if not self.ed_file.text().strip():
                self.lbl_note.setText("尚未选择草图文件，点「浏览…」加载磁盘上的 .FCStd")
                return
            geom, info = self._file_profile()
            plane = info.get("plane", "XZ")
            extra = "（XY→Z 自动转换）" if info.get("y_to_z") else ""
            _, area = Lib.validate(geom)
            sym = " · 左右居中：翻转可能看不出变化" if Lib.is_x_symmetric(geom) else ""
            self.lbl_note.setText("%s · %s平面%s · 面积 %.1f mm²%s" % (
                info.get("name", ""), plane, extra, area, sym))
        except Exception as exc:
            self.lbl_note.setText(str(exc))

    def _update_sel(self):
        n = len(self._objects)
        self.lbl_sel.setText("已选 %d 个对象（线条/草图）" % n)

    def _on_pick(self):
        self._objects = _selected_objects()
        self._update_sel()

    def accept(self):
        try:
            profile = self._current_profile()
            if not profile:
                raise ValueError("线脚库里没有可用草图")
            if not self._objects:
                raise ValueError("请先在 3D 视图选择引导线")
            transition = self.cb_transition.currentData() or "Right corner"
            sweeps, diag = Molding.create_molding(
                self.doc, self._objects, profile,
                scale=float(self.sp_scale.value()),
                mirror=bool(self.ck_mirror.isChecked()),
                transition=transition)
            msg = "已生成 %d 条线脚：%s" % (len(sweeps), diag["profile"])
            if diag["fallbacks"]:
                msg += "（部分线型已自动退回圆角过渡）"
            if diag["volume_dev"]:
                msg += "；体积偏差 %s%%" % ", ".join(
                    "%+.1f" % d for d in diag["volume_dev"])
            App.Console.PrintMessage("[线脚] %s\n" % msg)
            self.result = sweeps
            Gui.Control.closeDialog()
        except Exception as exc:
            QtGui.QMessageBox.warning(self.form, "线脚生成失败", str(exc))
            App.Console.PrintError("[线脚] 生成失败：%s\n" % traceback.format_exc())

    def reject(self):
        Gui.Control.closeDialog()


class AA_MoldingWizard:
    def __init__(self):
        self.name = "线脚扫掠向导"

    def GetLabel(self):
        return self.name

    def GetResources(self):
        return {"MenuText": self.name, "ToolTip": "从线脚库或自定义草图生成扫掠线脚",
                "Pixmap": _ICON_GUIDE}

    def IsActive(self):
        return True

    def Activated(self):
        if QtGui is None or App.ActiveDocument is None:
            App.Console.PrintError("[线脚] 请先打开一个项目文档。\n")
            return
        Gui.Control.showDialog(MoldingTaskPanel())


class AA_MoldingOneClick:
    """一键：用当前选择和库里第一条线脚直接生成。"""

    def __init__(self):
        self.name = "一键生成线脚"

    def GetLabel(self):
        return self.name

    def GetResources(self):
        return {"MenuText": self.name, "ToolTip": "按当前选择一键生成线脚（尖角/不翻转/1:1）",
                "Pixmap": _ICON_ONECLICK}

    def IsActive(self):
        return True

    def Activated(self):
        try:
            if App.ActiveDocument is None:
                raise ValueError("请先打开一个项目文档")
            doc = App.ActiveDocument  # 必须在读库前锁定
            objects = _selected_objects()  # 读库会开关临时文档并清空选择，必须先抓
            if not objects:
                raise ValueError("请先选择引导线")
            items = [it for it in _profile_items()
                     if not (isinstance(it[1], dict) and it[1].get("custom"))]
            if not items:
                raise ValueError("线脚库为空")
            sweeps, diag = Molding.create_molding(
                doc, objects, items[0][1],
                scale=1.0, mirror=False, transition="Right corner")
            App.Console.PrintMessage(
                "[线脚] 一键生成 %d 条：%s\n" % (len(sweeps), diag["profile"]))
        except Exception:
            App.Console.PrintError("[线脚] 一键生成失败：%s\n" % traceback.format_exc())


COMMANDS = {
    "AA_MoldingWizard": AA_MoldingWizard(),
    "AA_MoldingOneClick": AA_MoldingOneClick(),
}
