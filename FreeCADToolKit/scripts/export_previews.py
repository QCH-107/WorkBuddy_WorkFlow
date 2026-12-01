#!/usr/bin/env python3
"""Export axonometric / plan / section PNG previews from a FreeCAD document.

The GUI macro hides exterior walls and ceiling before rendering, warms up the
renderer (first saveImage is often blank), renders three views, then restores
visibility and saves the document.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

DEFAULT_HIDE_EXACT = [
    "WallWest", "WallEast", "WallFront", "WallRearL", "WallRearR",
    "WallRearLintel", "TransferReserve", "OfficeLink", "CeilingSlab",
]
DEFAULT_HIDE_PREFIX = ["HallSideWall_", "AcousticPanel"]

# Applied in order (specific prefixes first) to headless-generated documents,
# which otherwise have no view colours.
DEFAULT_COLORS = [
    ["Stage", [0.92, 0.78, 0.42]],
    ["RearPlatform", [0.92, 0.78, 0.42]],
    ["Backdrop", [0.84, 0.80, 0.70]],
    ["Podium", [0.55, 0.36, 0.20]],
    ["StageTable", [0.55, 0.36, 0.20]],
    ["StageChairs", [0.55, 0.36, 0.20]],
    ["Seats", [0.22, 0.31, 0.44]],
    ["Aisle", [0.52, 0.76, 0.88]],
    ["RearRamp", [0.52, 0.76, 0.88]],
    ["Grid", [0.52, 0.76, 0.88]],
    ["TransferReserve", [0.36, 0.58, 0.82]],
    ["OfficeLink", [0.94, 0.62, 0.30]],
    ["LiftShaft", [0.55, 0.78, 0.88]],
    ["LiftCar", [0.42, 0.45, 0.49]],
    ["AcousticPanel", [0.70, 0.73, 0.78]],
    ["RoomFloor", [0.87, 0.84, 0.77]],
    ["Row", [0.87, 0.84, 0.77]],
    ["CrossAisle", [0.87, 0.84, 0.77]],
    ["GroundSlab", [0.58, 0.60, 0.60]],
    ["LowerCol", [0.58, 0.60, 0.60]],
    ["TransferStep", [0.58, 0.60, 0.60]],
    ["Wall", [0.91, 0.91, 0.89]],
    ["Ceiling", [0.91, 0.91, 0.89]],
    ["MainFloorSlab", [0.76, 0.77, 0.76]],
    ["UpperCol", [0.76, 0.77, 0.76]],
    ["Rail", [0.42, 0.45, 0.49]],
]


def main():
    ap = argparse.ArgumentParser(description="Export FreeCAD three-view previews")
    ap.add_argument("fcstd", help="Path to .FCStd file")
    ap.add_argument("outdir", help="Directory for PNG previews")
    ap.add_argument("--freecad", default=os.environ.get(
        "FREECAD_EXE", r"D:\FreeCAD\bin\freecad.exe"))
    ap.add_argument("--hide-exact", nargs="*", default=DEFAULT_HIDE_EXACT)
    ap.add_argument("--hide-prefix", nargs="*", default=DEFAULT_HIDE_PREFIX)
    ap.add_argument("--colors", default=json.dumps(DEFAULT_COLORS),
                    help="JSON list of [name_prefix, [r,g,b]] pairs")
    ap.add_argument("--timeout", type=int, default=300)
    args = ap.parse_args()

    fcstd = os.path.abspath(args.fcstd)
    outdir = os.path.abspath(args.outdir)
    if not os.path.isfile(fcstd):
        print("ERROR: file not found: %s" % fcstd, file=sys.stderr)
        return 2
    os.makedirs(outdir, exist_ok=True)

    cfg = {
        "fcstd": fcstd,
        "outdir": outdir,
        "hide_exact": args.hide_exact,
        "hide_prefix": args.hide_prefix,
        "colors": json.loads(args.colors),
        "section_name": "剖面预览.png",
        "plan_name": "平面预览.png",
        "iso_name": "轴测预览.png",
    }
    tmpdir = tempfile.gettempdir()
    cfg_path = os.path.join(tmpdir, "freecad_preview_config.json")
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)

    macro_src = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", "assets", "export_previews.FCMacro")
    macro = os.path.join(tmpdir, "fc_export_previews.FCMacro")
    shutil.copyfile(macro_src, macro)

    try:
        proc = subprocess.run(
            [args.freecad, macro],
            capture_output=True, text=True,
            encoding="gbk", errors="replace", timeout=args.timeout,
        )
    except subprocess.TimeoutExpired:
        print("ERROR: preview export timed out", file=sys.stderr)
        return 3

    if proc.stdout:
        print(proc.stdout[-4000:])
    if proc.stderr:
        print(proc.stderr[-2000:], file=sys.stderr)

    expected = [cfg[k] for k in ("section_name", "plan_name", "iso_name")]
    missing = [n for n in expected if not os.path.isfile(os.path.join(outdir, n))]
    if missing:
        print("ERROR: missing previews: %s" % missing, file=sys.stderr)
        return 4
    for n in expected:
        print("Preview: %s (%d bytes)" % (
            os.path.join(outdir, n), os.path.getsize(os.path.join(outdir, n))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
