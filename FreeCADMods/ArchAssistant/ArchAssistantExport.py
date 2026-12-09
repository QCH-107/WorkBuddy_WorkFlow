# -*- coding: utf-8 -*-
"""
ArchAssistant 建筑助手 —— 材质与导出模块

职责
----
1. 给 Arch 构件赋材质标记（Material + IfcType + Description）
2. 导出 OBJ（材质名与颜色正确）
3. 经 Blender 中转导出 FBX

关键实现坑（实测锁定，勿改）
-----------------------------
- 原生 importOBJ.export 会递归展开父子结构（幕墙的 o 行变成子网格名），
  导致材质错位 → 必须先把构件转成「无 OutList 的代理对象」再导出。
- 材质颜色取自材质对象的 `Color` 属性（4 元组），
  不是 `Material` 字典（字符串）也不是 `DiffuseColor`（不存在）。
- FreeCAD Label 会自动去重加后缀（Wall_Concrete → Wall_Concrete001），
  材质映射必须用内部 `Name` 双保险。
- 复杂多边形面会被 Blender/UE 导入器丢弃 → 导出前必须预三角化。
- Blender 必须带 `--factory-startup`，否则用户目录里的第三方插件
  会因 GPU API 冲突把导出搞挂。
"""

import os
import re
import shutil
import subprocess
import sys

import FreeCAD as App


# ----------------------------------------------------------------------------
# 材质
# ----------------------------------------------------------------------------

def get_or_create_material(doc, name, color=None, ifc_type=None):
    """取得或创建材质对象。color 为 (r,g,b) 0~1。"""
    import Arch
    for obj in doc.Objects:
        if obj.isDerivedFrom("App::MaterialObjectPython"):
            if obj.Name == name or obj.Label == name:
                if color is not None:
                    try:
                        obj.Color = (color[0], color[1], color[2], 0.0)
                    except Exception:
                        pass
                return obj
    kwargs = {"name": name}
    if color is not None:
        kwargs["color"] = color
    mat = Arch.makeMaterial(**kwargs)
    if ifc_type and hasattr(mat, "IfcType"):
        try:
            mat.IfcType = ifc_type
        except Exception:
            pass
    return mat


def tag_component(comp, material=None, ifc_type=None, description=None):
    """给构件打上材质标记。返回标记摘要。"""
    if material is not None:
        comp.Material = material
    if ifc_type is not None and hasattr(comp, "IfcType"):
        try:
            comp.IfcType = ifc_type
        except Exception:
            pass
    if description is not None and hasattr(comp, "Description"):
        try:
            comp.Description = description
        except Exception:
            pass
    mat_label = ""
    if getattr(comp, "Material", None) is not None:
        mat_label = comp.Material.Label
    return {
        "object": comp.Name,
        "label": comp.Label,
        "material": mat_label,
        "ifc_type": getattr(comp, "IfcType", ""),
    }


# ----------------------------------------------------------------------------
# 导出：代理 + 预三角化 + 材质名重写
# ----------------------------------------------------------------------------

def build_export_proxies(doc, objects):
    """把 Arch 构件转成无 OutList 的代理 Mesh 对象，Label = 材质名。

    这是绕开 importOBJ 递归展开、保证材质名正确落盘的关键步骤。
    """
    import MeshPart
    proxies = []
    for obj in objects:
        shape = getattr(obj, "Shape", None)
        if shape is None or shape.isNull():
            continue
        real = obj.Material.Label if getattr(obj, "Material", None) is not None else obj.Label
        try:
            mesh = MeshPart.meshFromShape(
                Shape=shape, LinearDeflection=10, AngularDeflection=0.5, Relative=False)
        except Exception:
            continue
        mf = doc.addObject("Mesh::Feature", "AA_" + obj.Name)
        mf.Mesh = mesh
        doc.recompute()
        mf.Label = real
        doc.recompute()
        proxies.append({"src": obj, "proxy": mf, "material": real})
    return proxies


def _material_color(obj):
    """取材质颜色 (r,g,b)。正确来源是材质的 `Color` 属性。"""
    mat = getattr(obj, "Material", None)
    if mat is None:
        return (0.8, 0.8, 0.8)
    try:
        c = mat.Color
        return (float(c[0]), float(c[1]), float(c[2]))
    except Exception:
        pass
    try:
        c = mat.DiffuseColor[0]
        return (float(c[0]), float(c[1]), float(c[2]))
    except Exception:
        return (0.8, 0.8, 0.8)


