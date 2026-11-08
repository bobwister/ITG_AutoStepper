"""Procedural hard-surface humanoid robot (ITG tutorial robot, « Roboticks ») — Blender 5.x.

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
    "white":   mat("Roboticks_Silver", (0.52, 0.54, 0.58), 0.8, 0.28, coat=0.35),
    "grey":    mat("Roboticks_Graphite", (0.06, 0.065, 0.075), 0.3, 0.45),
    "dark":    mat("Roboticks_MatteBlack", (0.012, 0.013, 0.016), 0.0, 0.48, coat=0.15),
    "rubber":  mat("Roboticks_SoleRubber", (0.01, 0.011, 0.013), 0.0, 0.7),
    "visor":   mat("Roboticks_Faceplate", (0.005, 0.006, 0.009), 0.0, 0.3, coat=0.4),
    "cyan":    mat("Roboticks_EmissiveCyan", (0.0, 0.75, 1.0), 0.0, 0.3, emit=(0.0, 0.8, 1.0), strength=3.0),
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
    if axis == "X":
        return Vector((s, u, v))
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
    _ax = {"Z": Vector((0, 0, 1)), "Y": Vector((0, 1, 0)), "X": Vector((1, 0, 0))}[axis]
    axdir = (xform.to_3x3() @ _ax) if xform else _ax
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


# =========================================================== Roboticks — continuous sculpted armour
J = {}
def sym(name, p):
    x, y, z = p
    J[name + ".L"] = Vector((x, y, z))
    J[name + ".R"] = Vector((-x, y, z))

J["root"] = Vector((0, 0, 0))
J["hips"] = Vector((0, 0, 0.95))
J["spine"] = Vector((0, 0, 1.08))
J["chest"] = Vector((0, 0, 1.24))
J["neck"] = Vector((0, 0, 1.48))
J["head"] = Vector((0, 0, 1.56))
J["head_end"] = Vector((0, 0, 1.79))
sym("clav", (0.03, -0.004, 1.42))
sym("shoulder", (0.175, 0.006, 1.39))
sym("elbow", (0.262, 0.02, 1.148))
sym("wrist", (0.318, 0.0, 0.93))
sym("hand_end", (0.342, -0.006, 0.836))
sym("hip", (0.084, 0.0, 0.9))
sym("knee", (0.106, -0.01, 0.5))
sym("ankle", (0.124, 0.016, 0.13))
sym("toe", (0.128, -0.1, 0.05))
sym("toe_end", (0.132, -0.2, 0.05))

FRONT, BACK = -PI / 2, PI / 2
def near(a, b): return abs(math.atan2(math.sin(a - b), math.cos(a - b)))
def fatten(secs, k):
    return [(u[0], u[1] * k, u[2] * k, *u[3:6], *([u[6] * k] if len(u) > 6 else [])) for u in secs]

def scaled(secs, k):
    return [(s[0], s[1] * k, s[2] * k, s[3], s[4], s[5], (s[6] if len(s) > 6 else s[2]) * k) for s in secs]

# ================================================================ torso
CHEST = [  # (z, rx, ry_front, cx, cy, p, ry_back)
    (1.13, 0.094, 0.072, 0, 0.0, 2.3, 0.07),
    (1.19, 0.108, 0.082, 0, 0.0, 2.3, 0.076),
    (1.26, 0.124, 0.094, 0, 0.0, 2.35, 0.082),
    (1.33, 0.136, 0.1, 0, 0.0, 2.4, 0.088),
    (1.39, 0.142, 0.096, 0, 0.0, 2.4, 0.09),
    (1.43, 0.136, 0.088, 0, 0.0, 2.35, 0.086),
    (1.46, 0.116, 0.076, 0, 0.0, 2.25, 0.076),
    (1.482, 0.084, 0.06, 0, 0.0, 2.1, 0.06),
    (1.495, 0.05, 0.04, 0, 0.0, 2.0, 0.04),
]
chest = loft("Chest", CHEST, ["white"], "chest", n=64, rs=36)

def sculpt(ob, fn):
    for v in ob.data.vertices:
        v.co = fn(v.co)

def bust(co, amp=0.04, cx=0.056, cz=1.325, sx_=0.034, sz_=0.04):
    if co.y > 0.02:
        return co
    d = sum(math.exp(-((co.x - c) ** 2 / (2 * sx_ ** 2) + (co.z - cz) ** 2 / (2 * sz_ ** 2))) for c in (cx, -cx))
    under = 1.0 if co.z > cz - 0.045 else 0.55
    return Vector((co.x, co.y - amp * min(d, 1.0) * under, co.z))
sculpt(chest, bust)

# black armpit / side panels (under the arm, between chest and back)
for sx, sd in ((1, "L"), (-1, "R")):
    strip(f"SidePanel.{sd}", CHEST, 0.22, 0.8, 0.0 if sx > 0 else PI, 0.32, "dark", "chest",
          n=10, count=16, thick=0.004, lift=-0.001)
# panel seams on the chest plate
strip("UnderbustSeam", CHEST, 0.36, 0.372, FRONT, 1.15, "dark", "chest", n=30, count=4, thick=0.0018)
for sx, sd in ((1, "L"), (-1, "R")):
    strip(f"ChestSeam.{sd}", CHEST, 0.5, 0.86, FRONT + sx * 0.95, 0.012, "dark", "chest", n=2, count=14, thick=0.0018)
# sternum: black inset + cyan bar from the collar to mid-chest
strip("SternumInset", CHEST, 0.56, 0.97, FRONT, 0.13, "dark", "chest", n=6, count=18, thick=0.003, lift=0.001)
plate("ChestYoke", grow(subsecs(CHEST, 0.84, 1.0, 10), 0.003), lambda t: (FRONT, 0.2 + 0.75 * t), ["dark"], "chest",
      thick=0.003, n=24, rs=None, crease=0.9)
strip("SternumLight", CHEST, 0.6, 0.955, FRONT, 0.065, "cyan", "chest", n=4, count=18, thick=0.002, lift=0.0035)
for ob in ("UnderbustSeam", "ChestSeam.L", "ChestSeam.R", "SternumInset", "SternumLight", "ChestYoke"):
    sculpt(bpy.data.objects[ob], bust)

# back: shoulder-blade seam
strip("BackSeam", CHEST, 0.45, 0.46, BACK, 0.9, "dark", "chest", n=20, count=4, thick=0.0018)

# collar: black with cyan dashes
loft("Collar", [
    (1.46, 0.1, 0.066, 0, 0.004, 2.4), (1.485, 0.104, 0.068, 0, 0.004, 2.4),
    (1.505, 0.072, 0.052, 0, 0.004, 2.1), (1.515, 0.044, 0.04, 0, 0.004, 2.0)],
    ["dark", "cyan"], "chest", n=56, rs=14,
    mat_fn=lambda t, a: 1 if (0.4 < t < 0.62 and any(near(a, FRONT + k * 0.38) < 0.11 for k in (-2, -1, 1, 2))) else None)

# corset: black hourglass with cyan dashes (centre column + flanks)
CORSET = [(0.99, 0.118, 0.082, 0, 0.004, 2.5), (1.03, 0.096, 0.072, 0, 0.004, 2.5),
          (1.07, 0.086, 0.066, 0, 0.004, 2.4), (1.11, 0.094, 0.07, 0, 0.004, 2.4),
          (1.16, 0.108, 0.078, 0, 0.004, 2.4)]
loft("Corset", CORSET, ["dark"], "spine", n=56, rs=26, cap0=False, cap1=False,
     seams=(1.022, 1.055, 1.088, 1.121), seam_mat=0, seam_depth=0.955)
for i, (t0, t1) in enumerate(((0.16, 0.21), (0.42, 0.47), (0.68, 0.73))):
    strip(f"CorsetDash{i}", CORSET, t0, t1, FRONT, 0.17, "cyan", "spine", n=6, count=4, lift=0.0004)
    for sx, sd in ((1, "L"), (-1, "R")):
        strip(f"CorsetDash{i}.{sd}", CORSET, t0, t1, FRONT + sx * 0.7, 0.13, "cyan", "spine",
              n=5, count=4, lift=0.0004)

# pelvis: silver briefs, full seat, black V hip panels
PELV = [(1.0, 0.124, 0.084, 0, 0.004, 2.5, 0.09), (0.975, 0.152, 0.094, 0, 0.004, 2.6, 0.112),
        (0.935, 0.166, 0.1, 0, 0.004, 2.6, 0.128), (0.895, 0.15, 0.094, 0, 0.004, 2.5, 0.12),
        (0.86, 0.096, 0.076, 0, 0.004, 2.3, 0.084), (0.84, 0.04, 0.05, 0, 0.004, 2.0, 0.05)]
pelvis = loft("Pelvis", PELV, ["white", "dark"], "hips", n=64, rs=24,
              mat_fn=lambda t, a: None if (near(a, FRONT) < 1.15 - 0.85 * t ** 0.8 or near(a, BACK) < 1.25 - 0.3 * t
                                            or t < 0.12) else 1)
def glutes(co, amp=0.034):
    if co.y < 0.02:
        return co
    d = sum(math.exp(-((co.x - c) ** 2 / (2 * 0.05 ** 2) + (co.z - 0.905) ** 2 / (2 * 0.045 ** 2))) for c in (0.07, -0.07))
    return Vector((co.x, co.y + amp * min(d, 1.0), co.z))
sculpt(pelvis, glutes)
strip("BriefSeam", PELV, 0.16, 0.172, FRONT, 0.9, "dark", "hips", n=20, count=4, thick=0.0018)

# ================================================================ head (v4 — silver shell open on a black face)
# The helmet is a silver shell built in X-slices (left→right). Each slice is a ring in the
# YZ plane; the face window is cut out of each ring, so its outline (brow on top, pointed
# chin below) follows mesh vertices exactly. A black inner head shows through the window.
CR_C = Vector((0, 0.01, 1.675))
CR = (0.098, 0.112, 0.12)           # half width, half depth, half height
STRIPE = (0.022, 0.05)              # |x| range of each black crown stripe
STRIPE2 = (0.072, 0.083)            # outer band, wraps behind the ear pod
FACE_W = 0.058                      # half width of the face window at its widest

xs = []
cr_secs = []
for i in range(49):
    ph = PI * (0.02 + 0.96 * i / 48)
    x = -CR[0] * math.cos(ph)
    w = math.sin(ph)
    cr_secs.append((x, CR[1] * w, CR[2] * w, CR_C.y, CR_C.z, 2.15))
for e in (-STRIPE[1], -STRIPE[0], STRIPE[0], STRIPE[1], -FACE_W, FACE_W, -STRIPE2[1], -STRIPE2[0], STRIPE2[0], STRIPE2[1]):
    r = list(_interp(cr_secs, e)); r[0] = e
    cr_secs.append(tuple(r[:6]))
cr_secs.sort(key=lambda s_: s_[0])
xs = [s_[0] for s_ in cr_secs]

def face_window(x):
    """(brow elevation, chin depression) in ring radians; (0, 0) = no window."""
    q = abs(x) / FACE_W
    if q >= 1.0:
        return 0.0, 0.0
    ax = abs(x)
    if ax < STRIPE[0]:
        brow = 0.3 + 0.25 * (ax / STRIPE[0])        # silver centre band ends in a point on the forehead
    elif ax < STRIPE[1]:
        brow = 0.62                                  # black face flows up into the crown stripes
    else:
        brow = 0.62 * (1 - (ax - STRIPE[1]) / (FACE_W - STRIPE[1])) ** 0.6
    chin = 1.32 * (1 - q) ** 0.75
    return brow, chin

def shell_arc(t):
    # plate() samples rings by index → recover x from the index
    i = min(len(xs) - 1, max(0, round(t * (len(xs) - 1))))
    brow, chin = face_window(xs[i])
    if brow == 0 and chin == 0:
        return (0.0, PI)
    lo, hi = PI - brow, PI + chin             # window, measured from the front (a = π)
    return ((lo + hi) / 2 + PI, PI - (hi - lo) / 2)

def crown_stripes(t, a):
    i = t * (len(xs) - 1) - 0.5
    i0 = max(0, min(len(xs) - 2, int(math.floor(i))))
    x = 0.5 * (xs[i0] + xs[i0 + 1])
    upper = math.sin(a) > -0.2 or math.cos(a) > 0.35
    if STRIPE[0] < abs(x) < STRIPE[1] and upper:
        return 1
    if STRIPE2[0] < abs(x) < STRIPE2[1] and (math.sin(a) > -0.55 or math.cos(a) > 0.0):
        return 1
    return None

helmet = plate("Helmet", cr_secs, shell_arc, ["white", "dark"], "head", thick=0.007, n=72,
               axis="X", rs=None, mat_fn=crown_stripes, crease=0.8)

# black inner head seen through the window, + a pointed chin just below the shell
ellipsoid("InnerHead", CR_C + Vector((0, 0.002, 0)), (CR[0] * 0.93, CR[1] * 0.93, CR[2] * 0.93),
          ["visor"], "head", n=56, steps=24)
loft("Chin", [(1.592, 0.036, 0.046, 0, -0.026, 2.2), (1.57, 0.026, 0.036, 0, -0.026, 2.2),
              (1.552, 0.014, 0.022, 0, -0.03, 2.0), (1.545, 0.004, 0.01, 0, -0.033, 2.0)],
     ["visor"], "head", n=40, rs=10)

# cyan bar: thick rounded capsule on the face, at eye level
inner = bpy.data.objects["InnerHead"]
top, _ = surface_hit(inner, (0, -0.4, 1.705), (0, 1, 0))
bot, _ = surface_hit(inner, (0, -0.4, 1.63), (0, 1, 0))
Xb, Lb = limb_xform(top + Vector((0, -0.003, 0)), bot + Vector((0, -0.003, 0)))
loft("FaceLight", [(0.006, 0.002, 0.002, 0, 0, 2), (0.0, 0.0062, 0.0062, 0, 0, 2.2),
                   (-Lb, 0.0062, 0.0062, 0, 0, 2.2), (-Lb - 0.006, 0.002, 0.002, 0, 0, 2)],
     ["cyan"], "head", n=24, xform=Xb)

# ear pods: thin silver rim, black face, big glowing cyan ring, dark core + small cyan ring
for sx, side in ((1, "L"), (-1, "R")):
    hit, nrm = surface_hit(helmet, CR_C + Vector((0, 0.0, -0.02)), (sx, 0, 0))
    base = hit - Vector((sx * 0.014, 0, 0))
    disk(f"EarRim.{side}", base, (sx, 0, 0), 0.056, 0.024, ["white"], "head", n=56)
    disk(f"EarFace.{side}", base + Vector((sx * 0.012, 0, 0)), (sx, 0, 0), 0.05, 0.02, ["dark"], "head", n=56)
    torus(f"EarRing.{side}", base + Vector((sx * 0.031, 0, 0)), (sx, 0, 0), 0.036, 0.0075, ["cyan"], "head", n=64)
    disk(f"EarCore.{side}", base + Vector((sx * 0.026, 0, 0)), (sx, 0, 0), 0.024, 0.01, ["grey"], "head", n=40)
    torus(f"EarDot.{side}", base + Vector((sx * 0.036, 0, 0)), (sx, 0, 0), 0.011, 0.003, ["cyan"], "head")


# long black ribbed neck
nk = []
z = 1.475
for i in range(5):
    nk += [(z, 0.031, 0.03, 0, 0.012, 2), (z + 0.004, 0.034, 0.033, 0, 0.012, 2),
           (z + 0.017, 0.034, 0.033, 0, 0.012, 2), (z + 0.021, 0.031, 0.03, 0, 0.012, 2)]
    z += 0.021
loft("Neck", nk, ["dark"], "neck", n=40, cap0=False, cap1=False)

# ================================================================ arms
def arm(side, sx):
    S = "." + side
    OUTA = 0.0 if sx > 0 else PI
    sh, el, wr, he = J["shoulder" + S], J["elbow" + S], J["wrist" + S], J["hand_end" + S]

    # pauldron: big closed shoulder ball, black ring underneath
    pc = sh + Vector((sx * 0.022, 0.0, -0.022))
    ellipsoid("Pauldron" + S, pc, (0.078, 0.084, 0.092), ["white"], "upper_arm" + S, n=48, steps=20, p=2.2)
    X, L = limb_xform(sh, el)
    loft("ShoulderRing" + S, [(-0.045, 0.056, 0.056, 0, 0, 2), (-0.062, 0.056, 0.056, 0, 0, 2)],
         ["dark"], "upper_arm" + S, n=40, xform=X, cap0=False, cap1=False)
    loft("UpperArm" + S, [
        (-0.03, 0.05, 0.05, 0, 0, 2.1), (-0.07, 0.058, 0.056, 0, 0, 2.2, 0.06),
        (-0.13, 0.056, 0.054, 0, 0, 2.2, 0.058), (-0.19, 0.05, 0.048, 0, 0, 2.2),
        (-L + 0.03, 0.044, 0.043, 0, 0, 2.1), (-L + 0.012, 0.034, 0.034, 0, 0, 2)],
        ["white"], "upper_arm" + S, n=48, xform=X, rs=20)
    # elbow: black, small cyan dot on the outer side
    ellipsoid("Elbow" + S, el, (0.04, 0.042, 0.04), ["dark"], "forearm" + S, n=36)
    disk("ElbowDot" + S, el + Vector((sx * 0.034, 0.004, 0)), (sx, 0, 0), 0.011, 0.008, ["cyan"], "forearm" + S, n=24)
    X, L = limb_xform(el, wr)
    loft("Forearm" + S, [
        (-0.012, 0.034, 0.034, 0, 0, 2), (-0.03, 0.05, 0.05, 0, 0.002, 2.2),
        (-0.07, 0.054, 0.052, 0, 0.004, 2.3, 0.055), (-0.15, 0.044, 0.042, 0, 0.002, 2.3),
        (-L + 0.03, 0.033, 0.031, 0, 0, 2.2), (-L + 0.018, 0.028, 0.027, 0, 0, 2)],
        ["white"], "forearm" + S, n=48, xform=X, rs=20)
    loft("WristCuff" + S, [(-L + 0.026, 0.034, 0.032, 0, 0, 2.2), (-L + 0.004, 0.032, 0.03, 0, 0, 2.2),
                           (-L - 0.008, 0.026, 0.025, 0, 0, 2)], ["dark"], "forearm" + S, n=40, xform=X)
    # black glove
    hand_dir = (he - wr).normalized()
    Xh, Lh = limb_xform(wr, he)
    loft("Palm" + S, [
        (-0.006, 0.015, 0.026, 0, 0, 2.5), (-0.018, 0.019, 0.037, 0, 0, 3.0),
        (-0.07, 0.018, 0.041, 0, 0, 3.2), (-0.08, 0.014, 0.037, 0, 0, 2.8)],
        ["dark"], "hand" + S, n=36, xform=Xh)
    loft("Knuckles" + S, [(-0.066, 0.006, 0.036, sx * 0.014, 0, 2.6), (-0.072, 0.008, 0.039, sx * 0.015, 0, 3),
                          (-0.08, 0.006, 0.036, sx * 0.014, 0, 2.6)], ["grey"], "hand" + S, n=28, xform=Xh)
    for fi, fy in enumerate((-0.03, -0.01, 0.01, 0.029)):
        length = (0.029, 0.033, 0.032, 0.026)[fi]
        p = Xh @ Vector((0, fy, -0.08))
        d = hand_dir.copy()
        for ph in range(3):
            seg = length * (1.0, 0.8, 0.65)[ph]
            ang = math.radians(12 + 12 * ph)
            d = (d * math.cos(ang) + Vector((-sx, 0, 0)) * math.sin(ang)).normalized()
            q = p + d * seg
            Xf, Lf = limb_xform(p, q)
            r = 0.0095 - 0.0012 * ph
            loft(f"Finger{fi}_{ph}{S}", [
                (0.002, r * 0.8, r * 0.8, 0, 0, 2), (-0.002, r, r, 0, 0, 2.3),
                (-Lf + 0.002, r * 0.95, r * 0.95, 0, 0, 2.3), (-Lf - 0.003, r * 0.6, r * 0.6, 0, 0, 2)],
                ["dark"], "hand" + S, n=16, xform=Xf, subdiv=1)
            p = q
    p = Xh @ Vector((-sx * 0.013, -0.034, -0.022))
    d = (hand_dir * 0.5 + Vector((0, -0.6, 0)) + Vector((-sx * 0.5, 0, 0))).normalized()
    for ph in range(2):
        q = p + d * (0.028, 0.022)[ph]
        Xf, Lf = limb_xform(p, q)
        r = 0.0105 - 0.0012 * ph
        loft(f"Thumb_{ph}{S}", [
            (0.002, r * 0.8, r * 0.8, 0, 0, 2), (-0.002, r, r, 0, 0, 2.3),
            (-Lf, r * 0.95, r * 0.95, 0, 0, 2.3), (-Lf - 0.004, r * 0.6, r * 0.6, 0, 0, 2)],
            ["dark"], "hand" + S, n=16, xform=Xf, subdiv=1)
        d = (d + hand_dir * 0.6).normalized()
        p = q

arm("L", 1)
arm("R", -1)

# ================================================================ legs
def loft_split(name, secs, tb_fn, mats, bone, n=72, rings=48, ib=10, xform=None):
    """Closed loft whose ring `ib` follows the curve t = tb_fn(angle): faces above it
    take material 1, below material 0 — a perfectly smooth two-tone boundary."""
    secs = [tuple(x) for x in secs]
    s0, s1 = secs[0][0], secs[-1][0]
    bm = bmesh.new()
    grid = []
    for i in range(rings):
        row = []
        for k in range(n):
            a = -PI / 2 + 2 * PI * k / n
            aa = math.atan2(math.sin(a), math.cos(a))
            tb = tb_fn(aa)
            t = tb * i / ib if i <= ib else tb + (1 - tb) * (i - ib) / (rings - 1 - ib)
            sec = _interp(secs, s0 + (s1 - s0) * t)
            co = to3("Z", *ring_pt(a, sec))
            row.append(bm.verts.new(xform @ co if xform else co))
        grid.append(row)
    for i in range(rings - 1):
        for k in range(n):
            f = bm.faces.new((grid[i][k], grid[i][(k + 1) % n], grid[i + 1][(k + 1) % n], grid[i + 1][k]))
            f.material_index = 1 if i < ib else 0
    for ring, sec in ((grid[0], secs[0]), (grid[-1], secs[-1])):
        c = to3("Z", sec[0], sec[3], sec[4])
        pole = bm.verts.new(xform @ c if xform else c)
        for k in range(n):
            bm.faces.new((ring[k], ring[(k + 1) % n], pole))
    return finish(bm, name, mats, bone, 2)

def leg(side, sx):
    S = "." + side
    OUTA = 0.0 if sx > 0 else PI
    hp, kn, an = J["hip" + S], J["knee" + S], J["ankle" + S]

    X, L = limb_xform(hp, kn)
    # full thigh, starting inside the pelvis so there is no visible hip ball
    TH = [(0.06, 0.08, 0.08, 0, 0, 2.1), (0.0, 0.1, 0.1, 0, 0, 2.05, 0.104),
          (-0.07, 0.104, 0.102, 0, -0.004, 2.05, 0.1), (-0.16, 0.092, 0.092, 0, -0.004, 2.05, 0.086),
          (-0.25, 0.074, 0.075, 0, -0.002, 2.05, 0.068), (-L + 0.05, 0.054, 0.056, 0, 0, 2.0),
          (-L + 0.022, 0.044, 0.046, 0, 0, 2.0)]
    # black hip-crease panel: high on the outer hip, dropping to the crotch on the inner
    # side, wrapping round under the seat — boundary follows the crease smoothly
    def tb(a, OUTA=OUTA):
        k = (1 - math.cos(near(a, OUTA))) / 2           # 0 outer … 1 inner, smooth
        f = (1 - math.cos(near(a, BACK))) / 2           # 0 back … 1 front, smooth
        return 0.15 + (0.12 + 0.2 * f) * k ** 1.2
    thigh = loft_split("Thigh" + S, TH, tb, ["white", "dark"], "thigh" + S, n=72, rings=44, ib=9, xform=X)
    strip("ThighSeam" + S, TH, 0.25, 0.92, OUTA + sx * 0.9, 0.012, "dark", "thigh" + S,
          xform=X, n=2, count=18, thick=0.0018)

    # knee: black joint + big black front pad + cyan ring on the outer side
    ellipsoid("Knee" + S, kn, (0.044, 0.046, 0.044), ["dark"], "shin" + S, n=36)
    kc = kn + Vector((0, -0.04, 0.008))
    ellipsoid("KneePad" + S, kc, (0.048, 0.028, 0.068), ["dark"], "shin" + S, n=40, steps=18, p=2.3)
    torus("KneeRing" + S, kn + Vector((sx * 0.045, 0.004, 0)), (sx, 0, 0), 0.017, 0.004, ["cyan"], "shin" + S)
    disk("KneeDot" + S, kn + Vector((sx * 0.04, 0.004, 0)), (sx, 0, 0), 0.009, 0.008, ["dark"], "shin" + S, n=20)

    X, L = limb_xform(kn, an)
    SH = [(-0.02, 0.044, 0.044, 0, 0, 2.0), (-0.05, 0.054, 0.052, 0, 0, 2.05, 0.07),
          (-0.12, 0.062, 0.056, 0, 0, 2.05, 0.086), (-0.21, 0.05, 0.046, 0, 0, 2.05, 0.064),
          (-0.29, 0.039, 0.037, 0, 0, 2.05, 0.042), (-L + 0.03, 0.033, 0.032, 0, 0, 2.0),
          (-L + 0.015, 0.029, 0.029, 0, 0, 2.0)]
    loft("Shin" + S, SH, ["white"], "shin" + S, n=56, xform=X, rs=26)
    strip("ShinSeam" + S, SH, 0.08, 0.85, FRONT + sx * 0.55, 0.012, "dark", "shin" + S,
          xform=X, n=2, count=18, thick=0.0018)

    # ankle: black with a cyan disc on the outer side
    ellipsoid("Ankle" + S, an, (0.038, 0.04, 0.034), ["dark"], "foot" + S, n=32)
    disk("AnkleDisc" + S, an + Vector((sx * 0.03, 0.004, 0)), (sx, 0, 0), 0.022, 0.012, ["dark"], "foot" + S, n=32)
    torus("AnkleRing" + S, an + Vector((sx * 0.042, 0.004, 0)), (sx, 0, 0), 0.014, 0.004, ["cyan"], "foot" + S)

    # chunky sneaker
    x0 = an.x
    loft("Shoe" + S, [
        (0.075, 0.034, 0.04, x0, 0.08, 2.2), (0.068, 0.05, 0.058, x0, 0.08, 2.6),
        (0.035, 0.058, 0.07, x0, 0.082, 2.8), (-0.02, 0.062, 0.058, x0, 0.076, 3.0),
        (-0.08, 0.06, 0.044, x0, 0.07, 3.0), (-0.092, 0.056, 0.04, x0, 0.07, 2.8)],
        ["white", "dark"], "foot" + S, n=48, axis="Y", rs=14, seams=(0.005,))
    loft("ShoeToe" + S, [
        (-0.096, 0.056, 0.04, x0, 0.068, 3.0), (-0.11, 0.06, 0.042, x0, 0.066, 3.2),
        (-0.16, 0.056, 0.035, x0, 0.062, 3.0), (-0.183, 0.042, 0.028, x0, 0.06, 2.6),
        (-0.193, 0.022, 0.017, x0, 0.058, 2.2)],
        ["white"], "toe" + S, n=48, axis="Y", rs=12)
    loft("Sole" + S, [
        (0.085, 0.038, 0.033, x0, 0.033, 2.6), (0.077, 0.062, 0.034, x0, 0.033, 3.6),
        (-0.16, 0.068, 0.034, x0, 0.033, 3.8), (-0.195, 0.048, 0.034, x0, 0.033, 3.0),
        (-0.207, 0.024, 0.026, x0, 0.033, 2.4)],
        ["rubber", "cyan"], "foot" + S, n=64, axis="Y", rs=30,
        mat_fn=lambda t, a: 1 if (min(abs(a), PI - abs(a)) < 0.18 and (0.03 < t < 0.13 or 0.8 < t < 0.92)) else None)

leg("L", 1)
leg("R", -1)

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
