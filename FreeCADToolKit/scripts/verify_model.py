#!/usr/bin/env python3
"""Verify geometry validity of a FreeCAD document and print a summary."""
import argparse
import json
import os
import subprocess
import sys
import tempfile

CHECK_SCRIPT = r'''
import FreeCAD as App
import Part
import json
p = r"__FCSTD__"
d = App.openDocument(p)
parts = [o for o in d.Objects if o.TypeId.startswith("Part::")]
bad = []
vol = 0.0
for o in parts:
    try:
        if o.Shape.isNull() or not o.Shape.isValid():
            bad.append(o.Name)
        vol += o.Shape.Volume
    except Exception as e:
        bad.append(o.Name + ":" + str(e))
bb = Part.makeCompound([o.Shape for o in parts]).BoundBox if parts else None
groups = [(o.Name, o.Label, len(o.Group)) for o in d.Objects if o.TypeId == "App::DocumentObjectGroup"]
result = {
    "parts": len(parts),
    "invalid": bad,
    "volume_m3": round(vol, 2),
    "bbox": [round(bb.XMin, 2), round(bb.XMax, 2), round(bb.YMin, 2),
             round(bb.YMax, 2), round(bb.ZMin, 2), round(bb.ZMax, 2)] if bb else None,
    "groups": groups,
}
print("VERIFY_JSON " + json.dumps(result, ensure_ascii=False))
'''


def main():
    ap = argparse.ArgumentParser(description="Verify a FreeCAD model")
    ap.add_argument("fcstd", help="Path to .FCStd file")
    ap.add_argument("--freecadcmd", default=os.environ.get(
        "FREECADCMD", r"D:\FreeCAD\bin\freecadcmd.exe"))
    ap.add_argument("--timeout", type=int, default=180)
    args = ap.parse_args()

    fcstd = os.path.abspath(args.fcstd)
    if not os.path.isfile(fcstd):
        print("ERROR: file not found: %s" % fcstd, file=sys.stderr)
        return 2

    script = CHECK_SCRIPT.replace("__FCSTD__", fcstd.replace("\\", "\\\\"))
    tmp = os.path.join(tempfile.gettempdir(), "fc_verify.py")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(script)

    try:
        proc = subprocess.run(
            [args.freecadcmd, tmp],
            capture_output=True, text=True,
            encoding="gbk", errors="replace", timeout=args.timeout,
        )
    except subprocess.TimeoutExpired:
        print("ERROR: verification timed out", file=sys.stderr)
        return 3

    result = None
    for line in proc.stdout.splitlines():
        if line.startswith("VERIFY_JSON "):
            result = json.loads(line[len("VERIFY_JSON "):])
            break

    if result is None:
        print("ERROR: verification produced no result")
        print(proc.stdout[-2000:])
        if proc.stderr:
            print(proc.stderr[-2000:], file=sys.stderr)
        return 4

    print("Part objects : %d" % result["parts"])
    print("Invalid      : %d %s" % (len(result["invalid"]), result["invalid"][:20]))
    print("Volume (m3)  : %s" % result["volume_m3"])
    print("BBox         : %s" % result["bbox"])
    print("Groups       :")
    for name, label, count in result["groups"]:
        print("  %-22s %-40s %d" % (name, label, count))
    return 0 if not result["invalid"] else 1


if __name__ == "__main__":
    sys.exit(main())
