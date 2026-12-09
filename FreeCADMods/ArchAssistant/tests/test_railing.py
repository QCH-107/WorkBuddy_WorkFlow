# -*- coding: utf-8 -*-
"""栏杆几何核心无头自检（freecadcmd 运行，不需要 GUI）。

覆盖：
  1. 直段（单边）
  2. 楼梯折线（15 段 300mm 短边 + 斜线）——验证立柱按整链弧长布置，不是每级一根
  3. 两条不相连的链（多 wire）
  4. 分件模式 merge=False
  5. 自定义 spec（3 道横杆 / 间距 1200）
"""

import os
import sys
import traceback

import FreeCAD as App
import Part

# freecadcmd 控制台是 GBK，把无法编码的字符替换掉而不是抛异常
try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

HERE = r"D:/FreeCAD/Plugins/ArchAssistant"
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ArchAssistantRailing as R  # noqa: E402


def make_guide(doc, name, points, closed=False):
    """用折线点串造一个 Part::Feature 作为引导线。"""
    pts = [App.Vector(*p) for p in points]
    if closed:
        pts.append(pts[0])
    wire = Part.makePolygon(pts)
    obj = doc.addObject("Part::Feature", name)
    obj.Shape = wire
    return obj


def check(tag, objs, diag):
    """统一输出 + 基本断言。"""
    print("\n===== %s =====" % tag)
    print(R.describe(diag))
    bad = 0
    vol = 0.0
    for o in objs:
        sh = o.Shape
        if sh.isNull():
            print("  [X] %s 空形状" % o.Name)
            bad += 1
            continue
        if not sh.isValid():
            print("  [X] %s 无效几何" % o.Name)
            bad += 1
        vol += sh.Volume
    print("  对象 %d 件 / 无效 %d / 体积 %.4f m3 / 诊断体积 %.4f m3"
          % (len(objs), bad, vol / 1e9, diag["volume"] / 1e9))
    # 体积一致性：诊断值应等于实际累加
    if abs(vol - diag["volume"]) > max(1.0, vol * 1e-6):
        print("  [X] 诊断体积与实际不符")
        bad += 1
    return bad


