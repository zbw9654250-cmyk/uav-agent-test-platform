"""Source-grounded SFT candidates; human decisions are required for train release."""
import argparse
import collections
import csv
import json
import math
import pathlib
import statistics as st
from dataset import digest, read_json, write_json, SCHEMA
import audit

def enc(x): return json.dumps(x,sort_keys=True,ensure_ascii=False,allow_nan=False)
def lines(path,rows):
    with path.open('w',encoding='utf-8') as f:
        for r in rows: f.write(enc(r)+'\n')
def rms(xs): return math.sqrt(st.mean(x*x for x in xs))

def segments(rows):
    runs=[]; current=[]
    for r in rows:
        if abs(r['measured_elevator_rad']-r['commanded_elevator_rad'])>.005: current.append(r)
        else:
            if len(current)>=5: runs.append(current)
            current=[]
    if len(current)>=5: runs.append(current)
    return runs

def fit(rows):
    x=[r['commanded_elevator_rad'] for r in rows]; y=[r['measured_elevator_rad'] for r in rows]
    clip=lambda z,lo,hi:max(lo,min(hi,z))
    jam=clip(st.mean(y),-.02,.02)
    raw=st.mean(b-a for a,b in zip(x,y)); bias=(1 if raw>=0 else -1)*clip(abs(raw),.02,.05)
    den=sum(a*a for a in x); gain=clip(sum(a*b for a,b in zip(x,y))/den,.3,.6) if den else .3
    neg=[b for a,b in zip(x,y) if a<-.04]; pos=[b for a,b in zip(x,y) if a>.04]
    lower=clip(st.mean(neg),-.04,-.02) if neg else -.03
    upper=clip(st.mean(pos),.02,.04) if pos else .03
    predicted={'normal':x,'jam':[jam]*len(x),'bias':[clip(a+bias,-.35,.3) for a in x],
               'travel_gain_loss':[a*gain for a in x],'saturation':[clip(a,lower,upper) for a in x]}
    return {k:rms([a-b for a,b in zip(y,v)]) for k,v in predicted.items()}

