"""Read-only independent audit of frozen plans and acquired G3 artifacts."""
import collections
import csv
import hashlib
import math
import pathlib
import random
from dataset import read_json, digest, code_hashes, validate, PUBLIC_FIELDS, make_plan, public_task

def require(value,message):
    if not value: raise ValueError(message)

def sha(p):
    with pathlib.Path(p).open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def plan_at(batch):
    p=read_json(batch/'plan.private.json')
    require(read_json(batch/'plan.sha256.json')['sha256']==digest(p),'Modified frozen plan')
    require(p['code_sha256']==code_hashes(),'Code changed: use a new version and pilot')
    if (batch/'frozen_source').exists():
        for name,h in p['code_sha256'].items():
            require(sha(batch/'frozen_source'/name)==h,'Frozen source snapshot changed: '+name)
    expected=make_plan(p['purpose'])
    require(p['scenarios']==expected['scenarios'],'Plan differs from deterministic protocol')
    for s in p['scenarios']: validate(s)
    ids=[s['sample_id'] for s in p['scenarios']]
    require(len(ids)==len(set(ids)),'Repeated episode IDs')
    recipes={}
    for s in p['scenarios']:
        key=digest(s['phases'])
        require(key not in recipes or recipes[key]==s['group_id'],'Exact recipe overlap')
        recipes[key]=s['group_id']
    return p

def records_at(batch):
    records=read_json(batch/'attempts.private.json') if (batch/'attempts.private.json').exists() else []
    return records,{r['sample_id']:r for r in records}

def numeric_csv(p):
    with p.open(newline='') as f:
        return [{k.strip():float(v) for k,v in r.items()} for r in csv.DictReader(f,skipinitialspace=True)]

