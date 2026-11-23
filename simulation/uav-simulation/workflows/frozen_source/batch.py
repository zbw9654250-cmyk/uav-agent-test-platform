"""Resumable G3 runner. Formal execution requires an explicit USER CLI flag."""
import argparse
import collections
import concurrent.futures
import datetime
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import uuid
from dataset import make_plan, digest, read_json, write_json, code_hashes, PARALLEL_INSTANCES
import audit as checker

def atomic(p,data):
    tmp=p.with_suffix(p.suffix+'.tmp')
    write_json(tmp,data); tmp.replace(p)

def status(batch):
    plan=checker.plan_at(batch); records,latest=checker.records_at(batch)
    passed=[r for r in latest.values() if r['pass']]
    return {'purpose':plan['purpose'],'planned':len(plan['scenarios']),'attempts':len(records),
            'passed':len(passed),'failed':sum(not r['pass'] for r in latest.values()),
            'pending':len(plan['scenarios'])-len(latest),
            'passed_by_kind':dict(collections.Counter(r['fault_kind'] for r in passed)),
            'passed_by_split':dict(collections.Counter(r['split'] for r in passed)),
            'all_pass':len(passed)==len(plan['scenarios'])}

def environment(root):
    import importlib.metadata as m
    checker.require(sys.platform=='linux','Run in Ubuntu')
    for pkg,version in [('jsbsim','1.3.1'),('pymavlink','2.4.49'),('empy','3.3.4')]:
        checker.require(m.version(pkg)==version,'Wrong '+pkg)
    for name,rev in [('ardupilot','dbe792162d06cab66c3475fd5556bf7a120f119e'),('jsbsim','3b25f25e49b42d0489c04ac805674fc1450ca579')]:
        checker.require(subprocess.check_output(['git','-C',str(root/name),'rev-parse','HEAD'],text=True).strip()==rev,'Wrong '+name+' revision')
        checker.require(not subprocess.check_output(['git','-C',str(root/name),'status','--porcelain'],text=True).strip(),'Modified '+name+' tree')
    checker.require(os.access(root/'ardupilot/build/sitl/bin/arduplane',os.X_OK),'Missing ArduPlane')
    checker.require(shutil.which('JSBSim')==str(root/'jsbsim/build/src/JSBSim'),'Source enter_env.sh')
    checker.require(shutil.disk_usage(root).free>100*1024**3,'Need 100 GiB free for collection/backup margin')
    return {'python':sys.executable,'free_bytes':shutil.disk_usage(root).free,'code_sha256':code_hashes()}

def prepare(args):
    checker.require(not args.batch.exists(),'Batch exists: preserve it; use status/run')
    env=environment(args.root)
    g1=args.root/'datasets/g1_pilot_v3'
    # Run the unmodified historical auditor in a separate interpreter/module scope.
    raw=subprocess.check_output([sys.executable,str(args.root/'repro-kit/audit_g1_dataset.py'),'--batch',str(g1)],text=True)
    g1audit=json.loads(raw); checker.require(g1audit['pass'],'Local G1 gate failed')
    plan=make_plan(args.purpose)
    pilot_report=None
    if args.purpose=='formal':
        checker.require(args.pilot is not None,'Need --pilot')
        pilot_report=checker.audit(args.pilot)
        checker.require(pilot_report['pass'] and pilot_report['verified_passed']==50,'Need audited 50-episode pilot')
        candidate_report=read_json(args.pilot/'sft/yield_report.json')
        checker.require(candidate_report['source_plan_sha256']==pilot_report['plan_sha256'],'Stale pilot conversion')
        checker.require(candidate_report['automatic_checks_pass'] and candidate_report['candidate_yield_per_episode']>=3.2,'Pilot sample yield below budget: revise plan first')
        plan['pilot_evidence']={'batch':str(args.pilot),'audit_sha256':digest(pilot_report),
                                'candidate_report_sha256':digest(candidate_report)}
    args.batch.mkdir(parents=True)
    write_json(args.batch/'plan.private.json',plan)
    write_json(args.batch/'plan.sha256.json',{'sha256':digest(plan)})
    write_json(args.batch/'preflight.private.json',{'environment':env,'g1_audit_sha256':digest(g1audit),
               'formal_execution':'USER_ONLY; assistant must not start formal run','planned_only':True})
    write_json(args.batch/'source_code.sha256.json',code_hashes())
    snapshot=args.batch/'frozen_source'
    for name in code_hashes():
        source=pathlib.Path(__file__).resolve().parent/name
        target=snapshot/name; target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(source,target)
    checker.plan_at(args.batch)
    print(json.dumps(status(args.batch),indent=2))

