# -*- coding: utf-8 -*-
"""OpenEdgeChecker —— 非 GUI（freecadcmd）侧入口。

无界面时只保证目录在 sys.path 上，便于脚本直接
`import OpenEdgeCheckerAnalysis` 做批量闭合检查。
"""

import os
import sys


def _here():
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except Exception:
        return None


_H = _here()
if _H and _H not in sys.path:
    sys.path.insert(0, _H)
