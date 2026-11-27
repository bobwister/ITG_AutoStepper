"""Physical invariants, independent from Tech's expectations about chart style."""
from pathlib import Path
import json
import math
import shutil
import subprocess

import numpy as np
import pytest

from autostepper import parity, physics as p, simfile


TIMING = simfile.Timing(bpms=[(0, 140)])


def chart(arrows, step=12):
    return simfile.Chart(rows={192+step*i: ''.join('1' if c in token else '0' for c in 'LDUR')
                              for i,token in enumerate(arrows.split())})


def feet(result):
    return [''.join('G' if part in (1,2) else 'D' for c,part in enumerate(row.columns)
                    if row.note_mask>>c&1) for row in result[1]]


def restore(plan):
    moves = []
    for foot in ('l','r'):
        previous = None
        for m in plan[foot]:
            a,b = (p.Pose(v[0],v[1],v[2],(),v[3]) for v in (m['a'],m['b']))
            b = p.Pose(b.x,b.z,b.yaw,tuple(m['cols']),b.y)
            previous = p.Move(m['from'],m['to'],a,b,m['lift'],previous,tuple(m.get('keep',())))
        moves.append(previous)
    return tuple(moves)


def test_new_decider_stays_around_500_physical_lines():
    # An order of magnitude, not a hard limit: it flags a decider that grows past it by much.
    assert len(Path(p.__file__).read_text(encoding='utf-8').splitlines()) < 600


def test_cost_combines_distance_time_pressure_and_capacity():
    a,b,c = p.Pose(0,0),p.Pose(.1,0),p.Pose(.2,0)
    assert p.motion_cost(a,b,.2,.2,0,False) < p.motion_cost(a,c,.2,.2,0,False)
    assert p.motion_cost(a,b,.1,.1,0,False) > 8*p.motion_cost(a,b,.2,.2,0,False)
    assert math.isinf(p.motion_cost(a,c,.001,.001,0))
    single,bracket = p.Pose(.1,0,cols=(0,)),p.Pose(.1,0,cols=(0,1))
    assert p.motion_cost(a,bracket,.2,.2,0) > p.motion_cost(a,single,.2,.2,0)
    assert p.motion_cost(a,a,.1,.1,.025) > 0  # a jack unloads and presses again


def test_walk_and_non_crossed_example_alternate():
    assert feet(p.analyze(chart('L D U R'),TIMING)) == ['G','D','G','D']
    assert feet(p.analyze(chart('U L U L'),TIMING)) == ['D','G','D','G']


@pytest.mark.parametrize('sequence', ['L D U R', 'U L U L', 'LD UR LD UR', 'L D U U D D U U LD'])
def test_mirror_swaps_feet_and_preserves_cost(sequence):
    mirrored = sequence.translate(str.maketrans('LR','RL'))
    original = p.analyze(chart(sequence),TIMING)
    reflected = p.analyze(chart(mirrored),TIMING)
    assert feet(reflected) == [f.translate(str.maketrans('GD','DG')) for f in feet(original)]
    assert reflected[3]['cost'] == pytest.approx(original[3]['cost'],rel=1e-6)


def test_crossovers_are_possible_and_posturally_dearer():
    # Right on Left, Left on Up: crossed but with separated limbs.
    normal = [np.array([[p.placements(4,0)[0].x,0,-.34,0]]),np.array([[.34,0,0,0]])]
    crossed = [np.array([[p.placements(4,0)[0].x,0,-.34,0]]),np.array([[-.34,0,0,0]])]
    assert p.clearance(crossed)[0][0] > 0
    assert p.skeleton(crossed)[3][0] > p.skeleton(normal)[3][0]


def test_segment_distance_handles_interior_parallel_and_endpoint_minima():
    a,b = np.array([[0.,0,0]]),np.array([[1.,0,0]])
    assert p.segment_distance(a,b,np.array([[.5,-1,0]]),np.array([[.5,1,0]]))[0] == 0
    assert p.segment_distance(a,b,a+[0,1,0],b+[0,1,0])[0] == pytest.approx(1)
    assert p.segment_distance(a,b,np.array([[2.,1,0]]),np.array([[2.,2,0]]))[0] == pytest.approx(math.sqrt(2))


