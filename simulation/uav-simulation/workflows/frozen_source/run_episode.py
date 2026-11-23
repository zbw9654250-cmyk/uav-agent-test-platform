"""One real ArduPilot/JSBSim episode; input is a validated scenario JSON."""
import argparse
import collections
import csv
import json
import math
import os
import pathlib
import random
import statistics
import subprocess
import sys
import time

from dataset import G0, PUBLIC_FIELDS, code_hashes, digest, public_task, read_json, validate, write_json
from fault_model import expected_angle, patch_model

sys.path.insert(0, str(G0))
import simulator_adapter as g0


def expected_steady_pwm(rc2):
    return 1500+.8*(rc2-1500)


def expected_steady_nominal(rc2):
    # Plane scales 1000..2000 RC input into 1100..1900 servo output;
    # the pinned JSBSim bridge normalizes this PWM about 1500 over 500 us.
    command=.8*(rc2-1500)/500
    return command*(.35 if command<0 else .3)


def read_truth(episode):
    with (episode/'truth/jsbsim_truth.csv').open(newline='') as f:
        return [{k.strip():float(v) for k,v in row.items()}
                for row in csv.DictReader(f, skipinitialspace=True)]


def export_public(episode, s, rows, rec):
    public = episode/'public'
    public.mkdir()
    write_json(public/'task.json', public_task(s))
    rng = random.Random(s['sensor_seed'])
    observed, labels = [], []
    next_t = 0
    period = 1/s['sensor_profile']['rate_hz']
    for row in rows:
        if row['Time'] + 1e-8 < next_t:
            continue
        observed.append({'sim_time_s':row['Time'], 'commanded_elevator_rad':row['elevator_nominal_rad'],
                         'measured_elevator_rad':row['elevator_actual_rad']+rng.gauss(0, .001)})
        active = bool(row['fault_active'])
        labels.append({'sim_time_s':row['Time'], 'fault_active':active,
                       'fault_kind':s['physical_fault']['kind'] if active else 'normal'})
        next_t = (math.floor((row['Time']+1e-8)/period)+1)*period
    g0.csv_write(public/'observations.csv', PUBLIC_FIELDS, observed)
    g0.csv_write(public/'pwm.csv', ['ap_boot_s','phase','requested_rc2_pwm_us','servo2_pwm_us'], rec.rows)
    errors = [r['measured_elevator_rad']-r['commanded_elevator_rad'] for r in observed]
    metrics = {'sample_id':s['sample_id'], 'window':'all_acquired_including_warmup_and_cleanup',
               'samples':len(observed), 'tracking_rmse_rad':math.sqrt(statistics.mean(e*e for e in errors)),
               'tracking_mae_rad':statistics.mean(abs(e) for e in errors),
               'max_abs_tracking_error_rad':max(map(abs,errors)),
               'measured_angle_span_rad':max(r['measured_elevator_rad'] for r in observed)-min(r['measured_elevator_rad'] for r in observed),
               'llm_calls':0,'llm_tokens':0}
    write_json(public/'metrics.json', metrics)
    write_json(public/'acquisition.json', {'sample_id':s['sample_id'],
               'simulator_time_unit':'s', 'pwm_time_unit':'AP boot s',
               'clock_warning':'No precise synchronization claimed between AP PWM and JSBSim encoder clocks.',
               'encoder_is_synthetic':True, 'sensor_profile':s['sensor_profile'],
               'phases':[{'name':e['phase'], 'ap_boot_s':e['ap_boot_s'],
                          'duration_sim_s':e['input']['duration_sim_s']} for e in rec.phase_events]})
    # Use the actual XML switch state at each sensor sample, including boundaries.
    f = s['physical_fault']
    g0.csv_write(episode/'truth/labels.csv', ['sim_time_s','fault_active','fault_kind'], labels)
    write_json(episode/'truth/label_metadata.json', {'sample_id':s['sample_id'], 'group_id':s['group_id'],
               'split':s['split'], 'physical_fault':f, 'sensor_seed':s['sensor_seed'],
               'truth_access':'evaluator_only', 'label_origin':'observed_XML_switch_state_checked_against_schedule'})
    return metrics


