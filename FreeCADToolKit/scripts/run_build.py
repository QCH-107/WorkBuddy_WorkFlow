#!/usr/bin/env python3
"""Execute a FreeCAD build script safely.

FreeCAD 1.1.4's freecadcmd terminates immediately when the script path contains
non-ASCII characters. This wrapper copies such scripts to an ASCII temp path.
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile


def main():
    ap = argparse.ArgumentParser(description="Run a FreeCAD build script")
    ap.add_argument("script", help="Path to the build script (may contain Chinese characters)")
    ap.add_argument("--freecadcmd", default=os.environ.get(
        "FREECADCMD", r"D:\FreeCAD\bin\freecadcmd.exe"))
    ap.add_argument("--timeout", type=int, default=300)
    args = ap.parse_args()

    src = os.path.abspath(args.script)
    if not os.path.isfile(src):
        print("ERROR: script not found: %s" % src, file=sys.stderr)
        return 2

    if all(ord(c) < 128 for c in src):
        target = src
    else:
        digest = hashlib.md5(src.encode("utf-8")).hexdigest()[:10]
        target = os.path.join(tempfile.gettempdir(), "fc_build_%s.py" % digest)
        shutil.copyfile(src, target)
        print("[run_build] ASCII wrapper: %s" % target)

    try:
        proc = subprocess.run(
            [args.freecadcmd, target],
            capture_output=True,
            text=True,
            encoding="gbk",
            errors="replace",
            timeout=args.timeout,
        )
    except subprocess.TimeoutExpired:
        print("ERROR: freecadcmd timed out after %ds" % args.timeout, file=sys.stderr)
        return 3

    if proc.stdout:
        print(proc.stdout)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