def test_swept_collision_is_rejected_even_with_safe_endpoints():
    left,right = p.Pose(-.34,.15),p.Pose(.34,-.15)
    moves = (p.Move(0,.2,left,right,.025),p.Move(0,.2,right,left,.025))
    assert p.clearance([m.at(np.array([0.])) for m in moves])[0][0] > 0
    assert p.clearance([m.at(np.array([.2])) for m in moves])[0][0] > 0
    assert p.clearance([m.at(np.array([.1])) for m in moves])[0][0] < 0
    assert not p.valid_path(moves,0,.2,True)


def test_recent_validation_retains_the_start_of_an_ongoing_airborne_interval():
    left,right = p.Pose(-.34,0,cols=(0,)),p.Pose(.34,0,cols=(3,))
    hover = p.Pose(left.x,left.z,left.yaw,(),.12)
    launch = p.Move(0,.1,left,hover,.025)
    landing = p.Move(.8,.9,hover,left,.025,launch)
    other = p.Move(.55,.9,right,right,.025)
    assert p.chain(landing,.8)[0] is launch
    assert not p.valid_path((landing,other),.8,.9,True)  # both feet are airborne for .35 s, not .10 s


def test_recent_validation_ignores_grounded_history_without_changing_the_result(monkeypatch):
    result = p.analyze(chart('L D U R'),TIMING)
    moves = restore(result[3])
    start,end = result[3]['end']-.08,result[3]['end']
    recent = p.valid_path(moves,start,end,True)
    full_chain = p.chain
    monkeypatch.setattr(p,'chain',lambda move,since=-math.inf:full_chain(move))
    assert p.valid_path(moves,start,end,True) == recent


def test_foot_contacts_never_put_heel_on_up_or_toes_on_down():
    for mask in range(1,16):
        for foot in (0,1):
            for pose in p.placements(mask,foot):
                heel_z = pose.z + p.LENGTH/2*math.cos(pose.yaw)
                toe_z = pose.z - p.LENGTH/2*math.cos(pose.yaw)
                assert heel_z > -.26
                assert toe_z < .26
                assert abs(pose.yaw) < math.pi/2
                if len(pose.cols)==2:
                    assert any(c in (0,3) for c in pose.cols)
                    assert any(c in (1,2) for c in pose.cols)


def test_future_notes_can_change_an_earlier_foot_without_style_flags(monkeypatch):
    def forbidden(*args,**kwargs):
        raise AssertionError('Legacy parity decision called by Physics')
    monkeypatch.setattr(parity,'assign_feet',forbidden)
    p._analyze.cache_clear()
    prefix = p.analyze(chart('U'),TIMING)
    longer = p.analyze(chart('U R'),TIMING)
    assert feet(prefix) != feet(longer)[:len(prefix[1])]
    assert all(not row.bracket_style and not row.walk_read and not row.jack_chain for row in longer[1])


def test_holds_rolls_and_mines_are_checked_through_their_end():
    c = simfile.Chart(rows={192:'0400',240:'0010',288:'0300'})
    _,_,_,plan = p.analyze(c,TIMING)
    timeline,spans = p.events(c,TIMING)
    assert plan['end'] == pytest.approx(TIMING.row_to_sec(288))
    assert p.obligations(restore(plan),timeline,spans)
    roll = sorted(m['to'] for f in ('l','r') for m in plan[f] if 1 in m['cols'])
    assert len(roll) > 2 and max(np.diff(roll)) <= .35
    mined = simfile.Chart(rows={192:'1000',204:'M010',216:'0001'})
    plan = p.analyze(mined,TIMING)[3]
    moves = restore(plan)
    assert 0 not in p.contact(moves[0],TIMING.row_to_sec(204))
    assert p.obligations(moves,*p.events(mined,TIMING))


