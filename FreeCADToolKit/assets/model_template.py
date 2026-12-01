# -*- coding: utf-8 -*-
"""
FreeCAD 参数化建模脚本模板（单位：m）

用法：复制本文件 → 填写 P 参数与“BUILD GEOMETRY HERE” section → 用
scripts/run_build.py 执行（自动处理中文路径）。

坐标约定（务必按图纸明确写死）：
    X = 横向，Y = 纵深，Z = 标高
    主层完成面 Z=0；在注释中写清 Y 的哪一端是前端/主席台。
"""
import os
import math
import FreeCAD as App
import Part
from FreeCAD import Vector

OUT_DIR = r"___OUTPUT_DIR___"          # TODO: 改成实际输出目录
DOC_NAME = "Model"
DOC_LABEL = "概念模型"
FILE_NAME = "模型.FCStd"
os.makedirs(OUT_DIR, exist_ok=True)

doc = App.newDocument(DOC_NAME)
doc.Label = DOC_LABEL

# ----------------------------------------------------------------------------
# 1. 参数表：从图片提取，单位 m。所有几何都引用这里的参数，禁止散落硬编码。
# ----------------------------------------------------------------------------
P = {
    "grid": 9.10,
    "width": 18.20,
    "depth": 27.30,
    "row_pitch": 1.00,
    "row_rise": 0.15,
    "rows": 18,
    # TODO: 补充图纸中的尺寸链、标高、房间尺寸
}

# 常用色板
C = {
    "concrete": (0.76, 0.77, 0.76),
    "concrete_d": (0.58, 0.60, 0.60),
    "floor": (0.87, 0.84, 0.77),
    "stage": (0.92, 0.78, 0.42),
    "stage_edge": (0.62, 0.46, 0.20),
    "seat": (0.22, 0.31, 0.44),
    "wall": (0.91, 0.91, 0.89),
    "glass": (0.55, 0.78, 0.88),
    "circ": (0.52, 0.76, 0.88),
    "acoustic": (0.70, 0.73, 0.78),
    "reserve": (0.36, 0.58, 0.82),
    "office": (0.94, 0.62, 0.30),
    "steel": (0.42, 0.45, 0.49),
    "wood": (0.55, 0.36, 0.20),
}


# ----------------------------------------------------------------------------
# 2. 辅助函数
# ----------------------------------------------------------------------------
def group(name, label):
    g = doc.addObject("App::DocumentObjectGroup", name)
    g.Label = label
    return g


def style(obj, rgb, trans=0):
    try:
        obj.ViewObject.ShapeColor = rgb
        obj.ViewObject.LineColor = (0.18, 0.18, 0.18)
        obj.ViewObject.Transparency = trans
    except Exception:
        pass
    return obj


def box(g, name, label, x, y, z, dx, dy, dz, rgb, trans=0):
    o = doc.addObject("Part::Box", name)
    o.Label = label
    o.Length, o.Width, o.Height = dx, dy, dz
    o.Placement.Base = Vector(x, y, z)
    style(o, rgb, trans)
    g.addObject(o)
    return o


def feature(g, name, label, shape, rgb, trans=0):
    o = doc.addObject("Part::Feature", name)
    o.Label = label
    o.Shape = shape
    style(o, rgb, trans)
    g.addObject(o)
    return o


def wire(g, name, label, points, rgb):
    o = doc.addObject("Part::Feature", name)
    o.Label = label
    o.Shape = Part.makePolygon([Vector(*p) for p in points])
    style(o, rgb)
    g.addObject(o)
    return o


def ramp(g, name, label, x0, width, y_low, y_high, z_low, z_high, rgb):
    """沿 Y 上升的三角楔体，底面水平。"""
    pts = [Vector(x0, y_low, z_low), Vector(x0, y_high, z_high),
           Vector(x0, y_high, z_low), Vector(x0, y_low, z_low)]
    shape = Part.Face(Part.makePolygon(pts)).extrude(Vector(width, 0, 0))
    return feature(g, name, label, shape, rgb)


def row_top(k):
    """第 k 排完成面标高，k 从 1 起。"""
    return (k - 1) * P["row_rise"]


# ----------------------------------------------------------------------------
# 3. 分组（按需增删）
# ----------------------------------------------------------------------------
G00 = group("G00_Grid", "00 · 轴网与轮廓")
G01 = group("G01_Structure", "01 · 结构主体")
G02 = group("G02_Stage", "02 · 主席台/舞台")
G03 = group("G03_Auditorium", "03 · 观众席")
G04 = group("G04_Seats", "04 · 座椅")
G05 = group("G05_Wings", "05 · 侧翼房间")
G06 = group("G06_Ceiling", "06 · 吊顶与声学")
G07 = group("G07_Circulation", "07 · 交通与无障碍")
G08 = group("G08_Reservations", "08 · 预留与待深化")

# ----------------------------------------------------------------------------
# 4. BUILD GEOMETRY HERE
#    用 box / feature / wire / ramp 构建。重复几何（座椅、栏杆）用
#    Part.makeCompound 合并为每行一个对象，避免对象数爆炸。
# ----------------------------------------------------------------------------
# TODO: 按图建模


# ----------------------------------------------------------------------------
# 5. 参数表对象（可选，便于用户查看）
# ----------------------------------------------------------------------------
try:
    import Spreadsheet
    sh = doc.addObject("Spreadsheet::Sheet", "Parameters")
    sh.Label = "建模参数表（单位 m）"
    for r, (k, v) in enumerate(P.items(), start=1):
        sh.set("A%d" % r, str(k))
        sh.set("B%d" % r, str(v))
except Exception as e:
    print("Spreadsheet skipped: %s" % e)

# ----------------------------------------------------------------------------
# 6. 保存 / 导出 / 统计
# ----------------------------------------------------------------------------
doc.recompute()
parts = [o for o in doc.Objects if o.TypeId.startswith("Part::")]
fcstd_path = os.path.join(OUT_DIR, FILE_NAME)
doc.saveAs(fcstd_path)

step_path = os.path.join(OUT_DIR, FILE_NAME.replace(".FCStd", ".step"))
try:
    import Import
    Import.export(parts, step_path)
except Exception as e:
    print("STEP export skipped: %s" % e)

bb = Part.makeCompound([o.Shape for o in parts]).BoundBox
print("=== MODEL SUMMARY ===")
print("Part objects: %d" % len(parts))
print("BBox: X %.2f..%.2f  Y %.2f..%.2f  Z %.2f..%.2f" %
      (bb.XMin, bb.XMax, bb.YMin, bb.YMax, bb.ZMin, bb.ZMax))
print("Saved: %s" % fcstd_path)