def export_obj(doc, objects, out_path, proxies=None):
    """导出 OBJ + MTL，材质名与颜色正确。

    返回 (obj_path, mtl_path, 材质列表)
    """
    import importers.importOBJ as imp

    if proxies is None:
        proxies = build_export_proxies(doc, objects)
    if not proxies:
        return (None, None, [])

    out_path = os.path.abspath(out_path)
    mtl_path = os.path.splitext(out_path)[0] + ".mtl"

    imp.export([p["proxy"] for p in proxies], out_path)
    if not os.path.exists(out_path):
        return (None, None, [])

    # 解析 OBJ 的 o 块
    with open(out_path, "r", errors="ignore") as fh:
        lines = fh.read().splitlines()

    mapping = {}
    for p in proxies:
        mapping[p["proxy"].Label] = p["material"]

    blocks = []
    cur_obj = None
    cur = []
    for line in lines:
        if line.startswith("o "):
            if cur_obj is not None:
                blocks.append((cur_obj, cur))
            cur_obj = line[2:].strip()
            cur = []
        elif line.startswith("mtllib") or line.startswith("#"):
            continue
        else:
            cur.append(line)
    if cur_obj is not None:
        blocks.append((cur_obj, cur))

    out_lines = ["# FreeCAD Arch Assistant export", "mtllib %s" % os.path.basename(mtl_path)]
    mtl_entries = []
    for objname, content in blocks:
        real = mapping.get(objname)
        if real is None:
            for lbl, r in mapping.items():
                if objname.startswith(r):
                    real = r
                    break
        if real is None:
            real = objname
        out_lines.append("o %s" % real)
        out_lines.append("usemtl %s" % real)
        for line in content:
            if line.startswith("usemtl "):
                continue
            out_lines.append(line)
        if real not in [x[0] for x in mtl_entries]:
            color = (0.8, 0.8, 0.8)
            for p in proxies:
                if p["material"] == real:
                    color = _material_color(p["src"])
                    break
            mtl_entries.append((real, color))

    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out_lines) + "\n")

    with open(mtl_path, "w", encoding="utf-8") as fh:
        fh.write("# FreeCAD Arch Assistant export\n")
        for name, color in mtl_entries:
            fh.write("newmtl %s\n" % name)
            fh.write("Kd %.4f %.4f %.4f\n" % (color[0], color[1], color[2]))
            fh.write("Ka 0.0000 0.0000 0.0000\n")
            fh.write("Ks 0.0000 0.0000 0.0000\n")
            fh.write("d 1.0\n")
            fh.write("illum 2\n")

    return (out_path, mtl_path, [x[0] for x in mtl_entries])


# ----------------------------------------------------------------------------
# Blender 中转 FBX
# ----------------------------------------------------------------------------

BLENDER_CANDIDATES = [
    r"D:\Blender\blender.exe",
    r"C:\Program Files\Blender Foundation\Blender 4.3\blender.exe",
    r"C:\Program Files\Blender Foundation\Blender 4.2\blender.exe",
    r"C:\Program Files\Blender Foundation\Blender 4.1\blender.exe",
    r"C:\Program Files\Blender Foundation\Blender 3.6\blender.exe",
]


def find_blender():
    for p in BLENDER_CANDIDATES:
        if os.path.exists(p):
            return p
    for root in ("C:\\Program Files\\Blender Foundation", "D:\\Blender", "C:\\Blender"):
        if os.path.isdir(root):
            for dirpath, _dirs, files in os.walk(root):
                for f in files:
                    if f.lower() == "blender.exe":
                        return os.path.join(dirpath, f)
    return None


_FBX_SCRIPT = """
import bpy, sys
argv = sys.argv[sys.argv.index("--")+1:]
src, dst = argv[0], argv[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
if src.lower().endswith(".fbx"):
    bpy.ops.import_scene.fbx(filepath=src)
else:
    bpy.ops.import_scene.obj(filepath=src)
print("AA_IMPORTED:")
for o in bpy.data.objects:
    if o.type == 'MESH':
        print("  AA_MESH:", o.name, "->", [m.name if m else None for m in o.data.materials])
bpy.ops.export_scene.fbx(filepath=dst, use_selection=False, path_mode='COPY',
                         object_types={'MESH','EMPTY'}, apply_unit_scale=True,
                         mesh_smooth_type='FACE', use_mesh_modifiers=True)
print("AA_EXPORTED:", dst)
"""


def export_fbx_via_blender(obj_path, fbx_path, blender_path=None, timeout=300):
    """OBJ → Blender → FBX。

    必须带 --factory-startup，否则用户目录里的第三方插件会因
    GPU API 冲突把导出搞挂（实测踩过）。
    """
    if blender_path is None:
        blender_path = find_blender()
    if not blender_path or not os.path.exists(blender_path):
        return (False, "未找到 Blender 可执行文件")

    script_path = os.path.join(os.path.dirname(os.path.abspath(fbx_path)), "_aa_fbx.py")
    with open(script_path, "w", encoding="utf-8") as fh:
        fh.write(_FBX_SCRIPT)

    cmd = [
        blender_path, "--background", "--factory-startup",
        "--python", script_path, "--", obj_path, fbx_path,
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            encoding="utf-8", errors="ignore")
    except subprocess.TimeoutExpired:
        return (False, "Blender 导出超时（%ds）" % timeout)
    finally:
        try:
            os.remove(script_path)
        except OSError:
            pass

    if not os.path.exists(fbx_path):
        tail = (proc.stderr or "")[-600:] if proc else ""
        return (False, "Blender 未生成 FBX。stderr: %s" % tail)
    return (True, "FBX 已生成: %s (%d 字节)" % (fbx_path, os.path.getsize(fbx_path)))


# ----------------------------------------------------------------------------
# 校验
# ----------------------------------------------------------------------------

def verify_fbx_materials(fbx_path, keywords):
    """在 FBX 二进制里字节级检查材质名是否落盘。"""
    if not os.path.exists(fbx_path):
        return (False, ["文件不存在"])
    with open(fbx_path, "rb") as fh:
        data = fh.read()
    results = []
    ok = True
    for kw in keywords:
        hit = kw.encode("utf-8") in data
        results.append("%s: %s" % (kw, "命中" if hit else "缺失"))
        if not hit:
            ok = False
    return (ok, results)


def cleanup_proxies(doc, proxies):
    """删除导出用的临时代理对象。"""
    for p in proxies or []:
        try:
            doc.removeObject(p["proxy"].Name)
        except Exception:
            pass