def test_contact_windows_reject_a_late_mine_and_a_dropped_hold():
    pose = p.placements(1,0)[0]
    stand = p.Move(-1,0,pose,pose,0)
    other = p.Move(-1,0,p.placements(0,1)[0],p.placements(0,1)[0],0)
    assert not p.obligations((stand,other),[(.5,0,0,0,1,0)],[])
    assert not p.obligations((stand,other),[],[(0,1,1,'2')])
    assert not p.obligations((stand,other),[(.5,0,1,1,0,1)],[])


def test_a_later_move_cannot_erase_a_required_contact_under_a_hold():
    left,right = p.Pose(-.085,.34,cols=(1,)),p.placements(0,1)[0]
    moves = (p.Move(-.1,0,left,left,0),p.Move(-.1,0,right,right,0))
    event = (.3,0,4,4,0,4)
    assert p.advance(p.Node(moves,0,touch=(0.,0.)),event,4,.2) is not None
    assert p.advance(p.Node(moves,0,touch=(.2,0.)),event,4,.2) is None


def test_preparing_a_future_step_still_releases_the_panel_before_a_footswitch():
    left,right = p.placements(4,0)[0],p.placements(2,1)[0]
    moves = (p.Move(.5,1,left,left,0),p.Move(.5,.8,right,right,0))
    node = p.Node(moves,0,touch=(1.,.8))
    # A flight departing at 2.55 s cannot free Up for the other foot's 1.10 s press.
    assert p.advance(node,(1.1,0,4,4,0,4),0,1.,prepare=(0,p.placements(2,0)[0],3.)) is None


def test_a_lift_releases_a_previously_pressed_panel_and_finishes_its_motion():
    c = simfile.Chart(rows={192:'1000',240:'L000'})
    plan = p.analyze(c,TIMING)[3]
    timeline,spans = p.events(c,TIMING)
    moves = restore(plan)
    assert p.obligations(moves,timeline,spans)
    assert plan['end'] > TIMING.row_to_sec(240)
    assert not any(0 in p.contact(m,TIMING.row_to_sec(240)) for m in moves)


def pressure_tap(model='v2'):
    left,right = p.placements(0,0,model)[0],p.placements(10,1,model)[0]
    node = p.Node((p.Move(-.1,0,left,left,0),p.Move(-.1,0,right,right,0)),0,touch=(0,.049))
    return p.advance(node,(.05,0,2,10,0,2),0,.049,model)


def test_a_bracket_tap_preserves_the_other_part_of_the_foot():
    node = pressure_tap()
    assert node is not None
    move = node.moves[1]
    assert move.keep == (3,) and move.lift == 0
    assert p.contact(move,.001) == (1,3)  # the previous hit still has a positive dwell
    assert p.contact(move,.04) == (3,)
    assert p.contact(move,.05) == (1,3)
    assert p.obligations(node.moves,[(0,0,10,10,0,10),(.05,0,2,10,0,2)],[(0,.2,3,'2')])


def test_a_hold_tail_does_not_force_the_foot_off_its_bracket():
    node = pressure_tap()
    after = p.advance(node,(.06,0,0,8,0,0),0,.05)
    assert after is not None and after.moves[1] is node.moves[1]
    assert p.contact(after.moves[1],.051) == (1,3)


def test_lifting_the_heel_for_a_mine_keeps_the_side_panel_on_the_toe():
    node = pressure_tap()
    after = p.advance(node,(.15,0,0,8,2,0),0,.05)
    assert after is not None
    assert p.contact(after.moves[1],.14) == (3,)
    assert p.export(after.moves,0,.2)['r'][-1]['parts'] == {3:'toe'}


@pytest.mark.parametrize('model',['v1','v2'])
def test_inner_placements_reach_the_keys_with_the_actual_models_sole(model):
    for mask in range(1,16):
        for foot in (0,1):
            for pose in p.placements(mask,foot,model):
                assert p.coverage(pose,model)&mask == mask
                assert p.coverage(pose,model).bit_count()<=2


