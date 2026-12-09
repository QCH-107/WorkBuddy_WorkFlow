# -*- coding: utf-8 -*-
"""
ArchAssistant 建筑助手 —— 主模块与命令

对标 Revit 的「快速生成可视化模型」核心流程：
    单线平面图 → 双线墙体 → 材质标记 → 导出 UE 可用的 FBX

命令一览（菜单：建筑助手）
    AA_ConvertWalls   单线成墙（核心）
    AA_ConvertColumns 圆转柱
    AA_AssignMaterial 赋材质标记
    AA_ExportOBJ      导出 OBJ
    AA_ExportFBX      导出 FBX（经 Blender）
    AA_OneClick       一键建模（成墙+柱+赋材质+导出）
"""

import os
import sys
import traceback

import FreeCAD as App
import Part
import Arch

# GUI 相关模块惰性导入 —— freecadcmd（无头）没有 FreeCADGui，
# 核心几何逻辑必须能在无头环境下运行，便于自动化测试。
try:
    import FreeCADGui as Gui
    HAS_GUI = hasattr(Gui, "Workbench")
except ImportError:
    Gui = None
    HAS_GUI = False

# 保证能 import 到同目录的核心模块
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import ArchAssistantCore as Core
import ArchAssistantExport as Exp
import ArchAssistantWall as WallUI
import ArchAssistantWindow as WinUI
import ArchAssistantMoldingUI as MoldUI
import ArchAssistantRailingUI as RailUI


# ----------------------------------------------------------------------------
# 默认参数（可在 GUI 面板中修改）
# ----------------------------------------------------------------------------

DEFAULTS = {
    "wall_thickness": 200.0,      # mm
    "wall_height": 3000.0,        # mm
    "column_height": 3000.0,      # mm
    "column_radius": 300.0,       # mm
    "merge_walls": True,          # 是否合并墙体为单一实体
    "material_wall": "Wall_Concrete",
    "material_column": "Structure_Concrete",
    "color_wall": (0.72, 0.70, 0.66),
    "color_column": (0.55, 0.57, 0.60),
}

# 会话内保存的构件集合，供导出命令使用
_TAG = {}


def get_param(key):
    """优先读 GUI 面板设置，否则用默认值。"""
    panel = _TAG.get("panel")
    if panel is not None:
        try:
            return panel.get_param(key)
        except Exception:
            pass
    return DEFAULTS.get(key)


def log(msg):
    App.Console.PrintMessage("[建筑助手] %s\n" % msg)


def err(msg):
    App.Console.PrintError("[建筑助手][错误] %s\n" % msg)


# ----------------------------------------------------------------------------
# 选取辅助
# ----------------------------------------------------------------------------

def get_target_sketch():
    """取当前选中的草图；没选中则取文档里唯一的草图。"""
    sel = Gui.Selection.getSelectionEx()
    for o in sel:
        if o.TypeId == "Sketcher::SketchObject":
            return o.Object
    sketches = [o for o in App.ActiveDocument.Objects
                 if o.TypeId == "Sketcher::SketchObject"]
    if len(sketches) == 1:
        return sketches[0]
    if sketches:
        Gui.Selection.clearSelection()
        for o in sketches:
            Gui.Selection.addSelection(o)
        return sketches[0]
    return None


def extract_geometry(sketch):
    """从草图提取线段与圆。返回 (segments, circles)。

    弧线会被离散成折线（用于弧形墙）。
    """
    import Part
    segs = []
    circles = []
    for geo in sketch.Geometry:
        if isinstance(geo, Part.LineSegment):
            segs.append(((geo.StartPoint.x, geo.StartPoint.y),
                         (geo.EndPoint.x, geo.EndPoint.y)))
        elif isinstance(geo, Part.Circle):
            circles.append((geo.Center.x, geo.Center.y, geo.Radius))
        elif isinstance(geo, Part.ArcOfCircle):
            import math
            c = geo.Center
            r = geo.Radius
            a0 = math.atan2(geo.StartPoint.y - c.y, geo.StartPoint.x - c.x)
            a1 = math.atan2(geo.EndPoint.y - c.y, geo.EndPoint.x - c.x)
            pts = Core.tessellate_arc((c.x, c.y), r, a0, a1, 24)
            for i in range(len(pts) - 1):
                segs.append((pts[i], pts[i + 1]))
    return (segs, circles)


