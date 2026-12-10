# -*- coding: utf-8 -*-
"""OpenEdgeChecker —— 命令注册与 UI 注入。

注入策略（按可靠性排序，全部幂等 + 全 try 包裹）：
  1. Gui.addCommand            —— 命令本体，必然注册成功；
  2. 全局 Tools 菜单项          —— Qt 层挂一个 action，任何工作台都够得着；
  3. WorkbenchManipulator      —— 让按钮出现在 Sketcher 工具条上（C++ 工作台只能这样挂）；
  4. 当前活动工作台立即注入      —— 若 appendToolbar 可用，则不重启就让按钮出现。
"""

import os

import FreeCAD
import FreeCADGui

_HERE = os.path.dirname(os.path.abspath(__file__))
ICON = os.path.join(_HERE, "Resources", "icons", "OpenEdgeChecker.svg")

CMD_NAME = "OpenEdgeChecker_Check"
_TARGET_WBS = ("SketcherWorkbench", "PartDesignWorkbench")
_TOOLBAR = "Sketcher"
_MY_TOOLBAR = "开放端点检查"
_INJECTED = set()      # 已注入过的工作台类名，避免重复建工具条


def _log(msg):
    try:
        with open(os.path.join(_HERE, "load_log.txt"), "a", encoding="utf-8") as f:
            f.write("[开放端点检查] %s\n" % msg)
    except Exception:
        pass


# ────────────────────────────────────────────────────────────── 命令
class CheckOpenEdgesCommand(object):
    def GetResources(self):
        pix = ICON if os.path.isfile(ICON) else ""
        return {
            "Pixmap": pix,
            "MenuText": "检查开放端点",
            "ToolTip": "检查当前草图的未闭合端点，并在视口用红球标出（Ctrl+Shift+O）",
            "Accel": "Ctrl+Shift+O",
        }

    def IsActive(self):
        try:
            return FreeCADGui.ActiveDocument is not None
        except Exception:
            return False

    def Activated(self):
        import OpenEdgeCheckerPanel as P
        try:
            panel = P.OpenEdgePanel()
            FreeCADGui.Control.showDialog(panel)
            if panel.sketch is None:
                FreeCAD.Console.PrintMessage(
                    "[开放端点检查] 未检测到草图：请先选中一个草图，或进入草图编辑再点此命令。\n")
        except Exception:
            import traceback
            _log("Activated 异常:\n" + traceback.format_exc())
            FreeCAD.Console.PrintError("[开放端点检查] 打开面板失败，详见 load_log.txt\n")


# ────────────────────────────────────────────────────────────── 工具条注入
class SketcherToolbarManipulator(object):
    """给 C++ 工作台（Sketcher / PartDesign）追加工具条按钮。

    实测协议：modifyToolBars 返回 [{"append": 命令名, "toolBar": 工具条名}]，
    键名是 toolBar（驼峰 T），不是 toolbar。
    """

    def modifyToolBars(self):
        # 工具条改由 install() 时新建的「开放端点检查」专用条承担，
        # 这里不再往 Sketcher 等 C++ 工具条里塞按钮（名字易变、可能不存在）。
        return []

    def modifyMenuBar(self):
        """每次工作台激活都把入口补进 Tools 菜单，并补建专用工具条。

        Tools 是全局菜单，工作台切换时会被 FreeCAD 整条重建，
        所以一次性 Qt 插入留不住，必须走操纵器。
        """
        try:
            inject_active()
        except Exception:
            pass
        return [{"insert": "Tools", "menuItem": CMD_NAME, "after": ""}]


def inject_active():
    """让按钮立刻出现在当前活动工作台上（不重启 FreeCAD）。

    做法：给活动工作台**新建**一条「开放端点检查」工具条，
    不依赖 Sketcher/PartDesign 等既有工具条是否叫得准；
    BIM、Draft 这类 Python 工作台同样有 appendToolbar，一并生效。
    """
    try:
        wb = FreeCADGui.activeWorkbench()
        if wb is None:
            return False
        cls_name = wb.__class__.__name__
        if cls_name in _INJECTED:
            return True
        if not hasattr(wb, "appendToolbar"):
            return False
        wb.appendToolbar(_MY_TOOLBAR, [CMD_NAME])
        _INJECTED.add(cls_name)
        _log("appendToolbar('%s') 成功 -> %s" % (_MY_TOOLBAR, cls_name))
        return True
    except Exception as exc:
        _log("appendToolbar 失败: %s" % exc)
        return False


# ────────────────────────────────────────────────────────────── Tools 菜单
def _qa_action_class():
    """PySide6 里 QAction 在 QtGui；PySide2 在 QtWidgets。"""
    try:
        from PySide import QtGui
        if hasattr(QtGui, "QAction"):
            return QtGui.QAction
    except Exception:
        pass
    from PySide import QtWidgets
    return QtWidgets.QAction


_KEEP = []      # 持有 Qt 对象引用，防 PySide 把 QMenu 包装回收掉


# ────────────────────────────────────────────────────────────── 常驻工具条
BAR_NAME = "OpenEdgeCheckerBar"


