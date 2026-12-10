# -*- coding: utf-8 -*-
"""betterOBJExporter —— 按颜色/分组赋材质，逐对象导出 OBJ + MTL

把「逐个模型带材质导出」的流程固化成一个可复用的导出器：
  1. 遍历文档（或选中对象），剔除无几何 / 草图 / 基准 / 聚合容器等非实体对象
  2. 镜像件（Part::Mirroring）连带导出它的原始件——原始件常常不在任何组里，
     只导镜像会丢掉原始那一半；并在报告里点名「未导出的原始件」
  3. 读取每个对象的 ShapeColor，按颜色归并成材质（颜色 -> 材质名，可在材质表里改）
  4. 支持「按所属组覆盖材质名」：颜色不变，但材质槽独立（例如楼梯桁架不并入围护墙）
  5. 每个对象单独 tessellate 成三角网，顶点按 3 位小数去重，索引全局连续
  6. 输出标准 OBJ + MTL：mtllib / newmtl / Ka / Kd / Ks / Ns / d / illum / usemtl / o / f

FreeCAD 导出类型入口为 export(exportList, filename, colors=None)。
"""

import os
import json
import time

import FreeCAD as App

ADDON = "betterOBJExporter"
# 本文件位于 <addon>/betterOBJExporter/__init__.py，材质表放在插件根目录
PKG_DIR = os.path.dirname(os.path.abspath(__file__))
ADDON_DIR = os.path.dirname(PKG_DIR)
DEFAULT_TABLE_FILE = os.path.join(ADDON_DIR, "materials.json")
PARAM_PATH = "User parameter:BaseApp/Preferences/Mod/betterOBJExporter"

# 这些类型本身不是可导出的实体，直接跳过。
# 注意：PartDesign::Body 不在此列——Body 承载实体几何，而它的 Pad/Pocket 特征会被跳过，
#       只保留 Body 就刚好一份几何，不会重复。
SKIP_TYPES = {
    "App::Line",
    "App::Plane",
    "App::Point",
    "App::Origin",
    "App::DocumentObjectGroup",
    "App::GeometryPython",
    "App::Part",
    "App::LinkGroup",
    "Sketcher::SketchObject",
    "PartDesign::Pad",
    "PartDesign::Pocket",
    "PartDesign::Revolution",
    "PartDesign::Groove",
    "PartDesign::FeatureBase",
    "PartDesign::Sketch",
    "PartDesign::ShapeBinder",
    "PartDesign::SubShapeBinder",
}
# 装修用的角标、聚合容器（按名字兜底）
SKIP_NAME_PREFIX = ("BuildingPart", "Origin", "X_Axis", "Y_Axis", "Z_Axis", "XY_Plane",
                    "XZ_Plane", "YZ_Plane")

# 派生类对象：Shape 只是「源对象」的镜像副本。
# 关键点——源对象常常不进任何组（只被镜像引用），一旦「按组/按选择」导出，
# 源件会被静默漏掉，导出的模型就只剩镜像那一半。值 = 指向源件的属性名。
# 只登记「删掉源件就等于丢几何」的类型：阵列(Part::FeaturePython)的 Shape 自带副本，不能算。
DERIVED_SOURCE_PROP = {
    "Part::Mirroring": "Source",
}

DEFAULT_OPTIONS = {
    "deflection": 0.5,     # 线性细分精度 mm（越小越精细、文件越大）
    "scale": 1.0,          # 坐标缩放（0.001 = mm -> m）
    "visible_only": False,  # 只导出可见对象
    "dedupe": True,        # 顶点去重
    "precision": 3,        # 顶点去重的小数位
    "use_group_override": True,  # 启用按组覆盖材质名
    "include_mirror_source": True,  # 导出镜像件时连带导出其原始件
    "sort": True,          # 按（组, 标签）排序输出，便于阅读
    "ask": True,           # 从界面导出时先弹选项面板
    "report": True,        # 导出后弹出统计
}