# ----------------------------------------------------------------------------
# 命令 1：单线成墙
# ----------------------------------------------------------------------------

class AA_ConvertWalls:
    """把选中的草图（单线中心线）转换为墙体。"""

    def __init__(self):
        self.name = "建筑助手_单线成墙"

    def GetLabel(self):
        return self.name

    def Activated(self):
        doc = App.ActiveDocument
        if doc is None:
            err("没有打开的文档")
            return
        try:
            walls, diag = api_convert_walls(doc)
        except Exception as e:
            err("转换失败: %s" % e)
            log(traceback.format_exc())
            return

        log("单线成墙完成：%d 条中心线 -> %d 段墙" % (diag["input_segments"], len(walls)))
        log("  打断后基本边 %d，交叉口 %d，自由端点 %d，失败 %d"
            % (diag["edges_after_split"], diag["junctions"],
               diag["free_ends"], diag["failed"]))
        if diag.get("fallback_used"):
            log("  其中 %d 段因轮廓自交走了降级路径（逐边矩形重建）"
                % diag["fallback_used"])
        App.Console.PrintMessage(
            "[建筑助手] 已生成 %d 段墙体，总体积 %.1f m3\n"
            % (len(walls), sum(w.Shape.Volume for w in walls) / 1e9))



class AA_ConvertColumns:
    """把草图中的圆转换为圆柱（柱/圆桌）。"""

    def __init__(self):
        self.name = "建筑助手_圆转柱"

    def GetLabel(self):
        return self.name

    def Activated(self):
        doc = App.ActiveDocument
        if doc is None:
            err("没有打开的文档")
            return
        try:
            cols, info = api_convert_columns(doc)
        except Exception as e:
            err("转换失败: %s" % e)
            log(traceback.format_exc())
            return
        log("圆转柱完成：%d 根柱，高 %g mm，半径 %g mm"
            % (info["count"], info["height"], info["radius"]))



class AA_AssignMaterial:
    """给选中的构件赋材质标记。"""

    def __init__(self):
        self.name = "建筑助手_赋材质标记"

    def GetLabel(self):
        return self.name

    def Activated(self):
        doc = App.ActiveDocument
        if doc is None:
            err("没有打开的文档")
            return
        sel = Gui.Selection.getSelectionEx()
        objs = [o.Object for o in sel]
        if not objs:
            objs = _TAG.get("walls", []) + _TAG.get("columns", [])
        if not objs:
            err("请选中构件，或先执行「单线成墙」")
            return

        from PySide import QtGui
        name, ok = QtGui.QInputDialog.getText(
            Gui.getMainWindow(), "赋材质标记", "材质名：",
            QtGui.QLineEdit.Normal, get_param("material_wall"))
        if not ok or not name:
            return
        mat = Exp.get_or_create_material(doc, name, get_param("color_wall"))
        for o in objs:
            Exp.tag_component(o, mat, "Wall", "手工指定材质")
        doc.recompute()
        log("已为 %d 个构件赋材质：%s" % (len(objs), name))


class AA_ExportOBJ:
    """导出 OBJ（材质名 + 颜色正确）。"""

    def __init__(self):
        self.name = "建筑助手_导出OBJ"

    def GetLabel(self):
        return self.name

    def Activated(self):
        doc = App.ActiveDocument
        if doc is None:
            err("没有打开的文档")
            return
        objs = self._collect(doc)
        if not objs:
            err("没有可导出的构件")
            return

        from PySide import QtGui
        path, _filter = QtGui.QFileDialog.getSaveFileName(
            Gui.getMainWindow(), "导出 OBJ", os.path.join(App.getHomePath(), "arch_export.obj"),
            "OBJ 文件 (*.obj)")
        if not path:
            return

        try:
            res = api_export(doc, objs, os.path.splitext(path)[0], want_fbx=False)
        except Exception as e:
            err("OBJ 导出失败: %s" % e)
            return
        log("OBJ 导出完成：%s" % res["obj"])
        log("  材质：%s" % ", ".join(res["materials"]))