def ensure_main_toolbar():
    """在主窗口建一条**常驻**工具条。

    为什么不塞进 Sketcher 工具条：SketcherWorkbench 是 C++ 工作台，
    其 Python 包装对象没有 appendToolbar/appendMenu（BIM 那种纯 Python
    工作台才有），因此工具条只能自建于主窗口——好处是切工作台也不被重建。
    """
    try:
        from PySide import QtCore, QtGui, QtWidgets
        qaction = _qa_action_class()
        mw = FreeCADGui.getMainWindow()
        if mw is None:
            return False

        tb = mw.findChild(QtWidgets.QToolBar, BAR_NAME)
        if tb is None:
            tb = QtWidgets.QToolBar("开放端点检查", mw)
            tb.setObjectName(BAR_NAME)
            tb.setToolTip("草图开放端点检查（Ctrl+Shift+O）")
            try:
                tb.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
                tb.setIconSize(QtCore.QSize(24, 24))
                tb.setFloatable(False)
                # 不让它被拉成占满整行的空条
                tb.setSizePolicy(QtWidgets.QSizePolicy.Maximum,
                                 QtWidgets.QSizePolicy.Fixed)
            except Exception:
                pass
            # 紧贴 Sketcher 工具条放，借用同一行，不会独占一整条空行
            anchor = mw.findChild(QtWidgets.QToolBar, "Sketcher")
            if anchor is not None:
                mw.insertToolBar(anchor, tb)
            else:
                mw.addToolBar(QtCore.Qt.TopToolBarArea, tb)
            _KEEP.append(tb)
            _log("已创建常驻工具条（anchor=%s）" % (anchor.objectName() if anchor else "无"))

        if any(a.objectName() == "OpenEdgeCheckerBarAction" for a in tb.actions()):
            return True

        act = qaction("检查开放端点", tb)
        act.setObjectName("OpenEdgeCheckerBarAction")
        if os.path.isfile(ICON):
            act.setIcon(QtGui.QIcon(ICON))
        act.setToolTip("检查当前草图的未闭合端点并在视口标出（Ctrl+Shift+O）")
        act.triggered.connect(lambda *_: FreeCADGui.runCommand(CMD_NAME))
        tb.addAction(act)
        _KEEP.append(act)
        tb.show()
        # 收窄到内容宽度：QMainWindow 会把某行最后一条工具条拉满，看起来像空条
        try:
            tb.setMaximumWidth(max(tb.sizeHint().width() + 10, 80))
            tb.updateGeometry()
        except Exception:
            pass
        _log("工具条按钮已加")
        return True
    except Exception as exc:
        _log("ensure_main_toolbar 失败: %s" % exc)
        return False


def add_tools_menu():
    """在全局 Tools 菜单挂一项（任何工作台都可用）。"""
    try:
        from PySide import QtWidgets
        qaction = _qa_action_class()
        mw = FreeCADGui.getMainWindow()
        if mw is None:
            return False
        mbar = mw.menuBar()
        if mbar is None:
            return False
        _KEEP.append(mbar)

        target = None
        for act in mbar.actions():
            try:
                m = act.menu()
            except Exception:
                continue          # 某些包装已被回收，跳过
            if m is None:
                continue
            txt = (act.text() or "").replace("&", "").strip().lower()
            if txt == "tools":
                target = m
                _KEEP.append(m)
                break
        if target is None:
            return False

        # 自愈：先清掉历史残留。FreeCAD 切工作台时会整条重建 Tools，
        # 旧 action 可能变成「挂在菜单下但不在 actions() 里」的孤儿，
        # 只用 findChild 判断会误以为已添加，导致按钮永远不出现。
        try:
            for old in target.findChildren(qaction):
                if old.objectName() == "OpenEdgeCheckerToolsAction":
                    target.removeAction(old)
                    old.deleteLater()
        except Exception:
            pass

        act = qaction("检查草图开放端点", target)
        act.setObjectName("OpenEdgeCheckerToolsAction")
        act.setToolTip("检查当前草图的未闭合端点并在视口标出")
        act.triggered.connect(lambda *_: FreeCADGui.runCommand(CMD_NAME))
        target.addAction(act)
        _KEEP.append(act)
        _log("Tools 菜单项已添加（在 actions() 中：%s）" % (act in target.actions()))
        return True
    except Exception as exc:
        _log("add_tools_menu 失败: %s" % exc)
        return False


# ────────────────────────────────────────────────────────────── 守卫定时器
_WATCH = {"timer": None, "n": 0}


def ensure_entries():
    """保证工具条按钮与 Tools 菜单项都在——切工作台会重建菜单，靠这里补回。"""
    try:
        ensure_main_toolbar()
    except Exception:
        pass
    try:
        add_tools_menu()
    except Exception:
        pass


def start_watchdog(interval_ms=2000):
    """2 秒一次轻量巡检：只在入口缺失时补，存在时几乎零开销。"""
    try:
        from PySide import QtCore
        t = _WATCH.get("timer")
        if t is not None:
            try:
                if t.isActive():
                    return True
            except Exception:
                pass
        t = QtCore.QTimer(FreeCADGui.getMainWindow())
        t.setInterval(int(interval_ms))
        t.timeout.connect(ensure_entries)
        t.start()
        _WATCH["timer"] = t
        _log("入口守卫定时器已启动（%d ms）" % interval_ms)
        return True
    except Exception as exc:
        _log("start_watchdog 失败: %s" % exc)
        return False


# ────────────────────────────────────────────────────────────── 安装
def install():
    ok = False
    try:
        FreeCADGui.addCommand(CMD_NAME, CheckOpenEdgesCommand())
        ok = True
    except Exception as exc:
        _log("addCommand 失败: %s" % exc)

    # 官方操纵器（对 C++ 工作台是唯一官方入口，能生效就生效）
    try:
        if not getattr(FreeCADGui, "_oec_manipulator", None):
            FreeCADGui._oec_manipulator = SketcherToolbarManipulator()
        FreeCADGui.addWorkbenchManipulator(FreeCADGui._oec_manipulator)
        _log("addWorkbenchManipulator 已注册")
    except Exception as exc:
        _log("addWorkbenchManipulator 失败: %s" % exc)

    ensure_main_toolbar()
    add_tools_menu()
    start_watchdog()
    return ok
