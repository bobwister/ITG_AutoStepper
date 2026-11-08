import bpy, sys, os
blend, out = sys.argv[-2], sys.argv[-1]
os.makedirs(out, exist_ok=True)
def run(level, name, fbx):
    bpy.ops.wm.open_mainfile(filepath=blend)
    rig = bpy.data.objects["RobotRig"]
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    for ob in meshes:
        for md in list(ob.modifiers):
            if md.type == "SUBSURF":
                if level == 0:
                    ob.modifiers.remove(md)
                else:
                    md.levels = level
        with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob]):
            for md in list(ob.modifiers):
                if md.type != "ARMATURE":
                    bpy.ops.object.modifier_apply(modifier=md.name)
    bpy.ops.object.select_all(action="DESELECT")
    for ob in meshes: ob.select_set(True)
    act = meshes[0]
    bpy.context.view_layer.objects.active = act
    bpy.ops.object.join()
    act.name = act.data.name = "Roboticks"
    rig.name = "RoboticksRig"; rig.data.name = "RoboticksRig"
    rig.select_set(True)
    tris = sum(len(p.vertices) - 2 for p in act.data.polygons)
    print(name, "objects", len([o for o in bpy.data.objects if o.type=='MESH']), "tris", tris,
          "mats", len(act.data.materials), "vgroups", len(act.vertex_groups))
    bpy.ops.export_scene.gltf(filepath=os.path.join(out, name + ".glb"), export_format="GLB",
        use_selection=True, export_apply=False, export_animations=True,
        export_animation_mode="ACTIONS", export_skins=True, export_yup=True)
    if fbx:
        bpy.ops.export_scene.fbx(filepath=os.path.join(out, name + ".fbx"), use_selection=True,
            add_leaf_bones=False, bake_anim=True, bake_anim_use_all_actions=True,
            bake_anim_use_nla_strips=False, axis_forward="-Z", axis_up="Y")
    if level == 1:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, name + ".blend"))
run(1, "roboticks", True)
run(0, "roboticks_lite", True)
