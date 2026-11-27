"""Independent, reduced physical parity search. See docs/PHYSICS.md (no style inputs)."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from itertools import product, islice
from copy import deepcopy
from bisect import bisect_right
import math

import numpy as np

from . import parity
from .simfile import Chart, Timing

PITCH, LENGTH, WIDTH = .5, .292, .134  # the displayed mannequin's geometry
TOUCH, FLIGHT, HOVER, SETTLE, GRACE, ROLL = .025, .45, .10, .18, .25, .20
SPEED, ACCEL, BEAM, CHUNK, SHALLOW = 9., 450., 12, 4, 4  # certification: intervals per group, rounds over all
THIGH, SHIN, HIP = .40073, .37135, .084
CAPSULE = (.077, .022, .027)  # enclosing rounded soles, shins, thighs
KEYS = ((-1, 0), (0, 1), (0, -1), (1, 0))
BODY = {'v2': (THIGH, SHIN, HIP, .13, .077, .05, .905),
        'v1': (.405168, .422426, .094, .098, .071, .045, .925),
        'v3': (.405168, .422426, .094, .098, .076, .045, .925)}
SOLE = {'v2': (LENGTH,WIDTH), 'v1': (.254,.108), 'v3': (.344,.174)}
_poses = {}


class NoTrajectory(ValueError):
    """No certified trajectory in the finite candidate family, not a human impossibility."""


@dataclass(frozen=True)
class Pose:
    x: float
    z: float
    yaw: float = 0.
    cols: tuple = ()
    y: float = 0.


@lru_cache(maxsize=128)
def placements(mask, foot, model='v2'):
    length,width = SOLE[model]
    cols = tuple(c for c in range(4) if mask >> c & 1)
    if not cols:
        return (Pose(-.13 if foot == 0 else .13, .03),)
    if len(cols) == 1:
        x,z = KEYS[cols[0]]
        near = PITCH*(1-.957/2)+.02-(width if x else length)/2
        straight = tuple(Pose(x*d+(foot*2-1)*.085*(x==0),z*d,0.,cols) for d in (near,.34))
        return straight+tuple(Pose(p.x,p.z,p.yaw,cols) for other in range(4) if other not in cols
                              for p in placements(mask|1<<other,foot,model)[:1])
    if len(cols) != 2 or not any(c in (0, 3) for c in cols) or not any(c in (1, 2) for c in cols):
        return ()
    side = next(c for c in cols if c in (0, 3))
    middle = next(c for c in cols if c in (1, 2))
    x, z = KEYS[side][0], KEYS[middle][1]
    near = PITCH*(1-.957/2)+.02-width/3-((length+width)/2-2*width/3)/math.sqrt(2)
    return tuple(Pose(x*d,z*d,x*z*-math.pi/4,cols) for d in (near,.25))


@dataclass(frozen=True)
class Move:
    start: float
    end: float
    a: Pose
    b: Pose
    lift: float = .025
    previous: Move | None = None
    keep: tuple = ()  # loaded heel/toe contacts maintained during a pressure transfer

    def at(self, times):
        u = np.clip((times - self.start) / max(self.end - self.start, 1e-9), 0, 1)
        s = u**3 * (10 + u * (-15 + 6 * u))
        return np.stack((self.a.x + (self.b.x - self.a.x) * s,
                         self.a.y+(self.b.y-self.a.y)*s+64*self.lift*u**3*(1-u)**3,
                         self.a.z + (self.b.z - self.a.z) * s,
                         self.a.yaw + (self.b.yaw - self.a.yaw) * s), axis=-1)


def chain(move,since=-math.inf):
    result = []
    while move is not None:
        result.append(move)
        if move.start<=since and (not move.a.y or move.end<=since and not move.b.y):
            break
        move = move.previous
    return result[::-1]


def track(paths, times, owner):
    """Poses at times[i] along paths[owner[i]] (oldest move first) with the loading of the contact reached by then."""
    rows = [[(m.start,m.end,m.a.x,m.a.y,m.a.z,m.a.yaw,m.b.x,m.b.y,m.b.z,m.b.yaw,m.lift,.2*((1+.65*(len(m.b.cols)==2))**2-1))
             for m in path] for path in paths]
    table = np.array([row+[(math.inf,)*12]*(max(map(len,rows))-len(row)) for row in rows])
    index = np.sum(times[:,None] >= table[owner,:,0],axis=1)-1  # the move under way, else the first one
    start,end,ax,ay,az,ayaw,bx,by,bz,byaw,lift,load = table[owner,np.maximum(index,0)].T
    u = np.clip((times-start)/np.maximum(end-start,1e-9),0,1)
    s = u**3*(10+u*(-15+6*u))
    return (np.stack((ax+(bx-ax)*s,ay+(by-ay)*s+64*lift*u**3*(1-u)**3,az+(bz-az)*s,ayaw+(byaw-ayaw)*s),axis=-1),
            np.where((index>=0)&(times>=end),load,0.))


def sample(move, times):
    return track([chain(move)],times,np.zeros(len(times),dtype=int))[0]


def contact(move, time):
    while move.previous is not None and time < move.start:
        move = move.previous
    return move.b.cols if time >= move.end else move.a.cols if time < move.start else move.keep


def coverage(pose,model='v2'):
    length,width = SOLE[model]
    radius = width/3
    sn,cs = math.sin(pose.yaw),math.cos(pose.yaw)
    return sum(1<<c for c,(x,z) in enumerate(KEYS) if pose.y==0 and pose.x*x+pose.z*z
        +(length/2-radius)*abs(sn*x+cs*z)+(width/2-radius)*abs(cs*x-sn*z)+radius > PITCH*(1-.957/2))


def motion_cost(a, b, duration, interval, lift, strike=True):
    """Normalized acceleration integral + convex loading effort; no technique names."""
    if duration <= 0 or interval <= 0:
        return math.inf
    distance,angle = math.sqrt((b.x-a.x)**2+(b.z-a.z)**2+(b.y-a.y)**2),abs(b.yaw-a.yaw)
    if 1.875 * (distance + .15 * angle) / duration > SPEED:
        return math.inf
    if (5.78 * (distance + .15 * angle) + 24 * lift) / duration**2 > ACCEL:
        return math.inf
    movement = ((distance/.4)**2 + (.15*angle/.4)**2 + 8*(lift/.4)**2) * (.18/duration)**3
    force = 1 + .65 * (len(b.cols) == 2)
    loading = force**2 * (1+(.14/max(interval,.025))**2) if strike else 0.
    demand = math.sqrt(movement + loading)
    return movement + loading + .15 * (math.expm1(.7*demand) - .7*demand)


def skeleton(feet, model='v2'):
    """Same two-bone IK branch for every time; returns capsules, hips and posture."""
    key = (model,*(p.tobytes() for p in feet)) if len(feet[0])<=64 else None
    if (cached := _poses.get(key)) is not None: return cached
    thigh, shin, hip, ankle_y, ahead, hip_y, root_height = BODY[model]
    left, right = feet
    centre = (left[:, (0, 2)] + right[:, (0, 2)]) / 2
    delta = right[:, (0, 2)] - left[:, (0, 2)]
    turn = .5*np.arctan2(-delta[:,1],np.maximum(.1,delta[:,0]))  # continuous even when sides swap
    sn, cs = np.sin(turn), np.cos(turn)
    hips, ankles, poles = [], [], []
    for f, p in enumerate(feet):
        sign = 2*f-1
        hips.append(np.stack((centre[:, 0]+sign*hip*cs, np.zeros(len(p)), centre[:, 1]-sign*hip*sn), -1))
        ankles.append(np.stack((p[:, 0]+ahead*np.sin(p[:, 3]), p[:, 1]+ankle_y, p[:, 2]+ahead*np.cos(p[:, 3])), -1))
        poles.append(np.stack((-.6*np.sin(p[:, 3])-.4*sn+sign*.15*cs, np.zeros(len(p)),
                               -.6*np.cos(p[:, 3])-.4*cs-sign*.15*sn), -1))
    reach = .94*(thigh+shin)
    height = np.full(len(left), root_height-hip_y)
    for h, a in zip(hips, ankles):
        across = np.sum((h[:, (0, 2)]-a[:, (0, 2)])**2, axis=1)
        height = np.minimum(height, a[:, 1]+np.sqrt(np.maximum(0, reach**2-across)))
    capsules, strain = [], np.zeros(len(left))
    margin = height-.48
    for f, (h, a, pole, p) in enumerate(zip(hips, ankles, poles, feet)):
        h[:, 1] = height
        v = a-h
        d = np.linalg.norm(v, axis=1)
        margin = np.minimum(margin,np.minimum(d-.25,.965*(thigh+shin)-d))
        margin = np.minimum(margin,.1*(1.55-np.abs(p[:,3]-turn)))
        axis = v / np.maximum(d[:, None], 1e-9)
        pole -= axis * np.sum(pole*axis, axis=1)[:, None]
        norm = np.linalg.norm(pole, axis=1)
        margin = np.minimum(margin,.1*(norm-.35))
        pole /= np.maximum(norm[:, None], 1e-9)
        along = (thigh**2+d**2-shin**2)/(2*np.maximum(d, 1e-9))
        knee = h + along[:, None]*axis + np.sqrt(np.maximum(0, thigh**2-along**2))[:, None]*pole
        sole = p[:, :3].copy()
        sole[:, 1] += .035
        direction = np.stack((-np.sin(p[:, 3]), np.zeros(len(p)), -np.cos(p[:, 3])), -1)*.08
        capsules.append(((sole-direction, sole+direction), (a, knee), (knee, h)))
        adduction = np.maximum(0, -(2*f-1)*(p[:, 0]-h[:, 0]))/.3
        strain += adduction**2 + adduction**4 + .15*(p[:, 3]-turn)**2
    result = capsules,np.stack((centre[:,0],height+hip_y,centre[:,1]),-1),turn,strain,margin
    if key is not None:
        if len(_poses)>=512: _poses.clear()
        _poses[key] = result
    return result


def segment_distance(a, b, c, d):
    """Vectorized closest distance between finite 3D line segments."""
    u, v, w = b-a, d-c, a-c
    dot = lambda x, y: np.sum(x*y, axis=-1)
    aa, bb, cc, dd, ee = dot(u,u), dot(u,v), dot(v,v), dot(u,w), dot(v,w)
    den = aa*cc-bb*bb
    s = np.divide(bb*ee-cc*dd, den, out=np.zeros_like(den), where=den>1e-12)
    t = (bb*s+ee)/np.maximum(cc, 1e-12)
    inside = (den>1e-12) & (s>=0) & (s<=1) & (t>=0) & (t<=1)
    distances = [np.where(inside,np.linalg.norm(w+s[:,None]*u-t[:,None]*v,axis=-1),np.inf)]
    for point, origin, axis, length in ((a,c,v,cc),(b,c,v,cc),(c,a,u,aa),(d,a,u,aa)):
        projection = np.clip(dot(point-origin,axis)/np.maximum(length,1e-12),0,1)
        distances.append(np.linalg.norm(point-origin-projection[:,None]*axis,axis=-1))
    return np.min(distances,axis=0)


def clearance(feet, model='v2'):
    caps, hips, turn, strain, margin = skeleton(feet,model)
    pairs = tuple(product(range(3),repeat=2))
    points = [np.concatenate([caps[f][(i,j)[f]][k] for i,j in pairs]) for f,k in ((0,0),(0,1),(1,0),(1,1))]
    distances = segment_distance(*points).reshape(9,len(hips))
    radii = np.array([CAPSULE[i]+CAPSULE[j] for i,j in pairs])[:,None]
    return np.minimum(margin,np.min(distances-radii,axis=0)), strain


def valid_path(moves, start, end, certify=False, model='v2'):
    paths = [chain(m,start) for m in moves]
    starts = [[m.start for m in path] for path in paths]
    breaks = sorted({start,end,*(t for path in paths for x in path for t in (x.start,x.end) if start<t<end)})
    sampled, currents, bounds = [], [], []
    for lo, hi in zip(breaks, breaks[1:]):
        current = [path[max(0,bisect_right(ts,(lo+hi)/2)-1)] for path,ts in zip(paths,starts)]
        speed = 0.
        for move in current:
            if move.start < hi and move.end > lo:
                speed += (1.875*math.sqrt((move.b.x-move.a.x)**2+(move.b.z-move.a.z)**2+(move.b.y-move.a.y)**2)
                          + 10*move.lift + .8*abs(move.b.yaw-move.a.yaw))/(move.end-move.start)
        currents.append(current)
        bounds.append(80*speed)  # IK stays away from singularities: a conservative endpoint-speed enclosure.
        if not certify:
            times = np.linspace(lo,hi,max(2,math.ceil((hi-lo)/.025)+1))
            sampled.append([m.at(times) for m in current])
    if sampled and np.min(clearance([np.concatenate(feet) for feet in zip(*sampled)],model)[0]) <= 0:
        return False
    if certify and currents:  # a few rounds over the whole path find an early collision anywhere
        bounds = np.array(bounds)
        state = bisection(currents,bounds,np.array(breaks[:-1]),np.array(breaks[1:]),np.arange(len(currents)),SHALLOW,model)
        for first in range(0,len(currents),CHUNK):  # then deeper, a few intervals at a time, in order
            group = (state[2] >= first) & (state[2] < first+CHUNK) if state else None
            rest = state and bisection(currents,bounds,*(x[group] for x in state),22-SHALLOW,model)
            if rest is None or len(rest[2]):
                return False
    air = []
    for path in paths:
        spans = []
        for i,m in enumerate(path):
            stop = (path[i+1].start if i+1<len(path) else end) if m.b.y else m.end
            if (m.lift or m.a.y or m.b.y) and m.start < end:
                stop = min(stop,end)
                if spans and m.start <= spans[-1][1]:
                    spans[-1] = (spans[-1][0],stop)
                else:
                    spans.append((m.start,stop))
        air.append(spans)
    return all(min(b,d)-max(a,c) <= .22 for a,b in air[0] for c,d in air[1] if b>c and d>a)


def bisection(currents, bounds, lows, highs, owner, rounds, model):
    """Rounds of certification of the intervals owner[i], [lows[i], highs[i]]: what is left to split, or None."""
    for _ in range(rounds):
        if not len(owner):
            break
        if np.bincount(owner).max() > 32768:
            return None
        mid = (lows+highs)/2
        gaps = clearance([track([[currents[o][f]] for o in range(owner.min(),owner.max()+1)],mid,owner-owner.min())[0]
                          for f in range(2)],model)[0]
        if np.any(gaps <= 0):
            return None
        pending = gaps <= bounds[owner]*(highs-lows)/2
        lows, highs, mid, owner = lows[pending], highs[pending], mid[pending], owner[pending]
        lows, highs, owner = np.r_[lows,mid], np.r_[mid,highs], np.r_[owner,owner]
    return lows, highs, owner


def events(chart, timing):
    """Judged events, plus contact deadlines through hold/roll tails. No parity flags."""
    grouped, spans, heads = {}, [], {}
    for row, line in chart.sorted_rows():
        if timing.is_fake_row(row):
            continue
        t = round(timing.row_to_sec(row), 6)
        data = grouped.setdefault(t, [row, 0, 0, 0, 0])
        for c, ch in enumerate(line[:4]):
            if ch in '124':
                data[1] |= 1 << c
            if ch in '24':
                heads[c] = (t, ch)
            if ch == '3' and c in heads:
                head, kind = heads.pop(c)
                spans.append((head,t,c,kind))
            if ch in 'ML':
                data[2] |= 1 << c
            if ch == 'L':
                data[4] |= 1 << c
        if not any(data[1:]):
            grouped.pop(t, None)
    if heads:
        raise NoTrajectory('Hold ou roll sans fin : trajectoire Physics indéfinie.')
    for head, tail, c, kind in spans:
        ticks = max(1, math.ceil((tail-head)/(.18 if kind == '2' else ROLL)))
        for i in range(1, ticks+1):
            t = round(head+(tail-head)*i/ticks, 6)
            data = grouped.setdefault(t, [round(timing.sec_to_beat(t)*48), 0, 0, 0, 0])
            if kind == '4' and t < tail:
                data[3] |= 1 << c
    result = []
    for t, (row, notes, forbidden, pulses, lifts) in sorted(grouped.items()):
        required = notes | pulses
        for head, tail, c, kind in spans:
            if kind == '2' and head < t < tail and not forbidden >> c & 1:
                required |= 1 << c
        if required & forbidden:
            raise NoTrajectory(f'Contact et relâchement simultanés à {t:.3f} s.')
        result.append((t, row, notes, required, forbidden, notes|pulses,lifts))
    return result, spans


@dataclass
class Node:
    moves: tuple
    cost: float
    parent: Node | None = None
    assignment: tuple = ()
    touch: tuple = (-math.inf,-math.inf)


def retiming(plans, model):
    """Posture integral of each (moves, former moves, start, t, previous time) minus what the former plan had there
    until the previous time: retiming a foot changes past posture too. One IK call for all the plans of an event."""
    grids, n = [np.linspace(s,t,max(2,math.ceil((t-s)/.025)+1)) for *_,s,t,_ in plans]*2, len(plans)
    times, owner = np.concatenate(grids), np.repeat(np.arange(2*n),[len(g) for g in grids])
    feet, loads = zip(*(track([chain(p[k][f],p[2]) for k in (0,1) for p in plans],times,owner) for f in range(2)))
    strain, cuts = .8*skeleton(feet,model)[3]+loads[0]+loads[1], np.cumsum([0]+[len(g) for g in grids])
    return [float(np.trapezoid(strain[cuts[i]:cuts[i+1]]-np.where(grids[i]>p[4],0.,strain[cuts[n+i]:cuts[n+i+1]]),grids[i]))
            for i,p in enumerate(plans)]


def advance(node, event, split, previous_time, model='v2', prepare=None, poses=None, preview=False, extra_support=True, check=True):
    t, _, _, required, forbidden, presses = event[:6]
    moves, extra = list(node.moves), 0.
    masks = (split, required & ~split)
    for f in range(2):
        old = moves[f]
        target = masks[f]
        vacate = any((masks[1-f] | forbidden) >> c & 1 for c in contact(old,t-.035))
        if not target and not vacate:
            continue
        pose = poses[f] if poses else placements(target,f,model)[0] if target else Pose(old.b.x,old.b.z,old.b.yaw,(),.12)
        strike = bool(target & presses)
        keep = ()
        if target and not target & ~coverage(old.b,model) and (poses is None or pose is old.b):
            pose = Pose(old.b.x,old.b.z,old.b.yaw,tuple(c for c in range(4) if target>>c&1))
            keep = tuple(c for c in old.b.cols if (extra_support or target>>c&1) and not (presses|masks[1-f]|forbidden)>>c&1)
        if old.end > t+1e-8:
            return None
        if not strike and not vacate and target and not target & ~sum(1<<c for c in old.b.cols):
            continue  # a hold deadline need not unload an otherwise harmless part of the shoe
        if pose == old.b and (not strike or abs(old.end-t)<1e-8):
            continue
        end = t if target else t-.012
        if not target and prepare and prepare[0] == f:
            _, pose, end = prepare
            strike = True
        support = t-.18 if masks[0] and masks[1] else node.moves[1-f].end-.16
        start = max(old.end+TOUCH,node.touch[f]+TOUCH,end-(FLIGHT if pose.cols else HOVER if pose.y else SETTLE),support)
        if not target and len(event)>6 and any(event[6]>>c&1 for c in contact(old,t-.06)):
            start, end = max(old.end+TOUCH,node.touch[f]+TOUCH,t-.05),t+.07
        if keep:
            start = max(old.end+TOUCH,t-TOUCH-(.035 if forbidden else 0))
        if vacate and start >= t-.001:
            return None  # preparing a later landing must still free this panel before its new press
        lift = 0. if keep else .025 if target else .005
        cost = motion_cost(old.b,pose,end-start,t-old.end,lift,bool(pose.cols) and (not keep or strike))
        if not math.isfinite(cost):
            return None
        moves[f] = Move(start,end,old.b,pose,lift,old,keep)
        extra += cost
    if preview:
        return Node(tuple(moves),node.cost+extra)
    start = min([previous_time]+[m.start for m,old in zip(moves,node.moves) if m is not old])
    if check and not valid_path(moves, start, t,model=model):
        return None
    if check is None:  # the search batches the posture integrals of all its candidates
        return tuple(moves),extra,start
    extra += retiming([(moves,node.moves,start,t,previous_time)],model)[0]
    return Node(tuple(moves),node.cost+extra,node,masks,tuple(t if mask else node.touch[f] for f,mask in enumerate(masks)))


def obligations(moves, timeline, spans):
    supports = {c: [] for c in range(4)}
    presses = {c: [] for c in range(4)}
    for move in moves:
        path = chain(move)
        for i,m in enumerate(path):
            for c in m.keep:
                supports[c].append((m.start,m.end))
            for c in m.b.cols:
                supports[c].append((m.end,path[i+1].start if i+1<len(path) else math.inf))
                if c not in m.keep:
                    presses[c].append(m.end)
    for event in timeline:
        t,_,_,_,forbidden,_ = event[:6]
        for c in range(4):
            if event[5]>>c&1 and (not any(a<=t<b for a,b in supports[c]) or any(a<t-1e-8<b for a,b in supports[c])):
                return False  # a new hit needs a released sensor, including the other foot's contacts
            if forbidden>>c&1 and any(a<t+.035 and b>t-.035 for a,b in supports[c]):
                return False
            if len(event)>6 and event[6]>>c&1 and not any(a<=t-.06<b for a,b in supports[c]):
                return False
    for head,tail,c,kind in spans:
        cursor = head
        intervals = sorted(supports[c]) if kind=='2' else [(t,t) for t in sorted(presses[c])]
        for a,b in intervals:
            if b < head or a > tail:
                continue
            if a-cursor > (GRACE if kind=='2' else .35)+1e-8:
                return False
            cursor = max(cursor,b)
        if tail-cursor > (GRACE if kind=='2' else .35)+1e-8:
            return False
    return True


def export(moves, start, end, model='v2'):
    """Export the exact polynomials and IK parameters, never let the renderer replan."""
    result = {'start':start,'end':end,'pitch':PITCH,'body':BODY[model],'rig':model,'l':[],'r':[]}
    for foot, move in zip(('l','r'),moves):
        for m in chain(move):
            result[foot].append({'from':m.start,'to':m.end,'a':[m.a.x,m.a.z,m.a.yaw,m.a.y],
                'b':[m.b.x,m.b.z,m.b.yaw,m.b.y],'cols':list(m.b.cols),'lift':m.lift,'keep':list(m.keep),
                'parts':{c:('toe' if c==2 or (c in (0,3) and coverage(m.b,model)&2) else
                            'heel' if c==1 or coverage(m.b,model)&4 else 'sole') for c in m.b.cols}})
    return result


def analyze(chart, timing, model='v2'):
    if chart.steps_type != 'dance-single':
        raise NoTrajectory('Physics ne prend en charge que dance-single.')
    times = (timing.offset,*(tuple(map(tuple,getattr(timing,k))) for k in ('bpms','stops','delays','warps','fakes')))
    return deepcopy(_analyze(tuple(chart.sorted_rows()),times,model))


@lru_cache(maxsize=8)
def _analyze(notes, times, model):
    chart,timing = Chart(rows=dict(notes)),Timing(*times)
    timeline, spans = events(chart,timing)
    if not timeline:
        return dict.fromkeys(parity.COUNT_KEYS,0), [], [], None
    start = timeline[0][0]-.6
    initial = tuple(Move(start-.01,start,placements(0,f,model)[0],placements(0,f,model)[0],0) for f in range(2))
    nodes, previous = [Node(initial,0.)], start
    for index,event in enumerate(timeline):
        required = event[3]
        futures = [e for e in timeline[index+1:] if e[5] or e[4]][:2]
        splits = [m for m in range(16) if m & ~required == 0 and placements(m,0,model) and placements(required & ~m,1,model)]
        best, pending = {}, {}
        for node,split in product(nodes,splits):
            masks = (split,required & ~split)
            preparations = [None]+[(f,placements(1<<c,f,model)[0],future[0])
                for f in range(2) if not masks[f] and any((masks[1-f]|event[4])>>c&1 for c in contact(node.moves[f],event[0]-.035))
                for future in futures for c in range(4) if future[3]>>c&1]
            options = [((m.b,)+placements(mask,f,model)) if mask and not mask & ~coverage(m.b,model) else placements(mask,f,model)
                       + (() if mask else (Pose(m.b.x,m.b.z,m.b.yaw,(),.12),)) for f,mask,m in zip(range(2),masks,node.moves)]
            supports = (False,True) if any(mask and not mask & ~coverage(m.b,model) and any(not (required|event[4])>>c&1 for c in m.b.cols)
                                         for mask,m in zip(masks,node.moves)) else (False,)
            for preparation,poses,extra in product(preparations,product(*options),supports):
                planned = advance(node,event,split,previous,model,preparation,poses,extra_support=extra,check=None)
                if planned is not None:  # the same moves from the same node cost the same: one posture integral
                    key = (tuple(event[0] if mask else node.touch[f] for f,mask in enumerate(masks)),
                           tuple((m.b,m.start,m.end,m.a,m.lift,m.keep) for m in planned[0]))
                    pending.setdefault((id(node),key),(node,masks,key,*planned))
        values = list(pending.values())
        postures = retiming([(moves,node.moves,s,event[0],previous) for node,_,_,moves,_,s in values],model) if values else []
        for (node,masks,key,moves,extra,_),posture in zip(values,postures):
            candidate = Node(moves,node.cost+(extra+posture),node,masks,key[0])
            if key not in best or candidate.cost < best[key].cost:
                best[key] = candidate
        def priority(node):
            if not futures:
                return node.cost,node.cost
            future = futures[0]
            outcomes = (advance(node,future,split,event[0],model,poses=poses,preview=True)
                for split in range(16) if not split & ~future[3] and placements(split,0,model) and placements(future[3]&~split,1,model)
                for poses in product(placements(split,0,model),placements(future[3]&~split,1,model)))
            return min((n.cost for n in outcomes if n is not None),default=math.inf),node.cost
        nodes = list(islice((n for n in sorted(best.values(),key=priority) if valid_path(n.moves,
            min([previous]+[m.start for m,old in zip(n.moves,n.parent.moves) if m is not old]),event[0],model=model)),BEAM))
        if not nodes:
            raise NoTrajectory(f'Aucune trajectoire Physics trouvée à {event[0]:.3f} s (modèle réduit).')
        previous = event[0]
    end = max(previous,*(m.end for n in nodes for m in n.moves))
    winner = next((n for n in nodes if obligations(n.moves,timeline,spans)
                   and valid_path(n.moves,start,end,True,model)),None)
    if winner is None:
        raise NoTrajectory('Aucune trajectoire Physics certifiée sans collision dans le faisceau.')
    node,history = winner,[]
    while node.parent is not None:
        history.append(node)
        node = node.parent
    history.reverse()
    rows = []
    for event, node in zip(timeline,history):
        t, index, notes, required, _, _ = event[:6]
        if not notes:
            continue
        row = parity.Row(t, index/48, index, engine_second=t, note_mask=notes,
                         hold_mask=required & ~notes, parity_notes=notes.bit_count())
        cols = [0]*4
        # Legacy annotations use a heel id for a lone foot; actual contacts are in plan.parts.
        for f, mask in enumerate(node.assignment):
            chosen = sorted((c for c in range(4) if mask>>c&1),key=lambda c:KEYS[c][1],reverse=True)
            for i,c in enumerate(chosen):
                cols[c] = 1+f*2+i
        row.columns = tuple(cols)
        row.where = [next((c for c,part in enumerate(cols) if notes>>c&1 and part==p),-1) for p in range(5)]
        rows.append(row)
    counts, annotations = parity.tech_counts(rows,parity.SWITCH_LABEL_CUTOFF)
    plan = export(winner.moves,start,end,model)
    plan['cost'] = winner.cost
    plan['model'] = 'reduced-v1'
    return counts, rows, annotations, plan