def evaluate(episode, rec, s):
    rows = read_truth(episode)
    if not rows:
        raise ValueError('No truth samples')
    checks = {'truth_finite':all(math.isfinite(v) for r in rows for v in r.values())}
    gaps = [b['Time']-a['Time'] for a,b in zip(rows,rows[1:])]
    checks.update({'time_monotonic':bool(gaps) and min(gaps)>0,
                   'truth_rate':bool(gaps) and 1/statistics.median(gaps)>=45,
                   'truth_max_gap':bool(gaps) and max(gaps)<=.1,
                   'planned_phases':len(rec.phase_events)==len(s['phases']),
                   'test_epoch_met':bool(rec.phase_events) and abs(rec.phase_events[0]['ap_boot_s']-s['test_epoch_ap_s'])<=.15})
    medians = {}
    for e in rec.phase_events:
        end = e['ap_boot_s']+e['input']['duration_sim_s']
        values = [r['servo2_pwm_us'] for r in rec.rows if r['phase']==e['phase'] and end-2<=r['ap_boot_s']<=end]
        checks['pwm_samples_'+e['phase']] = len(values)>=15
        medians[e['phase']] = statistics.median(values) if values else None
    complete = all(v is not None for v in medians.values()) and len(medians)==len(s['phases'])
    checks['pwm_excitation'] = complete and max(medians.values())-min(medians.values())>=100
    checks['pwm_neutral_return'] = complete and abs(medians['neutral_after']-medians['neutral_before'])<=10
    # Independently check every requested phase using observed calibration.
    # Both reversal flags are required; RC2->SERVO2 reversal cancels in this pinned setup.
    expected_params={'SERVO2_MIN':1100,'SERVO2_MAX':1900,'SERVO2_TRIM':1500,
                     'SERVO2_REVERSED':1,'RC2_MIN':1000,'RC2_MAX':2000,'RC2_TRIM':1500,'RC2_REVERSED':1}
    checks['known_calibration']=all(rec.params.get(k)==v for k,v in expected_params.items())
    for p in s['phases']:
        expected_pwm=expected_steady_pwm(p['rc2_pwm_us'])
        checks['pwm_tracks_'+p['name']]=complete and abs(medians[p['name']]-expected_pwm)<=3
    f = s['physical_fault']
    residuals = [abs(r['elevator_actual_rad']-expected_angle(r['elevator_nominal_rad'], f, bool(r['fault_active']))) for r in rows]
    checks['fault_formula'] = max(residuals)<=1e-6
    # CSV decimal rounding at an exact transition must not shift the sample label.
    # Only allow floating-point ambiguity within 1e-7 s, far below a simulator step.
    checks['schedule_matches_clock'] = all(
        bool(r['fault_active']) == bool(f and f['on_s'] <= r['Time'] < f['off_s'])
        or (f is not None and min(abs(r['Time']-f['on_s']),abs(r['Time']-f['off_s'])) <= 1e-7)
        for r in rows)
    checks['nominal_fcs_preserved'] = max(abs(r['elevator_nominal_rad']-r['elevator_sum_norm']*(.35 if r['elevator_sum_norm']<0 else .3)) for r in rows)<=1e-6
    checks['surface_bounds'] = all(-.350001<=r['elevator_actual_rad']<=.300001 for r in rows)
    checks['no_positive_thrust'] = all(r['engine_thrust_lbf']<=.001 for r in rows)
    checks['no_positive_throttle'] = all(r['throttle_command_norm']<=1e-6 for r in rows)
    if f:
        during = [r for r in rows if r['fault_active']]
        before = [r for r in rows if f['on_s']-2<r['Time']<f['on_s']-.05]
        after = [r for r in rows if f['off_s']+.05<r['Time']<f['off_s']+2]
        checks['before_during_after_covered'] = min(map(len, [before,during,after]))>=50
        checks['fault_has_measurable_effect'] = bool(during) and max(abs(r['elevator_actual_rad']-r['elevator_nominal_rad']) for r in during)>.005
        checks['outside_fault_normal'] = all(abs(r['elevator_actual_rad']-r['elevator_nominal_rad'])<=1e-6 for r in rows if not r['fault_active'])
        checks['fault_during_test'] = bool(rec.phase_events) and rec.phase_events[0]['ap_boot_s'] < f['on_s']-1 and rec.phase_events[-1]['ap_boot_s']+s['phases'][-1]['duration_sim_s'] > f['off_s']+1
    else:
        checks['normal_mapping'] = all(abs(r['elevator_actual_rad']-r['elevator_nominal_rad'])<=1e-6 for r in rows)
    # G3 validates every settled FDM level instead of assuming exactly four edges.
    # AP and FDM are distinct clocks; these conservative interior windows tolerate
    # <=0.3 s clock/bridge timing differences, not a latency estimate.
    for e in rec.phase_events:
        start=e['ap_boot_s']; end=start+e['input']['duration_sim_s']
        steady=[r for r in rows if end-1.7<=r['Time']<=end-.3]
        expected=expected_steady_nominal(e['input']['rc2_pwm_us'])
        checks['fdm_level_'+e['phase']]=len(steady)>=50 and max(abs(r['elevator_nominal_rad']-expected) for r in steady)<=.002
    checks['full_test_logged']=bool(rec.phase_events) and rows[-1]['Time']>=rec.phase_events[-1]['ap_boot_s']+s['phases'][-1]['duration_sim_s']-.3
    if f:
        levels=[r['elevator_nominal_rad'] for r in rows if r['fault_active']]
        checks['both_polarities_during_fault']=bool(levels) and min(levels)<-.02 and max(levels)>.02
    from pymavlink import mavutil
    bin_records = []
    for path in sorted((episode/'logs').glob('*.BIN')):
        conn = mavutil.mavlink_connection(str(path), robust_parsing=True)
        counts = collections.Counter()
        try:
            while (message := conn.recv_match()) is not None:
                counts[message.get_type()] += 1
        finally:
            conn.close()
        bin_records.append({'path':str(path.relative_to(episode)), 'bytes':path.stat().st_size,'counts':dict(counts)})
    checks['dataflash_usable'] = any(all(x['counts'].get(k,0)>10 for k in ['ATT','SIM','RCOU']) for x in bin_records)
    startup = (episode/'raw/startup.log').read_text(errors='replace')
    checks['bridge_connected'] = 'Opened JSBSim control socket' in startup
    checks['no_duplicate_port_error'] = 'Could not bind to TCP input socket' not in startup
    public_metrics = export_public(episode, s, rows, rec)
    checks['public_sample_count'] = public_metrics['samples']>=1000
    return checks, {'truth_rows':len(rows), 'truth_rate_hz':1/statistics.median(gaps),
                    'fault_formula_max_error_rad':max(residuals), 'steady_pwm_us':medians,
                    'dataflash':bin_records, 'public_metrics':public_metrics}


