"""Turnaround renders of the robot in a separate scene ("V3_Preview"), main scene untouched.
Globals: OUT (folder), VIEWS (list of names), ACTION (None or (name, frame)), RES (w, h), SUBDIV (simplify level)
"""
import bpy, math, os
from mathutils import Vector

OUT = globals().get("OUT")
VIEWS = globals().get("VIEWS", ["front", "side", "back", "threeq"])
ACTION = globals().get("ACTION")
RES = globals().get("RES", (520, 940))
SUBDIV = globals().get("SUBDIV", 2)
CENTER = Vector(globals().get("CENTER", (0, 0, 0.9)))
SCALE = globals().get("SCALE", 2.0)
PREFIX = globals().get("PREFIX", "")

main = bpy.data.scenes["Scene"] if "Scene" in bpy.data.scenes else bpy.context.scene
pv = bpy.data.scenes.get("V3_Preview") or bpy.data.scenes.new("V3_Preview")
# link the robot objects
for ob in main.objects:
    if ob.type in ("MESH", "ARMATURE") and ob.name not in pv.collection.all_objects:
        pv.collection.objects.link(ob)
for ob in list(pv.collection.objects):
    if ob.type in ("MESH", "ARMATURE") and ob.name not in main.objects:
        pv.collection.objects.unlink(ob)
for c in main.collection.children:
    if c.name not in pv.collection.children:
        pv.collection.children.link(c)

def get(name, kind, data_fn):
    ob = bpy.data.objects.get(name)
    if not ob:
        ob = bpy.data.objects.new(name, data_fn())
    if ob.name not in pv.collection.objects:
        pv.collection.objects.link(ob)
    return ob

cam = get("PV_Cam", "CAMERA", lambda: bpy.data.cameras.new("PV_Cam"))
cam.data.type = "ORTHO"
cam.data.ortho_scale = SCALE
pv.camera = cam

def light(name, kind, energy, loc, size=1.0, color=(1, 1, 1)):
    ob = get(name, "LIGHT", lambda: bpy.data.lights.new(name, kind))
    ob.data.energy = energy
    ob.data.color = color
    if kind == "AREA":
        ob.data.size = size
    ob.location = loc
    d = Vector((0, 0, 0.95)) - Vector(loc)
    ob.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    return ob

light("PV_Key", "AREA", 450, (-2.2, -3.0, 2.8), 2.5)
light("PV_Fill", "AREA", 180, (2.8, -2.0, 1.4), 3.0, (0.85, 0.9, 1.0))
light("PV_Rim", "AREA", 380, (0.6, 3.2, 2.6), 2.0, (0.8, 0.9, 1.0))
light("PV_Rim2", "AREA", 220, (-2.4, 2.4, 1.0), 2.0)

w = pv.world or bpy.data.worlds.new("PV_World")
pv.world = w
try:
    w.use_nodes = True
except Exception:
    pass
bg = w.node_tree.nodes.get("Background")
if bg:
    bg.inputs[0].default_value = (0.035, 0.038, 0.048, 1)
    bg.inputs[1].default_value = 1.0

r = pv.render
r.engine = "BLENDER_EEVEE"
r.resolution_x, r.resolution_y = RES
r.resolution_percentage = 100
r.film_transparent = False
r.use_simplify = True
r.simplify_subdivision_render = SUBDIV
try:
    pv.eevee.taa_render_samples = 24
except Exception:
    pass
pv.view_settings.view_transform = "AgX"
pv.view_settings.look = "AgX - Medium High Contrast"
pv.view_settings.exposure = globals().get("EXPOSURE", 0.0)
pv.frame_current = main.frame_current

rig = bpy.data.objects.get("RobotRig")
old_action = rig.animation_data.action if rig.animation_data else None
def rest_pose():
    for pb in rig.pose.bones:
        pb.location = (0, 0, 0)
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.rotation_euler = (0, 0, 0)
        pb.scale = (1, 1, 1)
rest_pose()
POSE = globals().get("POSE")
def apply_pose(spec):
    from mathutils import Matrix
    for bname, rots in spec.items():
        b = rig.data.bones[bname]
        B = b.matrix_local.to_3x3()
        q = None
        for ax, deg in rots:
            R = Matrix.Rotation(math.radians(deg), 3, Vector(ax))
            r = (B.inverted() @ R @ B).to_quaternion()
            q = r if q is None else r @ q
        pb = rig.pose.bones[bname]
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = q
if POSE:
    apply_pose(POSE)
if ACTION:
    rig.animation_data.action = bpy.data.actions[ACTION[0]]
    try:
        rig.animation_data.action_slot = rig.animation_data.action_suitable_slots[0]
    except Exception:
        pass
    pv.frame_set(ACTION[1])
else:
    pv.frame_set(1)

VIEW = {
    "front": (0, -1, 0), "back": (0, 1, 0), "side": (-1, 0, 0), "left": (1, 0, 0),
    "threeq": (-0.7, -1, 0.12), "threeq_back": (0.8, 1, 0.1),
}
files = []
for v in VIEWS:
    d = Vector(VIEW[v]).normalized()
    cam.location = CENTER + d * 6
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    path = os.path.join(OUT, f"{PREFIX}{v}.png")
    r.filepath = path
    with bpy.context.temp_override(scene=pv):
        bpy.ops.render.render(write_still=True, scene=pv.name)
    files.append(path)
if ACTION or POSE:
    if ACTION:
        rig.animation_data.action = old_action
    rest_pose()
    main.frame_set(main.frame_current)
result = {"files": files}
