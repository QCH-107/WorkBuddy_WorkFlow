# -*- coding: utf-8 -*-
"""betterOBJExporter 的界面部分：导出选项面板、结果统计、材质表维护"""

import os

from PySide import QtCore, QtWidgets

import betterOBJExporter as core

ADDON = core.ADDON


def _label_cn(text):
    return text


class OptionsDialog(QtWidgets.QDialog):
    """导出前选项面板"""

    def __init__(self, filename, opts=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("%s — 导出选项" % ADDON)
        self.setMinimumWidth(460)
        self._opts = dict(core.DEFAULT_OPTIONS)
        self._opts.update(opts or {})

        lay = QtWidgets.QVBoxLayout(self)

        head = QtWidgets.QLabel(
            "<b>逐个对象 + 按颜色赋材质</b> 导出 OBJ / MTL")
        lay.addWidget(head)

        path = QtWidgets.QLabel(filename)
        path.setWordWrap(True)
        path.setStyleSheet("color:#555; background:#f2f2f2; padding:6px; border-radius:3px;")
        lay.addWidget(path)

        form = QtWidgets.QFormLayout()
        form.setLabelAlignment(QtCore.Qt.AlignRight)

        self.sp_def = QtWidgets.QDoubleSpinBox()
        self.sp_def.setRange(0.02, 10.0)
        self.sp_def.setSingleStep(0.1)
        self.sp_def.setDecimals(2)
        self.sp_def.setValue(float(self._opts["deflection"]))
        self.sp_def.setSuffix(" mm")
        self.sp_def.setToolTip("三角面细分精度。数值越小越贴合曲面，文件也越大。\n建筑直线构件 0.5 足够。")
        form.addRow("细分精度", self.sp_def)

        self.cb_unit = QtWidgets.QComboBox()
        self.cb_unit.addItem("毫米 mm（x1）", 1.0)
        self.cb_unit.addItem("厘米 cm（x0.1）", 0.1)
        self.cb_unit.addItem("米 m（x0.001）", 0.001)
        idx = 0
        for i in range(self.cb_unit.count()):
            if abs(self.cb_unit.itemData(i) - float(self._opts["scale"])) < 1e-9:
                idx = i
        self.cb_unit.setCurrentIndex(idx)
        form.addRow("单位缩放", self.cb_unit)

        self.chk_vis = QtWidgets.QCheckBox("只导出可见对象")
        self.chk_vis.setChecked(bool(self._opts["visible_only"]))
        form.addRow("", self.chk_vis)

        self.chk_dedupe = QtWidgets.QCheckBox("顶点去重（按 3 位小数合并）")
        self.chk_dedupe.setChecked(bool(self._opts["dedupe"]))
        form.addRow("", self.chk_dedupe)

        self.chk_ovr = QtWidgets.QCheckBox("按组覆盖材质名（如楼梯桁架独立成材质）")
        self.chk_ovr.setChecked(bool(self._opts["use_group_override"]))
        form.addRow("", self.chk_ovr)

        self.chk_sort = QtWidgets.QCheckBox("按（组, 标签）排序输出，便于阅读")
        self.chk_sort.setChecked(bool(self._opts["sort"]))
        form.addRow("", self.chk_sort)

        self.chk_mirror = QtWidgets.QCheckBox("镜像件连带导出原始件")
        self.chk_mirror.setChecked(bool(self._opts.get("include_mirror_source", True)))
        self.chk_mirror.setToolTip(
            "镜像件的形体是原始件的副本，原始件常常不在任何组里。\n"
            "勾选后按组/按选择导出时会把原始件一并带上，避免只导出半边。")
        form.addRow("", self.chk_mirror)

        lay.addLayout(form)

        line = QtWidgets.QFrame()
        line.setFrameShape(QtWidgets.QFrame.HLine)
        line.setFrameShadow(QtWidgets.QFrame.Sunken)
        lay.addWidget(line)

        self.chk_ask = QtWidgets.QCheckBox("下次导出不再询问，直接按此设置执行")
        self.chk_ask.setChecked(not bool(self._opts.get("ask", True)))
        lay.addWidget(self.chk_ask)

        btns = QtWidgets.QDialogButtonBox()
        self.btn_ok = btns.addButton("导出", QtWidgets.QDialogButtonBox.AcceptRole)
        btns.addButton("取消", QtWidgets.QDialogButtonBox.RejectRole)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def options(self):
        o = dict(self._opts)
        o["deflection"] = float(self.sp_def.value())
        o["scale"] = float(self.cb_unit.itemData(self.cb_unit.currentIndex()))
        o["visible_only"] = self.chk_vis.isChecked()
        o["dedupe"] = self.chk_dedupe.isChecked()
        o["use_group_override"] = self.chk_ovr.isChecked()
        o["include_mirror_source"] = self.chk_mirror.isChecked()
        o["sort"] = self.chk_sort.isChecked()
        o["ask"] = not self.chk_ask.isChecked()
        o["report"] = True
        return o


class ResultDialog(QtWidgets.QDialog):
    """导出结果统计"""

    def __init__(self, st, parent=None):
        super().__init__(parent)
        self.st = st
        self.setWindowTitle("%s — 导出完成" % ADDON)
        self.setMinimumSize(620, 420)

        lay = QtWidgets.QVBoxLayout(self)

        title = QtWidgets.QLabel("<b>导出完成</b>　%.2f 秒" % st["seconds"])
        lay.addWidget(title)

        info = QtWidgets.QLabel(
            "对象 %d 个　顶点 %s　三角面 %s　材质 %d 种<br>"
            "OBJ %.1f MB　MTL %.1f KB<br><span style='color:#555'>%s</span>"
            % (st["objects"], "{:,}".format(st["vertices"]), "{:,}".format(st["faces"]),
               len(st["materials"]), st["obj_mb"], st["mtl_kb"], st["obj"]))
        info.setWordWrap(True)
        lay.addWidget(info)

        added = st.get("added_sources") or []
        if added:
            lb = QtWidgets.QLabel("连带导出镜像原始件 %d 个：%s"
                                  % (len(added), "、".join(added)))
            lb.setWordWrap(True)
            lb.setStyleSheet("color:#1a5a8a;")
            lay.addWidget(lb)

        missing = st.get("missing_sources") or []
        if missing:
            lb = QtWidgets.QLabel("⚠ %d 个镜像原始件未导出，模型会缺这一半：%s"
                                  % (len(missing), "、".join(s for s, _m in missing)))
            lb.setWordWrap(True)
            lb.setStyleSheet("color:#a33;")
            lay.addWidget(lb)

        tb = QtWidgets.QTableWidget(len(st["materials"]), 5)
        tb.setHorizontalHeaderLabels(["材质名", "说明", "对象", "顶点", "面"])
        tb.verticalHeader().setVisible(False)
        tb.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        tb.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        for r, (name, cn, no, gv, gf) in enumerate(st["materials"]):
            vals = [name, cn or "", str(no), "{:,}".format(gv), "{:,}".format(gf)]
            for c, v in enumerate(vals):
                it = QtWidgets.QTableWidgetItem(v)
                if c >= 2:
                    it.setTextAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
                tb.setItem(r, c, it)
        tb.resizeColumnsToContents()
        hd = tb.horizontalHeader()
        hd.setStretchLastSection(False)
        hd.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        lay.addWidget(tb, 1)

        if st["skipped"]:
            sk = QtWidgets.QLabel("跳过 %d 个对象（无几何/无面）：%s"
                                  % (len(st["skipped"]),
                                     ", ".join(n for n, _ in st["skipped"][:12])))
            sk.setWordWrap(True)
            sk.setStyleSheet("color:#a55;")
            lay.addWidget(sk)

        btns = QtWidgets.QDialogButtonBox()
        b_open = btns.addButton("打开所在目录", QtWidgets.QDialogButtonBox.ActionRole)
        b_close = btns.addButton("关闭", QtWidgets.QDialogButtonBox.AcceptRole)
        b_open.clicked.connect(self._open_dir)
        b_close.clicked.connect(self.accept)
        lay.addWidget(btns)

    def _open_dir(self):
        try:
            os.startfile(os.path.dirname(self.st["obj"]))
        except Exception:
            pass


class MaterialTableDialog(QtWidgets.QDialog):
    """材质表查看 / 改名"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("%s — 材质表" % ADDON)
        self.setMinimumSize(680, 480)
        self.table = core.load_table()

        lay = QtWidgets.QVBoxLayout(self)
        tip = QtWidgets.QLabel(
            "颜色取自对象的 ShapeColor（3 位小数）。改「材质名」「说明」后保存，"
            "写入用户表，下次导出即生效。<br>"
            "启用列的勾选只影响下面的「按组覆盖」条目。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#555;")
        lay.addWidget(tip)

        self.tb = QtWidgets.QTableWidget(0, 5)
        self.tb.setHorizontalHeaderLabels(["色块", "材质名", "说明", "来源", "启用"])
        self.tb.verticalHeader().setVisible(False)
        hd = self.tb.horizontalHeader()
        hd.setStretchLastSection(False)
        hd.setSectionResizeMode(2, QtWidgets.QHeaderView.Stretch)
        lay.addWidget(self.tb, 1)

        self._rows = []
        for m in self.table["materials"]:
            self._add_row(m["rgb"], m.get("name", ""), m.get("cn", ""), "颜色", None)
        for ov in self.table["group_overrides"]:
            self._add_row(ov["rgb"], ov.get("name", ""), ov.get("cn", ""),
                          "组:" + ov.get("group", ""), bool(ov.get("enabled", True)))

        btns = QtWidgets.QDialogButtonBox()
        b_save = btns.addButton("保存", QtWidgets.QDialogButtonBox.AcceptRole)
        b_reset = btns.addButton("恢复默认", QtWidgets.QDialogButtonBox.ResetRole)
        btns.addButton("关闭", QtWidgets.QDialogButtonBox.RejectRole)
        b_save.clicked.connect(self._save)
        b_reset.clicked.connect(self._reset)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _add_row(self, rgb, name, cn, source, enabled):
        r = self.tb.rowCount()
        self.tb.insertRow(r)
        sw = QtWidgets.QLabel()
        sw.setFixedSize(36, 18)
        sw.setStyleSheet("background:%s; border:1px solid #888;" % core.rgb_to_hex(rgb))
        self.tb.setCellWidget(r, 0, sw)
        self.tb.setItem(r, 1, QtWidgets.QTableWidgetItem(name))
        self.tb.setItem(r, 2, QtWidgets.QTableWidgetItem(cn or ""))
        src = QtWidgets.QTableWidgetItem(source)
        src.setFlags(QtCore.Qt.ItemIsEnabled)
        self.tb.setItem(r, 3, src)
        if enabled is None:
            chk = QtWidgets.QTableWidgetItem("")
            chk.setFlags(QtCore.Qt.ItemIsEnabled)
            self.tb.setItem(r, 4, chk)
        else:
            it = QtWidgets.QTableWidgetItem()
            it.setFlags(QtCore.Qt.ItemIsUserCheckable | QtCore.Qt.ItemIsEnabled)
            it.setCheckState(QtCore.Qt.Checked if enabled else QtCore.Qt.Unchecked)
            self.tb.setItem(r, 4, it)
        self._rows.append(rgb)
        self.tb.resizeColumnsToContents()

    def _collect(self):
        mats = []
        for r, rgb in enumerate(self._rows):
            name = (self.tb.item(r, 1).text() or "Mat").strip()
            cn = (self.tb.item(r, 2).text() or "").strip()
            src = self.tb.item(r, 3).text()
            if src == "颜色":
                mats.append({"rgb": list(rgb), "name": name, "cn": cn})
        ovs = []
        for r, rgb in enumerate(self._rows):
            src = self.tb.item(r, 3).text()
            if not src.startswith("组:"):
                continue
            it = self.tb.item(r, 4)
            ovs.append({
                "group": src[2:],
                "rgb": list(rgb),
                "name": (self.tb.item(r, 1).text() or "").strip(),
                "cn": (self.tb.item(r, 2).text() or "").strip(),
                "enabled": it.checkState() == QtCore.Qt.Checked,
            })
        return {"materials": mats, "group_overrides": ovs}

    def _save(self):
        data = self._collect()
        try:
            core.save_user_table(data)
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, ADDON, "保存失败：\n%s" % e)
            return
        QtWidgets.QMessageBox.information(self, ADDON, "已保存到：\n%s" % core.user_table_path())

    def _reset(self):
        p = core.user_table_path()
        if os.path.exists(p):
            os.remove(p)
        self.table = core.load_table()
        self.tb.setRowCount(0)
        self._rows = []
        for m in self.table["materials"]:
            self._add_row(m["rgb"], m.get("name", ""), m.get("cn", ""), "颜色", None)
        for ov in self.table["group_overrides"]:
            self._add_row(ov["rgb"], ov.get("name", ""), ov.get("cn", ""),
                          "组:" + ov.get("group", ""), bool(ov.get("enabled", True)))
        QtWidgets.QMessageBox.information(self, ADDON, "已恢复默认材质表。")
