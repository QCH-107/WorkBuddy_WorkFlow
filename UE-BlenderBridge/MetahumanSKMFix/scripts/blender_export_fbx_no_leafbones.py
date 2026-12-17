# -*- coding: utf-8 -*-
# Blender 4.2 后台脚本: 从修好的 .blend 重新导出"骨骼集合与 MetaHuman 骨架匹配"的蒙皮 FBX。
# 关键点(踩坑总结):
#   1) add_leaf_bones=False —— 否则 Blender 自动为每根叶子骨追加 "*_end" 末端骨,
#      UE 旧 FBX 管线会把它当成"目标骨架缺失的骨骼", 触发自动向共享骨架加骨/合并失败/不兼容骨架。
#   2) 只选 Armature + Mesh (use_selection=True, object_types={'ARMATURE','MESH'}) ——
#      不要把同名 Empty 父物体带进去, 否则空节点会被旧管线当成根骨(多出一根 "SKM_..." 骨)。
#   3) 其余参数沿用与原始导出一致的默认: -Z Forward / Y Up, Apply Unit, global_scale=1,
#      FBX_SCALE_NONE, mesh_smooth_type='OFF', use_mesh_modifiers=False, bake_anim=False。
# 用法:
#   blender -b -P blender_export_fbx_no_leafbones.py -- <in.blend> <out.fbx> \
#       [mesh=<网格对象名, 默认 SKM_衣服包裹完成.001>] [arm=<骨架对象名, 默认 root>]
import bpy, sys

argv = sys.argv[sys.argv.index("--") + 1:]
IN_BLEND, OUT_FBX = argv[0], argv[1]
STRL = {}
for a in argv[2:]:
    if "=" in a:
        k, v = a.split("=", 1)
        STRL[k] = v
MESH_OBJ = STRL.get("mesh", "SKM_衣服包裹完成.001")
ARM_OBJ = STRL.get("arm", "root")

bpy.ops.wm.open_mainfile(filepath=IN_BLEND)
arm = bpy.data.objects[ARM_OBJ]
mesh = bpy.data.objects[MESH_OBJ]
for o in bpy.context.view_layer.objects:
    o.select_set(False)
arm.select_set(True)
mesh.select_set(True)
bpy.context.view_layer.objects.active = arm
bpy.ops.export_scene.fbx(
    filepath=OUT_FBX,
    use_selection=True,
    object_types={'ARMATURE', 'MESH'},
    add_leaf_bones=False,          # ★ 必关
    bake_anim=False,
    mesh_smooth_type='OFF',
    axis_forward='-Z', axis_up='Y',
    apply_unit_scale=True, global_scale=1.0,
    apply_scale_options='FBX_SCALE_NONE',
    use_mesh_modifiers=False,
)
n_bones = len(arm.data.bones)
print("EXPORTED %s | armature bones=%d (no leaf bones)" % (OUT_FBX, n_bones))
