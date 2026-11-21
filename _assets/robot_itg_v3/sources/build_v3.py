"""Robot ITG v3 - rebuild of the robot's mesh on the existing RobotRig (Blender 5.x).

Concept: _assets/robot_v3.png. White glossy armour over a black core, black joints,
and cyan neons split into zones (one material per zone) so the app can light each
zone on its own: Robot_Neon_<Zone>, zones in NEON_ZONES.

The rig (bones, rest pose, actions, NLA) is untouched: the old "Robot" mesh is
removed, the new parts are built in the rest pose, rigid-skinned (the waist blends
hips/spine/chest), joined into "Robot", bound to RobotRig with an Armature modifier.

Run inside the open robot_itg.blend:
    p = r"...\\robot_itg_v3\\sources\\build_v3.py"
    exec(compile(open(p).read(), p, "exec"), {"ROOT": r"...\\robot_itg_v3", "__name__": "__main__"})
"""
import bpy, bmesh, math, os
from mathutils import Vector, Matrix

PI = math.pi
FRONT, BACK = -PI / 2, PI / 2           # ring angles: front = -Y, back = +Y
ROOT = globals().get("ROOT")
JOIN = globals().get("JOIN", True)
SAVE = globals().get("SAVE", True)

scene = bpy.context.scene
rig = bpy.data.objects["RobotRig"]

# ------------------------------------------------------------------ cleanup
for name in ("Robot",):
    ob = bpy.data.objects.get(name)
    if ob and ob.type == "MESH":
        me = ob.data
        bpy.data.objects.remove(ob)
        if me.users == 0:
            bpy.data.meshes.remove(me)
COLL = bpy.data.collections.get("Robot_v3_build")
if COLL:
    for ob in list(COLL.objects):
        me = ob.data
        bpy.data.objects.remove(ob)
        if me and me.users == 0:
            bpy.data.meshes.remove(me)
else:
    COLL = bpy.data.collections.new("Robot_v3_build")
    scene.collection.children.link(COLL)
for m in list(bpy.data.materials):
    if m.name.startswith("Robot_") and m.users == 0:
        bpy.data.materials.remove(m)

# ------------------------------------------------------------------ materials
def make_mat(name, base, metal=0.0, rough=0.5, coat=0.0, coat_rough=0.05, emit=None, strength=0.0, spec=None):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    try:
        m.use_nodes = True
    except Exception:
        pass
    nt = m.node_tree
    nt.nodes.clear()
    b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    o = nt.nodes.new("ShaderNodeOutputMaterial")
    o.location = (320, 0)
    nt.links.new(b.outputs[0], o.inputs[0])
    b.inputs["Base Color"].default_value = (*base, 1)
    b.inputs["Metallic"].default_value = metal
    b.inputs["Roughness"].default_value = rough
    b.inputs["Coat Weight"].default_value = coat
    b.inputs["Coat Roughness"].default_value = coat_rough
    if spec is not None:
        b.inputs["Specular IOR Level"].default_value = spec
    if emit:
        b.inputs["Emission Color"].default_value = (*emit, 1)
        b.inputs["Emission Strength"].default_value = strength
    m.diffuse_color = (*base, 1)
    return m

CYAN = (0.0, 0.80, 1.0)
NEON_ZONES = ("Head", "Chest", "Core", "Spine", "Arm.L", "Arm.R", "Leg.L", "Leg.R", "Foot.L", "Foot.R")
MAT = {
    "white": make_mat("Robot_White", (0.70, 0.72, 0.77), 0.0, 0.34, coat=0.8, coat_rough=0.05),
    "black": make_mat("Robot_Black", (0.016, 0.022, 0.030), 0.0, 0.3, coat=0.7, coat_rough=0.08),   # slate, slightly blue
    "panel": make_mat("Robot_DarkPanel", (0.024, 0.040, 0.052), 0.0, 0.30, coat=0.8, coat_rough=0.06),  # teal-dark honeycomb
    "joint": make_mat("Robot_JointMetal", (0.06, 0.065, 0.075), 0.85, 0.32),
    "rubber": make_mat("Robot_Rubber", (0.008, 0.009, 0.011), 0.0, 0.85),
    "lens": make_mat("Robot_Lens", (0.003, 0.006, 0.01), 0.3, 0.05, coat=1.0),
}
for z in NEON_ZONES:
    MAT["neon:" + z] = make_mat("Robot_Neon_" + z, (0.0, 0.02, 0.04), 0.0, 0.6, emit=CYAN, strength=0.70, spec=0.0)   # matte: no white glare

PARTS = []   # (object, bone name or weight function)

# ------------------------------------------------------------------ helpers
LEVEL = globals().get("LEVEL", 1)            # subdivision baked into the joined mesh
def add_subsurf(ob, levels=None, render=2):
    levels = LEVEL if levels is None else levels
    sd = ob.modifiers.new("Subdiv", "SUBSURF")
    sd.levels, sd.render_levels = levels, render
    return sd


def finish(bm, name, mats, bone, subdiv=True):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for k in mats:
        me.materials.append(MAT[k])
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    COLL.objects.link(ob)
    if subdiv:
        add_subsurf(ob)
    PARTS.append((ob, bone))
    return ob


def sp(x, e):
    return math.copysign(abs(x) ** e, x)


def cr(p0, p1, p2, p3, t):
    return 0.5 * (2 * p1 + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                  + (-p0 + 3 * p1 - 3 * p2 + p3) * t * t * t)


def sec(s, rx, ryf, ryb=None, cx=0.0, cy=0.0, p=2.4, rxn=None):
    """Section: s, +x radius, -x radius, front(-v) radius, back(+v) radius, centre, exponent."""
    return (s, rx, rx if rxn is None else rxn, ryf, ryf if ryb is None else ryb, cx, cy, p)


class Profile:
    def __init__(self, secs):
        self.S = sorted(secs, key=lambda x: x[0])

    def at(self, s):
        S = self.S
        if s <= S[0][0]:
            return S[0]
        if s >= S[-1][0]:
            return S[-1]
        i = 0
        while not (S[i][0] <= s <= S[i + 1][0]):
            i += 1
        t = (s - S[i][0]) / (S[i + 1][0] - S[i][0])
        a, b, c, d = S[max(i - 1, 0)], S[i], S[i + 1], S[min(i + 2, len(S) - 1)]
        out = [s] + [cr(a[k], b[k], c[k], d[k], t) for k in range(1, 8)]
        for k in range(1, 5):
            out[k] = max(out[k], 1e-4)
        out[7] = max(out[7], 1.6)
        return tuple(out)


def tube_surface(prof, axis="Z", xform=None, bulge=None, mirror=False):
    """S(s, a, d): point of the profile at station s, ring angle a, grown by d."""
    def S(s, a, d=0.0):
        _, rxp, rxn, ryf, ryb, cx, cy, p = prof.at(s)
        c, sn = math.cos(a), math.sin(a)
        bu = bulge(s, a) if bulge else 0.0
        u = ((rxp if c >= 0 else rxn) + d + bu) * sp(c, 2 / p)
        v = ((ryb if sn >= 0 else ryf) + d + bu) * sp(sn, 2 / p)
        x, y = cx + u, cy + v
        co = Vector((x, y, s)) if axis == "Z" else Vector((x, s, y))
        if mirror:
            co.x = -co.x
        return xform @ co if xform else co
    return S


def gauss(x, c, w):
    return math.exp(-((x - c) / w) ** 2)


def wrap(a):
    return math.atan2(math.sin(a), math.cos(a))


DENS = globals().get("DENS", 0.72)          # global mesh density (polycount)
def dens(n):
    return n if n < 8 else max(8, int(round(n * DENS)))

def grid(S, uv, nu, nv, d, closed_u=False):
    nu, nv = dens(nu), dens(nv)
    bm = bmesh.new()
    cols = nu if closed_u else nu + 1
    rows = []
    for j in range(nv + 1):
        v = j / nv
        rows.append([bm.verts.new(S(*uv(i / nu, v), d)) for i in range(cols)])
    faces = []
    for j in range(nv):
        for i in range(nu):
            i2 = (i + 1) % cols if closed_u else i + 1
            f = bm.faces.new((rows[j][i], rows[j][i2], rows[j + 1][i2], rows[j + 1][i]))
            faces.append((f, (i + 0.5) / nu, (j + 0.5) / nv))
    return bm, rows, faces


def tube(name, S, s0, s1, ns, na, mats, bone, d=0.0, mat_fn=None, caps=(True, True), subdiv=True, a0=FRONT):
    uv = lambda u, v: (s0 + (s1 - s0) * v, a0 + 2 * PI * u)
    bm, rows, faces = grid(S, uv, na, ns, d, closed_u=True)
    if mat_fn:
        for f, u, v in faces:
            s, a = uv(u, v)
            r = mat_fn(s, wrap(a))
            f.material_index = r or 0
    for cap, ring, row_faces in zip(caps, (rows[0], rows[-1]), (faces[:len(rows[0])], faces[-len(rows[-1]):])):
        if cap:
            c = sum((v.co for v in ring), Vector()) / len(ring)
            pole = bm.verts.new(c)
            mi = row_faces[0][0].material_index
            for k in range(len(ring)):
                bm.faces.new((ring[k], ring[(k + 1) % len(ring)], pole)).material_index = mi
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-7)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return finish(bm, name, mats, bone, subdiv)


