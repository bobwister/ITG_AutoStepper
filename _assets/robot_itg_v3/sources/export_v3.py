"""Exports of the v3 robot (open file with the joined "Robot" + "RobotRig").
Globals: OUT (folder), NAME (file stem), FBX (bool)."""
import bpy, os
OUT = globals()["OUT"]; NAME = globals()["NAME"]; FBX = globals().get("FBX", True)
rig = bpy.data.objects["RobotRig"]; robot = bpy.data.objects["Robot"]
for pb in rig.pose.bones:
    pb.location = (0, 0, 0); pb.rotation_quaternion = (1, 0, 0, 0); pb.scale = (1, 1, 1)
vl = bpy.context.view_layer
for ob in vl.objects:
    ob.select_set(False)
robot.select_set(True); rig.select_set(True); vl.objects.active = rig
sel = [robot, rig]
with bpy.context.temp_override(selected_objects=sel, active_object=rig, object=rig):
    bpy.ops.export_scene.gltf(filepath=os.path.join(OUT, NAME + ".glb"), export_format="GLB",
        use_selection=True, export_apply=False, export_animations=True,
        export_animation_mode="ACTIONS", export_skins=True, export_yup=True)
    if FBX:
        bpy.ops.export_scene.fbx(filepath=os.path.join(OUT, NAME + ".fbx"), use_selection=True,
            add_leaf_bones=False, bake_anim=True, bake_anim_use_all_actions=True,
            bake_anim_use_nla_strips=False, axis_forward="-Z", axis_up="Y")
tris = sum(len(p.vertices) - 2 for p in robot.data.polygons)
result = {"name": NAME, "tris": tris, "size": os.path.getsize(os.path.join(OUT, NAME + ".glb"))}