# --------------------------------------------------------------------------
# 参数与材质表
# --------------------------------------------------------------------------
def load_options():
    opts = dict(DEFAULT_OPTIONS)
    try:
        pg = App.ParamGet(PARAM_PATH)
        for k, v in DEFAULT_OPTIONS.items():
            if isinstance(v, bool):
                opts[k] = pg.GetBool(k, v)
            elif isinstance(v, int):
                opts[k] = pg.GetInt(k, int(v))
            else:
                opts[k] = pg.GetFloat(k, float(v))
    except Exception:
        pass
    return opts


def save_options(opts):
    try:
        pg = App.ParamGet(PARAM_PATH)
        for k, v in opts.items():
            if k not in DEFAULT_OPTIONS:
                continue
            if isinstance(DEFAULT_OPTIONS[k], bool):
                pg.SetBool(k, bool(v))
            elif isinstance(DEFAULT_OPTIONS[k], int):
                pg.SetInt(k, int(v))
            else:
                pg.SetFloat(k, float(v))
    except Exception:
        pass


def user_table_path():
    return os.path.join(App.getUserAppDataDir(), ADDON + "_materials.json")


def _read_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def load_table():
    """内置表 + 用户覆盖表（用户表优先）。返回 dict(materials=list, group_overrides=list)。"""
    table = {"materials": [], "group_overrides": []}
    if os.path.exists(DEFAULT_TABLE_FILE):
        try:
            base = _read_json(DEFAULT_TABLE_FILE)
            table["materials"] = list(base.get("materials") or [])
            table["group_overrides"] = list(base.get("group_overrides") or [])
        except Exception as e:
            App.Console.PrintWarning("[betterOBJExporter] 读取内置材质表失败: %s\n" % e)
    up = user_table_path()
    if os.path.exists(up):
        try:
            usr = _read_json(up)
            mats = {mat_key(m.get("rgb")): m for m in table["materials"]}
            for m in usr.get("materials") or []:
                mats[mat_key(m.get("rgb"))] = m
            table["materials"] = list(mats.values())
            if usr.get("group_overrides") is not None:
                table["group_overrides"] = list(usr["group_overrides"])
        except Exception as e:
            App.Console.PrintWarning("[betterOBJExporter] 读取用户材质表失败: %s\n" % e)
    return table


def save_user_table(table):
    data = {
        "version": 1,
        "materials": table.get("materials") or [],
        "group_overrides": table.get("group_overrides") or [],
    }
    with open(user_table_path(), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return user_table_path()


# --------------------------------------------------------------------------
# 颜色 / 材质名
# --------------------------------------------------------------------------
def _rgb(x):
    return tuple(round(float(v), 3) for v in x[:3])


def mat_key(rgb):
    return "%.3f,%.3f,%.3f" % _rgb(rgb)


def rgb_to_hex(rgb):
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(round(v * 255)))) for v in _rgb(rgb))


def object_color(obj, colors=None):
    """取对象显示色；无 GUI 时退回 colors 字典或默认灰。"""
    if colors:
        for k in (obj.Name, obj.Label):
            if k in colors:
                try:
                    return _rgb(colors[k])
                except Exception:
                    pass
    vo = getattr(obj, "ViewObject", None)
    if vo is not None:
        try:
            return _rgb(vo.ShapeColor)
        except Exception:
            pass
    return (0.8, 0.8, 0.8)


# --------------------------------------------------------------------------
# 对象遍历
# --------------------------------------------------------------------------
def _skip(obj):
    if obj.TypeId in SKIP_TYPES:
        return True
    for p in SKIP_NAME_PREFIX:
        if obj.Name.startswith(p):
            return True
    return False


def _visible(obj):
    vo = getattr(obj, "ViewObject", None)
    if vo is None:
        return True
    try:
        return bool(vo.Visibility)
    except Exception:
        return True


def exportable(obj):
    """对象是不是「可导出的实体」。

    过滤掉：草图/基准/PLANE/聚合容器（_skip）、没有 Shape、形体为空、
    坐标异常（>1e6，多半是坏几何）、体积为 0（开口壳体/纯线框）。
    collect() 与依赖审计共用这一套判定，避免两处标准不一致。
    """
    if _skip(obj):
        return False
    sh = getattr(obj, "Shape", None)
    if sh is None or sh.isNull():
        return False
    try:
        bb = sh.BoundBox
        if abs(bb.XMin) > 1e6 or abs(bb.XMax) > 1e6:
            return False
        return sh.Volume > 0.0
    except Exception:
        return False