def backup(batch,root,records):
    """Immutable completed-chunk backup on the same disk; off-device copy still needed."""
    stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:6]
    dest=root/'backups'/batch.name
    dest.mkdir(parents=True,exist_ok=True)
    final=dest/(stamp+'.tar.gz'); pending=dest/(stamp+'.partial')
    files={batch/'plan.private.json',batch/'plan.sha256.json',batch/'attempts.private.json'}
    files.update(p for p in (batch/'frozen_source').rglob('*') if p.is_file())
    files.update(p for p in [batch/'preflight.private.json',batch/'source_code.sha256.json'] if p.exists())
    # Worker journals may still be appended while another completed chunk is
    # archived. attempts.private.json plus the immutable episode artifacts are
    # the recovery authority, so live journals are intentionally not archived.
    for r in records:
        files.update(p for p in pathlib.Path(r['episode']).rglob('*') if p.is_file())
    inventory={p.relative_to(batch).as_posix():checker.sha(p) for p in files}
    with tarfile.open(pending,'w:gz') as archive:
        for p in sorted(files): archive.add(p,arcname=p.relative_to(batch).as_posix(),recursive=False)
    import hashlib
    # Stream the compressed archive once. Random extractfile(name) calls can
    # repeatedly rewind gzip and become quadratic for thousands of artifacts.
    verified={}
    with tarfile.open(pending,'r|gz') as archive:
        for member in archive:
            checker.require(member.isfile() and member.name not in verified,'Invalid or duplicate backup member')
            with archive.extractfile(member) as f:
                verified[member.name]=hashlib.file_digest(f,'sha256').hexdigest()
    checker.require(set(verified)==set(inventory),'Backup inventory mismatch')
    checker.require(all(verified[name]==expected for name,expected in inventory.items()),'Backup hash mismatch')
    pending.rename(final)
    write_json(dest/(stamp+'.sha256.json'),{'archive':final.name,'sha256':checker.sha(final),'files':inventory})
    return str(final)

def worker_event(batch,instance,event):
    path=batch/f'execution_events.instance{instance}.private.jsonl'
    with path.open('a') as fp:
        fp.write(json.dumps(event)+'\n'); fp.flush(); os.fsync(fp.fileno())

def simulate_group(root,batch,scenarios):
    """One worker owns one port set and runs a paired group sequentially."""
    from run_episode import run as simulate
    results=[]; instance=scenarios[0]['instance']
    checker.require(all(s['instance']==instance for s in scenarios),'Mixed instances in worker group')
    for s in scenarios:
        worker_event(batch,instance,{'event':'start','sample_id':s['sample_id'],'instance':instance,
                                     'utc':datetime.datetime.now(datetime.timezone.utc).isoformat()})
        try:
            result=simulate(root,s,batch/'episodes')
        except Exception as exc:
            result={'sample_id':s['sample_id'],'group_id':s['group_id'],'split':s['split'],
                    'fault_kind':s['physical_fault']['kind'] if s['physical_fault'] else 'normal',
                    'pass':False,'error':repr(exc),'scenario_sha256':digest(s),'code_sha256':code_hashes()}
        worker_event(batch,instance,{'event':'finish','sample_id':s['sample_id'],'instance':instance,
                                     'pass':result['pass'],'utc':datetime.datetime.now(datetime.timezone.utc).isoformat()})
        results.append(result)
        if not result['pass']:
            break
    return results

