# -*- coding: utf-8 -*-
"""
ArchAssistant 建筑助手 —— GUI 初始化入口

【FreeCAD 加载机制 —— 踩过的坑，务必别改回去】
FreeCAD 的 RunInitGuiPy 用 exec(code) 执行本文件 **且不传 globals**：
  · 本文件里定义的函数，其 __globals__ 指向 FreeCADInit.py 的模块字典，
    因此 **函数体内无法访问本文件的模块级名字**（会 NameError）；
  · 而 NameError 若被内层 try/except 吞掉，就是「静默不注册工作台」，
    FreeCAD 日志里只会显示 "... done"，看不出任何异常。
  · __file__ 也未定义 → 目录必须自己推导。

结论：**本文件不允许定义任何普通函数**，全部逻辑走模块级顺序执行，
与官方 Mod/BIM/InitGui.py 同构（官方那份也没有函数）。
"""

import os
import sys
import traceback

# ── 推导插件目录（模块级内联，不用函数）──────────────────────────────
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
            _c = os.path.join(_p, "ArchAssistant")
            if os.path.isfile(os.path.join(_c, "ArchAssistant.py")):
                _HERE = _c
                break
        except Exception:
            continue

if not _HERE:
    try:
        import FreeCAD as _F
        for _root in (os.path.join(_F.getUserAppDataDir(), "Mod"),
                      os.path.join(_F.getResourceDir(), "Mod"),
                      os.path.join(_F.getHomePath(), "Mod")):
            if not os.path.isdir(_root):
                continue
            for _n in os.listdir(_root):
                _c = os.path.join(_root, _n)
                if os.path.isfile(os.path.join(_c, "ArchAssistant.py")):
                    _HERE = _c
                    break
            if _HERE:
                break
    except Exception:
        _HERE = None

if not _HERE:
    _HERE = os.getcwd()

if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

_LOG = os.path.join(_HERE, "load_log.txt")

try:
    with open(_LOG, "a", encoding="utf-8") as _f2:
        _f2.write("[建筑助手] InitGui.py 开始执行, _HERE=%s\n" % _HERE)
except Exception:
    pass

# ── 注册命令 + 工作台（模块级顺序执行）──────────────────────────────
try:
    import FreeCAD as App
    import FreeCADGui as Gui

    if not hasattr(Gui, "Workbench"):
        # 无头环境（freecadcmd）：不注册工作台
        try:
            with open(_LOG, "a", encoding="utf-8") as _f2:
                _f2.write("[建筑助手] 无 GUI 模式，跳过工作台注册\n")
        except Exception:
            pass
    else:
        import ArchAssistant

        ArchAssistant.register()

        # Boss 2026-12-08 决定：取消独立「建筑助手」工作台，
        # 插件只作为命令集嵌入官方 BIM 工作台。
        try:
            with open(_LOG, "a", encoding="utf-8") as _f2:
                _f2.write("[建筑助手] 注册完成, listWorkbenches=%s\n"
                          % [str(w) for w in Gui.listWorkbenches()])
        except Exception:
            pass

        # 线脚命令注入官方 BIM 工作台（类级补丁，幂等；失败不影响本工作台）
        try:
            import ArchAssistantBimIntegration as _BimInject
            from PySide import QtCore as _QtCore
            _QtCore.QTimer.singleShot(0, _BimInject.install)
            _QtCore.QTimer.singleShot(3000, _BimInject.install)
        except Exception:
            try:
                with open(_LOG, "a", encoding="utf-8") as _f2:
                    _f2.write("[建筑助手] BIM 注入调度失败:\n" + traceback.format_exc())
            except Exception:
                pass

        App.Console.PrintMessage(
            "[建筑助手] 插件已加载 —— 请在 BIM 工作台菜单「线脚」中使用\n")
except Exception:
    try:
        with open(_LOG, "a", encoding="utf-8") as _f2:
            _f2.write("[建筑助手] 注册失败:\n" + traceback.format_exc())
    except Exception:
        pass
    try:
        import FreeCAD as App
        App.Console.PrintError("[建筑助手] 注册失败:\n" + traceback.format_exc())
    except Exception:
        pass


# ── 兼容入口：函数体必须完全自包含（不得引用本文件模块级名字）───────
def Initialize():
    try:
        import FreeCAD as App
        import FreeCADGui as Gui
        if not hasattr(Gui, "Workbench"):
            return False
        import ArchAssistant
        ArchAssistant.register()
        import ArchAssistantBimIntegration
        ArchAssistantBimIntegration.install()
        return True
    except Exception:
        return False


def Close():
    pass