def group_index(doc):
    """对象名 -> 所属组名列表（含嵌套的上级组）"""
    parents = {}

    def walk(group, chain):
        for child in getattr(group, "Group", []):
            parents.setdefault(child.Name, [])
            for g in chain:
                if g not in parents[child.Name]:
                    parents[child.Name].append(g)
            if child.TypeId == "App::DocumentObjectGroup" or hasattr(child, "Group"):
                walk(child, chain + [child.Name])

    for o in doc.Objects:
        if o.TypeId == "App::DocumentObjectGroup":
            if not parents.get(o.Name):
                walk(o, [o.Name])
    return parents


def collect(doc, objects=None, options=None, colors=None, info=None):
    """返回 [(obj, rgb, groups)]

    info（可选 dict）：回填 {"added": [连带加入的镜像原始件...]}，
    供导出报告告诉用户「这次多带了哪些东西」。
    """
    opts = dict(DEFAULT_OPTIONS)
    opts.update(options or {})
    if objects:
        roots = list(objects)
    else:
        # 以整份文档为根：组会展开成子对象，未入组的散件（如独立墙体、线脚扫掠）
        # 也不会被漏掉。seen 去重，组与子对象重复出现只算一次。
        roots = list(doc.Objects)

    gmap = group_index(doc)
    seen = set()
    out = []

    def push(o):
        if o.Name in seen:
            return
        seen.add(o.Name)
        if not exportable(o):
            return
        if opts["visible_only"] and not _visible(o):
            return
        out.append((o, object_color(o, colors), gmap.get(o.Name, [])))

    def expand(items):
        for it in items:
            if it.TypeId == "App::DocumentObjectGroup" or (
                hasattr(it, "Group") and it.TypeId.startswith("App::")
            ):
                push(it)
                expand(list(getattr(it, "Group", [])))
            else:
                push(it)

    expand(roots)

    # ---------- 镜像件连带原始件 ----------
    # 场景：建模时把「檐沟排水」镜像到对面墙上，镜像件被拖进某个组，
    # 原始件却留在组外。此时按组/按选择导出，拿到的只有镜像那一半。
    # 这里顺着 Source 把原始件也拉进来——镜像件的 Shape 是副本，源件补上不会重复。
    added = []
    if opts.get("include_mirror_source", True):
        def adopt_source(o, depth=0):
            if depth > 8:
                return
            prop = DERIVED_SOURCE_PROP.get(o.TypeId)
            if not prop:
                return
            src = getattr(o, prop, None)
            if src is None or getattr(src, "Name", None) in seen:
                return
            if not exportable(src):
                return
            if opts["visible_only"] and not _visible(src):
                return
            push(src)
            added.append(src)
            adopt_source(src, depth + 1)

        for entry in list(out):
            adopt_source(entry[0])
    if info is not None:
        info["added"] = added

    if opts["sort"]:
        def key(entry):
            o, _c, gs = entry
            return (gs[0] if gs else "", o.Label or o.Name)
        out.sort(key=key)
    return out


def audit_derived_sources(entries):
    """找出「镜像件导出了、但它镜像的原始件没导出」的情况。

    只在关掉 include_mirror_source 时才会真的丢几何，但无论开关如何都值得
    报出来——否则用户只会看到 Blender 里少了半边，不知道是导出器干的。
    返回 [(源件, [引用它的镜像件...])]，按标签排序。
    """
    have = {o.Name for o, _c, _g in entries}
    miss = {}
    for o, _c, _g in entries:
        prop = DERIVED_SOURCE_PROP.get(o.TypeId)
        if not prop:
            continue
        src = getattr(o, prop, None)
        if src is None or getattr(src, "Name", None) in have:
            continue
        if not exportable(src):
            continue
        miss.setdefault(src, []).append(o)
    return sorted(miss.items(), key=lambda kv: (kv[0].Label or kv[0].Name))