def main():
    doc = App.newDocument("RailingTest")
    fails = 0

    # ---- 1. 直段 ----
    g1 = make_guide(doc, "Guide_Straight", [(0, 0, 0), (3000, 0, 0)])
    objs, diag = R.create_railing(doc, [g1], R.DEFAULT_SPEC, merge=True,
                                  group_name="AA_Railings")
    fails += check("1 直段 3000（合并）", objs, diag)
    print("  预期立柱 4 根（0/900/1800/2700/3000 → 5 根含末端）：实际 %d" % diag["posts"])

    # ---- 2. 楼梯折线：15 级 300 踏面 + 150 踢面，加一段水平平台 ----
    pts = [(0, 0, 0)]
    x, z = 0.0, 0.0
    for _ in range(15):
        x += 300.0
        pts.append((x, 0, z))        # 踏面（水平）
        z += 150.0
        pts.append((x, 0, z))        # 踢面（竖直）
    pts.append((x + 1200.0, 0, z))   # 顶部平台
    g2 = make_guide(doc, "Guide_Stair", pts)
    objs2, diag2 = R.create_railing(doc, [g2], R.DEFAULT_SPEC, merge=True,
                                    group_name="AA_Railings")
    fails += check("2 楼梯折线 + 平台", objs2, diag2)
    # 立柱位置 = 0, spacing, 2*spacing ... 再加链末端 → ceil(坡线长/spacing) + 1
    expect = int(-(-diag2["path_len"] // 900)) + 1
    print("  引导线折线长 %.0f → 坡线长 %.0f → 预期立柱 %d 根，实际 %d 根" % (
        g2.Shape.Length, diag2["path_len"], expect, diag2["posts"]))
    if abs(diag2["posts"] - expect) > 1:
        print("  [X] 立柱数量与整链间距不符")
        fails += 1

    # ---- 3. 两条不相连的链 ----
    g3a = make_guide(doc, "Guide_A", [(0, 3000, 0), (2000, 3000, 0)])
    g3b = make_guide(doc, "Guide_B", [(0, 5000, 0), (2000, 5000, 0)])
    objs3, diag3 = R.create_railing(doc, [g3a, g3b], R.DEFAULT_SPEC, merge=True,
                                    group_name="AA_Railings")
    fails += check("3 两条独立链", objs3, diag3)
    if diag3["wires"] != 2:
        print("  [X] 应识别 2 条链，实际 %d" % diag3["wires"])
        fails += 1

    # ---- 4. 分件模式 ----
    objs4, diag4 = R.create_railing(doc, [g1], R.DEFAULT_SPEC, merge=False,
                                    group_name="AA_Railings")
    fails += check("4 直段（分件）", objs4, diag4)
    print("  分件数 %d（= 横杆段 %d + 立柱 %d + 转角块）"
          % (len(objs4), diag4["rail_segments"], diag4["posts"]))

    # ---- 5. 自定义 spec：3 道横杆 / 间距 1200 / 总高 900 ----
    spec5 = {
        "height": 900.0, "post": 50.0, "post_spacing": 1200.0,
        "rails": [
            {"name": "下", "z": 100.0, "w": 60.0, "h": 60.0},
            {"name": "中", "z": 450.0, "w": 60.0, "h": 60.0},
            {"name": "扶手", "z": 860.0, "w": 70.0, "h": 70.0},
        ],
    }
    objs5, diag5 = R.create_railing(doc, [g1], spec5, merge=True,
                                    group_name="AA_Railings")
    fails += check("5 自定义 3 道横杆", objs5, diag5)
    if diag5["rails"] != 3:
        print("  [X] 横杆道数应为 3，实际 %d" % diag5["rails"])
        fails += 1

    # ---- 6. 直线 + 圆弧 + 直线（验圆弧不被拉成弦） ----
    e1 = Part.LineSegment(App.Vector(-1000, 0, 0), App.Vector(0, 0, 0)).toShape()
    e2 = Part.Arc(App.Vector(0, 0, 0), App.Vector(800, 800, 0),
                  App.Vector(1600, 0, 0)).toShape()
    e3 = Part.LineSegment(App.Vector(1600, 0, 0), App.Vector(2600, 0, 0)).toShape()
    g6 = doc.addObject("Part::Feature", "Guide_Arc")
    g6.Shape = Part.Wire([e1, e2, e3])
    objs6, diag6 = R.create_railing(doc, [g6], R.DEFAULT_SPEC, merge=True,
                                    group_name="AA_Railings")
    fails += check("6 直线 + 半圆弧 + 直线", objs6, diag6)
    print("  扫掠 %d 段（应为 3 = 3 道 × 1 个弧），失败 %d 段"
          % (diag6["swept"], diag6["sweep_fallback"]))
    bb6 = diag6["bbox"]
    # 弧顶 y=800，加半宽 40 → 若真的沿弧走，YMax 应接近 840；被拉成弦则只有 40
    print("  包围盒 Y[%.0f, %.0f]（弧顶应接近 840，若≈40 说明圆弧被拉直）"
          % (bb6[2], bb6[3]))
    if bb6[3] < 700:
        print("  [X] 圆弧被拉成弦")
        fails += 1
    if diag6["sweep_fallback"]:
        print("  [X] 有 %d 段扫掠失败" % diag6["sweep_fallback"])
        fails += 1

    # ---- 7. 非法参数应抛错 ----
    print("\n===== 7 非法参数 =====")
    for bad_spec, why in [
        ({"height": 0}, "总高 0"),
        ({"post_spacing": 10}, "间距过小"),
        ({"rails": [{"name": "x", "z": 5000, "w": 80, "h": 80}]}, "横杆超高"),
        ({"rails": [{"name": "x", "z": 100, "w": 0, "h": 80}]}, "截面为 0"),
    ]:
        try:
            R.normalize_spec(bad_spec)
            print("  [X] %s 未被拦截" % why)
            fails += 1
        except ValueError as exc:
            print("  [OK] %s → %s" % (why, exc))

    # ---- 7. 空选择应抛错 ----
    try:
        R.create_railing(doc, [], R.DEFAULT_SPEC)
        print("  [X] 空选择未被拦截")
        fails += 1
    except ValueError as exc:
        print("  [OK] 空选择 → %s" % exc)

    # ---- 8. 保存以便 GUI 里肉眼核对 ----
    out = r"D:/FreeCAD/Plugins/ArchAssistant/_railing_test2.FCStd"
    doc.recompute()
    doc.saveAs(out)
    print("\n已保存：%s" % out)
    print("\n===== 汇总：%d 项失败 =====" % fails)


try:
    main()
except Exception:
    traceback.print_exc()
    print("测试异常中止")