def panel(name, S, uv, nu, nv, mats, bone, d=0.006, thick=0.005, crease=0.8, mat_fn=None, subdiv=True):
    """Open sheet lying on S at height d, given thickness inward (Solidify), creased rims."""
    bm, rows, faces = grid(S, uv, nu, nv, d)
    if mat_fn:
        for f, u, v in faces:
            f.material_index = mat_fn(u, v) or 0
    bm.normal_update()
    f, u, v = faces[len(faces) // 2]
    s, a = uv(u, v)
    out = S(s, a, d + 0.01) - S(s, a, d)
    if f.normal.dot(out) < 0:
        bmesh.ops.reverse_faces(bm, faces=bm.faces)
    ob = finish(bm, name, mats, bone, subdiv=False)
    if thick > 0:
        so = ob.modifiers.new("Thickness", "SOLIDIFY")
        so.thickness = thick
        so.offset = -1.0
        so.use_rim = True
        so.use_even_offset = True
        so.edge_crease_inner = so.edge_crease_outer = so.edge_crease_rim = crease
    if subdiv:
        add_subsurf(ob)
    return ob


def rect(s0, s1, a0, a1):
    return lambda u, v: (s0 + (s1 - s0) * v, a0 + (a1 - a0) * u)


def rectc(s0, s1, ac, ah):
    return rect(s0, s1, ac - ah, ac + ah)


def neon(name, S, uv, nu, nv, zone, bone, d, thick=0.002, frame=None):
    """Light strip, optionally sitting in a black frame (frame=(uv, d))."""
    if frame:
        fuv, fd = frame
        panel(name + "Frame", S, fuv, nu + 2, nv + 2, ["black"], bone, d=fd, thick=0.003, crease=0.9)
    return panel(name, S, uv, nu, nv, ["neon:" + zone], bone, d=d, thick=thick, crease=0.9)


def limb_xform(p0, p1):
    p0, p1 = Vector(p0), Vector(p1)
    dvec = (p1 - p0).normalized()
    q = Vector((0, 0, -1)).rotation_difference(dvec)
    return Matrix.Translation(p0) @ q.to_matrix().to_4x4(), (p1 - p0).length


def axis_xform(c, normal):
    return Matrix.Translation(Vector(c)) @ Vector((0, 0, 1)).rotation_difference(
        Vector(normal).normalized()).to_matrix().to_4x4()


def disc(name, c, normal, r, thick, mats, bone, bevel=0.18, n=32, back=0.8):
    """Puck: back face at c, front face at c + normal * thick, rounded front edge."""
    X = axis_xform(c, normal)
    k = 1 - bevel * 0.7
    pr = Profile([sec(0.0, r * back, r * back, p=2.0), sec(thick * 0.15, r, r, p=2.0),
                  sec(thick * (1 - bevel), r, r, p=2.0), sec(thick, r * k, r * k, p=2.0)])
    return tube(name, tube_surface(pr, xform=X), 0.0, thick, 6, n, mats, bone, subdiv=True)


def cylinder(name, c, axis, r, half, mats, bone, n=32, bev=0.2):
    a = Vector(axis).normalized()
    return disc(name, Vector(c) - a * half, a, r, 2 * half, mats, bone, bevel=bev * r / (2 * half), n=n, back=1 - bev)


def torus(name, c, axis, R, r, mats, bone, n=40, m=10):
    bm = bmesh.new()
    X = axis_xform(c, axis)
    grid_ = []
    for i in range(n):
        a = 2 * PI * i / n
        grid_.append([bm.verts.new(X @ Vector(((R + r * math.cos(b)) * math.cos(a),
                                               (R + r * math.cos(b)) * math.sin(a), r * math.sin(b))))
                      for b in (2 * PI * j / m for j in range(m))])
    for i in range(n):
        for j in range(m):
            bm.faces.new((grid_[i][j], grid_[(i + 1) % n][j], grid_[(i + 1) % n][(j + 1) % m], grid_[i][(j + 1) % m]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return finish(bm, name, mats, bone, subdiv=True)


def ellipsoid(name, c, r, mats, bone, n=32, m=18, xform=None):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=n, v_segments=m, radius=1.0)
    M = Matrix.Translation(Vector(c)) @ Matrix.Diagonal((*r, 1.0))
    if xform:
        M = Matrix.Translation(Vector(c)) @ xform.to_3x3().to_4x4() @ Matrix.Diagonal((*r, 1.0))
    bmesh.ops.transform(bm, matrix=M, verts=bm.verts)
    return finish(bm, name, mats, bone, subdiv=True)


def ellipsoid_profile(rx, ry, rz, steps=14, p=2.0, ryb=None):
    out = []
    for i in range(steps + 1):
        ph = PI * (0.0 + i / steps)
        k = max(math.sin(ph), 1e-3)
        out.append(sec(-rz * math.cos(ph), rx * k, ry * k, (ryb or ry) * k, p=p))
    return Profile(out)


# ------------------------------------------------------------------ joints from the rig
B = {b.name: b for b in rig.data.bones}
W = rig.matrix_world
def head_of(n): return W @ B[n].head_local
def tail_of(n): return W @ B[n].tail_local

J = {
    "hips": head_of("hips"), "spine": head_of("spine"), "chest": head_of("chest"),
    "neck": head_of("neck"), "head": head_of("head"), "head_end": tail_of("head"),
}
for s in ("L", "R"):
    S_ = "." + s
    J["shoulder" + S_] = head_of("upper_arm" + S_)
    J["elbow" + S_] = head_of("forearm" + S_)
    J["wrist" + S_] = head_of("hand" + S_)
    J["hand_end" + S_] = tail_of("hand" + S_)
    J["hip" + S_] = head_of("thigh" + S_)
    J["knee" + S_] = head_of("shin" + S_)
    J["ankle" + S_] = head_of("foot" + S_)
    J["toe" + S_] = head_of("toe" + S_)
    J["toe_end" + S_] = tail_of("toe" + S_)

# ================================================================== TORSO
TORSO = Profile([
    sec(1.020, 0.135, 0.088, 0.090, cy=0.004, p=2.4),
    sec(1.080, 0.126, 0.085, 0.084, cy=0.006, p=2.4),
    sec(1.130, 0.115, 0.081, 0.079, cy=0.006, p=2.4),
    sec(1.165, 0.113, 0.081, 0.078, cy=0.006, p=2.4),
    sec(1.215, 0.119, 0.087, 0.082, cy=0.006, p=2.5),
    sec(1.270, 0.132, 0.093, 0.089, cy=0.006, p=2.6),
    sec(1.340, 0.151, 0.097, 0.097, cy=0.006, p=2.9),
    sec(1.400, 0.160, 0.096, 0.100, cy=0.008, p=3.1),
    sec(1.440, 0.160, 0.090, 0.098, cy=0.010, p=3.0),
    sec(1.476, 0.134, 0.078, 0.088, cy=0.010, p=2.7),
    sec(1.494, 0.092, 0.060, 0.068, cy=0.010, p=2.3),
    sec(1.510, 0.056, 0.046, 0.050, cy=0.010, p=2.0),
])
def torso_bulge(z, a):
    o = wrap(a - FRONT)
    bust = gauss(z, 1.352, 0.05) * (0.029 * (gauss(o, 0.50, 0.40) + gauss(o, -0.50, 0.40)) + 0.010 * gauss(o, 0.0, 0.30))   # shallow cleavage: no dark reflection
    blades = 0.007 * gauss(z, 1.40, 0.05) * (gauss(wrap(a - BACK), 0.62, 0.42) + gauss(wrap(a - BACK), -0.62, 0.42))
    return bust + blades
ST = tube_surface(TORSO, bulge=torso_bulge)
def dang(z, hw):
    """Angular half-width, around the front or back line, giving a half-width hw (m) at height z."""
    sec_ = TORSO.at(z)
    return min((hw / sec_[1]) ** (sec_[7] / 2), 1.2)

def waist_weights(co):
    z = co.z
    def ss(x): x = min(max(x, 0.0), 1.0); return x * x * (3 - 2 * x)
    if z >= 1.30:
        return {"chest": 1.0}
    if z >= 1.21:
        t = ss((z - 1.21) / 0.09); return {"chest": t, "spine": 1 - t}
    if z >= 1.09:
        return {"spine": 1.0}
    t = ss((z - 1.03) / 0.06); return {"spine": t, "hips": 1 - t}

tube("TorsoCore", ST, 1.02, 1.510, 44, 64, ["black"], waist_weights, d=-0.004, caps=(True, True))

# chest plates: V-neck top, under-bust bottom
def ss3(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)
def chest_top(off):          # off = |a - FRONT|: deep black V under the collar, rounded outer corner
    z = 1.488 - 0.046 * gauss(off, 0.0, 0.12) - 0.012 * min(off / 0.5, 1.0) ** 2
    return z - 0.20 * max(0.0, off - 0.62) ** 1.3
def chest_bot(off):
    return 1.268 - 0.050 * min(off / 0.86, 1.0) ** 1.3      # rib cage reaches lower on the flanks: belly top is a ^ arch
def pec_in(v):               # black sternum channel, wider under the collar
    return 0.019 + 0.030 * v ** 3
def pec_out(v):              # outer edge pulled in toward the top: black hollow between the pec and the shoulder
    return 0.90 - 0.22 * v ** 1.4
def pec_bot(off):                                            # under-bust line: pecs above, rib plates below
    return 1.312 + 0.030 * min(off / 0.98, 1.0) ** 1.3 - 0.006 * math.cos(min(off / 0.98, 1.0) * PI)
for sx, sd in ((1, "L"), (-1, "R")):
    def uv_pec(u, v, sx=sx):
        o0, o1 = pec_in(v), pec_out(v)
        off = o0 + u * (o1 - o0)
        z = pec_bot(off) + 0.004 + v * (chest_top(off) - pec_bot(off) - 0.004)
        return z, FRONT + sx * off
    panel("ChestPlate." + sd, ST, uv_pec, 30, 20, ["white"], "chest", d=0.008, thick=0.008)
    # rib plates under the bust: two faceted pieces each side, slightly recessed
    for k, (o0, o1) in enumerate(((0.019, 0.42), (0.46, 0.90))):
        def uv_rib(u, v, sx=sx, o0=o0, o1=o1):
            off = o0 + u * (o1 - o0)
            zb, zt = chest_bot(off), pec_bot(off) - 0.004
            return zb + v * max(zt - zb, 0.004), FRONT + sx * off
        panel(f"RibPlate{k}." + sd, ST, uv_rib, 12, 5, ["white"], "chest", d=0.0055, thick=0.006, crease=0.9)

    def uv_side(u, v, sx=sx):
        off = 0.92 + u * (1.48 - 0.92)
        zb = 1.215 + 0.04 * u
        zt = 1.46 - 0.02 * u
        return zb + v * (zt - zb), FRONT + sx * off
    panel("SidePlate." + sd, ST, uv_side, 14, 20, ["black"], "chest", d=0.006, thick=0.007)       # black flanks (concept)
    neon("FlankLight." + sd, ST, rectc(1.27, 1.39, FRONT + sx * 1.30, 0.035), 2, 8, "Chest", "chest", d=0.0075, thick=0.0022)
    # cyan slit between the pec and the side plate
    neon("ChestSlit." + sd, ST, lambda u, v, sx=sx: (pec_bot(0.46 + 0.42 * u) - 0.010 + 0.006 * v, FRONT + sx * (0.46 + 0.42 * u)),
         12, 1, "Chest", "chest", d=0.0068, thick=0.003)
    neon("TrapLight." + sd, ST, lambda u, v, sx=sx: (1.452 + 0.004 * u + (v - 0.5) * 0.008, FRONT + sx * (0.36 + 0.24 * u)),
         8, 2, "Chest", "chest", d=0.0085, thick=0.0025)
    # back plate (shoulder blade)
    # back plates (concept): white wings from the spine housing round to the flank, two pieces each side;
    # their lower edge falls toward the flank, the black is left to the spine and the waist only
    def bk_zb(off):
        return 1.262 - 0.045 * min(max((off - 0.14) / 1.41, 0.0), 1.0) ** 1.2
    def bk_zt(off):
        u = (off - 0.14) / (1.30 - 0.14)
        return 1.446 + 0.040 * math.sin(min(max(u, 0.0) / 0.40, 1.0) * PI / 2) - 0.035 * u - 0.06 * max(0.0, u - 0.8)   # black yoke under the nape
    def bk_split(off):
        return 1.336 - 0.022 * min(max((off - 0.50) / 1.05, 0.0), 1.0)
    def uv_back(u, v, sx=sx):            # upper plate (shoulder blade); reaches down to the waist line near the spine
        off = 0.14 + u * (1.55 - 0.14)
        k = ss3((off - 0.46) / 0.16)
        zl = bk_zb(off) + k * (bk_split(off) + 0.003 - bk_zb(off))
        return zl + v * (bk_zt(off) - zl), BACK - sx * off
    panel("BackPlate." + sd, ST, uv_back, 36, 24, ["white"], "chest", d=0.007, thick=0.007)
    def uv_back_low(u, v, sx=sx):        # lower plate, outer half: from the waist line up to the split
        off = 0.52 + u * (1.55 - 0.52)
        zb, zt = bk_zb(off), bk_split(off) - 0.003
        return zb + v * (zt - zb), BACK - sx * off
    panel("BackPlateLow." + sd, ST, uv_back_low, 24, 6, ["white"], "chest", d=0.007, thick=0.007)
    # chevron slashes on the back plates: outer-low to inner-high
    for k, (o0, z0, o1, z1, w) in enumerate(((1.04, 1.366, 0.46, 1.420, 0.019), (1.34, 1.262, 1.00, 1.290, 0.013))):
        sl = lambda e, w=w, o0=o0, z0=z0, o1=o1, z1=z1, sx=sx: (lambda u, v: (z0 + (z1 - z0) * (u * (1 + 2 * e) - e) + (v - 0.5) * (w + e * 0.08),
                                                                                BACK - sx * (o0 + (o1 - o0) * (u * (1 + 2 * e) - e))))
        neon(f"BackSlash{k}.{sd}", ST, sl(0.0), 8, 2, "Spine", "chest", d=0.0090, thick=0.0025, frame=(sl(0.07), 0.0082))
# sternum light between the pecs, tapering down
neon("Sternum", ST, lambda u, v: (1.300 + 0.142 * v, FRONT + (u - 0.5) * 2 * dang(1.300 + 0.142 * v, 0.0065)), 2, 12, "Chest", "chest", d=0.0015, thick=0.003)
neon("SternumLow", ST, lambda u, v: (1.262 + 0.040 * v, FRONT + (u - 0.5) * 2 * dang(1.262 + 0.040 * v, 0.0022)), 1, 4, "Chest", "chest", d=0.0060, thick=0.003)

# spine housing and its light blocks
def uv_spine(u, v):
    z = 1.10 + 0.388 * v
    return z, BACK + (u - 0.5) * 2 * dang(z, 0.030 + 0.012 * v * v)
panel("SpineHousing", ST, uv_spine, 12, 30, ["black"], "chest", d=0.013, thick=0.016)
for i in range(9):
    z = 1.118 + 0.0405 * i
    hw = 0.0155 + 0.0035 * i / 8
    neon(f"SpineLight{i}", ST, lambda u, v, z=z, hw=hw: (z + 0.026 * v, BACK + (u - 0.5) * 2 * dang(z + 0.013, hw)), 3, 3, "Spine",
         "chest" if z > 1.27 else "spine", d=0.0155, thick=0.003)

# abdomen: honeycomb of black flat-top hex plates, each with its light bar (concept: dark seams)
def hex_tile(name, zc, ac, hz, wa, bone, bar, d=0.0045):
    def uv(u, v):
        w = 1.0 - 0.5 * abs(2 * v - 1)
        return zc + (v - 0.5) * hz, ac + (u - 0.5) * wa * w
    panel(name, ST, uv, 6, 4, ["panel"], bone, d=d, thick=0.008, crease=0.9)
    if bar:
        neon(name + "Bar", ST, rectc(zc - 0.0045, zc + 0.0045, ac, bar), 4, 1, "Core", bone, d=d + 0.0012, thick=0.0022)
HEX = (0.054, 0.56)
for r, zc in enumerate((1.236, 1.176, 1.116)):
    hex_tile(f"AbHexC{r}", zc, FRONT, *HEX, "spine", 0.13)
    for sx, sd in ((1, "L"), (-1, "R")):
        if zc + HEX[0] / 2 < chest_bot(0.96) - 0.004:
            hex_tile(f"AbHexO{r}.{sd}", zc, FRONT + sx * 0.96, *HEX, "spine", 0.035)
for r, zc in enumerate((1.206, 1.146)):
    for sx, sd in ((1, "L"), (-1, "R")):
        if zc + HEX[0] / 2 < chest_bot(0.48) - 0.004:
            hex_tile(f"AbHexS{r}.{sd}", zc, FRONT + sx * 0.48, *HEX, "spine", 0.075)
for sx, sd in ((1, "L"), (-1, "R")):
    for r, zc in enumerate((1.206, 1.146)):
        if zc + HEX[0] / 2 < bk_zb(0.62) - 0.004:
            hex_tile(f"BackHexS{r}.{sd}", zc, BACK + sx * 0.62, *HEX, "spine", 0.07)
    for r, zc in enumerate((1.236, 1.176, 1.116)):
        if zc + HEX[0] / 2 < bk_zb(1.10) - 0.004:
            hex_tile(f"BackHexO{r}.{sd}", zc, BACK + sx * 1.10, *HEX, "spine", 0.035)

# collar
COLLAR = Profile([sec(1.445, 0.100, 0.068, 0.080, cy=0.01, p=2.5), sec(1.468, 0.094, 0.064, 0.074, cy=0.01, p=2.4),
                  sec(1.486, 0.070, 0.056, 0.062, cy=0.01, p=2.2), sec(1.498, 0.054, 0.050, 0.054, cy=0.008, p=2.0)])
SC = tube_surface(COLLAR)
tube("Collar", SC, 1.445, 1.498, 8, 48, ["black"], "chest")
neon("CollarCentre", SC, rectc(1.455, 1.472, FRONT, 0.16), 3, 2, "Chest", "chest", d=0.002)
for sx, sd in ((1, "L"), (-1, "R")):
    for k, off in enumerate((0.42, 0.78)):
        neon(f"CollarDot{k}.{sd}", SC, rectc(1.470, 1.482, FRONT + sx * off, 0.09), 3, 2, "Chest", "chest", d=0.002)
    neon(f"CollarBack.{sd}", SC, rectc(1.468, 1.483, BACK + sx * 0.45, 0.16), 3, 2, "Spine", "chest", d=0.002)

# ================================================================== NECK
NECK = []
z = 1.476
for i in range(6):
    NECK += [sec(z, 0.046, 0.043, 0.046, cy=0.006, p=2.4), sec(z + 0.004, 0.050, 0.047, 0.050, cy=0.006, p=2.4),
             sec(z + 0.015, 0.050, 0.047, 0.050, cy=0.006, p=2.4)]
    z += 0.019
SN = tube_surface(Profile(NECK))
tube("Neck", SN, 1.476, 1.586, 28, 32, ["joint"], "neck")
for sx, sd in ((1, "L"), (-1, "R")):
    neon("NeckLight." + sd, SN, rectc(1.497, 1.560, FRONT + sx * 0.40, 0.10), 2, 6, "Head", "neck", d=0.0035)

# ================================================================== HEAD
# Measured on the concept's side view (neck axis as origin): the helmet is an egg lying front-back,
# ~0.33 deep, 0.25 wide, 0.29 tall; it reaches 0.14 ahead of the neck and 0.19 behind it at ear level,
# the face drops almost vertically to a chin hanging forward and low, the jaw line rising back to the nape.
HC = J["head"] + Vector((0, 0.022, 0.070))       # ~1.655, slightly behind the neck axis
HR = dict(x=0.124, yf=0.163, yb=0.165, zt=0.145, zb_front=0.140, zb_back=0.092)
def head_r(dv):
    dx, dy, dz = dv
    lo = max(0.0, -dz)
    front = max(0.0, -dy)
    back = max(0.0, dy)
    rx = HR["x"] * (1.0 - (0.30 + 0.25 * front) * lo ** 1.35)        # V jaw seen from the front
    ry = HR["yf"] if dy < 0 else HR["yb"]
    rz = HR["zt"] if dz >= 0 else HR["zb_back"] + (HR["zb_front"] - HR["zb_back"]) * (0.5 - 0.5 * dy)
    p = 2.3 + 0.7 * front * lo + 0.15 * front * max(dz, 0.0) - 0.1 * back   # flat, near-vertical face
    k = (abs(dx) / rx) ** p + (abs(dy) / ry) ** p + (abs(dz) / rz) ** p
    return k ** (-1.0 / p)

def surf_from(P0, dv, d=0.0):
    """Point of the helmet surface on the ray P0 + t*dv (P0 inside), pushed out by d (radially from HC)."""
    lo_, hi_ = 0.0, 0.5
    for _ in range(32):
        t = 0.5 * (lo_ + hi_)
        q = P0 + dv * t
        r = q - HC
        if r.length < head_r(r.normalized()):
            lo_ = t
        else:
            hi_ = t
    q = P0 + dv * lo_
    return q + (q - HC).normalized() * d

def SH(xi, psi, d=0.0):
    """Plane-slicing parametrisation: constant xi = constant share of the half-width."""
    dv = Vector((xi, -math.cos(psi), math.sin(psi))).normalized()
    return HC + dv * (head_r(dv) + d)

def SH_sphere(th, ph, d=0.0):
    dv = Vector((math.cos(ph) * math.sin(th), -math.cos(ph) * math.cos(th), math.sin(ph)))
    return HC + dv * (head_r(dv) + d)

# core (black): closed sphere
def head_core():
    bm = bmesh.new()
    nt, nph = dens(64), dens(40)
    rows = []
    for j in range(1, nph):
        ph = -PI / 2 + PI * j / nph
        rows.append([bm.verts.new(SH_sphere(2 * PI * i / nt, ph)) for i in range(nt)])
    for j in range(len(rows) - 1):
        for i in range(nt):
            bm.faces.new((rows[j][i], rows[j][(i + 1) % nt], rows[j + 1][(i + 1) % nt], rows[j + 1][i]))
    for ring, ph in ((rows[0], -PI / 2), (rows[-1], PI / 2)):
        pole = bm.verts.new(SH_sphere(0, ph))
        for i in range(nt):
            bm.faces.new((ring[i], ring[(i + 1) % nt], pole))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return finish(bm, "HeadCore", ["black"], "head")
head_core()

SHF = lambda p, q, d: SH(p, q, d)
FP_BOT, FP_TOP, FP_KNEE = -1.02, 0.34, -0.22
def fp_w(psi):
    """Faceplate half-width (xi share): long shield, chamfered top, V down to the chin."""
    if psi > FP_KNEE:
        w = 0.26
        cham = psi - (FP_TOP - 0.08)
        return w - 1.3 * cham if cham > 0 else w
    t = max((psi - FP_BOT) / (FP_KNEE - FP_BOT), 0.0)
    return 0.03 + 0.23 * t ** 0.85
def fp_uv(u, v):
    psi = FP_BOT + v * (FP_TOP - FP_BOT)
    return (2 * u - 1) * fp_w(psi), psi
panel("FacePlate", SHF, fp_uv, 16, 34, ["black"], "head", d=0.007, thick=0.006, crease=0.85)
neon("FaceLight", SHF, lambda u, v: ((2 * u - 1) * 0.034, -0.50 + v * 0.68), 2, 12, "Head", "head", d=0.0098, thick=0.0025,
     frame=(lambda u, v: ((2 * u - 1) * 0.068, -0.57 + v * 0.82), 0.0085))
# forehead / crown panel: one wide piece, chamfered where it meets the faceplate
def crown_uv(u, v):
    psi = 0.38 + v * (2.05 - 0.38)
    w = 0.27 + 0.05 * min((psi - 0.38) / 0.9, 1.0) - 1.3 * max(0.0, 0.08 - (psi - 0.38))
    return (2 * u - 1) * w, psi
panel("HelmetCrown", SHF, crown_uv, 12, 36, ["white"], "head", d=0.006, thick=0.006)
for sx, sd in ((1, "L"), (-1, "R")):
    # polar parametrisation around the ear axis: b = angle from the ear axis, g = angle round it
    # (g: 0 back, 90 top, 180 front, 270 down).  Constant b = constant xi share, so b = 1.30 is the
    # black stripe beside the crown (xi 0.27) and b = 0.68 the black socket band round the ear pod.
    # the ear axis sits behind the head centre (concept: pods behind the neck)
    EAR0 = HC + Vector((0, 0.032, 0.0))
    def SR(b, g, d, sx=sx, E=EAR0):
        dv = Vector((sx * math.cos(b), math.sin(b) * math.cos(g), math.sin(b) * math.sin(g)))
        return surf_from(E, dv, d)
    # one white side plate from the crown stripe down to the ear socket, open toward the jaw
    def plate_edge(g, inside, sx=sx):
        """Largest b (furthest from the ear) at angle g where inside(point) still holds."""
        lo_, hi_ = 0.4, 1.57
        for _ in range(22):
            b = 0.5 * (lo_ + hi_)
            if inside(SR(b, g, 0.0)):
                lo_ = b
            else:
                hi_ = b
        return lo_
    def share(q):
        return abs(q.x - HC.x) / max((q - HC).length, 1e-6)
    def off_face(q):
        r = q - HC
        xi = abs(r.x) / max(math.hypot(r.y, r.z), 1e-6)
        psi = math.atan2(r.z, -r.y)
        return xi > fp_w(psi) + 0.05 if psi < FP_TOP else share(q) > 0.345
    def edge_uv(g0, g1, inside, cache, b0=0.89):
        def uv(u, v):
            g = math.radians(g0 + u * (g1 - g0))
            if g not in cache:
                cache[g] = plate_edge(g, inside)
            return b0 + v * (cache[g] - b0), g
        return uv
    side_in = lambda q: share(q) > 0.345
    # white side shell, cut in three by black seams; the lower back stays black
    for k, (g0, g1) in enumerate(((-45, 70), (76, 150), (156, 199))):
        panel(f"HelmetSide{k}." + sd, SR, edge_uv(g0, g1, side_in, {}), max(8, int((g1 - g0) / 5)), 14,
              ["white"], "head", d=0.006, thick=0.006)
    # jaw guards: two angled plates down to the chin, inner edge following the faceplate's V
    for k, (g0, g1) in enumerate(((205, 236), (242, 272))):
        panel(f"JawGuard{k}." + sd, SR, edge_uv(g0, g1, off_face, {}), 10, 14, ["white"], "head", d=0.0065, thick=0.006)
    neon("JawLight." + sd, SHF, lambda u, v, sx=sx: (sx * (fp_w(-0.92 + 0.5 * v) + 0.014 + 0.022 * u), -0.92 + 0.5 * v),
         2, 8, "Head", "head", d=0.0045)
    # segmented black collar round the ear pod, a light in every segment
    NSEG = 10
    for k in range(NSEG):
        gc = 360.0 * (k + 0.5) / NSEG
        panel(f"EarCollar{k}." + sd, SR, lambda u, v, gc=gc: (0.52 + v * 0.32, math.radians(gc - 16.5 + 33.0 * u)), 6, 5,
              ["black"], "head", d=0.010, thick=0.012, crease=0.9)
        neon(f"EarCollarLight{k}." + sd, SR, lambda u, v, gc=gc: (0.63 + v * 0.10, math.radians(gc - 6.5 + 13.0 * u)), 3, 2,
             "Head", "head", d=0.0115, thick=0.0022)
    # light along the front of the head, in the stripe between the face and the side shell
    neon("FaceEdgeLight." + sd, SHF, lambda u, v, sx=sx: (sx * (0.330 + 0.020 * u), -0.25 + v * 1.75), 2, 24, "Head", "head", d=0.0035)
    # accents: a slanted light on the front-top shell, two on the nape
    neon("TopAccent." + sd, SR, lambda u, v: (1.00 + 0.09 * v, math.radians(132 + 22 * u + 8 * v)), 5, 2, "Head", "head", d=0.0075, thick=0.0022)
    for k, gc in enumerate((-62, -78)):
        neon(f"NapeLight{k}." + sd, SR, lambda u, v, gc=gc: (0.96 + 0.10 * v, math.radians(gc - 5 + 10 * u)), 2, 3, "Head", "head", d=0.003)
    # ear pod: white rim, black socket, light ring, dark lens with an inner ring
    n = Vector((sx, 0, 0))
    base = surf_from(EAR0, n) - n * 0.010
    disc("EarPod." + sd, base, n, 0.068, 0.030, ["white"], "head", bevel=0.3)
    disc("EarSocket." + sd, base, n, 0.054, 0.032, ["black"], "head", bevel=0.25)
    torus("EarRing." + sd, base + n * 0.032, n, 0.043, 0.006, ["neon:Head"], "head")
    disc("EarLens." + sd, base, n, 0.035, 0.034, ["lens"], "head", bevel=0.35)
    torus("EarIris." + sd, base + n * 0.0348, n, 0.019, 0.0026, ["neon:Head"], "head", n=32, m=8)
neon("BackHeadLight", SHF, lambda u, v: ((2 * u - 1) * 0.034, 2.35 + v * 0.70), 2, 10, "Head", "head", d=0.004)

# ================================================================== PELVIS
PELV = Profile([
    sec(1.100, 0.124, 0.084, 0.084, cy=0.005, p=2.4),
    sec(1.070, 0.140, 0.089, 0.091, cy=0.006, p=2.5),
    sec(1.040, 0.156, 0.093, 0.098, cy=0.007, p=2.6),
    sec(1.000, 0.178, 0.097, 0.106, cy=0.008, p=2.7),
    sec(0.950, 0.199, 0.100, 0.112, cy=0.010, p=2.8),
    sec(0.915, 0.192, 0.097, 0.110, cy=0.010, p=2.7),
    sec(0.888, 0.150, 0.085, 0.096, cy=0.010, p=2.5),
    sec(0.868, 0.088, 0.066, 0.076, cy=0.008, p=2.2),
    sec(0.852, 0.040, 0.040, 0.046, cy=0.006, p=2.0),
])
def pelvis_bulge(z, a):
    return 0.008 * gauss(z, 0.95, 0.05) * (gauss(wrap(a - BACK), 0.6, 0.42) + gauss(wrap(a - BACK), -0.6, 0.42))   # buttocks now on the thighs
SPV = tube_surface(PELV, bulge=pelvis_bulge)
tube("PelvisCore", SPV, 0.852, 1.100, 26, 56, ["black"], "hips", d=-0.004)

def pv_ang(z, x):           # angle from the front/back line reaching lateral offset x on the pelvis at height z
    sc = PELV.at(z)
    return math.asin(min((x / sc[1]) ** (sc[7] / 2), 1.0))
def half_front(z):          # brief: narrow V, straight from the crotch up to the belt (concept)
    t = min(max((z - 0.862) / (1.050 - 0.862), 0.0), 1.0)
    return pv_ang(z, 0.022 + 0.113 * t)
def half_back(z):
    t = min(max((z - 0.866) / (1.046 - 0.866), 0.0), 1.0)
    return pv_ang(z, 0.012 + 0.120 * t ** 0.9)
def band(name, ztop, zbot, centre, half, nu=30, nv=18):
    panel(name, SPV, lambda u, v: (ztop - v * (ztop - zbot), centre + (2 * u - 1) * half(ztop - v * (ztop - zbot))),
          nu, nv, ["white"], "hips", d=0.006, thick=0.006)
band("BeltFront", 1.088, 1.056, FRONT, lambda z: 1.30, 30, 4)
band("BriefFront", 1.050, 0.864, FRONT, half_front)
band("BeltBack", 1.084, 1.052, BACK, lambda z: 1.22, 30, 4)
band("BriefBack", 1.046, 0.868, BACK, half_back)
GAP = 0.27                  # raised black leg band between the brief and the hip shell
for sx, sd in ((1, "L"), (-1, "R")):
    for nm, ctr, hf, z0, z1 in (("LegBand", FRONT, half_front, 1.050, 0.868), ("LegBandBack", BACK, half_back, 1.046, 0.872)):
        sg = sx if ctr == FRONT else -sx
        panel(f"{nm}.{sd}", SPV, lambda u, v, sg=sg, ctr=ctr, hf=hf, z0=z0, z1=z1: (z0 - v * (z0 - z1), ctr + sg * (hf(z0 - v * (z0 - z1)) + 0.012 + u * (GAP - 0.024))),
              4, 16, ["black"], "hips", d=0.0085, thick=0.009, crease=0.9)
        neon(f"{nm}Light.{sd}", SPV, lambda u, v, sg=sg, ctr=ctr, hf=hf, z0=z0: (z0 - 0.050 + 0.034 * v, ctr + sg * (hf(z0 - 0.033) + 0.05 + u * (GAP - 0.10))),
             2, 4, "Core", "hips", d=0.0098, thick=0.0025)
    def uv_hip(u, v, sx=sx):          # hip shell: a strip under the belt; the thigh shell carries the hip below it
        oe = half_front(1.048) + GAP + u * (PI - half_back(1.048) - half_front(1.048) - 2 * GAP)
        z = 1.048 - v * (1.048 - (0.946 + 0.012 * math.sin(oe)))
        a0 = half_front(z) + GAP
        a1 = PI - half_back(z) - GAP
        off = a0 + u * (a1 - a0)
        return z, FRONT + sx * off
    panel("HipPlate." + sd, SPV, uv_hip, 24, 14, ["white"], "hips", d=0.006, thick=0.006)

# ================================================================== ARMS
def arm(sd, sx):
    S_ = "." + sd
    mir = sx < 0
    OUT = 0.0
    sh, el, wr, he = J["shoulder" + S_], J["elbow" + S_], J["wrist" + S_], J["hand_end" + S_]
    zone = "neon:Arm" + S_
    ellipsoid("ShoulderJoint" + S_, sh, (0.046, 0.046, 0.046), ["joint"], "upper_arm" + S_)
    # shoulder plate (concept): a separate shell with a flat lateral face, seen from the side as a round disc.
    # Its lower edge is a diagonal cut (high at the armpit, low outside) over a black gap, then the arm shell.
    Xu, Lu = limb_xform(sh, el)
    PAU = Profile([
        sec(0.050, 0.010, 0.012, 0.012, cx=0.006, p=2.0),
        sec(0.045, 0.030, 0.036, 0.036, cx=0.006, p=2.0, rxn=0.028),
        sec(0.032, 0.048, 0.054, 0.054, cx=0.006, p=2.1, rxn=0.042),
        sec(0.012, 0.060, 0.065, 0.065, cx=0.006, p=2.25, rxn=0.052),
        sec(-0.015, 0.066, 0.071, 0.071, cx=0.005, p=2.45, rxn=0.057),
        sec(-0.045, 0.068, 0.071, 0.071, cx=0.005, p=2.6, rxn=0.058),
        sec(-0.072, 0.067, 0.067, 0.067, cx=0.004, p=2.55, rxn=0.057),
        sec(-0.097, 0.065, 0.061, 0.060, cx=0.003, p=2.4, rxn=0.055),
        sec(-0.120, 0.063, 0.055, 0.054, cx=0.002, p=2.2, rxn=0.053)])
    SPA = tube_surface(PAU, xform=Xu, mirror=mir)
    cap_low = lambda a: -0.080 - 0.035 * math.cos(a)        # out -.115, front -.080, in -.045
    arm_top = lambda a: -0.1015 - 0.0235 * math.cos(a)      # out -.125, front -.1015, in -.078
    A0, A1 = OUT - 2.70, OUT + 2.70

    def cap_uv(s_top, lo, a0=A0, a1=A1):
        def f(u, v):
            a = a0 + (a1 - a0) * u
            return (s_top + (lo(a) - s_top) * v, a)
        return f
    panel("Deltoid" + S_, SPA, cap_uv(0.049, cap_low), 40, 24, ["white"], "upper_arm" + S_, d=0.0, thick=0.009, crease=0.9)
    # two screws low on the flat face
    for k, ah in enumerate((-0.42, 0.42)):
        sc = cap_low(ah) + 0.017
        c0 = SPA(sc, ah, -0.0015)
        nrm = (SPA(sc, ah, 0.01) - SPA(sc, ah, 0.0)).normalized()
        disc(f"ShoulderScrew{k}{S_}", c0, nrm, 0.0048, 0.003, ["black"], "upper_arm" + S_, n=16)

    X, L = limb_xform(sh, el)
    UA = Profile([sec(-0.02, 0.046, 0.046), sec(-0.07, 0.056, 0.057, 0.055, rxn=0.050, p=2.1),
                  sec(-0.11, 0.061, 0.062, 0.058, rxn=0.053, p=2.15), sec(-0.19, 0.056, 0.056, 0.054, rxn=0.051, p=2.15),
                  sec(-0.235, 0.051, 0.051, 0.049, rxn=0.048, p=2.3), sec(-0.255, 0.040, 0.040)])
    SUA = tube_surface(UA, xform=X, mirror=mir)
    tube("UpperArmCore" + S_, SUA, -0.02, -0.255, 16, 32, ["black"], "upper_arm" + S_, d=-0.006)
    panel("UpperArm" + S_, SUA, cap_uv(-0.226, arm_top, PI + 0.22, 3 * PI - 0.22), 32, 18, ["white"], "upper_arm" + S_, d=0.0, thick=0.006)
    # small light in the gap under the plate, outer side
    neon("ShoulderLight" + S_, SUA, rectc(-0.1175, -0.1225, OUT, 0.30), 6, 1, "Arm" + S_, "upper_arm" + S_, d=-0.0035)

    cylinder("Elbow" + S_, el, (1, 0, 0), 0.050, 0.058, ["joint"], "forearm" + S_)
    eo = el + Vector((sx * 0.058, 0, 0))
    torus("ElbowRing" + S_, eo, (sx, 0, 0), 0.032, 0.0052, [zone], "forearm" + S_)
    disc("ElbowCap" + S_, eo - Vector((sx * 0.004, 0, 0)), (sx, 0, 0), 0.025, 0.010, ["black"], "forearm" + S_)

    X, L = limb_xform(el, wr)
    FA = Profile([sec(-0.02, 0.042, 0.042), sec(-0.05, 0.068, 0.064, 0.066, rxn=0.060, p=2.4),
                  sec(-0.10, 0.068, 0.062, 0.064, rxn=0.060, p=2.5), sec(-0.17, 0.053, 0.049, 0.050, rxn=0.048, p=2.5),
                  sec(-0.215, 0.042, 0.040, 0.040, rxn=0.039, p=2.3), sec(-0.235, 0.033, 0.033)])
    SFA = tube_surface(FA, xform=X, mirror=mir)
    tube("ForearmCore" + S_, SFA, -0.02, -0.235, 16, 32, ["black"], "forearm" + S_, d=-0.006)
    panel("Forearm" + S_, SFA, rect(-0.044, -0.200, PI + 0.22, 3 * PI - 0.22), 30, 16, ["white"], "forearm" + S_, d=0.0, thick=0.006)
    neon("ForearmLight" + S_, SFA, rectc(-0.06, -0.112, OUT, 0.09), 2, 6, "Arm" + S_, "forearm" + S_, d=0.0015)
    tube("Cuff" + S_, tube_surface(Profile([sec(-0.200, 0.045, 0.043), sec(-0.205, 0.048, 0.046),
                                              sec(-0.228, 0.045, 0.043), sec(-0.236, 0.038, 0.037)]), xform=X, mirror=mir),
         -0.200, -0.236, 6, 32, ["black"], "forearm" + S_, caps=(False, False))
    neon("CuffLight" + S_, tube_surface(Profile([sec(-0.205, 0.048, 0.046), sec(-0.228, 0.045, 0.043)]), xform=X, mirror=mir),
         rectc(-0.209, -0.217, OUT, 0.5), 6, 1, "Arm" + S_, "forearm" + S_, d=0.0012)

    # hand (dark): palm, back plate, segmented fingers
    ellipsoid("Wrist" + S_, wr, (0.034, 0.036, 0.030), ["joint"], "hand" + S_, n=24, m=12)
    hand_dir = (he - wr).normalized()
    Xh, Lh = limb_xform(wr, he)
    HS = 1.55                                   # chunkier hands, as on the concept
    Xh = Xh @ Matrix.Diagonal((HS, HS, HS, 1.0))
    tube("Palm" + S_, tube_surface(Profile([sec(-0.010, 0.012, 0.022), sec(-0.02, 0.018, 0.034, p=3.2),
                                             sec(-0.066, 0.017, 0.037, p=3.4), sec(-0.077, 0.011, 0.031, p=3.0)]), xform=Xh, mirror=mir),
         -0.010, -0.077, 10, 28, ["black"], "hand" + S_)
    tube("HandPlate" + S_, tube_surface(Profile([sec(-0.018, 0.006, 0.026, cx=0.0155, p=2.6), sec(-0.025, 0.009, 0.034, cx=0.016, p=3.0),
                                                 sec(-0.062, 0.009, 0.035, cx=0.016, p=3.0), sec(-0.070, 0.006, 0.029, cx=0.0155, p=2.6)]),
                                         xform=Xh, mirror=mir),
         -0.018, -0.070, 8, 24, ["white"], "hand" + S_)
    tube("Knuckles" + S_, tube_surface(Profile([sec(-0.069, 0.010, 0.036, cx=0.008, p=3.0), sec(-0.072, 0.012, 0.038, cx=0.008, p=3.2),
                                                sec(-0.080, 0.012, 0.038, cx=0.008, p=3.2), sec(-0.083, 0.010, 0.035, cx=0.008, p=3.0)]),
                                        xform=Xh, mirror=mir),
         -0.069, -0.083, 4, 24, ["joint"], "hand" + S_)
    for fi, fy in enumerate((-0.026, -0.0088, 0.0088, 0.025)):
        length = (0.025, 0.028, 0.027, 0.022)[fi]
        p = Xh @ Vector((0, fy, -0.076)) if not mir else Xh @ Vector((0, fy, -0.076))
        dd = hand_dir.copy()
        for ph in range(3):
            seg = HS * length * (1.0, 0.8, 0.65)[ph]
            ang = math.radians(24 + 22 * ph)
            dd = (dd * math.cos(ang) + Vector((-sx, 0, 0)) * math.sin(ang)).normalized()
            q = p + dd * seg
            Xf, Lf = limb_xform(p, q)
            r = HS * (0.0118 - 0.0010 * ph)
            tube(f"Finger{fi}_{ph}{S_}", tube_surface(Profile([sec(0.002, r * 0.8, r * 0.8), sec(-0.002, r, r, p=2.3),
                                                               sec(-Lf + 0.002, r * 0.95, r * 0.95, p=2.3), sec(-Lf - 0.003, r * 0.6, r * 0.6)]), xform=Xf),
                 0.002, -Lf - 0.003, 4, 12, ["joint" if ph == 0 else "black"], "hand" + S_)
            p = q
    p = Xh @ Vector((-sx * 0.012, -0.03, -0.02))
    dd = (hand_dir * 0.5 + Vector((0, -0.6, 0)) + Vector((-sx * 0.5, 0, 0))).normalized()
    for ph in range(2):
        q = p + dd * HS * (0.025, 0.019)[ph]
        Xf, Lf = limb_xform(p, q)
        r = HS * (0.009 - 0.0012 * ph)
        tube(f"Thumb_{ph}{S_}", tube_surface(Profile([sec(0.002, r * 0.8, r * 0.8), sec(-0.002, r, r, p=2.3),
                                                      sec(-Lf, r * 0.95, r * 0.95, p=2.3), sec(-Lf - 0.004, r * 0.6, r * 0.6)]), xform=Xf),
             0.002, -Lf - 0.004, 4, 12, ["joint" if ph == 0 else "black"], "hand" + S_)
        dd = (dd + hand_dir * 0.6).normalized()
        p = q

arm("L", 1)
arm("R", -1)

# ================================================================== LEGS
def leg(sd, sx):
    S_ = "." + sd
    mir = sx < 0
    OUT = 0.0
    zone = "Leg" + S_
    hp, kn, an = J["hip" + S_], J["knee" + S_], J["ankle" + S_]

    X, L = limb_xform(hp, kn)
    TH = Profile([          # rounder sections, outer bulge high, tapering into the knee
        sec(0.090, 0.030, 0.030, 0.030, cx=0.012, p=2.0, rxn=0.020),
        sec(0.075, 0.070, 0.080, 0.086, cx=0.012, p=2.1, rxn=0.035),
        sec(0.055, 0.086, 0.094, 0.106, cx=0.012, p=2.15, rxn=0.045),       # the thigh shell carries the hip, flush under the belt
        sec(0.025, 0.094, 0.098, 0.116, cx=0.011, p=2.15, rxn=0.060),
        sec(0.000, 0.104, 0.099, 0.122, cx=0.011, p=2.15, rxn=0.074),
        sec(-0.030, 0.109, 0.099, 0.122, cx=0.012, p=2.15, rxn=0.080),       # hip flare; buttock: see glute
        sec(-0.090, 0.104, 0.098, 0.110, cx=0.011, p=2.15, rxn=0.078),
        sec(-0.160, 0.086, 0.092, 0.088, cx=0.007, p=2.15, rxn=0.068),
        sec(-0.230, 0.069, 0.076, 0.070, cx=0.004, p=2.1, rxn=0.058),
        sec(-0.300, 0.058, 0.061, 0.056, cx=0.001, p=2.1, rxn=0.051),
        sec(-0.350, 0.055, 0.055, 0.051, p=2.1, rxn=0.049),
        sec(-0.385, 0.054, 0.053, 0.050, p=2.05),
        sec(-0.405, 0.046, 0.046, 0.046, p=2.0),
    ])
    S0 = tube_surface(TH, xform=X, mirror=mir)            # bare thigh surface (no buttock)
    def band_x(z, back):     # lateral position of the middle of the leg band (pelvis) at height z
        if back:
            z = min(max(z, 0.872), 1.046)
            return abs(SPV(z, BACK - sx * (half_back(z) + GAP * 0.5), 0.0085).x)
        z = min(max(z, 0.868), 1.050)
        return abs(SPV(z, FRONT + sx * (half_front(z) + GAP * 0.5), 0.0085).x)
    _sb = {}
    def s_band(a):           # highest station at angle a where the thigh lies outside the leg band (cheek under the band)
        key = round(wrap(a), 3)
        if key in _sb:
            return _sb[key]
        back = math.sin(key) > 0
        f = lambda s: abs(S0(s, key, 0.0).x) - band_x(S0(s, key, 0.0).z, back)
        lo, hi = -0.078, 0.090
        if f(hi) >= 0:
            r = 1.0
        elif f(lo) < 0:
            r = lo
        else:
            for _ in range(22):
                mid = 0.5 * (lo + hi)
                if f(mid) >= 0: lo = mid
                else: hi = mid
            r = lo
        _sb[key] = r
        return r
    def s_top(a):
        base = 0.012 + 0.040 * math.cos(a) + 0.012 * math.sin(a) - 0.008 * math.cos(2 * a)
        return min(base, s_band(a))
    def ss(x):
        x = min(max(x, 0.0), 1.0)
        return x * x * (3 - 2 * x)
    def glute(s, a):        # buttock: rises from under the leg band, round, closed by a sharp fold (concept, back view)
        ga = math.exp(-(wrap(a - (PI / 2 + 0.50)) / 0.85) ** 2)
        if ga < 1e-3:
            return 0.0
        sf = -0.072
        rise = ss((s_top(a) - s) / 0.035)
        fall = 1.0 if s > sf else math.exp(-((s - sf) / 0.020) ** 2)
        crease = math.exp(-((s - (sf - 0.020)) / 0.009) ** 2)
        return ga * (0.030 * rise * fall - 0.004 * crease)
    STH = tube_surface(TH, xform=X, mirror=mir, bulge=glute)
    tube("ThighCore" + S_, S0, 0.08, -0.40, 32, 44, ["black"], "thigh" + S_, d=-0.018)
    seam = PI - 0.02                 # inner side, between the legs
    def uv_th(u, v):
        a = seam + 0.05 + u * (2 * PI - 0.10)
        st = s_top(a)
        sb = -0.355 - 0.012 * math.cos(a - FRONT)
        return st + v * (sb - st), a
    panel("Thigh" + S_, STH, uv_th, 52, 44, ["white"], "thigh" + S_, d=0.0, thick=0.008)
    hd = STH(-0.035, OUT, 0.0)
    nrm = (STH(-0.035, OUT, 0.01) - hd).normalized()
    disc("HipDisc" + S_, hd - nrm * 0.006, nrm, 0.034, 0.014, ["black"], "thigh" + S_)
    torus("HipRing" + S_, hd + nrm * 0.008, nrm, 0.024, 0.0042, ["neon:" + zone], "thigh" + S_)
    disc("HipCap" + S_, hd, nrm, 0.016, 0.011, ["joint"], "thigh" + S_)

    # knee
    cylinder("Knee" + S_, kn + Vector((0, 0.004, -0.006)), (1, 0, 0), 0.060, 0.068, ["joint"], "shin" + S_)
    KP = ellipsoid_profile(0.072, 0.058, 0.090, steps=14, p=3.6)      # boxy, hexagon-like pad
    SKP = tube_surface(KP, xform=Matrix.Translation(kn + Vector((0, -0.016, -0.010))), mirror=mir)
    panel("KneePad" + S_, SKP, rect(-0.080, 0.074, FRONT - 1.2, FRONT + 1.2), 22, 18, ["black"], "shin" + S_, d=0.0, thick=0.008)
    neon("KneeLight" + S_, SKP, rectc(-0.014, 0.014, FRONT + 1.05, 0.10), 2, 3, zone, "shin" + S_, d=0.0015)
    neon("KneeLightIn" + S_, SKP, rectc(-0.014, 0.014, FRONT - 1.05, 0.10), 2, 3, zone, "shin" + S_, d=0.0015)
    for side in (1, -1):
        ko = kn + Vector((side * sx * 0.078, 0.006, -0.008))
        nn = Vector((side * sx, 0, 0))
        disc(f"KneeHousing{'O' if side > 0 else 'I'}{S_}", ko - nn * 0.016, nn, 0.046, 0.016, ["black"], "shin" + S_)
        torus(f"KneeRing{'O' if side > 0 else 'I'}{S_}", ko, nn, 0.032, 0.0058, ["neon:" + zone], "shin" + S_)
        disc(f"KneeCap{'O' if side > 0 else 'I'}{S_}", ko - nn * 0.006, nn, 0.024, 0.0105, ["joint"], "shin" + S_)

    X, L = limb_xform(kn, an)
    SH_ = Profile([         # calf peaks just under the knee, mass toward the back/outside, slim ankle
        sec(-0.020, 0.056, 0.052, 0.058, rxn=0.052, p=2.1),
        sec(-0.060, 0.090, 0.058, 0.100, cx=0.005, cy=0.008, rxn=0.080, p=2.15),
        sec(-0.100, 0.102, 0.058, 0.122, cx=0.007, cy=0.014, rxn=0.088, p=2.15),
        sec(-0.150, 0.090, 0.056, 0.108, cx=0.006, cy=0.012, rxn=0.078, p=2.15),
        sec(-0.210, 0.066, 0.050, 0.078, cx=0.003, cy=0.006, rxn=0.058, p=2.1),
        sec(-0.270, 0.050, 0.046, 0.054, cy=0.002, rxn=0.045, p=2.1),
        sec(-0.330, 0.040, 0.041, 0.042, rxn=0.037, p=2.05),
        sec(-0.380, 0.038, 0.040, 0.040, p=2.0),
        sec(-0.425, 0.032, 0.033, 0.033, p=2.0),
    ])
    SSH = tube_surface(SH_, xform=X, mirror=mir)
    tube("ShinCore" + S_, SSH, -0.02, -0.425, 28, 40, ["black"], "shin" + S_, d=-0.006)
    panel("ShinFront" + S_, SSH, rect(-0.050, -0.372, FRONT - 1.40, FRONT - 0.035), 18, 30, ["white"], "shin" + S_, d=0.0, thick=0.008)
    panel("ShinFrontB" + S_, SSH, rect(-0.050, -0.372, FRONT + 0.035, FRONT + 1.40), 18, 30, ["white"], "shin" + S_, d=0.0, thick=0.008)
    panel("Calf" + S_, SSH, rect(-0.060, -0.360, BACK - 1.40, BACK - 0.03), 18, 30, ["white"], "shin" + S_, d=0.0, thick=0.008)
    panel("CalfB" + S_, SSH, rect(-0.060, -0.360, BACK + 0.03, BACK + 1.40), 18, 30, ["white"], "shin" + S_, d=0.0, thick=0.008)
    neon("ShinSlotOut" + S_, SSH, rectc(-0.215, -0.345, OUT, 0.075), 2, 10, zone, "shin" + S_, d=-0.001, thick=0.004)
    neon("CalfSlot" + S_, SSH, rectc(-0.225, -0.350, BACK, 0.16), 3, 10, zone, "shin" + S_, d=0.0015,
         frame=(rectc(-0.215, -0.360, BACK, 0.22), 0.0010))
    neon("ShinSlotIn" + S_, SSH, rectc(-0.24, -0.33, PI, 0.06), 2, 8, zone, "shin" + S_, d=-0.001, thick=0.004)

    # ankle
    ellipsoid("Ankle" + S_, an, (0.034, 0.036, 0.032), ["joint"], "foot" + S_, n=28, m=14)
    for side in (1, -1):
        ao = an + Vector((side * sx * 0.050, 0.010, 0.056))
        nn = Vector((side * sx, 0, 0))
        tag = "O" if side > 0 else "I"
        disc(f"AnkleDisc{tag}{S_}", ao - nn * 0.012, nn, 0.037, 0.018, ["black"], "shin" + S_)
        torus(f"AnkleRing{tag}{S_}", ao + nn * 0.006, nn, 0.027, 0.005, ["neon:Foot" + S_], "shin" + S_)
        disc(f"AnkleCap{tag}{S_}", ao - nn * 0.004, nn, 0.018, 0.0105, ["joint"], "shin" + S_)

    # ---- shoe (axis Y: s = y; ring angle: -pi/2 = down, +pi/2 = up)
    x0 = an.x
    fzone = "Foot" + S_
    UP_HEEL = Profile([
        sec(0.100, 0.051, 0.037, 0.034, cx=x0, cy=0.082, p=2.1),
        sec(0.090, 0.070, 0.056, 0.076, cx=x0, cy=0.084, p=2.1),
        sec(0.050, 0.080, 0.060, 0.085, cx=x0, cy=0.084, p=2.3),
        sec(0.005, 0.082, 0.060, 0.074, cx=x0, cy=0.083, p=2.4),
        sec(-0.045, 0.082, 0.060, 0.059, cx=x0, cy=0.080, p=2.5),
        sec(-0.092, 0.082, 0.058, 0.049, cx=x0, cy=0.077, p=2.5),
    ])
    UP_TOE = Profile([
        sec(-0.088, 0.082, 0.058, 0.049, cx=x0, cy=0.077, p=2.5),
        sec(-0.150, 0.080, 0.056, 0.046, cx=x0, cy=0.073, p=2.5),
        sec(-0.195, 0.070, 0.051, 0.040, cx=x0, cy=0.069, p=2.3),
        sec(-0.217, 0.052, 0.043, 0.031, cx=x0, cy=0.066, p=2.1),
        sec(-0.228, 0.023, 0.022, 0.013, cx=x0, cy=0.065, p=2.1),
    ])
    SUH = tube_surface(UP_HEEL, axis="Y")
    SUT = tube_surface(UP_TOE, axis="Y")
    tube("ShoeCore" + S_, SUH, 0.100, -0.092, 16, 40, ["black", "white"], "foot" + S_, d=-0.004, a0=-PI / 2,
         mat_fn=lambda s, a: 0 if (0.025 < s < 0.035 or s < -0.086) else 1)
    tube("ToeCore" + S_, SUT, -0.088, -0.228, 12, 40, ["black", "white"], "toe" + S_, d=-0.004, a0=-PI / 2,
         mat_fn=lambda s, a: 0 if s > -0.096 else 1)
    # white overlays (stop above the sole)
    # each overlay split in three: upper shell + two side rails, with a seam line all round
    BANDS = ((-PI / 2 + 0.5, -0.30, 8), (-0.19, PI + 0.19, 22), (PI + 0.30, 3 * PI / 2 - 0.5, 8))
    for k, (a0, a1, na) in enumerate(BANDS):
        panel(f"ShoeHeel{k}" + S_, SUH, rect(0.099, 0.034, a0, a1), na, 10, ["white"], "foot" + S_, d=0.002, thick=0.006)
        panel(f"ShoeMid{k}" + S_, SUH, rect(0.026, -0.087, a0, a1), na, 12, ["white"], "foot" + S_, d=0.002, thick=0.006)
        panel(f"ShoeToe{k}" + S_, SUT, rect(-0.095, -0.2265, a0, a1), na, 12, ["white"], "toe" + S_, d=0.002, thick=0.006)
    # ankle collar (black) and tongue light
    neon("ShoeTongue" + S_, SUH, rectc(-0.030, -0.070, PI / 2, 0.12), 2, 6, fzone, "foot" + S_, d=0.0035)
    # sole: black rubber with light strips along the sides and round the toe
    def sole(name, s0, s1, prof, bone):
        SS = tube_surface(prof, axis="Y")
        def mf(s, a):
            band = abs(math.sin(a)) < 0.32          # mid-height band, broken into segments
            gap = any(abs(s - g) < 0.009 for g in (0.045, -0.035, -0.135))
            return 1 if band and not gap else 0
        tube(name, SS, s0, s1, 14 if bone.startswith("foot") else 10, 56, ["rubber", "neon:" + fzone], bone, mat_fn=mf, a0=-PI / 2)
    SOLE_H = Profile([sec(0.108, 0.051, 0.025, 0.025, cx=x0, cy=0.026, p=3.0), sec(0.100, 0.078, 0.026, 0.026, cx=x0, cy=0.026, p=4.0),
                      sec(0.0, 0.087, 0.026, 0.026, cx=x0, cy=0.026, p=4.5), sec(-0.090, 0.087, 0.026, 0.026, cx=x0, cy=0.026, p=4.5)])
    SOLE_T = Profile([sec(-0.093, 0.087, 0.026, 0.026, cx=x0, cy=0.026, p=4.5), sec(-0.185, 0.083, 0.026, 0.026, cx=x0, cy=0.026, p=4.2),
                      sec(-0.222, 0.060, 0.025, 0.025, cx=x0, cy=0.026, p=3.4), sec(-0.236, 0.028, 0.022, 0.022, cx=x0, cy=0.026, p=2.4)])
    sole("SoleHeel" + S_, 0.108, -0.090, SOLE_H, "foot" + S_)
    sole("SoleToe" + S_, -0.093, -0.236, SOLE_T, "toe" + S_)

leg("L", 1)
leg("R", -1)

# ================================================================== skinning + join
BONES = [b.name for b in rig.data.bones if b.use_deform]
for ob, bone in PARTS:
    for bn in BONES:
        if bn not in ob.vertex_groups:
            ob.vertex_groups.new(name=bn)
    if callable(bone):
        for v in ob.data.vertices:
            for bn, w in bone(v.co).items():
                if w > 0:
                    ob.vertex_groups[bn].add([v.index], w, "REPLACE")
    else:
        ob.vertex_groups[bone].add(list(range(len(ob.data.vertices))), 1.0, "REPLACE")

def stats(objs):
    dg = bpy.context.evaluated_depsgraph_get()
    tris = 0
    for ob in objs:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        me.calc_loop_triangles()
        tris += len(me.loop_triangles)
        ev.to_mesh_clear()
    return tris

parts = [ob for ob, _ in PARTS]
REPORT = {"parts": len(parts), "tris_export": stats(parts)}
if globals().get("PER_PART"):
    dg = bpy.context.evaluated_depsgraph_get()
    pp = []
    for ob in parts:
        ev = ob.evaluated_get(dg); me = ev.to_mesh(); me.calc_loop_triangles(); pp.append((len(me.loop_triangles), ob.name)); ev.to_mesh_clear()
    pp.sort(reverse=True)
    REPORT["top"] = pp[:40]

if JOIN:
    view_layer = bpy.context.view_layer
    if bpy.context.object and bpy.context.object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for ob in view_layer.objects:
        ob.select_set(False)
    for ob in parts:
        ob.select_set(True)
    view_layer.objects.active = parts[0]
    with bpy.context.temp_override(active_object=parts[0], object=parts[0], selected_objects=parts,
                                   selected_editable_objects=parts):
        bpy.ops.object.convert(target="MESH")
        bpy.ops.object.join()
    robot = view_layer.objects.active
    robot.name = "Robot"
    robot.data.name = "Robot"
    # merge duplicate material slots
    mats = list(robot.data.materials)
    uniq = []
    for m in mats:
        if m not in uniq:
            uniq.append(m)
    remap = [uniq.index(m) for m in mats]
    idx = [0] * len(robot.data.polygons)
    robot.data.polygons.foreach_get("material_index", idx)
    idx = [remap[i] for i in idx]
    robot.data.materials.clear()
    for m in uniq:
        robot.data.materials.append(m)
    robot.data.polygons.foreach_set("material_index", idx)
    # move to the scene collection, bind to the rig
    for c in list(robot.users_collection):
        c.objects.unlink(robot)
    scene.collection.objects.link(robot)
    robot.parent = rig
    robot.matrix_parent_inverse.identity()
    am = robot.modifiers.new("Armature", "ARMATURE")
    am.object = rig
    bpy.data.collections.remove(COLL)
    rig.data.pose_position = "POSE"
    for ob in view_layer.objects:
        ob.select_set(False)
    robot.select_set(True)
    view_layer.objects.active = robot
    REPORT.update(verts=len(robot.data.vertices), polys=len(robot.data.polygons),
                  mats=[m.name for m in robot.data.materials], vgroups=len(robot.vertex_groups))

rig["neon_zones"] = ",".join("Robot_Neon_" + z for z in NEON_ZONES)
if SAVE and ROOT:
    os.makedirs(ROOT, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(ROOT, globals().get("BLEND_NAME", "robot_itg_v3.blend")))
    REPORT["saved"] = bpy.data.filepath
result = REPORT
