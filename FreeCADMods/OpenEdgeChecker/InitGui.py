# -*- coding: utf-8 -*-
"""OpenEdgeChecker —— GUI 初始化入口。

【与 ArchAssistant 同构的踩坑约定，勿改】
FreeCAD 的 RunInitGuiPy 用 exec(code) 执行本文件且不传 globals：
  · 本文件内定义的函数，其 __globals__ 指向 FreeCADInit 的字典，
    函数体里访问本文件的模块级名字会 NameError；
  · __file__ 也可能未定义。
结论：本文件只做模块级顺序执行，逻辑全部落在 OpenEdgeCheckerCommands 里。
"""

import os
import sys
import traceback

# ── 推导插件目录（模块级内联）────────────────────────────────────
_HERE = None
try:
    _f = globals().get("__file__")
    if _f:
        _HERE = os.path.dirname(os.path.abspath(_f))
except Exception:
    _HERE = None

if not _HERE:
    for _p in list(sys.path):
        try:
            _c = os.path.join(_p, "OpenEdgeChecker")
            if os.path.isfile(os.path.join(_c, "OpenEdgeCheckerCommands.py")):
                _HERE = _c
                break
        except Exception:
            continue

if not _HERE:
    try:
        import FreeCAD as _F
        for _root in (os.path.join(_F.getUserAppDataDir(), "Mod"),
                      os.path.join(_F.getResourceDir(), "Mod")):
            if not os.path.isdir(_root):
                continue
            _c = os.path.join(_root, "OpenEdgeChecker")
            if os.path.isfile(os.path.join(_c, "OpenEdgeCheckerCommands.py")):
                _HERE = _c
                break
    except Exception:
        _HERE = None

if not _HERE:
    _HERE = os.getcwd()

if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

_LOG = os.path.join(_HERE, "load_log.txt")

try:
    with open(_LOG, "a", encoding="utf-8") as _lf:
        _lf.write("[开放端点检查] InitGui.py 开始执行, _HERE=%s\n" % _HERE)
except Exception:
    pass

# ── 注册（模块级顺序执行）──────────────────────────────────────
try:
    import FreeCAD as App
    import FreeCADGui as Gui

    if not hasattr(Gui, "Workbench"):
        try:
            with open(_LOG, "a", encoding="utf-8") as _lf:
                _lf.write("[开放端点检查] 无 GUI 模式，跳过命令注册\n")
        except Exception:
            pass
    else:
        import OpenEdgeCheckerCommands as _OEC

        _OEC.install()

        # 菜单可能在 InitGui 之后才建好，补一次（幂等）
        try:
            from PySide import QtCore as _QtCore
            _QtCore.QTimer.singleShot(1500, _OEC.add_tools_menu)
        except Exception:
            pass

        App.Console.PrintMessage(
            "[开放端点检查] 已加载 —— Sketcher/PartDesign 工具条按钮、"
            "菜单 Sketch → 检查开放端点、快捷键 Ctrl+Shift+O\n")
except Exception:
    try:
        with open(_LOG, "a", encoding="utf-8") as _lf:
            _lf.write("[开放端点检查] 注册失败:\n" + traceback.format_exc())
    except Exception:
        pass
    try:
        import FreeCAD as App
        App.Console.PrintError("[开放端点检查] 注册失败，详见 load_log.txt\n")
    except Exception:
        pass


# ── 兼容入口：函数体必须完全自包含 ─────────────────────────────
def Initialize():
    try:
        import FreeCADGui as Gui
        if not hasattr(Gui, "Workbench"):
            return False
        import OpenEdgeCheckerCommands
        OpenEdgeCheckerCommands.install()
        return True
    except Exception:
        return False


def Close():
    pass
