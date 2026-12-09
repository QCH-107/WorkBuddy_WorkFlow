# -*- coding: utf-8 -*-
"""betterOBJExporter —— GUI 入口（只做顺序执行，真实逻辑在包内 gui.py）

【FreeCAD 加载机制 —— 别改回去】
RunInitGuiPy 同样用 exec(code) 且不传 globals：
  · 本文件里定义的函数/类，其 __globals__ 指向 FreeCADInit 的字典，
    方法体内访问不到本文件的模块级变量（NameError），一旦被 except 吞掉
    就是「静默不注册」。所以这里只做 import + 一行调用。
"""

import os
import sys
import traceback

_bobj_gui_logfile = None


def _bobj_gui_log(path, msg):
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as _f:
            _f.write(msg + "\n")
    except Exception:
        pass


# ── 推导插件根目录 ──────────────────────────────────────────────────
_bobj_gui_here = None
_bobj_gui_cands = []
try:
    _bobj_gui_f = globals().get("__file__")
    if _bobj_gui_f:
        _bobj_gui_cands.append(os.path.dirname(os.path.abspath(_bobj_gui_f)))
except Exception:
    pass
_bobj_gui_cands.extend(list(sys.path))

for _bobj_gui_c in _bobj_gui_cands:
    try:
        if not _bobj_gui_c:
            continue
        if os.path.isfile(os.path.join(_bobj_gui_c, "InitGui.py")) and os.path.isdir(
            os.path.join(_bobj_gui_c, "betterOBJExporter")
        ):
            _bobj_gui_here = os.path.abspath(_bobj_gui_c)
            break
    except Exception:
        continue

if _bobj_gui_here:
    _bobj_gui_logfile = os.path.join(_bobj_gui_here, "load_log.txt")
    if _bobj_gui_here not in sys.path:
        sys.path.insert(0, _bobj_gui_here)

_bobj_gui_log(_bobj_gui_logfile, "[betterOBJExporter] InitGui.py 开始执行")

try:
    import betterOBJExporter.gui as _bobj_g

    _bobj_g.register()
    _bobj_gui_log(_bobj_gui_logfile, "[betterOBJExporter] 命令与工作台注册完成")
except Exception as _bobj_gui_e:
    _bobj_gui_log(_bobj_gui_logfile, "[betterOBJExporter] InitGui 失败: %r" % _bobj_gui_e)
    _bobj_gui_log(_bobj_gui_logfile, traceback.format_exc())
