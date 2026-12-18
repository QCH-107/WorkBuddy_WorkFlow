"""Clean armor SKM FBX (exported from Blender with accidental Add-Leaf-Bones) for UE reimport.

Usage:
  blender -b --factory-startup -P clean_armor_fbx.py -- <in_fbx> <out_fbx> [<in_fbx> <out_fbx> ...]
"""
import bpy, sys, os

argv = sys.argv[sys.argv.index("--") + 1:]
pairs = [(argv[i], argv[i + 1]) for i in range(0, len(argv), 2)]

for src, dst in pairs:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=src)
    arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    meshes = [o for o in bpy.data.objects if o.type == 'MESH']
    others = [o for o in bpy.data.objects if o.type not in ('ARMATURE', 'MESH')]
    assert len(arms) == 1 and len(meshes) == 1 and not others, (arms, meshes, others)
    arm, mesh = arms[0], meshes[0]
    bones = arm.data.bones
    ends = [b.name for b in bones if b.name.endswith('_end')]
    real_before = [b.name for b in bones if not b.name.endswith('_end')]
    print(f"[clean] {os.path.basename(src)}: bones={len(bones)} ends={len(ends)} real={len(real_before)}")

    # Any vertex group bound to an *_end bone? (should be none; report)
    vg_ends = [g.name for g in mesh.vertex_groups if g.name.endswith('_end')]
    if vg_ends:
        print(f"[clean] WARNING: vertex groups bound to end bones: {vg_ends[:10]}")

    # Remove leaf bones in edit mode
    if ends:
        bpy.context.view_layer.objects.active = arm
        arm.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        eb = arm.data.edit_bones
        removed = 0
        # remove tips first (they are leaves); iterate a few passes to be safe
        for _ in range(3):
            todo = [b for b in eb if b.name.endswith('_end')]
            if not todo:
                break
            for b in todo:
                eb.remove(b)
                removed += 1
        bpy.ops.object.mode_set(mode='OBJECT')
        print(f"[clean] removed edit bones: {removed}")

    # Remove end vertex groups if any
    for name in vg_ends:
        g = mesh.vertex_groups.get(name)
        if g:
            mesh.vertex_groups.remove(g)

    real_after = [b.name for b in arm.data.bones]
    assert real_after == real_before, "bone list changed unexpectedly"
    assert not any(n.endswith('_end') for n in real_after)

    # Rename the armature object/data to exactly "root" (the root bone name of metahuman_base_skel).
    # Blender names armature objects after the imported FBX root node; when the FBX was imported into a
    # scene that already had "root", Blender renames it to "root.001"/"root.002". Exporting that name makes
    # UE's FBX importer create a root bone "root_001"/"root_002" instead of "root", which breaks skeleton
    # compatibility ("metahuman_base_skel is missing bones ... root_002" / AssetCheck incompatible skeleton).
    old_arm_name = arm.name
    root_name = "root"
    if old_arm_name != root_name or arm.data.name != root_name:
        arm.name = root_name
        arm.data.name = root_name
        print(f"[clean] armature renamed: {old_arm_name!r} -> {arm.name!r} (data={arm.data.name!r})")

    # Select only armature + mesh for export
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    arm.select_set(True)
    mesh.select_set(True)
    bpy.context.view_layer.objects.active = arm

    os.makedirs(os.path.dirname(dst), exist_ok=True)
    bpy.ops.export_scene.fbx(
        filepath=dst,
        use_selection=True,
        object_types={'ARMATURE', 'MESH'},
        add_leaf_bones=False,
        bake_anim=False,
        mesh_smooth_type='OFF',
        axis_forward='-Z', axis_up='Y',
        apply_unit_scale=True, global_scale=1.0,
        apply_scale_options='FBX_SCALE_NONE',
        use_mesh_modifiers=False,
    )
    print(f"[clean] EXPORTED {dst} size={os.path.getsize(dst)} real_bones={len(real_after)}")
print("[clean] ALL DONE")
