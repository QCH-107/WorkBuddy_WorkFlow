# -*- coding: utf-8 -*-
"""把建筑助手全部命令嵌入官方 BIM 工作台（2026-12-08 Boss 决策）。

不再注册独立「建筑助手」工作台。所有命令（墙/窗/材质/导出/线脚/栏杆）
以菜单形式挂进 BIM 工作台；线脚与栏杆各有独立菜单与工具条。

实测（FreeCAD 1.1.4）：
  · Gui.listWorkbenches()["BIMWorkbench"] 可能是类，也可能是实例；
  · 必须补丁 **类** 的 createTools：补丁实例会导致 self 丢失（Workbench failure）；
  · 若 BIM 在插件加载前已初始化，还要对已初始化实例直接追加菜单/工具条。
"""

import os
import traceback

import FreeCAD as App
import FreeCADGui as Gui

_MOLDING_COMMANDS = ["AA_MoldingWizard", "AA_MoldingOneClick"]
_RAILING_COMMANDS = ["AA_RailingWizard", "AA_RailingOneClick"]
_ORIG_CREATE_TOOLS = None
_HERE = os.path.dirname(os.path.abspath(__file__))
_LOG = os.path.join(_HERE, "load_log.txt")


def _log(msg):
    try:
        with open(_LOG, "a", encoding="utf-8") as f:
            f.write("[BIM注入] %s\n" % msg)
    except Exception:
        pass


def _all_commands():
    """插件全部命令（来自 ArchAssistant.COMMANDS）。

    线脚 / 栏杆两组命令有各自的专属菜单，这里从「建筑助手」主菜单里剔除，
    避免同一个命令在一个菜单里出现两次。
    """
    try:
        import ArchAssistant
        skip = set(_MOLDING_COMMANDS) | set(_RAILING_COMMANDS)
        cmds = [c for c in ArchAssistant.COMMANDS.keys() if c not in skip]
        return cmds + list(_MOLDING_COMMANDS) + list(_RAILING_COMMANDS)
    except Exception:
        return list(_MOLDING_COMMANDS) + list(_RAILING_COMMANDS)


def _add_menus(inst, tag):
    allc = _all_commands()
    try:
        inst.appendMenu("建筑助手", allc)
        _log("%s: 建筑助手菜单 %d 项" % (tag, len(allc)))
    except Exception as exc:
        _log("%s appendMenu 建筑助手失败: %s" % (tag, exc))
    try:
        inst.appendMenu("线脚", _MOLDING_COMMANDS)
        inst.appendToolbar("线脚", _MOLDING_COMMANDS)
        _log("%s: 线脚菜单/工具条已加" % tag)
    except Exception as exc:
        _log("%s 线脚菜单失败: %s" % (tag, exc))
    try:
        inst.appendMenu("栏杆", _RAILING_COMMANDS)
        inst.appendToolbar("栏杆", _RAILING_COMMANDS)
        _log("%s: 栏杆菜单/工具条已加" % tag)
    except Exception as exc:
        _log("%s 栏杆菜单失败: %s" % (tag, exc))


def _inject_instance(inst, tag="实例"):
    """对已经初始化的 BIM 工作台实例直接加菜单/工具条。"""
    if inst is None or getattr(inst, "_aa_molding_instance_injected", False):
        return False
    if not hasattr(inst, "bimtools"):
        return False
    try:
        inst._aa_molding_instance_injected = True
        _add_menus(inst, tag)
        return True
    except Exception:
        _log("实例注入异常: " + traceback.format_exc())
        return False


def _aa_molding_create_tools(self):
    """官方 createTools 的类级包装：在官方建菜单时追加插件菜单。"""
    _ORIG_CREATE_TOOLS(self)
    self._aa_molding_instance_injected = True
    _add_menus(self, "createTools")


def install():
    """幂等安装；返回 True 表示已注入。"""
    global _ORIG_CREATE_TOOLS
    try:
        obj = Gui.listWorkbenches().get("BIMWorkbench")
        if obj is None:
            _log("BIMWorkbench 尚未出现")
            return False
        cls = obj if isinstance(obj, type) else obj.__class__
        if not getattr(cls, "_aa_molding_injected", False):
            orig = cls.createTools
            if getattr(orig, "_aa_molding_wrapper", False):
                cls._aa_molding_injected = True
            else:
                _ORIG_CREATE_TOOLS = orig
                _aa_molding_create_tools._aa_molding_wrapper = True
                cls.createTools = _aa_molding_create_tools
                cls._aa_molding_injected = True
                _log("已补丁 BIMWorkbench.createTools")

        if not isinstance(obj, type):
            _inject_instance(obj, "listWorkbenches")
        try:
            active = Gui.activeWorkbench()
            if active is not None and active.__class__.__name__ == "BIMWorkbench":
                _inject_instance(active, "activeWorkbench")
        except Exception:
            pass
        return True
    except Exception:
        _log("install 异常: " + traceback.format_exc())
        return False
