# -*- coding: utf-8 -*-
"""Run a python script inside the already-running UE editor via the Output Log Cmd box.

Flow that works with the docked editor layout (UE on the right half of a 2560x1440 screen):
  click viewport -> press `~` (focuses the Cmd input) -> Ctrl+V -> Enter

Usage: python run_ue.py <script_path_on_disk> [wait_seconds]
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clip
import ue_ui

# Defaults are for the docked editor layout on a 2560x1440 screen (UE on the right half).
# Override with env vars UE_HWND / UE_VIEWPORT="x,y" if your layout differs; find HWND via ue_ui.find_ue_window().
UE_HWND = int(os.environ.get("UE_HWND", "5637816"))
_vp = os.environ.get("UE_VIEWPORT", "1900,420").split(",")
VIEWPORT_XY = (int(_vp[0]), int(_vp[1]))
script = sys.argv[1].replace("\\", "/")
wait_s = float(sys.argv[2]) if len(sys.argv) > 2 else 2.5

cmd = f'py "{script}"'
old = clip.get_clip()
ue_ui.u.SetForegroundWindow(UE_HWND)
time.sleep(0.2)
ue_ui.move_click(*VIEWPORT_XY)
time.sleep(0.35)
ue_ui.press_vk(0xC0, 0x29, hold=0.07)
time.sleep(0.45)
clip.set_clip(cmd)
ue_ui.key_vk(0x11, 0x1D, False)
time.sleep(0.05)
ue_ui.key_vk(0x56, 0x2F, False)
time.sleep(0.05)
ue_ui.key_vk(0x56, 0x2F, True)
ue_ui.key_vk(0x11, 0x1D, True)
time.sleep(0.35)
ue_ui.press_vk(0x0D, 0x1C, hold=0.08)
time.sleep(wait_s)
try:
    clip.set_clip(old if old is not None else "")
except Exception:
    pass
print("sent:", cmd)
