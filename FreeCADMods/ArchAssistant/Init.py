# -*- coding: utf-8 -*-
"""
ArchAssistant 建筑助手 —— FreeCAD 插件入口

安装位置：
    %APPDATA%\FreeCAD\v1-1\Mod\ArchAssistant\

FreeCAD 的 RunInitPy 用 exec(code) 执行本文件 **且不传 globals**，
所以本文件里 **不要定义依赖模块级名字的函数**，全部走模块级顺序执行。
__file__ 在 exec 环境下未定义 → 目录要自己推导。
"""

import os
import sys
import traceback


def _find_here():
    """推导本插件所在目录。"""
    try:
        f = globals().get("__file__")
        if f:
            return os.path.dirname(os.path.abspath(f))
    except Exception:
        pass
    for p in list(sys.path):
        try:
            cand = os.path.join(p, "ArchAssistant")
            if os.path.isfile(os.path.join(cand, "ArchAssistant.py")):
                return cand
        except Exception:
            continue
    try:
        import FreeCAD
        for root in (os.path.join(FreeCAD.getUserAppDataDir(), "Mod"),
                     os.path.join(FreeCAD.getResourceDir(), "Mod"),
                     os.path.join(FreeCAD.getHomePath(), "Mod")):
            if not os.path.isdir(root):
                continue
            for name in os.listdir(root):
                cand = os.path.join(root, name)
                if os.path.isfile(os.path.join(cand, "ArchAssistant.py")):
                    return cand
    except Exception:
        pass
    return os.getcwd()


_HERE = _find_here()
if _HERE and _HERE not in sys.path:
    sys.path.insert(0, _HERE)

__version__ = "0.1.0"
__author__ = "FreeCAD 建筑助手项目"

_LOG = os.path.join(_HERE or ".", "load_log.txt")
try:
    with open(_LOG, "a", encoding="utf-8") as f:
        f.write("[建筑助手] Init.py 已执行 v%s  _HERE=%s\n" % (__version__, _HERE))
except Exception:
    pass

# ── 平台决策（2026-12-08 Boss 确认）：取消独立「建筑助手」工作台 ─────────
# 插件只作为命令集嵌入官方 BIM 工作台，由 InitGui 负责注册命令与注入。
try:
    with open(_LOG, "a", encoding="utf-8") as f:
        f.write("[建筑助手] 已取消独立工作台，插件命令仅注入 BIM 工作台\n")
except Exception:
    pass
