# -*- coding: utf-8 -*-
"""FbxTransporter 插件启动脚本：UE 编辑器启动时由 PythonScriptPlugin 自动执行，注册右键菜单入口。"""
import os
import sys
import traceback

try:
    _here = os.path.dirname(os.path.abspath(__file__))
except Exception:
    import unreal as _unreal
    _here = os.path.join(str(_unreal.Paths.project_plugins_dir()).replace("\\", "/"), "FbxTransporter", "Content", "Python")

if _here not in sys.path:
    sys.path.insert(0, _here)

try:
    import fbx_transporter
    fbx_transporter.register_menu()
except Exception:
    try:
        import unreal
        unreal.log_error("[FbxTransporter] init_unreal failed: " + traceback.format_exc())
    except Exception:
        pass
