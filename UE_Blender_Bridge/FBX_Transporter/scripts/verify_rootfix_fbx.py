# -*- coding: utf-8 -*-
"""Compare old clean FBX (out_pre_rootfix) vs new clean FBX (out_new): only armature object name must differ."""
import bpy, json, os

PAIRS = {
    "chest": ("D:/blender/_weightpaint_work/armor_weights/out_pre_rootfix/SKM_chest_weights.fbx",
              "D:/blender/_weightpaint_work/armor_weights/out_new/SKM_chest_weights.fbx"),
    "skirt": ("D:/blender/_weightpaint_work/armor_weights/out_pre_rootfix/SKM_skirt_weights.fbx",
              "D:/blender/_weightpaint_work/armor_weights/out_new/SKM_skirt_weights.fbx"),
    "boots": ("D:/blender/_weightpaint_work/armor_weights/out_pre_rootfix/SKM_boots_weights.fbx",
              "D:/blender/_weightpaint_work/armor_weights/out_new/SKM_boots_weights.fbx"),
}
OUT = "D:/blender/_weightpaint_work/armor_weights/verify_rootfix_report.json"


def load(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=path)
    arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
    mesh = next(o for o in bpy.data.objects if o.type == 'MESH')
    bones = [(b.name, b.parent.name if b.parent else None, tuple(round(c, 6) for c in b.head_local))
             for b in arm.data.bones]
    vg = {g.index: g.name for g in mesh.vertex_groups}
    verts = []
    for v in mesh.data.vertices:
        ws = sorted((vg[g.group], round(g.weight, 6)) for g in v.groups)
        verts.append((tuple(round(c, 6) for c in v.co), tuple(ws)))
    return {
        "arm_name": arm.name, "arm_data": arm.data.name, "mesh_name": mesh.name,
        "bones": bones,
        "verts": verts,
        "polys": len(mesh.data.polygons),
        "mat_slots": [s.material.name if s.material else None for s in mesh.material_slots],
    }


rep = {}
for tag, (a_path, b_path) in PAIRS.items():
    A = load(a_path)
    B = load(b_path)
    r = {
        "old_arm": A["arm_name"], "new_arm": B["arm_name"], "new_arm_data": B["arm_data"],
        "mesh_name_equal": A["mesh_name"] == B["mesh_name"],
        "bone_count": [len(A["bones"]), len(B["bones"])],
        "bones_equal": A["bones"] == B["bones"],
        "verts_equal": A["verts"] == B["verts"],
        "n_verts": [len(A["verts"]), len(B["verts"])],
        "polys": [A["polys"], B["polys"]],
        "mat_slots_equal": A["mat_slots"] == B["mat_slots"],
    }
    r["ok"] = (r["new_arm"] == "root" and r["bones_equal"] and r["verts_equal"]
               and r["polys"][0] == r["polys"][1] and r["mat_slots_equal"] and r["mesh_name_equal"])
    rep[tag] = r
    print("[verify]", tag, json.dumps(r, ensure_ascii=False))

with open(OUT, "w", encoding="utf-8") as fh:
    json.dump(rep, fh, ensure_ascii=False, indent=1)
print("[verify] DONE")