# --------------------------------------------------------------------------
# 材质决议
# --------------------------------------------------------------------------
def resolve(entries, table, options=None):
    """给每个对象定材质名。返回 (materials, assigned)
    materials: {key: {"name","cn","rgb","ks","ns","illum"}}
    assigned:  [(obj, material_key)]
    """
    opts = dict(DEFAULT_OPTIONS)
    opts.update(options or {})

    by_color = {}
    for m in table.get("materials") or []:
        if not m.get("rgb"):
            continue
        by_color[mat_key(m["rgb"])] = {
            "name": m.get("name") or "Mat",
            "cn": m.get("cn") or "",
            "rgb": _rgb(m["rgb"]),
            "ks": float(m.get("ks", 0.05)),
            "ns": float(m.get("ns", 8.0)),
            "illum": int(m.get("illum", 2)),
        }

    overrides = []
    if opts["use_group_override"]:
        for ov in table.get("group_overrides") or []:
            if ov.get("enabled", True) is False:
                continue
            if not ov.get("group") or not ov.get("rgb"):
                continue
            overrides.append((ov["group"], mat_key(ov["rgb"]),
                              ov.get("name") or "Mat", ov.get("cn") or ""))

    materials = {}
    assigned = []
    used_names = set()

    def alloc_name(base):
        name = base
        i = 2
        while name in used_names:
            name = "%s_%d" % (base, i)
            i += 1
        used_names.add(name)
        return name

    for obj, rgb, groups in entries:
        ckey = mat_key(rgb)
        pick = None
        for gname, gkey, mname, mcn in overrides:
            if gkey == ckey and gname in groups:
                pick = (mname, mcn)
                break
        base = by_color.get(ckey)
        if pick:
            key = "G|" + ckey + "|" + pick[0]
            if key not in materials:
                materials[key] = {
                    "name": alloc_name(pick[0]),
                    "cn": pick[1] or (base["cn"] if base else ""),
                    "rgb": rgb,
                    "ks": base["ks"] if base else 0.05,
                    "ns": base["ns"] if base else 8.0,
                    "illum": base["illum"] if base else 2,
                }
        else:
            key = ckey
            if key not in materials:
                if base:
                    materials[key] = dict(base, name=alloc_name(base["name"]))
                else:
                    materials[key] = {
                        "name": alloc_name("Mat_" + rgb_to_hex(rgb).lstrip("#")),
                        "cn": "未登记颜色 %s" % rgb_to_hex(rgb),
                        "rgb": rgb,
                        "ks": 0.05,
                        "ns": 8.0,
                        "illum": 2,
                    }
        assigned.append((obj, key))
    return materials, assigned


# --------------------------------------------------------------------------
# 导出
# --------------------------------------------------------------------------
class _Writer:
    """带缓冲的文本写入器"""

    def __init__(self, fh, flush_every=20000):
        self.fh = fh
        self.buf = []
        self.n = 0
        self.flush_every = flush_every

    def write(self, s):
        self.buf.append(s)
        self.n += 1
        if self.n >= self.flush_every:
            self.fh.write("".join(self.buf))
            self.buf = []
            self.n = 0

    def close(self):
        if self.buf:
            self.fh.write("".join(self.buf))
            self.buf = []