def optional_support_node():
    bracket = p.placements(5,0)[0]
    left = p.Pose(bracket.x,bracket.z,bracket.yaw,(0,))
    right = p.placements(0,1)[0]
    return p.Node((p.Move(-.1,0,left,left,0),p.Move(-.1,0,right,right,0)),0,touch=(0,0))


def test_a_fast_heel_toe_transfer_can_use_an_appui_without_a_hold():
    node = optional_support_node()
    event = (.053571,0,4,4,0,4)
    assert p.advance(node,event,4,0,extra_support=False) is None
    out = p.advance(node,event,4,0)
    assert out is not None and out.moves[0].keep == (0,)
    assert p.contact(out.moves[0],.04) == (0,)
    assert p.contact(out.moves[0],event[0]) == (2,)
    assert p.obligations(out.moves,[(0,0,1,1,0,1),event],[])


def test_an_optional_appui_is_released_when_a_mine_requires_it():
    out = p.advance(optional_support_node(),(.2,0,4,4,1,4),4,0)
    assert out is not None and out.moves[0].keep == ()
    assert 0 not in p.contact(out.moves[0],.18)


def test_a_single_arrow_can_prepare_another_orientation_instead_of_locking_the_bracket():
    node = pressure_tap()
    wanted = p.placements(8,1)[-1]
    out = p.advance(node,(.3,0,8,8,0,8),0,.05,poses=(node.moves[0].b,wanted))
    assert out is not None
    assert out.moves[1].b == wanted and out.moves[1].b.yaw != node.moves[1].b.yaw


@pytest.mark.parametrize('model',['v1','v2'])
def test_genesis_fast_passage_returns_every_foot_assignment(model):
    # GENESIS at 287.696 s: single panels still allow diagonal heel/toe poses.
    notes = ((12,'0010'),(36,'1000'),(48,'0101'),(72,'0010'),(84,'0001'),(90,'1000'),
             (96,'0010'),(108,'0100'),(120,'0010'),(132,'0100'),(144,'0001'),(156,'1000'),(180,'0100'))
    c = simfile.Chart(rows=dict(notes))
    from autostepper import server
    reading = server._reading_dict(c,TIMING,physical=True,physics_model=model)
    assert len(reading['feet'])==len(notes)
    assert all(reading['feet'][row][col] in ('l','r') for row,line in notes for col,ch in enumerate(line) if ch=='1')


@pytest.mark.parametrize('model',['v1','v2'])
@pytest.mark.parametrize('section',['mines','rest','rolls'])
def test_last_man_standing_mines_and_overlapping_rolls_have_certified_readings(model,section):
    timing = simfile.Timing(offset=.004,bpms=[(0,128),(96,256),(152,64),(154,128),(282,64)])
    notes = {
        'mines': {1332:'1000',1344:'0100',1360:'0110',1376:'1100',1408:'MM00',
                  1416:'0001',1428:'0010',1440:'0001'},
        'rest': {7296:'1001',7356:'MMMM',7392:'0110',7440:'0100'},
        'rolls': {7296:'0004',7320:'00M0',7332:'4000',7368:'0040',7392:'3033'},
    }[section]
    c = simfile.Chart(rows=notes)
    from autostepper import server
    reading = server._reading_dict(c,timing,physical=True,physics_model=model)
    plan = reading['physics']
    assert plan['end'] >= timing.row_to_sec(max(notes))-1e-6
    assert all(reading['feet'][row][col] in ('l','r')
               for row,line in notes.items() for col,ch in enumerate(line) if ch in '124')
    moves = restore(plan)
    assert p.obligations(moves,*p.events(c,timing))
    if section == 'rest':
        at_mine = timing.row_to_sec(7356)
        assert all(not p.contact(m,at_mine) for m in moves)
        assert all(p.sample(m,np.array([at_mine]))[0,1] == 0 for m in moves)


def test_rolls_need_repeated_presses_while_holds_need_continuous_support():
    for head,required in [('2',6),('4',4)]:
        c = simfile.Chart(rows={192:'0'+head+'00',204:'0010',240:'0300'})
        timeline,_ = p.events(c,TIMING)
        at_note = next(e for e in timeline if e[1]==204)
        assert at_note[3] == required


