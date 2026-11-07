"""Procedural hard-surface humanoid robot (ITG tutorial robot) — Blender 5.x.

Dark gunmetal core + white armour plates (real thickness via Solidify with
creased rims), emissive light strips, rigid-skinned armature, two actions.
Run: python build.py <outdir>
"""
import bpy, bmesh, math, sys, os
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

OUT = sys.argv[-1] if len(sys.argv) > 1 else "."
os.makedirs(OUT, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = 30
PI = math.pi

# ---------------------------------------------------------------- materials
def mat(name, base, metal=0.0, rough=0.5, coat=0.0, emit=None, strength=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*base, 1)
    b.inputs["Metallic"].default_value = metal
    b.inputs["Roughness"].default_value = rough
    b.inputs["Coat Weight"].default_value = coat
    b.inputs["Coat Roughness"].default_value = 0.06
    if emit:
        b.inputs["Emission Color"].default_value = (*emit, 1)
        b.inputs["Emission Strength"].default_value = strength
    return m

M = {
    "white":   mat("Robot_WhitePlastic", (0.80, 0.82, 0.85), 0.0, 0.3, coat=0.7),
    "grey":    mat("Robot_SteelGrey", (0.42, 0.45, 0.5), 1.0, 0.28),
    "dark":    mat("Robot_Gunmetal", (0.045, 0.05, 0.06), 0.9, 0.36),
    "rubber":  mat("Robot_DarkRubber", (0.02, 0.022, 0.026), 0.0, 0.65),
    "visor":   mat("Robot_Visor", (0.004, 0.006, 0.012), 0.5, 0.05, coat=1.0),
    "cyan":    mat("Robot_EmissiveCyan", (0.02, 0.5, 1.0), 0.0, 0.3, emit=(0.02, 0.55, 1.0), strength=4.0),
    "magenta": mat("Robot_EmissiveMagenta", (1.0, 0.05, 0.5), 0.0, 0.3, emit=(1.0, 0.04, 0.5), strength=4.0),
}

PARTS = []  # (object, bone)


def finish(bm, name, mats, bone, subdiv=2, recalc=True):
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    if recalc:
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(M[m])
    me.shade_smooth()
    ob = bpy.data.objects.new(name, me)
    scene.collection.objects.link(ob)
    if subdiv:
        add_subsurf(ob, subdiv)
    PARTS.append((ob, bone))
    return ob


def add_subsurf(ob, render_levels=2):
    sd = ob.modifiers.new("Subdiv", "SUBSURF")
    sd.levels = min(render_levels, 1)      # export density
    sd.render_levels = render_levels       # render density
    return sd


def sgnpow(x, e):
    return math.copysign(abs(x) ** e, x)


def ring_pt(a, sec):
    s, ru, rv, cu, cv, p = sec[:6]
    rvb = sec[6] if len(sec) > 6 else rv
    c, sn = math.cos(a), math.sin(a)
    u = ru * sgnpow(c, 2 / p)
    v = (rv if sn < 0 else rvb) * sgnpow(sn, 2 / p)
    return s, cu + u, cv + v


def to3(axis, s, u, v):
    return Vector((u, v, s)) if axis == "Z" else Vector((u, s, v))


def _interp(secs, s):
    for a, b in zip(secs, secs[1:]):
        lo, hi = sorted((a[0], b[0]))
        if lo - 1e-9 <= s <= hi + 1e-9:
            t = 0 if b[0] == a[0] else (s - a[0]) / (b[0] - a[0])
            # smoothstep-free linear blend; length may be 6 or 7
            la, lb = list(a), list(b)
            if len(la) < 7: la.append(la[2])
            if len(lb) < 7: lb.append(lb[2])
            return tuple(la[i] + (lb[i] - la[i]) * t for i in range(7))
    s7 = list(secs[-1])
    if len(s7) < 7: s7.append(s7[2])
    return tuple(s7)


def resample(secs, count):
    s0, s1 = secs[0][0], secs[-1][0]
    out = []
    for i in range(count):
        s = s0 + (s1 - s0) * i / (count - 1)
        r = list(_interp(secs, s)); r[0] = s
        out.append(tuple(r))
    return out


# ---------------------------------------------------------------- loft (closed)
def loft(name, secs, mats, bone, n=40, axis="Z", xform=None, mat_fn=None,
         seams=(), seam_mat=1, seam_depth=0.94, cap0=True, cap1=True, subdiv=2, rs=None):
    secs = [tuple(x) for x in secs]
    if rs:
        secs = resample(secs, rs)
    direction = 1 if secs[-1][0] > secs[0][0] else -1
    tags = [False] * len(secs)
    for sp in seams:
        d = 0.0035 * direction
        for off, tag in ((-d, True), (0, True), (d, False)):
            r = list(_interp(secs, sp + off)); r[0] = sp + off
            if off == 0:
                r[1] *= seam_depth; r[2] *= seam_depth; r[6] *= seam_depth
            secs.append(tuple(r)); tags.append(tag)
    order = sorted(range(len(secs)), key=lambda i: secs[i][0] * direction)
    secs = [secs[i] for i in order]; tags = [tags[i] for i in order]
    s0, s1 = secs[0][0], secs[-1][0]
    bm = bmesh.new()
    rings = []
    for sec in secs:
        ring = []
        for k in range(n):
            a = -PI / 2 + 2 * PI * k / n
            co = to3(axis, *ring_pt(a, sec))
            ring.append(bm.verts.new(xform @ co if xform else co))
        rings.append(ring)
    for i in range(len(rings) - 1):
        for k in range(n):
            f = bm.faces.new((rings[i][k], rings[i][(k + 1) % n],
                              rings[i + 1][(k + 1) % n], rings[i + 1][k]))
            mi = 0
            if tags[i] and seams:
                mi = seam_mat
            elif mat_fn:
                t = (0.5 * (secs[i][0] + secs[i + 1][0]) - s0) / (s1 - s0)
                a = -PI / 2 + 2 * PI * (k + 0.5) / n
                r = mat_fn(t, math.atan2(math.sin(a), math.cos(a)))
                mi = 0 if r is None else r
            f.material_index = mi
    for cap, ring, sec in ((cap0, rings[0], secs[0]), (cap1, rings[-1], secs[-1])):
        if not cap:
            continue
        c = to3(axis, sec[0], sec[3], sec[4])
        pole = bm.verts.new(xform @ c if xform else c)
        for k in range(n):
            bm.faces.new((ring[k], ring[(k + 1) % n], pole))
    return finish(bm, name, mats, bone, subdiv)


# ---------------------------------------------------------------- plate (open arc shell)
def plate(name, secs, arc, mats, bone, thick=0.006, n=36, axis="Z", xform=None,
          mat_fn=None, rs=24, crease=0.7):
    """Open shell following the loft profile over angles arc(t)=(centre, halfwidth)."""
    secs = resample([tuple(x) for x in secs], rs) if rs else secs
    s0, s1 = secs[0][0], secs[-1][0]
    bm = bmesh.new()
    rows = []
    for i, sec in enumerate(secs):
        t = i / (len(secs) - 1)
        c, w = arc(t) if callable(arc) else arc
        row = []
        for k in range(n + 1):
            a = c - w + 2 * w * k / n
            co = to3(axis, *ring_pt(a, sec))
            row.append(bm.verts.new(xform @ co if xform else co))
        rows.append(row)
    for i in range(len(rows) - 1):
        t = (i + 0.5) / (len(rows) - 1)
        c, w = arc(t) if callable(arc) else arc
        for k in range(n):
            f = bm.faces.new((rows[i][k], rows[i][k + 1], rows[i + 1][k + 1], rows[i + 1][k]))
            if mat_fn:
                a = c - w + 2 * w * (k + 0.5) / n
                r = mat_fn(t, math.atan2(math.sin(a), math.cos(a)))
                f.material_index = 0 if r is None else r
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    # make sure normals point away from the profile axis
    bm.faces.ensure_lookup_table()
    f = bm.faces[len(bm.faces) // 2]
    i_mid = len(secs) // 2
    ax = to3(axis, secs[i_mid][0], secs[i_mid][3], secs[i_mid][4])
    if xform:
        ax = xform @ ax
        nrm = (xform.to_3x3() @ Vector((0, 0, 0)))  # unused
    cen = f.calc_center_median()
    # compare against the profile axis line (project out the axis direction)
    axdir = (xform.to_3x3() @ (Vector((0, 0, 1)) if axis == "Z" else Vector((0, 1, 0)))) if xform else \
        (Vector((0, 0, 1)) if axis == "Z" else Vector((0, 1, 0)))
    radial = cen - ax
    radial -= axdir.normalized() * radial.dot(axdir.normalized())
    if f.normal.dot(radial) < 0:
        bmesh.ops.reverse_faces(bm, faces=bm.faces)
    ob = finish(bm, name, mats, bone, subdiv=0, recalc=False)
    so = ob.modifiers.new("Thickness", "SOLIDIFY")
    so.thickness = thick
    so.offset = -1.0
    so.use_rim = True
    so.use_even_offset = True
    so.edge_crease_inner = crease
    so.edge_crease_outer = crease
    so.edge_crease_rim = crease
    so.material_offset_rim = 0
    add_subsurf(ob, 2)
    return ob


def subsecs(secs, t0, t1, count=12):
    """Resample the profile over the normalised window [t0, t1]."""
    secs = [tuple(x) for x in secs]
    s0, s1 = secs[0][0], secs[-1][0]
    out = []
    for i in range(count):
        s = s0 + (s1 - s0) * (t0 + (t1 - t0) * i / (count - 1))
        r = list(_interp(secs, s)); r[0] = s
        out.append(tuple(r))
    return out


def grow(secs, d):
    return [(x[0], x[1] + d, x[2] + d, x[3], x[4], x[5], (x[6] if len(x) > 6 else x[2]) + d) for x in secs]


def strip(name, secs, t0, t1, centre, half, mat, bone, lift=0.0, thick=0.0025,
          axis="Z", xform=None, n=6, count=12):
    """Raised light strip / trim lying on a profile (outer surface + lift)."""
    return plate(name, grow(subsecs(secs, t0, t1, count), lift + thick), (centre, half), [mat], bone,
                 thick=thick, n=n, axis=axis, xform=xform, rs=None, crease=0.9)


def split_plate(name, secs, cuts, arc, mats, bone, gap=0.006, **kw):
    """Plate split into panels at normalised cuts, leaving a dark gap."""
    edges = [0.0] + list(cuts) + [1.0]
    L = abs(secs[-1][0] - secs[0][0])
    g = gap / L / 2
    obs = []
    for i in range(len(edges) - 1):
        t0 = edges[i] + (g if i > 0 else 0)
        t1 = edges[i + 1] - (g if i < len(edges) - 2 else 0)
        rs = max(6, int(18 * (t1 - t0)) + 4)
        a = (lambda tt, i0=t0, i1=t1: arc(i0 + (i1 - i0) * tt)) if callable(arc) else arc
        obs.append(plate(name.format(i=i), subsecs(secs, t0, t1, rs), a, mats, bone, rs=None, **kw))
    return obs


def limb_xform(p0, p1):
    p0, p1 = Vector(p0), Vector(p1)
    d = (p1 - p0).normalized()
    q = Vector((0, 0, -1)).rotation_difference(d)
    return Matrix.Translation(p0) @ q.to_matrix().to_4x4(), (p1 - p0).length


def ellipsoid_secs(rx, ry, rz, cx=0, cy=0, cz=0, steps=14, p=2.0, ph0=0.02, ph1=0.98):
    out = []
    for i in range(steps + 1):
        ph = PI * (ph0 + (ph1 - ph0) * i / steps)
        out.append((cz + rz * math.cos(ph), rx * math.sin(ph), ry * math.sin(ph), cx, cy, p))
    return out


def ellipsoid(name, c, r, mats, bone, n=32, steps=14, p=2.0, mat_fn=None, xform=None):
    return loft(name, ellipsoid_secs(r[0], r[1], r[2], c[0], c[1], c[2], steps, p),
                mats, bone, n=n, mat_fn=mat_fn, xform=xform)


def torus(name, c, axis, R, r, mats, bone, n=40, m=12):
    bm = bmesh.new()
    q = Vector((0, 0, 1)).rotation_difference(Vector(axis).normalized())
    X = Matrix.Translation(Vector(c)) @ q.to_matrix().to_4x4()
    grid = []
    for i in range(n):
        a = 2 * PI * i / n
        grid.append([bm.verts.new(X @ Vector(((R + r * math.cos(b)) * math.cos(a),
                                                (R + r * math.cos(b)) * math.sin(a), r * math.sin(b))))
                     for b in (2 * PI * j / m for j in range(m))])
    for i in range(n):
        for j in range(m):
            bm.faces.new((grid[i][j], grid[(i + 1) % n][j], grid[(i + 1) % n][(j + 1) % m], grid[i][(j + 1) % m]))
    return finish(bm, name, mats, bone, subdiv=1)


def disk(name, c, normal, r, thick, mats, bone, n=32, bevel=0.15):
    """Puck whose back face sits at c and front face at c + normal*thick."""
    X = Matrix.Translation(Vector(c)) @ Vector((0, 0, 1)).rotation_difference(
        Vector(normal).normalized()).to_matrix().to_4x4()
    secs = [(0.0, r * 0.9, r * 0.9, 0, 0, 2), (thick * 0.1, r, r, 0, 0, 2),
            (thick * (1 - bevel), r, r, 0, 0, 2), (thick, r * (1 - bevel * 0.6), r * (1 - bevel * 0.6), 0, 0, 2)]
    return loft(name, secs, mats, bone, n=n, xform=X)


def surface_hit(ob, origin, direction):
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    tree = BVHTree.FromObject(ev, dg)
    loc, nrm, idx, dist = tree.ray_cast(Vector(origin), Vector(direction).normalized())
    return loc, nrm


# =========================================================== skeleton layout
# Character faces -Y; its LEFT side is +X (".L").
J = {}
def sym(name, p):
    x, y, z = p
    J[name + ".L"] = Vector((x, y, z))
    J[name + ".R"] = Vector((-x, y, z))

J["root"] = Vector((0, 0, 0))
J["hips"] = Vector((0, 0, 0.97))
J["spine"] = Vector((0, 0, 1.10))
J["chest"] = Vector((0, 0, 1.27))
J["neck"] = Vector((0, 0, 1.505))
J["head"] = Vector((0, 0, 1.585))
J["head_end"] = Vector((0, 0, 1.80))
sym("clav", (0.035, -0.005, 1.455))
sym("shoulder", (0.198, 0.004, 1.425))
sym("elbow", (0.238, 0.016, 1.162))
sym("wrist", (0.262, -0.002, 0.925))
sym("hand_end", (0.27, -0.008, 0.835))
sym("hip", (0.094, 0.0, 0.925))
sym("knee", (0.104, -0.006, 0.52))
sym("ankle", (0.11, 0.012, 0.098))
sym("toe", (0.112, -0.09, 0.03))
sym("toe_end", (0.114, -0.175, 0.03))

FRONT, BACK = -PI / 2, PI / 2

# ================================================================ torso
# (z, rx, ry_front, cx, cy, p, ry_back)
CHEST = [
    (1.15, 0.128, 0.092, 0, 0.0, 2.6, 0.082),
    (1.22, 0.142, 0.108, 0, 0.0, 2.7, 0.086),
    (1.30, 0.160, 0.124, 0, 0.0, 2.9, 0.092),
    (1.37, 0.170, 0.128, 0, 0.0, 3.0, 0.096),
    (1.43, 0.166, 0.118, 0, 0.0, 3.0, 0.094),
    (1.475, 0.146, 0.098, 0, 0.0, 2.8, 0.088),
    (1.50, 0.11, 0.075, 0, 0.0, 2.5, 0.07),
]
def scaled(secs, k, dz=0.0):
    return [(s[0] + dz, s[1] * k, s[2] * k, s[3], s[4], s[5], s[6] * k) for s in secs]

# dark core (visible in the side gaps), with a cyan rib light on each flank
loft("TorsoCore", [(1.10, 0.11, 0.08, 0, 0, 2.4, 0.075)] + scaled(CHEST, 0.955) +
     [(1.53, 0.06, 0.05, 0, 0, 2.2, 0.05)],
     ["dark", "cyan"], "chest", n=56, rs=40,
     mat_fn=lambda t, a: 1 if (0.42 < t < 0.78 and min(abs(a - 0.2), abs(abs(a) - (PI - 0.2))) < 0.035) else None)

def chest_lines(t, a):
    r = a - FRONT
    tl = 0.70 - 0.20 * abs(r)
    if 0.22 < abs(r) < 1.15 and abs(t - tl) < 0.016:
        return 1
    return None

chest_arc = lambda t: (FRONT, 1.05 + 0.42 * t)
chest_plate = plate("ChestPlate", CHEST[1:], chest_arc, ["white"], "chest", thick=0.008, n=40, rs=26)
for sx, sd in ((1, "L"), (-1, "R")):
    # pec light strips, lying on the plate
    strip(f"ChestLight.{sd}", CHEST[1:], 0.6, 0.618, FRONT + sx * 0.72, 0.36, "cyan", "chest", n=10)
    strip(f"ChestLightLow.{sd}", CHEST[1:], 0.535, 0.548, FRONT + sx * 0.62, 0.22, "cyan", "chest", n=8)
plate("BackPlate", CHEST[1:-1], (BACK, 1.15), ["white"], "chest", thick=0.008, n=32, rs=20)
# spine housing on the back plate
loft("SpineHousing", [
    (1.21, 0.03, 0.02, 0, 0.098, 3.0), (1.23, 0.045, 0.03, 0, 0.1, 3.4),
    (1.40, 0.05, 0.032, 0, 0.1, 3.4), (1.42, 0.035, 0.02, 0, 0.098, 3.0)],
    ["grey", "cyan"], "chest", n=40, rs=20,
    mat_fn=lambda t, a: 1 if (abs(a - BACK) < 0.22 and 0.2 < t < 0.8) else None)

# chest core light (placed on the real plate surface)
hit, nrm = surface_hit(chest_plate, (0, -0.5, 1.345), (0, 1, 0))
disk("ChestCoreHousing", hit - Vector((0, -0.006, 0)), (0, -1, 0), 0.036, 0.012, ["grey"], "chest")
disk("ChestCore", hit - Vector((0, -0.004, 0)), (0, -1, 0), 0.024, 0.0115, ["cyan"], "chest")
torus("ChestCoreRing", hit + Vector((0, -0.0065, 0)), (0, -1, 0), 0.03, 0.003, ["dark"], "chest")

# collar
loft("Collar", [
    (1.465, 0.115, 0.082, 0, 0.004, 2.4), (1.50, 0.122, 0.084, 0, 0.004, 2.4),
    (1.525, 0.082, 0.06, 0, 0.004, 2.1), (1.535, 0.048, 0.045, 0, 0.004, 2.0)],
    ["dark"], "chest", n=40)

# abdomen: ribbed gunmetal
ab = []
z = 1.0
for i in range(6):
    ab += [(z, 0.092, 0.066, 0, 0.004, 2.4), (z + 0.008, 0.104, 0.077, 0, 0.004, 2.4),
           (z + 0.017, 0.104, 0.077, 0, 0.004, 2.4), (z + 0.025, 0.092, 0.066, 0, 0.004, 2.4)]
    z += 0.025
loft("Abdomen", ab, ["dark"], "spine", n=40, cap0=False, cap1=False)
# small white abdominal plate (front)
split_plate("AbPlate{i}", [(1.02, 0.1, 0.085, 0, 0.0, 2.6), (1.10, 0.112, 0.092, 0, 0, 2.6),
                  (1.15, 0.118, 0.096, 0, 0, 2.6)], (0.5,),
      lambda t: (FRONT, 0.45 + 0.12 * t), ["white"], "spine", thick=0.006, n=20)

# pelvis: dark core + white armour (front + back), side gaps
PELV = [(1.01, 0.13, 0.088, 0, 0.004, 2.6, 0.085), (0.975, 0.146, 0.098, 0, 0.006, 2.8, 0.095),
        (0.935, 0.148, 0.1, 0, 0.006, 2.8, 0.098), (0.895, 0.122, 0.092, 0, 0.006, 2.6, 0.092),
        (0.865, 0.07, 0.075, 0, 0.004, 2.4, 0.07), (0.85, 0.035, 0.05, 0, 0.004, 2.0, 0.05)]
loft("PelvisCore", scaled(PELV, 0.95), ["dark"], "hips", n=48, rs=20)
plate("PelvisFront", PELV[:5], lambda t: (FRONT, 1.25 - 0.55 * t), ["white"], "hips",
      thick=0.008, n=32, rs=16)
plate("PelvisBack", PELV[:5], lambda t: (BACK, 1.2 - 0.35 * t), ["white"], "hips",
      thick=0.008, n=28, rs=16)
hit, _ = surface_hit(bpy.data.objects["PelvisFront"], (0, -0.5, 0.96), (0, 1, 0))
disk("BeltBuckle", hit - Vector((0, -0.003, 0)), (0, -1, 0), 0.022, 0.01, ["grey"], "hips")
disk("BeltLight", hit - Vector((0, -0.002, 0)), (0, -1, 0), 0.011, 0.0115, ["cyan"], "hips")

# ================================================================ head
HEAD_C = Vector((0, -0.006, 1.665))
HR = (0.088, 0.104, 0.116)
hs = ellipsoid_secs(HR[0], HR[1], HR[2], 0, HEAD_C.y, HEAD_C.z, steps=26, p=2.1)
egg = []
for s in hs:
    k = 1.0 - 0.17 * max(0.0, (HEAD_C.z - s[0]) / HR[2]) ** 1.3   # narrower chin
    egg.append((s[0], s[1] * k, s[2] * (0.94 + 0.06 * k), s[3], s[4], s[5]))
helmet = loft("Helmet", egg, ["white", "dark"], "head", n=56,
              mat_fn=lambda t, a: 1 if (0.44 < t < 0.455 and abs(a - BACK) < 1.35) else None)

def visor():
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    tree = BVHTree.FromObject(helmet.evaluated_get(dg), dg)
    bm = bmesh.new()
    nt, nf = 36, 28
    th0, th1 = -1.2, 1.2
    ph0, ph1 = -0.78, 0.28
    grid = []
    for i in range(nf + 1):
        ph = ph0 + (ph1 - ph0) * i / nf
        w = 1.0 - 0.32 * max(0.0, (-ph - 0.3) / 0.48) ** 1.4      # taper at the chin
        row = []
        for j in range(nt + 1):
            th = (th0 + (th1 - th0) * j / nt) * w
            d = Vector((math.cos(ph) * math.sin(th), -math.cos(ph) * math.cos(th), math.sin(ph)))
            loc, nrm, _, _ = tree.ray_cast(HEAD_C - d * 0.0, d)
            row.append(bm.verts.new(loc + nrm * 0.0015))
        grid.append(row)
    for i in range(nf):
        for j in range(nt):
            f = bm.faces.new((grid[i][j], grid[i][j + 1], grid[i + 1][j + 1], grid[i + 1][j]))
            phc = ph0 + (ph1 - ph0) * (i + 0.5) / nf
            thc = th0 + (th1 - th0) * (j + 0.5) / nt
            if 0.0 < phc < 0.04 and 0.17 < abs(thc) < 0.8:
                f.material_index = 1
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.faces.ensure_lookup_table()
    f = bm.faces[len(bm.faces) // 2]
    if f.normal.dot(f.calc_center_median() - HEAD_C) < 0:
        bmesh.ops.reverse_faces(bm, faces=bm.faces)
    ob = finish(bm, "Visor", ["visor", "cyan"], "head", subdiv=0, recalc=False)
    so = ob.modifiers.new("Thickness", "SOLIDIFY")
    so.thickness = 0.007
    so.offset = 1.0
    so.use_rim = True
    so.edge_crease_rim = so.edge_crease_outer = so.edge_crease_inner = 0.8
    add_subsurf(ob, 2)
    return ob
visor()

# helmet crest (ridge over the skull)
crest = loft("HelmetCrest", [
    (-0.035, 0.004, 0.004, 0, 0, 2), (-0.03, 0.012, 0.01, 0, 0, 2.6),
    (0.09, 0.012, 0.01, 0, 0, 2.6), (0.095, 0.004, 0.004, 0, 0, 2)],
    ["grey"], "head", n=20, axis="Y", rs=30)
for v in crest.data.vertices:
    ang = v.co.y / 0.12
    loc, nrm = None, None
    d = Vector((0, math.sin(ang) * 0.9, math.cos(ang))).normalized()
    hit, n_ = surface_hit(helmet, HEAD_C, d)
    v.co = hit + n_ * (v.co.z + 0.002) + Vector((v.co.x, 0, 0))

# ear pods
for sx, side in ((1, "L"), (-1, "R")):
    hit, nrm = surface_hit(helmet, HEAD_C + Vector((0, 0.008, -0.005)), (sx, 0, 0))
    base = hit - Vector((sx * 0.008, 0, 0))
    disk(f"EarPod.{side}", base, (sx, 0, 0), 0.038, 0.024, ["grey"], f"head")
    torus(f"EarRing.{side}", base + Vector((sx * 0.024, 0, 0)), (sx, 0, 0), 0.026, 0.0042, ["cyan"], "head")
    disk(f"EarCap.{side}", base + Vector((sx * 0.02, 0, 0)), (sx, 0, 0), 0.017, 0.009, ["dark"], "head")
    # antenna stub
    a0 = base + Vector((sx * 0.02, 0.012, 0.022))
    Xa, La = limb_xform(a0 + Vector((0, 0.01, 0.07)), a0)
    loft(f"Antenna.{side}", [(0, 0.003, 0.003, 0, 0, 2), (-0.003, 0.0045, 0.0045, 0, 0, 2),
                             (-La, 0.0045, 0.0045, 0, 0, 2)], ["dark"], "head", n=12, xform=Xa, subdiv=1)

# neck: ribbed cylinder + jaw
nk = []
z = 1.50
for i in range(5):
    nk += [(z, 0.03, 0.03, 0, 0.004, 2), (z + 0.006, 0.037, 0.035, 0, 0.004, 2),
           (z + 0.014, 0.037, 0.035, 0, 0.004, 2), (z + 0.02, 0.03, 0.03, 0, 0.004, 2)]
    z += 0.02
loft("Neck", nk, ["dark"], "neck", n=32, cap0=False, cap1=False)

# ================================================================ arms
def arm(side, sx):
    S = "." + side
    OUTA = 0.0 if sx > 0 else PI          # outward-facing angle in the ring
    def near(a, b): return abs(math.atan2(math.sin(a - b), math.cos(a - b)))
    sh, el, wr, he = J["shoulder" + S], J["elbow" + S], J["wrist" + S], J["hand_end" + S]

    ellipsoid("ShoulderJoint" + S, sh, (0.046, 0.046, 0.046), ["dark"], "upper_arm" + S, n=32)
    # pauldron: open-bottom shell cap
    pc = sh + Vector((sx * 0.014, 0.0, 0.002))
    pa = ellipsoid_secs(0.074, 0.078, 0.07, pc.x, pc.y, pc.z, steps=14, p=2.4, ph0=0.0, ph1=0.74)
    plate("Pauldron" + S, pa[1:], (0, PI), ["white"], "upper_arm" + S, thick=0.008, n=40, rs=None)
    strip("PauldronTrim" + S, pa[1:], 0.70, 0.76, 0, PI, "grey", "upper_arm" + S, n=40, count=4)
    ellipsoid("PauldronTop" + S, pc + Vector((0, 0, 0.069)), (0.024, 0.024, 0.006), ["grey"], "upper_arm" + S, n=24)

    X, L = limb_xform(sh, el)
    UA = [(-0.03, 0.03, 0.03, 0, 0, 2), (-0.05, 0.04, 0.04, 0, 0.0, 2.2, 0.042),
          (-0.11, 0.044, 0.042, 0, 0, 2.3, 0.046), (-0.18, 0.04, 0.038, 0, 0, 2.3, 0.04),
          (-L + 0.04, 0.034, 0.033, 0, 0, 2.2), (-L + 0.02, 0.026, 0.026, 0, 0, 2)]
    loft("UpperArmCore" + S, scaled([(*u, u[2]) if len(u) < 7 else u for u in UA], 0.9),
         ["dark"], "upper_arm" + S, n=32, xform=X)
    plate("UpperArmShell" + S, UA[1:5], (OUTA, 2.3), ["white"], "upper_arm" + S,
          thick=0.006, n=28, xform=X, rs=16)
    strip("UpperArmLight" + S, UA[1:5], 0.3, 0.8, OUTA, 0.05, "cyan", "upper_arm" + S, xform=X, n=3)

    ellipsoid("Elbow" + S, el, (0.034, 0.036, 0.034), ["dark"], "forearm" + S, n=32)
    torus("ElbowRing" + S, el, (sx, 0, 0), 0.028, 0.004, ["cyan"], "forearm" + S)

    X, L = limb_xform(el, wr)
    FA = [(-0.02, 0.026, 0.026, 0, 0, 2), (-0.035, 0.036, 0.036, 0, 0.002, 2.3),
          (-0.075, 0.041, 0.039, 0, 0.004, 2.5, 0.042), (-0.15, 0.035, 0.032, 0, 0.002, 2.5),
          (-L + 0.03, 0.029, 0.027, 0, 0, 2.3), (-L + 0.012, 0.021, 0.021, 0, 0, 2)]
    loft("ForearmCore" + S, scaled([(*u, u[2]) if len(u) < 7 else u for u in FA], 0.9),
         ["dark"], "forearm" + S, n=32, xform=X)
    split_plate("ForearmShell{i}" + S, FA[1:5], (0.45,), lambda t: (OUTA + 0.2 * sx, 2.15 - 0.25 * t),
          ["white"], "forearm" + S, thick=0.006, n=28, xform=X)

    ellipsoid("Wrist" + S, wr, (0.022, 0.024, 0.02), ["dark"], "hand" + S, n=24)
    hand_dir = (he - wr).normalized()
    Xh, Lh = limb_xform(wr, he)
    loft("Palm" + S, [
        (-0.012, 0.012, 0.022, 0, 0, 2.5), (-0.02, 0.015, 0.032, 0, 0, 3.2),
        (-0.068, 0.014, 0.035, 0, 0, 3.4), (-0.076, 0.011, 0.032, 0, 0, 3.0)],
        ["dark"], "hand" + S, n=32, xform=Xh)
    loft("HandPlate" + S, [
        (-0.022, 0.005, 0.024, sx * 0.012, 0, 2.6), (-0.028, 0.007, 0.029, sx * 0.013, 0, 3.0),
        (-0.06, 0.007, 0.029, sx * 0.013, 0, 3.0), (-0.066, 0.005, 0.024, sx * 0.012, 0, 2.6)],
        ["white"], "hand" + S, n=28, xform=Xh)
    for fi, fy in enumerate((-0.026, -0.0088, 0.0088, 0.025)):
        length = (0.025, 0.028, 0.027, 0.022)[fi]
        p = Xh @ Vector((0, fy, -0.076))
        d = hand_dir.copy()
        for ph in range(3):
            seg = length * (1.0, 0.8, 0.65)[ph]
            ang = math.radians(14 + 12 * ph)
            d = (d * math.cos(ang) + Vector((-sx, 0, 0)) * math.sin(ang)).normalized()
            q = p + d * seg
            Xf, Lf = limb_xform(p, q)
            r = 0.0082 - 0.0012 * ph
            loft(f"Finger{fi}_{ph}{S}", [
                (0.002, r * 0.8, r * 0.8, 0, 0, 2), (-0.002, r, r, 0, 0, 2.2),
                (-Lf + 0.002, r * 0.95, r * 0.95, 0, 0, 2.2), (-Lf - 0.003, r * 0.6, r * 0.6, 0, 0, 2)],
                ["white" if ph == 0 else "dark"], "hand" + S, n=16, xform=Xf, subdiv=1)
            p = q
    p = Xh @ Vector((-sx * 0.012, -0.03, -0.02))
    d = (hand_dir * 0.5 + Vector((0, -0.6, 0)) + Vector((-sx * 0.5, 0, 0))).normalized()
    for ph in range(2):
        q = p + d * (0.025, 0.019)[ph]
        Xf, Lf = limb_xform(p, q)
        r = 0.009 - 0.0012 * ph
        loft(f"Thumb_{ph}{S}", [
            (0.002, r * 0.8, r * 0.8, 0, 0, 2), (-0.002, r, r, 0, 0, 2.2),
            (-Lf, r * 0.95, r * 0.95, 0, 0, 2.2), (-Lf - 0.004, r * 0.6, r * 0.6, 0, 0, 2)],
            ["white" if ph == 0 else "dark"], "hand" + S, n=16, xform=Xf, subdiv=1)
        d = (d + hand_dir * 0.6).normalized()
        p = q

arm("L", 1)
arm("R", -1)

# ================================================================ legs
def leg(side, sx, glow):
    S = "." + side
    OUTA = 0.0 if sx > 0 else PI
    def near(a, b): return abs(math.atan2(math.sin(a - b), math.cos(a - b)))
    hp, kn, an = J["hip" + S], J["knee" + S], J["ankle" + S]
    ellipsoid("HipJoint" + S, hp + Vector((sx * 0.012, 0, 0.0)), (0.056, 0.056, 0.054), ["dark"], "thigh" + S, n=32)

    X, L = limb_xform(hp, kn)
    TH = [(-0.01, 0.05, 0.05, 0, 0, 2), (-0.045, 0.07, 0.074, 0, -0.002, 2.4, 0.07),
          (-0.13, 0.074, 0.08, 0, -0.006, 2.5, 0.072), (-0.25, 0.062, 0.068, 0, -0.004, 2.5, 0.062),
          (-L + 0.06, 0.05, 0.054, 0, 0, 2.3), (-L + 0.03, 0.04, 0.042, 0, 0, 2.1)]
    loft("ThighCore" + S, scaled([(*u, u[2]) if len(u) < 7 else u for u in TH], 0.9),
         ["dark"], "thigh" + S, n=40, xform=X)
    split_plate("ThighShell{i}" + S, TH[1:5], (0.34,), lambda t: (OUTA + 0.35 * sx, 2.25 - 0.2 * t),
          ["white"], "thigh" + S, thick=0.007, n=36, xform=X)
    strip("ThighLight" + S, TH[1:5], 0.42, 0.82, OUTA, 0.04, glow, "thigh" + S, xform=X, n=3)

    ellipsoid("Knee" + S, kn, (0.042, 0.044, 0.042), ["dark"], "shin" + S, n=32)
    kc = kn + Vector((0, -0.03, 0.006))
    plate("KneeCap" + S, ellipsoid_secs(0.04, 0.03, 0.05, kc.x, kc.y, kc.z, steps=12, p=2.4),
          (FRONT, 1.2), ["white"], "shin" + S, thick=0.006, n=20, rs=None)

    X, L = limb_xform(kn, an)
    SH = [(-0.02, 0.04, 0.04, 0, 0, 2), (-0.05, 0.05, 0.054, 0, 0.0, 2.4, 0.06),
          (-0.14, 0.052, 0.054, 0, 0.0, 2.5, 0.072), (-0.26, 0.044, 0.046, 0, 0.0, 2.5, 0.054),
          (-L + 0.05, 0.035, 0.038, 0, 0, 2.3), (-L + 0.025, 0.028, 0.03, 0, 0, 2.1)]
    loft("ShinCore" + S, scaled([(*u, u[2]) if len(u) < 7 else u for u in SH], 0.9),
         ["dark"], "shin" + S, n=40, xform=X)
    split_plate("ShinGuard{i}" + S, SH[1:5], (0.62,), lambda t: (FRONT, 1.75 - 0.3 * t), ["white"],
          "shin" + S, thick=0.007, n=32, xform=X)
    strip("ShinLight" + S, SH[1:5], 0.12, 0.56, FRONT, 0.05, glow, "shin" + S, xform=X, n=3)
    plate("CalfPlate" + S, SH[1:5], lambda t: (BACK, 0.95 - 0.2 * t), ["white"],
          "shin" + S, thick=0.007, n=18, xform=X, rs=16)

    ellipsoid("Ankle" + S, an, (0.03, 0.032, 0.028), ["dark"], "foot" + S, n=28)
    x0 = an.x
    loft("Boot" + S, [
        (0.062, 0.03, 0.03, x0, 0.05, 2.2), (0.055, 0.042, 0.046, x0, 0.05, 2.6),
        (0.03, 0.048, 0.06, x0, 0.054, 2.8), (-0.03, 0.052, 0.048, x0, 0.048, 3.0),
        (-0.08, 0.05, 0.036, x0, 0.042, 3.0), (-0.088, 0.044, 0.03, x0, 0.042, 2.8)],
        ["white", "dark"], "foot" + S, n=40, axis="Y", seams=(0.0,))
    loft("Toe" + S, [
        (-0.092, 0.046, 0.03, x0, 0.04, 3.0), (-0.1, 0.05, 0.032, x0, 0.038, 3.2),
        (-0.15, 0.046, 0.027, x0, 0.034, 3.0), (-0.17, 0.034, 0.021, x0, 0.032, 2.6),
        (-0.178, 0.018, 0.013, x0, 0.03, 2.2)],
        ["white"], "toe" + S, n=40, axis="Y")
    loft("Sole" + S, [
        (0.068, 0.03, 0.014, x0, 0.016, 2.6), (0.06, 0.048, 0.016, x0, 0.016, 3.6),
        (-0.15, 0.054, 0.016, x0, 0.016, 3.8), (-0.176, 0.038, 0.016, x0, 0.016, 3.0),
        (-0.186, 0.018, 0.012, x0, 0.016, 2.4)],
        ["rubber", glow], "foot" + S, n=48, axis="Y",
        mat_fn=lambda t, a: 1 if (abs(abs(a) - PI / 2) > 1.25 and 0.08 < t < 0.9) else None)

leg("L", 1, "magenta")
leg("R", -1, "cyan")

# ================================================================ armature
arm_data = bpy.data.armatures.new("RobotRig")
rig = bpy.data.objects.new("RobotRig", arm_data)
scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
eb = arm_data.edit_bones

def bone(name, h, t, parent=None, connect=False):
    b = eb.new(name)
    b.head, b.tail = Vector(h), Vector(t)
    if parent:
        b.parent = eb[parent]
        b.use_connect = connect
    return b

bone("root", J["root"], J["root"] + Vector((0, 0.25, 0)))
bone("hips", J["hips"], J["spine"], "root")
bone("spine", J["spine"], J["chest"], "hips", True)
bone("chest", J["chest"], J["neck"], "spine", True)
bone("neck", J["neck"], J["head"], "chest", True)
bone("head", J["head"], J["head_end"], "neck", True)
for s in ("L", "R"):
    S = "." + s
    bone("clavicle" + S, J["clav" + S], J["shoulder" + S], "chest")
    bone("upper_arm" + S, J["shoulder" + S], J["elbow" + S], "clavicle" + S, True)
    bone("forearm" + S, J["elbow" + S], J["wrist" + S], "upper_arm" + S, True)
    bone("hand" + S, J["wrist" + S], J["hand_end" + S], "forearm" + S, True)
    bone("thigh" + S, J["hip" + S], J["knee" + S], "hips")
    bone("shin" + S, J["knee" + S], J["ankle" + S], "thigh" + S, True)
    bone("foot" + S, J["ankle" + S], J["toe" + S], "shin" + S, True)
    bone("toe" + S, J["toe" + S], J["toe_end" + S], "foot" + S, True)
# consistent rolls
bpy.ops.armature.select_all(action="SELECT")
bpy.ops.armature.calculate_roll(type="GLOBAL_NEG_Y")
bpy.ops.object.mode_set(mode="OBJECT")

for ob, bn in PARTS:
    vg = ob.vertex_groups.new(name=bn)
    vg.add(list(range(len(ob.data.vertices))), 1.0, "REPLACE")
    ob.parent = rig
    am = ob.modifiers.new("Armature", "ARMATURE")
    am.object = rig

# ================================================================ animation
for pb in rig.pose.bones:
    pb.rotation_mode = "QUATERNION"

def world_rot(bname, axis, deg):
    """Quaternion for a pose bone that rotates it by `deg` about an
    armature-space axis (relative to its rest orientation)."""
    b = arm_data.bones[bname]
    R = Matrix.Rotation(math.radians(deg), 3, Vector(axis))
    B = b.matrix_local.to_3x3()
    return (B.inverted() @ R @ B).to_quaternion()

def pose(spec):
    """spec: {bone: [(axis, deg), ...]}  composes armature-space rotations."""
    for pb in rig.pose.bones:
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
    for bname, rots in spec.items():
        if bname == "root_loc":
            rig.pose.bones["root"].location = rots
            continue
        q = None
        for ax, deg in rots:
            r = world_rot(bname, ax, deg)
            q = r if q is None else r @ q
        rig.pose.bones[bname].rotation_quaternion = q

def key(frame):
    for pb in rig.pose.bones:
        pb.keyframe_insert("rotation_quaternion", frame=frame)
        pb.keyframe_insert("location", frame=frame)

X_, Y_, Z_ = (1, 0, 0), (0, 1, 0), (0, 0, 1)
# Sign conventions (armature space, character faces -Y, left = +X):
#   about X, negative  -> a downward bone swings forward
#   about Y, negative  -> a downward bone swings toward +X (character's left)
#   about Z, negative  -> the front turns toward -X (character's right)
ARMS_REST = {"upper_arm.L": [(Y_, -3)], "upper_arm.R": [(Y_, 3)],
             "forearm.L": [(X_, -8)], "forearm.R": [(X_, -8)]}

def with_arms(d):
    out = dict(ARMS_REST)
    out.update(d)
    return out

rig.animation_data_create()

# --- Idle (seamless loop, 72 frames)
idle = bpy.data.actions.new("Idle")
rig.animation_data.action = idle
for f, br in ((1, 0), (37, 1), (73, 0)):
    pose(with_arms({
        "chest": [(X_, -1.5 * br)],
        "head": [(X_, 2 * br), (Z_, 2 * br)],
        "upper_arm.L": [(Y_, -3 - 2 * br), (X_, -2 * br)],
        "upper_arm.R": [(Y_, 3 + 2 * br), (X_, -2 * br)],
        "forearm.L": [(X_, -8 - 4 * br)], "forearm.R": [(X_, -8 - 4 * br)],
        "root_loc": (0, 0, -0.006 * br),
        "thigh.L": [(X_, -1.5 * br)], "thigh.R": [(X_, -1.5 * br)],
        "shin.L": [(X_, 3 * br)], "shin.R": [(X_, 3 * br)],
        "foot.L": [(X_, -1.5 * br)], "foot.R": [(X_, -1.5 * br)],
    }))
    key(f)
idle.use_fake_user = True

# --- CrossoverLeft: the left foot crosses in front of the right leg onto the
# right-hand side; hips open toward the right, the planted right leg is
# counter-rotated so its foot stays put, arms balance.
cross = bpy.data.actions.new("CrossoverLeft")
rig.animation_data.action = cross
rest = with_arms({})
lift = with_arms({
    "hips": [(Z_, -10)], "spine": [(Z_, 3)], "chest": [(Z_, 3)], "head": [(Z_, 4)],
    "thigh.L": [(X_, -34), (Y_, 7)], "shin.L": [(X_, 52)], "foot.L": [(X_, 8), (Z_, 10)],
    "thigh.R": [(Z_, 10), (X_, -3)], "shin.R": [(X_, 5)], "foot.R": [(X_, -2)],
    "upper_arm.L": [(Y_, -12), (X_, -4)], "upper_arm.R": [(Y_, 12), (X_, 8)],
    "forearm.L": [(X_, -14)], "forearm.R": [(X_, -18)],
    "root_loc": (0, 0, -0.012),
})
plant = with_arms({
    "hips": [(Z_, -25)], "spine": [(Z_, 7)], "chest": [(Z_, 9)], "head": [(Z_, 9)],
    "thigh.L": [(X_, -12), (Y_, 15)], "shin.L": [(X_, 6)], "foot.L": [(X_, 3), (Z_, 25)],
    "thigh.R": [(Z_, 25), (X_, -5)], "shin.R": [(X_, 10)], "foot.R": [(X_, -5)],
    "upper_arm.L": [(Y_, -18), (X_, -5)], "upper_arm.R": [(Y_, 16), (X_, 10)],
    "forearm.L": [(X_, -16)], "forearm.R": [(X_, -20)],
    "root_loc": (0, 0, -0.03),
})
for f, p in ((1, rest), (10, lift), (20, plant), (40, plant), (50, lift), (60, rest)):
    pose(p)
    key(f)
cross.use_fake_user = True

# NLA tracks so every exporter sees both clips
for act in (idle, cross):
    tr = rig.animation_data.nla_tracks.new()
    tr.name = act.name
    tr.strips.new(act.name, 1, act)
    tr.mute = True
rig.animation_data.action = None
for pb in rig.pose.bones:
    pb.rotation_quaternion = (1, 0, 0, 0)
    pb.location = (0, 0, 0)

# ================================================================ export
bpy.ops.object.select_all(action="DESELECT")
rig.select_set(True)
for ob, _ in PARTS:
    ob.select_set(True)
bpy.context.view_layer.objects.active = rig

tris = 0
dg = bpy.context.evaluated_depsgraph_get()
for ob, _ in PARTS:
    me = ob.evaluated_get(dg).to_mesh()
    me.calc_loop_triangles()
    tris += len(me.loop_triangles)
    ob.evaluated_get(dg).to_mesh_clear()
print("PARTS", len(PARTS), "TRIS", tris)

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "robot_itg.blend"))
bpy.ops.export_scene.gltf(
    filepath=os.path.join(OUT, "robot_itg.glb"), export_format="GLB",
    use_selection=True, export_apply=True, export_animations=True,
    export_animation_mode="ACTIONS", export_skins=True, export_yup=True)
bpy.ops.export_scene.fbx(
    filepath=os.path.join(OUT, "robot_itg.fbx"), use_selection=True,
    use_mesh_modifiers=True, add_leaf_bones=False, bake_anim=True,
    bake_anim_use_all_actions=True, bake_anim_use_nla_strips=False,
    path_mode="COPY", embed_textures=True, axis_forward="-Z", axis_up="Y")

# lightweight LOD: base cage only (no subdivision)
for ob, _ in PARTS:
    for md in ob.modifiers:
        if md.type == "SUBSURF":
            md.levels = 0
bpy.context.view_layer.update()
bpy.ops.export_scene.gltf(
    filepath=os.path.join(OUT, "robot_itg_lite.glb"), export_format="GLB",
    use_selection=True, export_apply=True, export_animations=True,
    export_animation_mode="ACTIONS", export_skins=True, export_yup=True)
tris = 0
dg = bpy.context.evaluated_depsgraph_get()
for ob, _ in PARTS:
    me = ob.evaluated_get(dg).to_mesh(); me.calc_loop_triangles(); tris += len(me.loop_triangles)
    ob.evaluated_get(dg).to_mesh_clear()
print("LITE TRIS", tris)
print("DONE")