def export_obj(filename, options=None, objects=None, doc=None, colors=None, table=None):
    """执行导出，返回统计 dict"""
    t0 = time.time()
    opts = dict(DEFAULT_OPTIONS)
    opts.update(options or {})
    doc = doc or App.ActiveDocument
    if doc is None:
        raise RuntimeError("没有打开的文档")
    table = table or load_table()

    info = {}
    entries = collect(doc, objects, opts, colors, info)
    if not entries:
        raise RuntimeError("没有可导出的几何对象")

    missing = audit_derived_sources(entries)

    materials, assigned = resolve(entries, table, opts)

    base, _ext = os.path.splitext(filename)
    mtl_file = base + ".mtl"
    scale = float(opts.get("scale") or 1.0)
    nd = int(opts.get("precision", 3))
    dedupe = bool(opts.get("dedupe", True))
    defl = float(opts.get("deflection", 0.5))
    unit_note = "mm" if abs(scale - 1.0) < 1e-12 else "缩放 %.6g" % scale

    # ---------- MTL ----------
    with open(mtl_file, "w", encoding="utf-8", newline="\n") as fm:
        fm.write("# %s 材质库 / 由 %s 按对象颜色生成\n" % (os.path.basename(base), ADDON))
        fm.write("# %s\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
        for key, mat in materials.items():
            r, g, b = mat["rgb"]
            fm.write("\n# %s  RGB(%.3f, %.3f, %.3f)  %s\n"
                     % (mat["cn"] or mat["name"], r, g, b, rgb_to_hex(mat["rgb"])))
            fm.write("newmtl %s\n" % mat["name"])
            fm.write("Ka %.4f %.4f %.4f\n" % (r * 0.6, g * 0.6, b * 0.6))
            fm.write("Kd %.4f %.4f %.4f\n" % (r, g, b))
            fm.write("Ks %.4f %.4f %.4f\n" % (mat["ks"], mat["ks"], mat["ks"]))
            fm.write("Ns %.1f\n" % mat["ns"])
            fm.write("d 1.0\n")
            fm.write("illum %d\n" % mat["illum"])

    # ---------- OBJ ----------
    buckets = {}
    for obj, key in assigned:
        buckets.setdefault(key, []).append(obj)

    nv = 0
    nf = 0
    nobj = 0
    stats = []
    skipped = []

    with open(filename, "w", encoding="utf-8", newline="\n") as fo:
        w = _Writer(fo)
        w.write("# %s\n" % os.path.basename(filename))
        w.write("# 由 FreeCAD %s + %s 导出\n" % (".".join(App.Version()[:3]), ADDON))
        w.write("# 单位: %s   Z 轴向上   对象 %d 个   材质 %d 种\n"
                % (unit_note, len(entries), len(materials)))
        if info.get("added"):
            w.write("# 其中 %d 个镜像原始件由 include_mirror_source 连带导出\n"
                    % len(info["added"]))
        if missing:
            w.write("# !! 警告: %d 个镜像原始件未导出（%s）\n"
                    % (len(missing), ", ".join(s for s, _m in missing[:6])))
        w.write("# 时间: %s\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
        w.write("mtllib %s\n" % os.path.basename(mtl_file))

        for key, mat in materials.items():
            w.write("\n# ==================== %s (%s) ====================\n"
                    % (mat["name"], mat["cn"] or ""))
            w.write("usemtl %s\n" % mat["name"])
            gv = 0
            gf = 0
            for obj in buckets.get(key, []):
                try:
                    pts, tris = obj.Shape.tessellate(defl)
                except Exception as e:
                    skipped.append((obj.Name, "tess:" + str(e)[:40]))
                    continue
                if not tris:
                    skipped.append((obj.Name, "no-face"))
                    continue

                label = (obj.Label or obj.Name).replace("\n", " ")
                w.write("o %s\n" % label)
                vmap = {}
                vbuf = []
                fbuf = []
                for p in pts:
                    if dedupe:
                        k = (round(p.x, nd), round(p.y, nd), round(p.z, nd))
                        if k in vmap:
                            continue
                        vmap[k] = nv + 1
                        nv += 1
                    else:
                        k = (p.x, p.y, p.z)
                        vmap[len(vmap)] = nv + 1
                        nv += 1
                    vbuf.append("v %.3f %.3f %.3f\n" % (k[0] * scale, k[1] * scale, k[2] * scale))

                if dedupe:
                    for t in tris:
                        try:
                            a = vmap[(round(pts[t[0]].x, nd), round(pts[t[0]].y, nd), round(pts[t[0]].z, nd))]
                            b = vmap[(round(pts[t[1]].x, nd), round(pts[t[1]].y, nd), round(pts[t[1]].z, nd))]
                            c = vmap[(round(pts[t[2]].x, nd), round(pts[t[2]].y, nd), round(pts[t[2]].z, nd))]
                        except KeyError:
                            continue
                        fbuf.append("f %d %d %d\n" % (a, b, c))
                else:
                    for t in tris:
                        fbuf.append("f %d %d %d\n" % (vmap[t[0]], vmap[t[1]], vmap[t[2]]))

                for line in vbuf:
                    w.write(line)
                for line in fbuf:
                    w.write(line)
                gv += len(vmap)
                gf += len(fbuf)
                nobj += 1
            w.write("# %s: %d 对象, %d 顶点, %d 面\n"
                    % (mat["name"], len(buckets.get(key, [])), gv, gf))
            stats.append((mat["name"], mat["cn"], len(buckets.get(key, [])), gv, gf))
            nf += gf
        w.close()

    out = {
        "obj": filename,
        "mtl": mtl_file,
        "objects": nobj,
        "vertices": nv,
        "faces": nf,
        "materials": stats,
        "skipped": skipped,
        "added_sources": [o.Label or o.Name for o in info.get("added", [])],
        "missing_sources": [(s.Label or s.Name, [m.Label or m.Name for m in ms])
                            for s, ms in missing],
        "seconds": round(time.time() - t0, 2),
        "obj_mb": round(os.path.getsize(filename) / 1048576.0, 2),
        "mtl_kb": round(os.path.getsize(mtl_file) / 1024.0, 1),
    }
    if opts.get("report"):
        report(out)
    return out


def report(st):
    c = App.Console
    c.PrintMessage("\n=== betterOBJExporter 导出完成 (%.2fs) ===\n" % st["seconds"])
    c.PrintMessage("对象 %d | 顶点 %d | 三角面 %d | 材质 %d\n"
                   % (st["objects"], st["vertices"], st["faces"], len(st["materials"])))
    for name, cn, no, gv, gf in st["materials"]:
        c.PrintMessage("  %-16s %-16s 对象 %-4d 顶点 %-8d 面 %d\n" % (name, cn or "", no, gv, gf))
    added = st.get("added_sources") or []
    if added:
        c.PrintMessage("  连带导出镜像原始件 %d 个: %s\n"
                       % (len(added), ", ".join(added[:10]) + ("..." if len(added) > 10 else "")))
    missing = st.get("missing_sources") or []
    if missing:
        c.PrintWarning("  !! %d 个镜像原始件未导出，模型会缺这一半: %s\n"
                       % (len(missing), ", ".join(s for s, _m in missing[:10])))
    if st["skipped"]:
        c.PrintWarning("  跳过 %d 个: %s\n" % (len(st["skipped"]), st["skipped"][:8]))
    c.PrintMessage("OBJ %.1f MB | MTL %.1f KB\n" % (st["obj_mb"], st["mtl_kb"]))
    c.PrintMessage("  %s\n\n" % st["obj"])


# --------------------------------------------------------------------------
# FreeCAD 导出类型入口
# --------------------------------------------------------------------------
# FreeCAD 的派发逻辑（在报告视图里能看到它生成的代码）：
#   import betterOBJExporter
#   if hasattr(betterOBJExporter, "exportOptions"):
#       options = betterOBJExporter.exportOptions(filename)
#       betterOBJExporter.export(objs, filename, options)
#   else:
#       betterOBJExporter.export(objs, filename)
# 所以下面这两个函数就是「导出对话框」这条链路的接入口。
# --------------------------------------------------------------------------
def exportOptions(filename):
    """选定文件名之后、真正导出之前被调用——正好用来弹选项面板。"""
    opts = load_options()
    if not (App.GuiUp and opts.get("ask", True)):
        return opts
    try:
        from .ui import OptionsDialog
    except Exception:
        return opts
    dlg = OptionsDialog(filename, opts)
    if not dlg.exec_():
        return {"_cancel": True}
    o = dlg.options()
    save_options(o)
    return o


def export(exportList, filename, options=None):
    """执行导出。options 为 exportOptions() 的返回值，也可直接传 dict。"""
    opts = dict(DEFAULT_OPTIONS)
    if isinstance(options, dict):
        if options.get("_cancel"):
            App.Console.PrintWarning("[betterOBJExporter] 已取消导出\n")
            return None
        opts.update(options)
    else:
        # 被脚本直接调用的情况：读记住的选项，必要时补弹面板
        opts.update(load_options())
        if opts.get("ask", True) and App.GuiUp:
            o = exportOptions(filename)
            if isinstance(o, dict) and o.get("_cancel"):
                return None
            if isinstance(o, dict):
                opts.update(o)

    try:
        st = export_obj(filename, opts, objects=exportList)
    except Exception as e:
        if App.GuiUp:
            from PySide import QtWidgets

            QtWidgets.QMessageBox.critical(None, ADDON, "导出失败：\n%s" % e)
        raise
    if opts.get("report", True) and App.GuiUp:
        from .ui import ResultDialog

        ResultDialog(st).exec_()
    return st
