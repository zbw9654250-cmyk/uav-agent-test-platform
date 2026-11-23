"""G3 ground protocol. All geometry/split cells are independent of RNG seeds."""
import copy
import hashlib
import itertools
import json
import pathlib
import random
import uuid
from fault_model import KINDS, VERSION, validate_fault

HERE = pathlib.Path(__file__).resolve().parent
G0 = HERE/'vendor'
SCHEMA = 'g3_ground_multilevel_v1'
PUBLIC_FIELDS = ['sim_time_s', 'commanded_elevator_rad', 'measured_elevator_rad']
FAMILIES = ('alternating_levels', 'reverse_levels', 'asymmetric_dwell',
            'staircase_return', 'repeated_recovery')
PROFILE = {'name':'synthetic_encoder_v1','rate_hz':20,'noise_std_rad':.001,'latency_s':0}
EPOCH = 40.0
PARALLEL_INSTANCES = tuple(range(1,11))

def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def read_json(p):
    return json.loads(pathlib.Path(p).read_text(encoding='utf-8'))

def write_json(p,x):
    p=pathlib.Path(p)
    p.write_text(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')

def code_hashes():
    return {p.relative_to(HERE).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(HERE.rglob('*')) if p.is_file() and p.suffix in ('.py','.sh','.json') and '__pycache__' not in p.parts}

def recipe(family,split,cell):
    a,b,c,d=cell
    high={'train':120+8*a,'validation':160+3*a,'test':185+3*a,'dev':102+3*a}[split]
    small=35+20*b
    short=round(3.0+.4*c,3)
    long=round(4.0+.4*d,3)
    sequences={
        'alternating_levels':[-small,small,-high,high,-small,small],
        'reverse_levels':[high,-high,small,-small,high,-high],
        'asymmetric_dwell':[-high,small,-small,high,-high,small],
        'staircase_return':[-small,-high,-small,small,high,small],
        'repeated_recovery':[-high,0,high,0,-small,0,small,0,-high,high],
    }
    levels=sequences[family]
    phases=[{'name':'neutral_before','rc2_pwm_us':1500,'duration_sim_s':4.0}]
    for i,v in enumerate(levels):
        duration=(long if v<0 else short) if family=='asymmetric_dwell' else (long if i%2 else short)
        phases.append({'name':f'step_{i+1:02d}','rc2_pwm_us':1500+v,'duration_sim_s':duration})
    phases.append({'name':'neutral_after','rc2_pwm_us':1500,'duration_sim_s':4.0})
    return phases

def validate(s):
    json.dumps(s,allow_nan=False)
    assert s['dataset_schema']==SCHEMA and s['fault_model_version']==VERSION
    assert s['split'] in ('dev','train','validation','test')
    assert s['family_id'] in FAMILIES
    uuid.UUID(s['sample_id'])
    assert s['instance'] in PARALLEL_INSTANCES and s['speedup']==1 and s['workflow_fault'] is None
    assert s['test_epoch_ap_s']==EPOCH
    assert s['sensor_profile']==PROFILE
    assert s['phases']==recipe(s['family_id'],s['split'],s['recipe_cell'])
    assert len(s['phases'])>=8
    assert len({p['name'] for p in s['phases']})==len(s['phases'])
    for p in s['phases']:
        assert isinstance(p['rc2_pwm_us'],int) and 1300<=p['rc2_pwm_us']<=1700
        assert 3<=p['duration_sim_s']<=4.8
    base=read_json(G0/'scenario_g0.json')
    for key in ('home','minimum_boot_time_s','ready_timeout_wall_s','episode_timeout_wall_s',
                'acceptance','mavlink_requested_rate_hz','jsbsim_output_rate_hz'):
        assert s[key]==base[key],key
    validate_fault(s['physical_fault'])
    if s['physical_fault']:
        f=s['physical_fault']
        assert f['on_s']==EPOCH+4.75
        assert f['off_s']==round(EPOCH+sum(p['duration_sim_s'] for p in s['phases'][:-1])-.75,3)
        if f['kind']=='jam': assert -.02<=f['angle_rad']<=.02
        if f['kind']=='bias': assert .02<=abs(f['bias_rad'])<=.05
        if f['kind']=='travel_gain_loss': assert .3<=f['gain']<=.6
        if f['kind']=='saturation': assert -.04<=f['min_rad']<=-.02 and .02<=f['max_rad']<=.04

def make_plan(purpose):
    assert purpose in ('pilot','formal')
    base=read_json(G0/'scenario_g0.json')
    splits={'dev':10} if purpose=='pilot' else {'train':391,'validation':49,'test':49}
    rows=[]
    # Interleave template families before selecting a fixed number of recipe cells.
    bank=[(family,cell) for cell in itertools.product(range(3),repeat=4) for family in FAMILIES]
    for split,count in splits.items():
        candidates=list(bank)
        random.Random(73091).shuffle(candidates)
        if split=='dev':
            candidates=[(f,(0,0,0,0)) for f in FAMILIES]+[(f,(1,2,2,2)) for f in FAMILIES]
        for family,cell in candidates[:count]:
            instance=PARALLEL_INSTANCES[(len(rows)//5) % len(PARALLEL_INSTANCES)]
            phases=recipe(family,split,cell)
            group=digest([SCHEMA,family,split,cell])[:24]
            rng=random.Random(int(digest([group,'faults'])[:16],16))
            specs=[None,{'kind':'jam','angle_rad':round(rng.uniform(-.02,.02),5)},
                   {'kind':'bias','bias_rad':round(rng.choice([-1,1])*rng.uniform(.02,.05),5)},
                   {'kind':'travel_gain_loss','gain':round(rng.uniform(.3,.6),4)},
                   {'kind':'saturation','min_rad':-round(rng.uniform(.02,.04),5),'max_rad':round(rng.uniform(.02,.04),5)}]
            for spec in specs:
                kind=spec['kind'] if spec else 'normal'
                fault={**spec,'on_s':EPOCH+4.75,'off_s':round(EPOCH+sum(p['duration_sim_s'] for p in phases[:-1])-.75,3)} if spec else None
                s={**copy.deepcopy(base),'dataset_schema':SCHEMA,'scenario_id':SCHEMA,'fault_model_version':VERSION,
                   'family_id':family,'recipe_cell':list(cell),'split':split,'group_id':group,
                   'instance':instance,
                   'sample_id':str(uuid.UUID(digest([SCHEMA,group,kind])[:32])),
                   'phases':phases,'test_epoch_ap_s':EPOCH,'physical_fault':fault,'sensor_profile':PROFILE,
                   'sensor_seed':int(digest([group,'encoder'])[:16],16),
                   'description':'Multi-level ground elevator acquisition, not airborne or Agent evaluation.',
                   'rng_status':'Recipe/encoder seeds fixed; SITL internal RNG not fully controlled.'}
                validate(s); rows.append(s)
    return {'schema':SCHEMA,'purpose':purpose,'code_sha256':code_hashes(),'scenarios':rows,
            'execution_policy':{'workers':len(PARALLEL_INSTANCES),'instances':list(PARALLEL_INSTANCES),'speedup':1,
                                'parallel_unit':'paired five-condition group'},
            'split_policy':'Recipe groups and all five conditions stay together. Primary excitation amplitude bands: dev 102..105, train 120..136, validation 160..166, test 185..191 us. At least 15 us gap. Same five template families: parameter extrapolation, NOT unseen-family generalization.',
            'history_exclusion':'All old G1/G2 use exactly five phases, two non-neutral levels, uniform 5..6 s dwell. G3 has 8 or 12 phases, >=4 non-neutral phases, multiple magnitudes, every dwell <=4.8 s. Structural distance excludes old template and its neighboring numeric cells, not just old IDs.',
            'candidate_budget':{'target_approved_train':5000,'assumed_candidates_per_episode':3.2,'assumed_retention':.8,'retention_measured':False}}

def public_task(s):
    return {'schema':SCHEMA,'sample_id':s['sample_id'],'vehicle':'Rascal','test_type':'ground_disarmed_elevator',
            'instruction':'按给定多阶段序列执行未解锁 MANUAL 地面升降舵测试，保持最低油门，计算跟踪指标，检测异常并说明诊断证据与局限。',
            'phases':s['phases'],'observation_profile':s['sensor_profile'],
            'units':dict(zip(PUBLIC_FIELDS,['s','rad','rad'])),'mechanical_bounds_rad':[-.35,.3],
            'note':'Simulated encoder only. AP PWM and JSBSim timestamps are separate clocks.'}