def levitation_section():
    source = next((Path(__file__).resolve().parents[1]/'_example').rglob('Levitation Minneapolis.ssc'),None)
    if source is None:
        pytest.skip('Levitation reference unavailable')
    song = simfile.load(source)
    original = next(c for c in song.charts if c.steps_type=='dance-single')
    return simfile.Chart(rows={r:line for r,line in original.rows.items() if 3432<=r<=3732}),original.timing or song.timing


def test_levitation_hold_deadlines_merge_with_nearby_authored_notes():
    c,timing = levitation_section()
    timeline,_ = p.events(c,timing)
    at_note = [e for e in timeline if abs(e[0]-timing.row_to_sec(3588))<1e-5]
    assert len(at_note)==1 and at_note[0][2]==1


def test_levitation_bracket_section_returns_feet_and_labels_after_the_hold_tail():
    from autostepper import server
    c,timing = levitation_section()
    reading = server._reading_dict(c,timing,physical=True)
    for row,line in c.rows.items():
        for col,note in enumerate(line):
            if note in '124':
                assert reading['feet'][row][col] in ('l','r')
    assert reading['tech_rows'] and reading['physics']['end']>=timing.row_to_sec(3732)-1e-6


def test_empty_impossible_and_unclosed_charts_have_explicit_results():
    assert p.analyze(simfile.Chart(),TIMING)[3] is None
    with pytest.raises(p.NoTrajectory):
        p.analyze(simfile.Chart(rows={192:'0100',193:'0010',194:'1000'}),TIMING)
    with pytest.raises(p.NoTrajectory,match='sans fin'):
        p.analyze(simfile.Chart(rows={192:'0200'}),TIMING)


def test_cached_readings_ignore_metadata_and_do_not_leak_mutations():
    c = chart('L D U R')
    first = p.analyze(c,TIMING)
    first[3]['l'].clear()
    c.description = 'BR+ SS+ FS+'
    assert p.analyze(c,TIMING)[3]['l']


@pytest.mark.skipif(shutil.which('node') is None,reason='Node unavailable')
@pytest.mark.parametrize('model', ['v1','v2'])
@pytest.mark.parametrize('kind',['walk','pressure'])
def test_javascript_uses_the_same_foot_and_pelvis_trajectories(model,kind):
    plan = (p.analyze(chart('L D U R'),TIMING,model)[3] if kind=='walk'
            else p.export(pressure_tap(model).moves,0,.1,model))
    times = np.linspace(plan['start'],plan['end'],39)
    module = Path(p.__file__).parent/'web'/'physics-dance.js'
    script = """const {physicsPoseAt,physicsMotion}=await import(process.argv[1]);
const {plan,times}=JSON.parse(process.argv[2]);
const motion=physicsMotion(plan);
console.log(JSON.stringify({poses:times.map(t=>physicsPoseAt(plan,t)),
lit:times.map(t=>motion.spans.map(spans=>spans.some(([a,b])=>a<=t && t<b)))}));"""
    result = subprocess.run(['node','--input-type=module','-e',script,module.as_uri(),json.dumps({'plan':plan,'times':times.tolist()})],
                            check=True,capture_output=True,text=True)
    displayed = json.loads(result.stdout)
    moves = restore(plan)
    expected = [p.sample(m,times) for m in moves]
    _,hips,turn,_,_ = p.skeleton(expected,model)
    for i,pose in enumerate(displayed['poses']):
        assert displayed['lit'][i] == [any(c in p.contact(m,float(times[i])) for m in moves) for c in range(4)]
        assert [pose['hips'][axis] for axis in ('x','y','z')] == pytest.approx(hips[i],abs=1e-9)
        assert pose['turn'] == pytest.approx(turn[i],abs=1e-9)
        for f,name in enumerate(('l','r')):
            foot = pose['feet'][name]
            assert [foot[k] for k in ('x','y','z','yaw')] == pytest.approx(expected[f][i],abs=1e-9)
            assert foot['keys'] == list(p.contact(moves[f],float(times[i])))