class AA_ExportFBX:
    """导出 FBX（OBJ → Blender → FBX）。"""

    def __init__(self):
        self.name = "建筑助手_导出FBX"

    def GetLabel(self):
        return self.name

    def Activated(self):
        doc = App.ActiveDocument
        if doc is None:
            err("没有打开的文档")
            return
        objs = self._collect(doc)
        if not objs:
            err("没有可导出的构件")
            return

        blender = Exp.find_blender()
        if not blender:
            err("未找到 Blender。可在设置里指定路径，或先导出 OBJ 再手动转 FBX")
            return

        from PySide import QtGui
        path, _filter = QtGui.QFileDialog.getSaveFileName(
            Gui.getMainWindow(), "导出 FBX", os.path.join(App.getHomePath(), "arch_export.fbx"),
            "FBX 文件 (*.fbx)")
        if not path:
            return

        try:
            res = api_export(doc, objs, os.path.splitext(path)[0], want_fbx=True, blender_path=blender)
        except Exception as e:
            err("导出失败: %s" % e)
            return
        if not res.get("fbx"):
            err(res.get("fbx_error", "FBX 导出失败"))
            return
        log("FBX 导出完成：%s" % res["fbx"])
        log("  材质：%s" % ", ".join(res["materials"]))
        log("  材质校验：%s" % ("全部命中" if res.get("fbx_verify")
                                 else "; ".join(res.get("fbx_checks", []))))

    def _collect(self, doc):
        sel = Gui.Selection.getSelectionEx()
        objs = [o.Object for o in sel if hasattr(o.Object, "Shape")]
        if not objs:
            objs = _TAG.get("walls", []) + _TAG.get("columns", [])
        if not objs:
            objs = [o for o in doc.Objects
                    if o.Name.startswith("AAWall") or o.Name.startswith("AACol")]
        return objs


class AA_OneClick:
    """一键建模：单线成墙 + 圆转柱 + 赋材质 + 导出 FBX。"""

    def __init__(self):
        self.name = "建筑助手_一键建模"

    def GetLabel(self):
        return self.name

    def Activated(self):
        doc = App.ActiveDocument
        if doc is None:
            err("没有打开的文档")
            return
        sketch = get_target_sketch()
        if sketch is None:
            err("请先选中一个草图")
            return

        try:
            walls, diag = api_convert_walls(doc, sketch)
        except Exception as e:
            err("成墙失败: %s" % e)
            return
        cols = []
        try:
            cols, _info = api_convert_columns(doc, sketch)
        except Exception:
            pass

        objs = walls + cols
        if not objs:
            err("一键建模中止：没有生成构件")
            return

        out_dir = os.path.join(App.getHomePath(), "ArchAssistant_Export")
        if not os.path.isdir(out_dir):
            os.makedirs(out_dir)
        base = os.path.join(out_dir, os.path.splitext(doc.Name)[0] or "model")

        try:
            res = api_export(doc, objs, base, want_fbx=True)
        except Exception as e:
            err("导出失败: %s" % e)
            return

        log("OBJ 已导出：%s" % res["obj"])
        if res.get("fbx"):
            log("FBX 已导出：%s" % res["fbx"])
            log("  材质校验：%s" % ("全部命中" if res.get("fbx_verify")
                                     else "; ".join(res.get("fbx_checks", []))))
        elif res.get("fbx_error"):
            err("FBX 未导出：%s" % res["fbx_error"])
        log("一键建模完成，共 %d 个构件" % len(objs))