def build(batch,out):
    audit.require(not out.exists(),'Output exists: preserve review history; select new output path')
    report=audit.audit(batch); plan=audit.plan_at(batch); _,latest=audit.records_at(batch)
    out.mkdir(parents=True)
    records=[]; rejected=[]; seen={}; sources={}; used_groups=set(); input_targets={}
    def add(task_type,evidence,target,s,shared=False):
        instructions={
            'requirement_parsing':'解析给定的合成测试要求，返回结构化约束。',
            'scenario_generation':'依据约束生成公开测试配置，不添加故障标签。',
            'metric_calculation':'由统计量计算 RMSE、MAE、最大绝对误差和测量跨度。',
            'anomaly_detection':'根据公开观测摘要及指定规则判断持续异常，不把越限区间当作真实故障时间。',
            'fault_diagnosis':'解释候选模型拟合证据；多个兼容候选时保留歧义。'}
        messages=[{'role':'system','content':'你是 Rascal 地面升降舵测试助手。仅依据公开证据输出 JSON。模拟编码器不代表真实硬件；不得编造执行或修复轨迹。'},
                  {'role':'user','content':enc({'instruction':instructions[task_type],'evidence':evidence})},
                  {'role':'assistant','content':enc(target)}]
        public_input=enc(messages[:-1])
        for secret in ('physical_fault','fault_active','sensor_seed','condition_label','private_truth'):
            audit.require(secret not in public_input,'Private field leakage: '+secret)
        key=digest(messages); inp=digest(messages[:-1]); answer=digest(target)
        audit.require(inp not in input_targets or input_targets[inp]==answer,'Conflicting answer for identical input')
        input_targets[inp]=answer
        if key in seen:
            audit.require(seen[key]['split']==s['split'],'Cross-split exact duplicate')
            rejected.append({'task_type':task_type,'source':s['sample_id'],'reason':'exact_duplicate'}); return
        item={'sample_id':'g3qa_'+key[:24],'sample_family':'simulation_domain','task_type':task_type,
              'group_id':s['group_id'],'split':s['split'],'template_family':s['family_id'],
              'source_episode_ids':[x['sample_id'] for x in plan['scenarios'] if x['group_id']==s['group_id']] if shared else [s['sample_id']],
              'messages':messages,'target':target,
              'audit':{'human_review':'pending','training_eligible':False,'automatic_checks':'passed',
                       'supervision':'synthetic requirements and deterministic public-observation rules/fit summaries'}}
        records.append(item); seen[key]=item
    for s in plan['scenarios']:
        ep=pathlib.Path(latest[s['sample_id']]['episode']); public=ep/'public'
        for name in ('task.json','observations.csv','metrics.json'): sources[str(public/name)]=audit.sha(public/name)
        task=read_json(public/'task.json'); phases=task['phases']
        if s['group_id'] not in used_groups:
            used_groups.add(s['group_id'])
            sequence='；'.join(f"{p['name']}：RC2={p['rc2_pwm_us']} 微秒，保持 {p['duration_sim_s']} 秒" for p in phases)
            request='对 Rascal 进行地面未解锁 MANUAL 测试，保持最低油门。按以下顺序执行：'+sequence+'。用20 Hz模拟编码器记录指令与测量舵角，计算误差并检测异常。'
            parsed={'vehicle':'Rascal','armed':False,'mode':'MANUAL','throttle':'minimum','channel':'RC2',
                    'phases':phases,'encoder_rate_hz':20,'outputs':['tracking_metrics','anomaly_evidence']}
            add('requirement_parsing',{'request':request,'origin':'synthetic_requirement_derived_from_recipe'},parsed,s,True)
            recipe={'schema':SCHEMA,'vehicle':'Rascal','armed':False,'mode':'MANUAL','throttle':'minimum',
                    'phases':phases,'sensor_profile':task['observation_profile']}
            add('scenario_generation',{'requirements':parsed,'contract':{'schema':SCHEMA,'rc2_bounds_us':[1300,1700],
                'duration_bounds_s':[3,4.8],'note':'公开配置，需要执行器适配；不是已执行工具调用。'}},recipe,s,True)
        rows=audit.numeric_csv(public/'observations.csv'); errors=[r['measured_elevator_rad']-r['commanded_elevator_rad'] for r in rows]
        sufficient={'n':len(rows),'sum_squared_error_rad2':sum(e*e for e in errors),'sum_abs_error_rad':sum(map(abs,errors)),
                    'max_abs_error_rad':max(map(abs,errors)),'measured_min_rad':min(r['measured_elevator_rad'] for r in rows),
                    'measured_max_rad':max(r['measured_elevator_rad'] for r in rows)}
        m=read_json(public/'metrics.json'); names=('samples','tracking_rmse_rad','tracking_mae_rad','max_abs_tracking_error_rad','measured_angle_span_rad')
        add('metric_calculation',{'statistics':sufficient,'window':'all_acquired_including_warmup_and_cleanup',
            'formulas':'RMSE=sqrt(sum_squared_error/n); MAE=sum_abs_error/n; span=max-min'}, {k:m[k] for k in names},s)
        runs=segments(rows)
        intervals=[{'start_sim_s':r[0]['sim_time_s'],'end_sim_s':r[-1]['sim_time_s'],'samples':len(r)} for r in runs]
        bins=collections.defaultdict(list)
        for r in rows: bins[math.floor(r['sim_time_s'])].append(r['measured_elevator_rad']-r['commanded_elevator_rad'])
        add('anomaly_detection',{'rule':{'abs_residual_rad':.005,'minimum_consecutive_samples':5},
            'one_second_rmse':[{'start_sim_s':t,'samples':len(v),'rmse_rad':rms(v)} for t,v in sorted(bins.items())],
            'consecutive_exceedance_intervals':intervals},
            {'anomaly_detected':bool(runs),'observed_intervals':intervals,
             'conclusion':'公开观测检出持续跟踪异常。' if runs else '指定规则下未检出持续异常；不等于证明无故障。'},s)
        if runs:
            lo=runs[0][0]['sim_time_s']+.15; hi=runs[-1][-1]['sim_time_s']-.15
            selected=[r for r in rows if lo<=r['sim_time_s']<=hi]
            if len(selected)<20:
                rejected.append({'source':s['sample_id'],'reason':'insufficient_diagnostic_window'}); continue
            scores=fit(selected); compatible=sorted(k for k,v in scores.items() if v<=.003)
            # Private labels are a post hoc consistency screen, NEVER a diagnostic input.
            truth=s['physical_fault']['kind'] if s['physical_fault'] else 'normal'
            if len(compatible)==1 and compatible[0]!=truth:
                rejected.append({'source':s['sample_id'],'reason':'public_unique_fit_conflicts_with_truth'}); continue
            by_level=collections.defaultdict(list)
            for r in selected: by_level[r['commanded_elevator_rad']].append(r['measured_elevator_rad'])
            add('fault_diagnosis',{'window_sim_s':[lo,hi],'selection':'public residual interval, trimmed 0.15 s at both ends',
                'command_level_statistics':[{'command_rad':x,'n':len(v),'measured_mean_rad':st.mean(v),'measured_std_rad':st.pstdev(v)} for x,v in sorted(by_level.items())],
                'candidate_fit_rmse_rad':scores,'compatible_threshold_rad':.003,
                'model_family':{'normal':'y=x','jam':'y=c; c in [-.02,.02]','bias':'y=clip(x+b,-.35,.3); |b| in [.02,.05]',
                                'travel_gain_loss':'y=g*x; g in [.3,.6]','saturation':'y=clip(x,l,u); l in [-.04,-.02], u in [.02,.04]'},
                'fit_method':'Constrained single-parameter least squares; saturation sides estimated where |command|>.04, absent side defaults .03.'},
                {'status':'unique_within_declared_models' if len(compatible)==1 else 'ambiguous' if compatible else 'no_candidate_fit',
                 'compatible_candidates':compatible,'diagnosis':compatible[0] if len(compatible)==1 else 'insufficient_evidence',
                 'limitation':'解释外部计算的受限合成模型拟合，不代表独立时序诊断或真实舵机结论。'},s)
    lines(out/'candidates.review.jsonl',records); lines(out/'excluded.jsonl',rejected)
    for split in sorted({r['split'] for r in records}):
        # Test answers are kept in a separate evaluator file; no ready-made test training messages.
        subset=[r for r in records if r['split']==split]
        lines(out/(split+'.prompts.jsonl'),[{'sample_id':r['sample_id'],'messages':r['messages'][:-1]} for r in subset])
        lines(out/(split+'.answers.private.jsonl'),[{'sample_id':r['sample_id'],'target':r['target']} for r in subset])
    with (out/'human_review.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['sample_id','split','task_type','decision','reason','reviewer']); w.writeheader()
        for r in records: w.writerow({k:r[k] for k in ('sample_id','split','task_type')})
    result={'source_plan_sha256':report['plan_sha256'],'source_episodes':len(plan['scenarios']),
            'unique_candidates':len(records),'candidate_yield_per_episode':len(records)/len(plan['scenarios']),
            'candidate_counts':dict(collections.Counter(r['task_type'] for r in records)),
            'by_split':dict(collections.Counter(r['split'] for r in records)),
            'diagnostic_states':dict(collections.Counter(r['target']['status'] for r in records if r['task_type']=='fault_diagnosis')),
            'automatic_checks_pass':True,'human_approved':0,'training_eligible':0,'human_retention_rate':None,
            'template_families':len({r['template_family'] for r in records}),
            'diversity_limit':'Five hand-designed sequence families with parameter variants, not hundreds of independent task concepts.',
            'rejected':len(rejected)}
    write_json(out/'yield_report.json',result); write_json(out/'source_manifest.json',sources)
    write_json(out/'candidate_seal.json',{'candidates_sha256':audit.sha(out/'candidates.review.jsonl'),
                                        'yield_report_sha256':audit.sha(out/'yield_report.json')})
    print(json.dumps(result,ensure_ascii=False,indent=2))

def release(source,out):
    audit.require(not out.exists(),'Do not overwrite training release')
    seal=read_json(source/'candidate_seal.json')
    audit.require(audit.sha(source/'candidates.review.jsonl')==seal['candidates_sha256'],'Candidate file changed')
    candidates=[json.loads(x) for x in (source/'candidates.review.jsonl').read_text(encoding='utf-8').splitlines()]
    with (source/'human_review.csv').open(encoding='utf-8-sig',newline='') as f: review=list(csv.DictReader(f))
    audit.require(len({r['sample_id'] for r in review})==len(review),'Duplicate review IDs')
    decisions={r['sample_id']:r for r in review}
    audit.require(set(decisions)=={r['sample_id'] for r in candidates},'Review IDs differ from candidates')
    selected=[]
    for r in candidates:
        item=decisions[r['sample_id']]
        audit.require(item['split']==r['split'] and item['task_type']==r['task_type'],'Review metadata changed')
        audit.require(item['decision'] in ('','accept','reject'),'Unknown review decision')
        if item['decision']=='accept':
            audit.require(item['reviewer'].strip() and item['reason'].strip(),'Accepted review needs reviewer and reason')
            if r['split']=='train': selected.append(r)
    audit.require(selected,'No approved TRAIN candidates; dev/validation/test cannot be released as train')
    out.mkdir(parents=True)
    lines(out/'train.messages.jsonl',[{'messages':r['messages']} for r in selected])
    lines(out/'train.provenance.private.jsonl',[{k:r[k] for k in ('sample_id','group_id','source_episode_ids','task_type')} for r in selected])
    write_json(out/'release_report.json',{'approved_train':len(selected),'target_train':5000,'target_met':len(selected)>=5000,
                'candidate_seal':seal,'review_sha256':audit.sha(source/'human_review.csv'),
                'training_messages_sha256':audit.sha(out/'train.messages.jsonl')})

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('command',choices=['build','release'])
    p.add_argument('--batch',type=pathlib.Path); p.add_argument('--source',type=pathlib.Path); p.add_argument('--out',type=pathlib.Path,required=True)
    a=p.parse_args()
    if a.command=='build': build(a.batch.resolve(),a.out.resolve())
    else: release(a.source.resolve(),a.out.resolve())