def run(args):
    import fcntl
    plan=checker.plan_at(args.batch)
    if plan['purpose']=='formal':
        checker.require(args.user_start_full,'Formal collection is USER-START ONLY: pass --user-start-full yourself')
        evidence=plan['pilot_evidence']; pilot=pathlib.Path(evidence['batch'])
        checker.require(digest(checker.audit(pilot))==evidence['audit_sha256'],'Pilot evidence changed')
        checker.require(digest(read_json(pilot/'sft/yield_report.json'))==evidence['candidate_report_sha256'],'Pilot candidates changed')
    environment(args.root)
    with (args.root/'dataset_instance1.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        from verify_fault_model import verify
        check=args.batch/('fcs_check_'+uuid.uuid4().hex[:8])
        checker.require(verify(args.root/'ardupilot/Tools/autotest/aircraft/Rascal',check),'FCS check failed')
        records,latest=checker.records_at(args.batch)
        indexed={r.get('episode') for r in records}
        orphaned=[p for p in (args.batch/'episodes').glob('*') if p.is_dir() and str(p.resolve()) not in indexed]
        checker.require(not orphaned,'Unindexed attempt folders remain after interruption: run recover before resuming')
        groups=collections.defaultdict(list)
        for s in plan['scenarios']: groups[s['group_id']].append(s)
        queues={instance:collections.deque() for instance in PARALLEL_INSTANCES}
        processed=0; chunk=[]
        for group,scenarios in groups.items():
            instances={s['instance'] for s in scenarios}
            checker.require(len(instances)==1 and next(iter(instances)) in PARALLEL_INSTANCES,
                            'Each paired group needs one declared worker instance')
            if all(latest.get(s['sample_id'],{}).get('pass') for s in scenarios):
                for s in scenarios: checker.episode(s,latest[s['sample_id']],args.batch)
                continue
            if processed>=args.max_groups: break
            pending=[]
            for s in scenarios:
                prior=latest.get(s['sample_id'])
                if prior and prior['pass']:
                    checker.episode(s,prior,args.batch)
                    continue
                checker.require(prior is None or args.retry_failed,'Previous failure: inspect logs; explicitly --retry-failed')
                pending.append(s)
            instance=next(iter(instances))
            queues[instance].append((group,scenarios,pending))
            processed+=1
        active={}; fatal=None
        with concurrent.futures.ProcessPoolExecutor(max_workers=len(PARALLEL_INSTANCES)) as pool:
            for instance in PARALLEL_INSTANCES:
                if queues[instance]:
                    group,scenarios,pending=queues[instance].popleft()
                    active[pool.submit(simulate_group,args.root,args.batch,pending)]=(instance,group,scenarios)
            while active:
                done,_=concurrent.futures.wait(active,return_when=concurrent.futures.FIRST_COMPLETED)
                for future in done:
                    instance,group,scenarios=active.pop(future)
                    try:
                        new_results=future.result()
                    except Exception as exc:
                        new_results=[]
                        fatal=f'Worker {instance} failed: {exc!r}; run recover before resume'
                    for result in new_results:
                        result['attempt_index']=1+sum(r['sample_id']==result['sample_id'] for r in records)
                        records.append(result); latest[result['sample_id']]=result
                        atomic(args.batch/'attempts.private.json',records)
                        print(json.dumps(status(args.batch)),flush=True)
                        if result['pass']:
                            scenario=next(s for s in scenarios if s['sample_id']==result['sample_id'])
                            checker.episode(scenario,result,args.batch)
                        elif fatal is None:
                            fatal='Episode failed: stopped new scheduling without changing thresholds or deleting history'
                    if all(latest.get(s['sample_id'],{}).get('pass') for s in scenarios):
                        chunk.extend(latest[s['sample_id']] for s in scenarios)
                        if len(chunk)>=100:
                            print('BACKUP='+backup(args.batch,args.root,chunk),flush=True); chunk=[]
                    if fatal is None and queues[instance]:
                        next_group,next_scenarios,next_pending=queues[instance].popleft()
                        active[pool.submit(simulate_group,args.root,args.batch,next_pending)]=(instance,next_group,next_scenarios)
        if chunk: print('BACKUP='+backup(args.batch,args.root,chunk),flush=True)
        report=checker.audit(args.batch,allow_partial=True)
        atomic(args.batch/'audit.private.json',report)
        checker.require(fatal is None,fatal)
        print(json.dumps(status(args.batch),indent=2))

def recover(args):
    """Index interrupted attempt folders; never erase them or infer a successful run."""
    import fcntl
    with (args.root/'dataset_instance1.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        plan=checker.plan_at(args.batch); records,latest=checker.records_at(args.batch)
        scenarios={s['sample_id']:s for s in plan['scenarios']}
        indexed={r.get('episode') for r in records}
        for ep in sorted((args.batch/'episodes').glob('*')):
            if not ep.is_dir() or str(ep.resolve()) in indexed: continue
            # Fail safely if an incomplete folder has no readable identity.
            s=read_json(ep/'scenario.json'); s.pop('episode_id',None)
            checker.require(s==scenarios.get(s['sample_id']),'Orphan scenario not in frozen plan')
            if (ep/'evaluation/result.json').exists() and (ep/'artifact_sha256.json').exists():
                result=read_json(ep/'evaluation/result.json')
                if result['pass']: checker.episode(s,result,args.batch)
            else:
                result={'sample_id':s['sample_id'],'group_id':s['group_id'],'split':s['split'],
                        'fault_kind':s['physical_fault']['kind'] if s['physical_fault'] else 'normal',
                        'episode':str(ep.resolve()),'pass':False,'error':'Hard interruption: incomplete saved attempt',
                        'scenario_sha256':digest(s),'code_sha256':code_hashes()}
            result['attempt_index']=1+sum(r['sample_id']==s['sample_id'] for r in records)
            records.append(result)
        atomic(args.batch/'attempts.private.json',records)
    print(json.dumps(status(args.batch),indent=2))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['prepare','run','status','audit','recover'])
    p.add_argument('--batch',type=pathlib.Path,required=True)
    p.add_argument('--root',type=pathlib.Path,default=pathlib.Path.home()/'uav-sim')
    p.add_argument('--purpose',choices=['pilot','formal'],default='pilot')
    p.add_argument('--pilot',type=pathlib.Path)
    p.add_argument('--max-groups',type=int,default=20)
    p.add_argument('--retry-failed',action='store_true')
    p.add_argument('--user-start-full',action='store_true')
    args=p.parse_args(); args.batch=args.batch.resolve(); args.root=args.root.resolve()
    if args.pilot: args.pilot=args.pilot.resolve()
    checker.require(args.max_groups>0,'max-groups must be positive')
    if args.command=='prepare': prepare(args)
    elif args.command=='run': run(args)
    elif args.command=='recover': recover(args)
    elif args.command=='status': print(json.dumps(status(args.batch),indent=2))
    else:
        report=checker.audit(args.batch); atomic(args.batch/'audit.private.json',report)
        print(json.dumps({k:v for k,v in report.items() if k!='episodes'},indent=2))

if __name__=='__main__': main()