# ----------------------------------------------------------------------------
# GUI 面板
# ----------------------------------------------------------------------------

class AA_Panel:
    """建筑助手参数面板。"""

    def __init__(self):
        self.widgets = {}
        self.form = None

    def _add(self, form, label, widget):
        form.addRow(label, widget)
        self.widgets[label] = widget

    def get_param(self, key):
        w = self.widgets.get(key)
        if w is None:
            return DEFAULTS.get(key)
        if hasattr(w, "value"):
            return w.value()
        if hasattr(w, "isChecked"):
            return w.isChecked()
        if hasattr(w, "text"):
            return w.text()
        return DEFAULTS.get(key)

    def show(self):
        from PySide import QtGui
        from PySide import QtCore

        mw = Gui.getMainWindow()
        dock = getattr(mw, "AA_DockWidget", None)
        if dock is None:
            dock = QtGui.QDockWidget("建筑助手", mw)
            mw.addDockWidget(QtCore.Qt.RightDockWidgetArea, dock)
            mw.AA_DockWidget = dock

        widget = QtGui.QWidget()
        form = QtGui.QFormLayout(widget)

        sp = QtGui.QDoubleSpinBox()
        sp.setRange(10.0, 2000.0)
        sp.setValue(DEFAULTS["wall_thickness"])
        sp.setSuffix(" mm")
        self._add(form, "墙厚", sp)

        sh = QtGui.QDoubleSpinBox()
        sh.setRange(100.0, 20000.0)
        sh.setValue(DEFAULTS["wall_height"])
        sh.setSuffix(" mm")
        self._add(form, "墙高", sh)

        sc = QtGui.QDoubleSpinBox()
        sc.setRange(10.0, 5000.0)
        sc.setValue(DEFAULTS["column_radius"])
        sc.setSuffix(" mm")
        self._add(form, "柱半径", sc)

        sch = QtGui.QDoubleSpinBox()
        sch.setRange(100.0, 20000.0)
        sch.setValue(DEFAULTS["column_height"])
        sch.setSuffix(" mm")
        self._add(form, "柱高", sch)

        mw_mat = QtGui.QLineEdit(DEFAULTS["material_wall"])
        self._add(form, "墙材质名", mw_mat)

        mc_mat = QtGui.QLineEdit(DEFAULTS["material_column"])
        self._add(form, "柱材质名", mc_mat)

        merge = QtGui.QCheckBox("合并墙体为单一实体")
        merge.setChecked(DEFAULTS["merge_walls"])
        self._add(form, "合并", merge)

        dock.setWidget(widget)
        dock.show()
        _TAG["panel"] = self
        log("建筑助手面板已打开")


# ----------------------------------------------------------------------------
# 无头可用的核心 API（GUI 命令与自动化测试共用同一套实现）
# ----------------------------------------------------------------------------