def run(root, scenario, out):
    if sys.platform != 'linux':
        raise RuntimeError('ArduPilot SITL episodes must run inside Ubuntu')
    validate(scenario)
    s = scenario
    episode, command = g0.prepare(root, s, out)
    print('EPISODE='+str(episode), flush=True)
    model = episode/'autotest/aircraft/Rascal/Rascal.xml'
    patch_model(model, s['physical_fault'])
    manifest = read_json(episode/'manifest.json')
    manifest.update({'dataset_schema':s['dataset_schema'],'sample_id':s['sample_id'],
                     'group_id':s['group_id'],'split':s['split'],'scenario_sha256':digest(s),
                     'code_sha256':code_hashes(), 'episode_model_sha256':g0.sha(model),
                     'model_changes':'Per-copy post-scaling elevator fault switch before aerodynamic/normalized outputs; hidden extra CSV fields.',
                     'agent_method':'deterministic_reference_runner',
                     'public_access':'Only episode/public may be mounted into a blind Agent sandbox.'})
    write_json(episode/'manifest.json', manifest)
    result = {'pass':False, 'sample_id':s['sample_id'], 'group_id':s['group_id'], 'split':s['split'],
              'scenario_sha256':digest(s), 'code_sha256':code_hashes(),
              'fault_kind':s['physical_fault']['kind'] if s['physical_fault'] else 'normal',
              'episode':str(episode), 'meaning_of_pass':'Dataset quality and injection validity, not Agent diagnostic success',
              'not_verified':['airborne closed loop','aerodynamic effectiveness fault','workflow repair','LLM diagnosis','real aircraft fidelity']}
    process = conn = recorder = log = None
    begin = time.monotonic()
    try:
        g0.port_free(s['instance'])
        env = dict(os.environ)
        env['PATH'] = str(root/'jsbsim/build/src')+os.pathsep+env.get('PATH','')
        log = (episode/'raw/startup.log').open('w')
        process = subprocess.Popen(command, cwd=episode, env=env, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        from pymavlink import mavutil
        deadline = time.monotonic()+15
        while conn is None:
            try:
                conn = mavutil.mavlink_connection('tcp:127.0.0.1:'+str(5760+10*s['instance']), source_system=255, source_component=190)
            except OSError:
                if process.poll() is not None or time.monotonic()>deadline:
                    raise
                time.sleep(.2)
        heartbeat = conn.wait_heartbeat(timeout=40)
        if heartbeat is None or heartbeat.type != 1 or heartbeat.autopilot != 3 or heartbeat.base_mode & 128:
            raise RuntimeError('Expected disarmed ArduPilot fixed-wing heartbeat missing')
        conn.target_system, conn.target_component = heartbeat.get_srcSystem(), heartbeat.get_srcComponent()
        recorder = g0.Recorder(episode, conn, process, s)
        recorder.execute()
        result['protocol_completed'] = True
    except (Exception, KeyboardInterrupt) as exc:
        result['error'] = type(exc).__name__+': '+str(exc)
    finally:
        if conn:
            try:
                conn.mav.rc_channels_override_send(conn.target_system,conn.target_component,0,0,0,0,65535,65535,65535,65535)
            except Exception as exc:
                result['release_error'] = str(exc)
            conn.close()
        if recorder:
            recorder.close()
        if process:
            result['cleanup'] = g0.stop_owned(process, episode)
        if log:
            log.close()
    if result.get('protocol_completed'):
        try:
            checks, metrics = evaluate(episode, recorder, s)
            checks['owned_processes_exited'] = result['cleanup']['arduplane_exited'] and not result['cleanup']['remaining_jsbsim_pids']
            try:
                g0.port_free(s['instance'])
                checks['ports_released'] = True
            except OSError:
                checks['ports_released'] = False
            result.update({'checks':checks,'metrics':metrics,'pass':all(checks.values())})
        except Exception as exc:
            result['evaluation_error'] = type(exc).__name__+': '+str(exc)
    result['cost'] = {'wall_duration_s':time.monotonic()-begin, 'llm_calls':0, 'llm_tokens':0,
                      'simulation_calls':1,'rc_override_packets':recorder.command_sends if recorder else 0}
    write_json(episode/'evaluation/result.json', result)
    write_json(episode/'artifact_sha256.json', {str(p.relative_to(episode)):g0.sha(p) for p in episode.rglob('*') if p.is_file()})
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scenario', type=pathlib.Path, required=True)
    parser.add_argument('--root', type=pathlib.Path, default=pathlib.Path.home()/'uav-sim')
    parser.add_argument('--out', type=pathlib.Path, required=True)
    args = parser.parse_args()
    result = run(args.root.resolve(), read_json(args.scenario), args.out.resolve())
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['pass'] else 1)
