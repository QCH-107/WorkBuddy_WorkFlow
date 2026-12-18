# -*- coding: utf-8 -*-
"""Restore the Interchange FBX import runtime cvars back to ON (the apply script toggles them OFF in-memory only)."""
import json, unreal

WORK_DIR = r"D:/blender/_weightpaint_work/armor_weights"   # <-- EDIT: same dir as ue_apply_armor_weights.OUT_DIR
rep = {}
for cv in ("Interchange.FeatureFlags.Import.Enable", "Interchange.FeatureFlags.Import.FBX"):
    try:
        before = bool(unreal.SystemLibrary.get_console_variable_bool_value(cv))
        if not before:
            unreal.SystemLibrary.execute_console_command(None, cv + " 1")
        rep[cv] = {"before": before, "after": bool(unreal.SystemLibrary.get_console_variable_bool_value(cv))}
    except Exception as exc:
        rep[cv] = "<ERR %s>" % exc
with open(WORK_DIR + "/restore_flags_report.json", "w", encoding="utf-8") as fh:
    json.dump(rep, fh, ensure_ascii=False, indent=1)
unreal.log("[armor] FLAGS RESTORED " + json.dumps(rep))