def api_convert_walls(doc, sketch=None, thickness=None, height=None,
                      material_name=None, color=None, merge=None,
                      prefix="AAWall_", label_prefix="墙体_"):
    """单线成墙。返回 (墙体列表, 诊断dict)。

    这是所有入口（GUI 命令 / 一键建模 / 自动化脚本）的唯一实现，
    避免多处逻辑漂移。
    """
    thickness = float(thickness if thickness is not None else get_param("wall_thickness"))
    height = float(height if height is not None else get_param("wall_height"))
    merge = bool(merge if merge is not None else get_param("merge_walls"))

    if sketch is None:
        sketch = get_target_sketch()
    if sketch is None:
        raise RuntimeError("未找到草图，请先选中一个草图")

    segs, _circles = extract_geometry(sketch)
    if not segs:
        raise RuntimeError("草图中没有找到直线段")

    solids, diag = Core.lines_to_walls(segs, thickness, height, Part, App)

    for o in list(doc.Objects):
        if o.Name.startswith(prefix):
            try:
                doc.removeObject(o.Name)
            except Exception:
                pass

    walls = []
    for i, solid in enumerate(solids):
        base = doc.addObject("Part::Feature", "%sBase_%d" % (prefix, i))
        base.Shape = solid
        doc.recompute()
        wall = Arch.makeWall(base)
        doc.recompute()
        wall.Label = "%s%02d" % (label_prefix, i + 1)
        walls.append(wall)

    if merge and len(walls) > 1:
        try:
            fused = Core.fuse_solids([w.Shape for w in walls], Part)
            if fused is not None and fused.isValid():
                for w in walls:
                    doc.removeObject(w.Name)
                doc.recompute()
                base = doc.addObject("Part::Feature", "%sBase_Merged" % prefix)
                base.Shape = fused
                doc.recompute()
                merged = Arch.makeWall(base)
                doc.recompute()
                merged.Label = "%s合并" % label_prefix
                walls = [merged]
        except Exception as e:
            log("合并失败（保留分体墙）：%s" % e)

    mat_name = material_name or get_param("material_wall")
    mat_color = color if color is not None else get_param("color_wall")
    mat = Exp.get_or_create_material(doc, mat_name, mat_color)
    for w in walls:
        Exp.tag_component(w, mat, "Wall", "建筑助手自动生成墙体")
    doc.recompute()

    _TAG["walls"] = walls
    _TAG["sketch"] = sketch
    return (walls, diag)


def api_convert_columns(doc, sketch=None, height=None, radius=None,
                        material_name=None, color=None, prefix="AACol_",
                        label_prefix="柱_"):
    """圆转柱。返回 (柱列表, 信息dict)。"""
    height = float(height if height is not None else get_param("column_height"))
    radius = float(radius if radius is not None else get_param("column_radius"))

    if sketch is None:
        sketch = get_target_sketch()
    if sketch is None:
        raise RuntimeError("未找到草图，请先选中一个草图")

    _segs, circles = extract_geometry(sketch)
    if not circles:
        raise RuntimeError("草图中没有找到圆形")

    solids = Core.circles_to_columns(circles, height, Part, App, radius)

    for o in list(doc.Objects):
        if o.Name.startswith(prefix):
            try:
                doc.removeObject(o.Name)
            except Exception:
                pass

    cols = []
    for i, solid in enumerate(solids):
        base = doc.addObject("Part::Feature", "%sBase_%d" % (prefix, i))
        base.Shape = solid
        doc.recompute()
        col = Arch.makeStructure(base)
        doc.recompute()
        col.Label = "%s%02d" % (label_prefix, i + 1)
        cols.append(col)

    mat_name = material_name or get_param("material_column")
    mat_color = color if color is not None else get_param("color_column")
    mat = Exp.get_or_create_material(doc, mat_name, mat_color)
    for c in cols:
        Exp.tag_component(c, mat, "Column", "建筑助手自动生成柱")
    doc.recompute()

    _TAG["columns"] = cols
    return (cols, {"count": len(cols), "height": height, "radius": radius})


def api_export(doc, objects, base_path, want_fbx=True, blender_path=None):
    """导出 OBJ（+ 可选 FBX）。返回结果dict。"""
    if not objects:
        raise RuntimeError("没有可导出的构件")
    base_path = os.path.abspath(base_path)
    out_dir = os.path.dirname(base_path)
    if out_dir and not os.path.isdir(out_dir):
        os.makedirs(out_dir)

    proxies = Exp.build_export_proxies(doc, objects)
    if not proxies:
        raise RuntimeError("构建导出代理失败")

    obj_path, mtl_path, mats = Exp.export_obj(doc, objects, base_path + ".obj", proxies)
    Exp.cleanup_proxies(doc, proxies)
    if not obj_path:
        raise RuntimeError("OBJ 导出失败")

    result = {"obj": obj_path, "mtl": mtl_path, "materials": mats, "fbx": None}

    if want_fbx:
        blender = blender_path or Exp.find_blender()
        if blender:
            fbx_path = base_path + ".fbx"
            ok, msg = Exp.export_fbx_via_blender(obj_path, fbx_path, blender)
            if ok:
                result["fbx"] = fbx_path
                vok, checks = Exp.verify_fbx_materials(fbx_path, mats)
                result["fbx_verify"] = vok
                result["fbx_checks"] = checks
            else:
                result["fbx_error"] = msg
        else:
            result["fbx_error"] = "未找到 Blender"

    return result