def episode(s,record,batch):
    ep=pathlib.Path(record['episode']).resolve()
    require(ep.is_relative_to((batch/'episodes').resolve()),'Episode outside current batch')
    hashes=read_json(ep/'artifact_sha256.json')
    required={'scenario.json','manifest.json','evaluation/result.json','truth/jsbsim_truth.csv',
              'truth/labels.csv','truth/label_metadata.json','public/task.json','public/observations.csv',
              'public/metrics.json','public/pwm.csv','public/acquisition.json','raw/startup.log',
              'raw/observed_parameters.json','derived/phase_events.json','raw/mavlink.jsonl','raw/tool_events.jsonl'}
    require(required.issubset(hashes),'Missing required artifact in hash manifest')
    actual={p.relative_to(ep).as_posix() for p in ep.rglob('*') if p.is_file() and p.name!='artifact_sha256.json'}
    require(set(hashes)==actual,'Artifact inventory mismatch')
    for name,h in hashes.items():
        file=(ep/name).resolve()
        require(file.is_relative_to(ep) and file.is_file() and sha(file)==h,'Corrupt artifact: '+name)
    result=read_json(ep/'evaluation/result.json')
    require(result=={k:v for k,v in record.items() if k!='attempt_index'},'Index/result mismatch')
    require(result['pass'] and result['checks'] and all(result['checks'].values()),'Episode failed')
    require(result['scenario_sha256']==digest(s) and result['code_sha256']==code_hashes(),'Scenario/code mismatch')
    saved=read_json(ep/'scenario.json'); saved.pop('episode_id')
    require(saved==s,'Saved scenario mismatch')
    manifest=read_json(ep/'manifest.json')
    require(manifest['scenario_sha256']==digest(s) and manifest['code_sha256']==code_hashes(),'Manifest mismatch')
    require(manifest['versions']=={'ardupilot':'dbe792162d06cab66c3475fd5556bf7a120f119e',
                                  'jsbsim':'3b25f25e49b42d0489c04ac805674fc1450ca579'},'Upstream version mismatch')
    rows=numeric_csv(ep/'truth/jsbsim_truth.csv')
    public=numeric_csv(ep/'public/observations.csv')
    require(read_json(ep/'public/task.json')==public_task(s),'Public task differs from frozen recipe')
    labelmeta=read_json(ep/'truth/label_metadata.json')
    for key in ('sample_id','group_id','split','physical_fault','sensor_seed'):
        require(labelmeta[key]==s[key],'Private metadata mismatch: '+key)
    require(len(rows)>1000 and len(public)>1000,'Insufficient data')
    require(all(set(r)==set(PUBLIC_FIELDS) for r in public),'Public field leakage')
    for series in (rows,public):
        require(all(math.isfinite(v) for r in series for v in r.values()),'Non-finite data')
    require(all(0<b['Time']-a['Time']<=.1 for a,b in zip(rows,rows[1:])),'Bad truth timestamps')
    require(all(.039<b['sim_time_s']-a['sim_time_s']<.061 for a,b in zip(public,public[1:])),'Bad encoder cadence')
    f=s['physical_fault']
    # Recompute commanded-level coverage independently of the saved pass booleans.
    events=read_json(ep/'derived/phase_events.json')
    require(len(events)==len(s['phases']),'Missing test phases')
    require(abs(events[0]['ap_boot_s']-40)<=.15,'Missed test epoch')
    for event,phase in zip(events,s['phases']):
        require(event['input']==phase and event['phase']==phase['name'],'Phase request mismatch')
        end=event['ap_boot_s']+phase['duration_sim_s']
        samples=[r for r in rows if end-1.7<=r['Time']<=end-.3]
        bridge=.0016*(phase['rc2_pwm_us']-1500)
        target=bridge*(.35 if bridge<0 else .3)
        require(len(samples)>=50 and max(abs(r['elevator_nominal_rad']-target) for r in samples)<=.002,'FDM stage coverage mismatch')
    require(rows[-1]['Time']>=events[-1]['ap_boot_s']+s['phases'][-1]['duration_sim_s']-.3,'Truncated last stage')
    for r in rows:
        active=bool(f and f['on_s']<=r['Time']<f['off_s'])
        near=f and min(abs(r['Time']-f['on_s']),abs(r['Time']-f['off_s']))<=1e-7
        require(near or bool(r['fault_active'])==active,'Schedule mismatch')
        expected=r['elevator_nominal_rad']
        if f and r['fault_active']:
            if f['kind']=='jam': expected=f['angle_rad']
            elif f['kind']=='bias': expected+=f['bias_rad']
            elif f['kind']=='travel_gain_loss': expected*=f['gain']
            else: expected=max(f['min_rad'],min(f['max_rad'],expected))
            expected=max(-.35,min(.3,expected))
        require(abs(expected-r['elevator_actual_rad'])<=1e-6,'Fault formula mismatch')
        require(r['engine_thrust_lbf']<=.001 and r['throttle_command_norm']<=1e-6,'Ground throttle constraint')
    # Reproduce public encoder sampling and independent stream noise exactly.
    rng=random.Random(s['sensor_seed']); selected=[]; next_t=0
    for r in rows:
        if r['Time']+1e-8<next_t: continue
        selected.append(r)
        next_t=(math.floor((r['Time']+1e-8)/.05)+1)*.05
    require(len(selected)==len(public),'Downsampling count mismatch')
    with (ep/'truth/labels.csv').open() as fp: labels=list(csv.DictReader(fp))
    require(len(labels)==len(public),'Label count mismatch')
    for truth,obs,label in zip(selected,public,labels):
        require(obs['sim_time_s']==truth['Time'] and obs['commanded_elevator_rad']==truth['elevator_nominal_rad'],'Public command/time mismatch')
        require(abs(obs['measured_elevator_rad']-(truth['elevator_actual_rad']+rng.gauss(0,.001)))<1e-12,'Encoder mismatch')
        active=bool(truth['fault_active'])
        require(float(label['sim_time_s'])==obs['sim_time_s'] and label['fault_active']==str(active),'Label alignment mismatch')
        require(label['fault_kind']==(f['kind'] if active else 'normal'),'Wrong label')
    errors=[r['measured_elevator_rad']-r['commanded_elevator_rad'] for r in public]
    m=read_json(ep/'public/metrics.json')
    recompute={'samples':len(public),'tracking_rmse_rad':math.sqrt(sum(e*e for e in errors)/len(errors)),
               'tracking_mae_rad':sum(map(abs,errors))/len(errors),'max_abs_tracking_error_rad':max(map(abs,errors)),
               'measured_angle_span_rad':max(r['measured_elevator_rad'] for r in public)-min(r['measured_elevator_rad'] for r in public)}
    require(all(math.isclose(m[k],v,rel_tol=1e-10,abs_tol=1e-12) for k,v in recompute.items()),'Metric mismatch')
    bins=list((ep/'logs').glob('*.BIN'))
    require(bins and all(x.stat().st_size>0 for x in bins),'Missing BIN')
    return {'sample_id':s['sample_id'],'hashed_files':len(hashes),'truth_rows':len(rows),'public_rows':len(public),
            'wall_s':result['cost']['wall_duration_s'],'bytes':sum(x.stat().st_size for x in ep.rglob('*') if x.is_file())}

def audit(batch,allow_partial=False):
    plan=plan_at(batch); records,latest=records_at(batch)
    require(set(latest).issubset({s['sample_id'] for s in plan['scenarios']}),'Unknown indexed episode')
    results=[]
    for s in plan['scenarios']:
        if latest.get(s['sample_id'],{}).get('pass'): results.append(episode(s,latest[s['sample_id']],batch))
        elif not allow_partial: raise ValueError('Incomplete or failed batch')
    return {'pass':len(results)==len(plan['scenarios']),'verified_passed':len(results),'episodes':results,
            'plan_sha256':digest(plan),'code_sha256':code_hashes(),
            'totals':{k:sum(r[k] for r in results) for k in ('hashed_files','truth_rows','public_rows','wall_s','bytes')},
            'dataflash_scope':'Hashes and saved per-run parsing checks; no independent full BIN reparse.',
            'scope':'Ground acquisition/injection validity; not LLM accuracy or human sample approval.'}
