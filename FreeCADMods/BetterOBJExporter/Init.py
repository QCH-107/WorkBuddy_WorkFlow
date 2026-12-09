# -*- coding: utf-8 -*-
"""betterOBJExporter —— 启动期注册（不依赖 GUI）

【FreeCAD 加载机制 —— 别改回去】
FreeCAD 的 RunInitPy 用 exec(code) 执行本文件，且 **不传 globals**：
  · 因此 __file__ 指向的是 FreeCADInit.py，不是本文件 → 目录必须自己找；
  · 本文件里的模块级名字会写进 FreeCADInit 的全局字典，所以统一加 _bobj_ 前缀，
    不要用 os / sys 之外的通名重复赋值；
  · 本文件不要定义依赖模块级名字的函数。
"""

import os
import sys

_bobj_logfile = None


def _bobj_log(path, msg):
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as _f:
            _f.write(msg + "\n")
    except Exception:
        pass


# ── 推导插件根目录 ──────────────────────────────────────────────────
_bobj_here = None
_bobj_cands = []
try:
    _bobj_f = globals().get("__file__")
    if _bobj_f:
        _bobj_cands.append(os.path.dirname(os.path.abspath(_bobj_f)))
except Exception:
    pass
_bobj_cands.extend(list(sys.path))
try:
    import FreeCAD as _bobj_F

    _bobj_cands.append(os.path.join(_bobj_F.getUserAppDataDir(), "Mod", "betterOBJExporter"))
except Exception:
    pass

for _bobj_c in _bobj_cands:
    try:
        if not _bobj_c:
            continue
        if os.path.isfile(os.path.join(_bobj_c, "Init.py")) and os.path.isdir(
            os.path.join(_bobj_c, "betterOBJExporter")
        ):
            _bobj_here = os.path.abspath(_bobj_c)
            break
    except Exception:
        continue

if _bobj_here:
    _bobj_logfile = os.path.join(_bobj_here, "load_log.txt")
    if _bobj_here not in sys.path:
        sys.path.insert(0, _bobj_here)
_bobj_log(_bobj_logfile, "[betterOBJExporter] Init.py 开始执行  here=%s" % _bobj_here)

# ── 注册导出类型 ────────────────────────────────────────────────────
# 显示名沿用 FreeCAD 内置的 OBJ 命名，导出对话框按显示名排序，
# 因此这一条会紧跟在「Wavefront OBJ - Arch module (*.obj)」下一行（WebGL 之前）。
_bobj_type = "Wavefront OBJ - betterOBJExporter (*.obj)"

try:
    import FreeCAD as _bobj_F2

    _bobj_F2.addExportType(_bobj_type, "betterOBJExporter")
    _bobj_log(_bobj_logfile, "[betterOBJExporter] 已注册导出类型: %s" % _bobj_type)
    _bobj_log(_bobj_logfile, "[betterOBJExporter] obj 模块列表: %s"
              % (_bobj_F2.getExportType().get("obj"),))
except Exception as _bobj_e:
    import traceback as _bobj_tb

    _bobj_log(_bobj_logfile, "[betterOBJExporter] 注册失败: %r" % _bobj_e)
    _bobj_log(_bobj_logfile, _bobj_tb.format_exc())