# ----------------------------------------------------------------------------
# 命令表（Boss 2026-12-08 决定：无独立工作台，全部命令注入官方 BIM）
# ----------------------------------------------------------------------------

COMMANDS = {
    "AA_ConvertWalls": AA_ConvertWalls(),
    "AA_ConvertColumns": AA_ConvertColumns(),
    "AA_AssignMaterial": AA_AssignMaterial(),
    "AA_ExportOBJ": AA_ExportOBJ(),
    "AA_ExportFBX": AA_ExportFBX(),
    "AA_OneClick": AA_OneClick(),
}


class AA_ShowPanel:
    """打开参数面板。"""

    def __init__(self):
        self.name = "建筑助手_参数面板"

    def GetLabel(self):
        return self.name

    def Activated(self):
        panel = _TAG.get("panel_instance")
        if panel is None:
            panel = AA_Panel()
            _TAG["panel_instance"] = panel
        panel.show()


COMMANDS["AA_ShowPanel"] = AA_ShowPanel()

# 单线成墙向导 + 项目预设（P0 官方链路：Task panel + Arch Wall + OverrideWidth）
COMMANDS.update(WallUI.COMMANDS)
COMMANDS.update(WinUI.COMMANDS)
COMMANDS.update(MoldUI.COMMANDS)
COMMANDS.update(RailUI.COMMANDS)


# 命令 → 图标（FreeCAD addCommand 要求命令对象提供 GetResources）
_COMMAND_ICONS = {
    "AA_ConvertWalls": "AA_Wall.svg",
    "AA_ConvertColumns": "AA_Column.svg",
    "AA_AssignMaterial": "AA_Material.svg",
    "AA_ExportOBJ": "AA_Export.svg",
    "AA_ExportFBX": "AA_FBX.svg",
    "AA_OneClick": "AA_OneClick.svg",
    "AA_ShowPanel": "AA_Wall.svg",
    "AA_WallWizard": "AA_Wall.svg",
    "AA_WallPreset": "AA_Material.svg",
    "AA_UndoWall": "AA_Wall.svg",
    "AA_OpenWindow": "AA_Wall.svg",
    "AA_MoldingWizard": "AA_Wall.svg",
    "AA_MoldingOneClick": "AA_OneClick.svg",
    "AA_RailingWizard": "AA_RailingGuide.png",
    "AA_RailingOneClick": "AA_RailingOneClick.png",
}


def _make_get_resources(cmd, icon_name):
    """给命令对象补一个 GetResources()，返回 FreeCAD 需要的图标资源字典。

    注意：这里赋的是普通函数（不是绑定方法），所以定义成零参闭包。
    """
    icon = os.path.join(_HERE, "Resources", "icons", icon_name)

    def _gr():
        label = cmd.GetLabel() if hasattr(cmd, "GetLabel") else ""
        res = {"MenuText": label, "ToolTip": label, "HelpText": label}
        if os.path.isfile(icon):
            res["Pixmap"] = icon
        return res

    return _gr


def register():
    """注册所有命令（仅 GUI 环境有效）。"""
    if not HAS_GUI:
        return False
    for name, cmd in COMMANDS.items():
        if name in Gui.listCommands():
            continue
        if not hasattr(cmd, "GetResources"):
            cmd.GetResources = _make_get_resources(cmd, _COMMAND_ICONS.get(name, "AA_Wall.svg"))
        if not hasattr(cmd, "IsActive"):
            cmd.IsActive = lambda: True
        Gui.addCommand(name, cmd)
    return True


__all__ = ["register", "COMMANDS"]
