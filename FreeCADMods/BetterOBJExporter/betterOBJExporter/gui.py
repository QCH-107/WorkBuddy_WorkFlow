# -*- coding: utf-8 -*-
"""betterOBJExporter 的 GUI 部分：命令、工作台、菜单。

这里是普通模块（不是 exec 出来的 InitGui.py），所以可以正常定义类与方法。
InitGui.py 只负责 import 本模块并调用 register()。
"""

import os

import FreeCAD
import FreeCADGui

ADDON = "betterOBJExporter"
PKG_DIR = os.path.dirname(os.path.abspath(__file__))
ADDON_DIR = os.path.dirname(PKG_DIR)
ICON_DIR = os.path.join(ADDON_DIR, "Resources", "icons")
ICON = os.path.join(ICON_DIR, "betterOBJExporter.svg")

# FreeCADGui 里的 Workbench 基类
_Workbench = getattr(FreeCADGui, "Workbench", object)


def icon():
    return ICON if os.path.exists(ICON) else "Std_Export"


class CmdExportWithMaterials:
    """导出带材质 OBJ：选中对象（未选则整份文档）→ 存盘 → 选项 → 导出"""

    def GetResources(self):
        return {
            "MenuText": "导出带材质 OBJ…",
            "ToolTip": "逐个对象、按颜色赋材质导出 OBJ + MTL\n未选中对象时导出整份文档",
            "Pixmap": icon(),
        }

    def IsActive(self):
        return FreeCAD.ActiveDocument is not None

    def Activated(self):
        from PySide import QtWidgets

        import betterOBJExporter as core

        doc = FreeCAD.ActiveDocument
        if doc is None:
            return
        sel = list(FreeCADGui.Selection.getSelection())
        objs = sel if sel else list(doc.Objects)

        ddir = os.path.dirname(doc.FileName) if doc.FileName else os.path.expanduser("~")
        default = os.path.join(ddir, (doc.Label or "model") + ".obj")
        path, _f = QtWidgets.QFileDialog.getSaveFileName(
            QtWidgets.QApplication.activeWindow(),
            "%s — 导出 OBJ" % ADDON,
            default,
            "Wavefront OBJ (*.obj)",
            options=QtWidgets.QFileDialog.DontUseNativeDialog,
        )
        if not path:
            return
        if not path.lower().endswith(".obj"):
            path += ".obj"

        # 直接复用 FreeCAD 导出类型入口那套逻辑（选项面板 -> 导出 -> 统计）
        core.export(objs, path)


class CmdMaterialTable:
    def GetResources(self):
        return {
            "MenuText": "材质表…",
            "ToolTip": "查看 / 修改 颜色 → 材质名 的对应关系与按组覆盖",
            "Pixmap": icon(),
        }

    def IsActive(self):
        return True

    def Activated(self):
        from .ui import MaterialTableDialog

        MaterialTableDialog().exec_()


class CmdResetOptions:
    def GetResources(self):
        return {
            "MenuText": "恢复默认导出选项",
            "ToolTip": "清除记住的导出参数（细分精度、单位、可见性等）",
            "Pixmap": icon(),
        }

    def IsActive(self):
        return True

    def Activated(self):
        from PySide import QtWidgets

        import betterOBJExporter as core

        core.save_options(dict(core.DEFAULT_OPTIONS))
        QtWidgets.QMessageBox.information(None, ADDON, "导出选项已恢复默认。")


class BetterOBJExporterWorkbench(_Workbench):
    MenuText = "betterOBJExporter"
    ToolTip = "按颜色赋材质、逐个对象导出 OBJ + MTL"
    Icon = ICON if os.path.exists(ICON) else "Std_Export"

    def Initialize(self):
        cmds = ["betterOBJ_Export", "betterOBJ_Materials", "betterOBJ_ResetOptions"]
        self.appendToolbar("betterOBJExporter", cmds)
        self.appendMenu("betterOBJExporter", cmds)

    def Activated(self):
        pass

    def Deactivated(self):
        pass

    def ContextMenu(self, recipient):
        pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"


_REGISTERED = False


def _add_workbench():
    try:
        FreeCADGui.addWorkbench(BetterOBJExporterWorkbench())
        FreeCAD.Console.PrintLog("[betterOBJExporter] 工作台已注册\n")
    except Exception as e:  # pragma: no cover
        FreeCAD.Console.PrintWarning("[betterOBJExporter] 工作台注册失败: %s\n" % e)


def register():
    """由 InitGui.py 调用。可重复调用（幂等）。"""
    global _REGISTERED
    if _REGISTERED:
        return
    FreeCADGui.addCommand("betterOBJ_Export", CmdExportWithMaterials())
    FreeCADGui.addCommand("betterOBJ_Materials", CmdMaterialTable())
    FreeCADGui.addCommand("betterOBJ_ResetOptions", CmdResetOptions())
    _REGISTERED = True
    FreeCAD.Console.PrintLog("[betterOBJExporter] 命令已注册\n")

    # 工作台要等 GUI 初始化收尾之后再挂，否则启动期注册会被丢掉
    try:
        from PySide import QtCore

        QtCore.QTimer.singleShot(0, _add_workbench)
    except Exception:
        _add_workbench()
