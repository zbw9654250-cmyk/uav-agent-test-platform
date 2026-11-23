"""G0 pilot: start an isolated local SITL, record a disarmed elevator sweep.

No LLM is called. --prepare-only writes an episode but does not start SITL.
Requires the pinned Ubuntu tutorial environment. No simulator source is modified.
"""
import argparse
import collections
import csv
import datetime as dt
import hashlib
import json
import math
import os
import pathlib
import signal
import socket
import statistics
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET

PROPERTIES = {
    'elevator_command_norm': 'fcs/elevator-cmd-norm',
    'pitch_trim_norm': 'fcs/pitch-trim-cmd-norm',
    'elevator_sum_norm': 'fcs/pitch-trim-sum',
    'elevator_actual_rad': 'fcs/elevator-pos-rad',
    'throttle_command_norm': 'fcs/throttle-cmd-norm',
    'engine_thrust_lbf': 'propulsion/engine[0]/thrust-lbs',
    'pitch_rate_rad_s': 'velocities/q-rad_sec',
    'pitch_rad': 'attitude/theta-rad',
    'roll_rad': 'attitude/phi-rad',
    'true_airspeed_ft_s': 'velocities/vt-fps',
    'jsbsim_altitude_ft': 'position/h-sl-ft'
}


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def csv_write(path, fields, rows):
    with path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)


def port_free(instance):
    for port, kind in [(5760 + 10*instance, socket.SOCK_STREAM),
                       (5762 + 10*instance, socket.SOCK_STREAM),
                       (5763 + 10*instance, socket.SOCK_STREAM),
                       (5505 + 10*instance, socket.SOCK_STREAM),
                       (5504 + 10*instance, socket.SOCK_DGRAM)]:
        with socket.socket(socket.AF_INET, kind) as sock:
            try:
                sock.bind(('127.0.0.1', port))
            except OSError as exc:
                protocol='tcp' if kind==socket.SOCK_STREAM else 'udp'
                raise OSError(exc.errno,f'instance={instance} {protocol} port={port}: {exc.strerror}') from exc


def prepare(root, scenario, out_root):
    import shutil
    ap = root / 'ardupilot'
    jsb = root / 'jsbsim/build/src/JSBSim'
    plane = ap / 'build/sitl/bin/arduplane'
    for binary in [plane, jsb]:
        if not binary.is_file() or not os.access(binary, os.X_OK):
            raise RuntimeError(f'Missing executable: {binary}')
    expected = {'ardupilot': 'dbe792162d06cab66c3475fd5556bf7a120f119e',
                'jsbsim': '3b25f25e49b42d0489c04ac805674fc1450ca579'}
    versions = {}
    runtime_hashes = None
    if 'runtime_binary_sha256' in scenario:
        runtime_hashes = {'ardupilot': sha(plane), 'jsbsim': sha(jsb)}
        if runtime_hashes != scenario['runtime_binary_sha256']:
            raise RuntimeError('SITL runtime binary hashes differ from the OOD profile')
    else:
        for name, commit in expected.items():
            versions[name] = subprocess.check_output(['git','-C',str(root/name),'rev-parse','HEAD'],text=True).strip()
            if versions[name] != commit:
                raise RuntimeError(f'{name}: unexpected commit; revalidate before changing the pin')
            if subprocess.check_output(['git','-C',str(root/name),'status','--porcelain'],text=True).strip():
                raise RuntimeError(f'{name}: source checkout has changes; preserve and review them first')
    episode_id = 'g0_' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '_' + uuid.uuid4().hex[:8]
    episode = (out_root / episode_id).resolve()
    episode.mkdir(parents=True, exist_ok=False)
    for directory in ['raw','truth','derived','evaluation','autotest/aircraft']:
        (episode / directory).mkdir(parents=True)
    aircraft_model = scenario.get('aircraft_model', 'Rascal')
    aircraft_xml = scenario.get('aircraft_xml', aircraft_model + '.xml')
    configured_source = scenario.get('aircraft_source')
    if configured_source:
        original = pathlib.Path(configured_source)
        if not original.is_absolute():
            original = root / original
    else:
        original = ap / 'Tools/autotest/aircraft' / aircraft_model
    if not original.is_dir():
        raise RuntimeError(f'Missing aircraft model directory: {original}')
    copied = episode / 'autotest/aircraft' / aircraft_model
    shutil.copytree(original, copied)
    if configured_source:
        shared_engine = root / 'jsbsim' / 'engine'
        if shared_engine.is_dir():
            shutil.copytree(shared_engine, episode / 'autotest/engine')
    model = copied / aircraft_xml
    if not model.is_file():
        raise RuntimeError(f'Missing aircraft model XML: {model}')
    tree = ET.parse(model)
    node = tree.getroot()
    removed = []
    # Only top-level network inputs; never remove flight-control component inputs.
    for child in list(node.findall('input')):
        removed.append(dict(child.attrib))
        node.remove(child)
    for child in list(node.findall('output')):
        node.remove(child)
    # JSBSim CLI prefixes output names with its output path ("."). Its cwd is
    # episode/autotest, so use a relative path instead of an absolute name.
    log = ET.SubElement(node,'output', {'name':'../truth/jsbsim_truth.csv',
                                      'type':'CSV','rate':str(scenario['jsbsim_output_rate_hz'])})
    for caption, prop in PROPERTIES.items():
        ET.SubElement(log,'property',{'caption':caption}).text = prop
    tree.write(model,encoding='utf-8',xml_declaration=True)
    shutil.copy2(ap/'Tools/autotest/default_params/plane-jsbsim.parm', episode/'plane-jsbsim.parm')
    (episode/'experiment.parm').write_text('LOG_DISARMED 1\n',encoding='utf-8')
    config = {**scenario,'episode_id':episode_id}
    write_json(episode/'scenario.json',config)
    instance = scenario['instance']
    jsbsim_model = scenario.get('jsbsim_model', aircraft_model)
    frame_model = 'jsbsim' if jsbsim_model == 'Rascal' else f'jsbsim:{jsbsim_model}'
    command = [str(plane),'--instance',str(instance),'--model',frame_model,'--speedup','1',
               '--home='+','.join(map(str,scenario['home'])),
               '--autotest-dir',str(episode/'autotest'),
               '--defaults',str(episode/'plane-jsbsim.parm')+','+str(episode/'experiment.parm'),
               '--serial0','tcp:0:wait']
    manifest = {'episode_id':episode_id, 'scenario_id':scenario['scenario_id'],
                'family_id':scenario['family_id'], 'split':'pilot_only',
                'created_utc':dt.datetime.now(dt.timezone.utc).isoformat(),
                'versions':versions,'python':sys.version, 'command':command,
                'script_sha256':sha(pathlib.Path(__file__)),
                'aircraft_model': aircraft_model,
                'original_model_sha256':sha(original/aircraft_xml),
                'episode_model_sha256':sha(model),
                'removed_model_root_inputs':removed,
                'model_changes':'Remove duplicate top-level TCP input; add selected-property CSV output. Aerodynamics and FCS unchanged.',
                'ports':{'mavlink_tcp':5760+10*instance,'control_tcp':5505+10*instance,'fdm_udp':5504+10*instance},
                'agent_method':'deterministic_reference_runner', 'llm_calls':0,
                'llm_tokens':0,'rng_status':scenario['rng_status']}
    if runtime_hashes is not None:
        manifest['runtime_binary_sha256'] = runtime_hashes
    write_json(episode/'manifest.json',manifest)
    (episode/'python_packages.txt').write_text(subprocess.check_output([sys.executable,'-m','pip','freeze'],text=True))
    return episode, command


def owned_jsbsim(episode):
    found = []
    for item in pathlib.Path('/proc').iterdir():
        if not item.name.isdigit():
            continue
        try:
            argv = (item/'cmdline').read_bytes().split(b'\x00')
            if (item/'exe').resolve().name == 'JSBSim' and any(
                    arg.startswith(b'--script='+str(episode/'autotest').encode()+b'/') for arg in argv):
                found.append(int(item.name))
        except OSError:
            pass
    return found


class Recorder:
    def __init__(self, episode, conn, process, scenario):
        self.episode, self.conn, self.process, self.scenario = episode, conn, process, scenario
        self.start = time.monotonic()
        self.t = None
        self.phase = 'warmup'
        self.last = {}
        self.params = {}
        self.hb_time = 0
        self.rc_time = 0
        self.rc2 = None
        self.command_sends = 0
        self.messages = collections.Counter()
        self.phase_events = []
        self.rows = []
        self.stream = (episode/'raw/mavlink.jsonl').open('w',encoding='utf-8')
        self.events = (episode/'raw/tool_events.jsonl').open('w',encoding='utf-8')

    def event(self, name, payload):
        event = {'episode_id':self.episode.name,'event_id':uuid.uuid4().hex,
                 'actor':'reference_runner','tool':name,'phase':self.phase,
                 'wall_elapsed_s':time.monotonic()-self.start,'ap_boot_s':self.t,**payload}
        self.events.write(json.dumps(event)+'\n')
        self.events.flush()
        return event

    def pump(self):
        from pymavlink import mavutil
        now = time.monotonic()
        if self.process.poll() is not None:
            raise RuntimeError('ArduPlane exited unexpectedly')
        if now-self.start > self.scenario['episode_timeout_wall_s']:
            raise TimeoutError('Whole episode wall-time budget exceeded')
        if now-self.hb_time >= 1:
            self.conn.mav.heartbeat_send(6,8,0,0,4)
            self.hb_time = now
        if self.rc2 is not None and now-self.rc_time >= 0.1:
            self.conn.mav.rc_channels_override_send(self.conn.target_system,self.conn.target_component,
                                                   1500,self.rc2,1000,1500,65535,65535,65535,65535)
            self.rc_time = now
            self.command_sends += 1
        msg = self.conn.recv_match(blocking=True,timeout=0.1)
        if msg is None or msg.get_srcSystem() != self.conn.target_system or msg.get_type() == 'BAD_DATA':
            return
        kind = msg.get_type()
        self.messages[kind] += 1
        self.last[kind] = msg
        if kind == 'ATTITUDE':
            new_t = msg.time_boot_ms/1000
            if self.t is not None and new_t < self.t:
                raise RuntimeError('Autopilot clock moved backwards')
            self.t = new_t
            if not all(math.isfinite(getattr(msg,k)) for k in ['roll','pitch','yaw','rollspeed','pitchspeed','yawspeed']):
                raise RuntimeError('Non-finite attitude')
        if kind == 'HEARTBEAT' and msg.get_srcComponent() == self.conn.target_component:
            if msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED:
                raise RuntimeError('G0 requires disarmed state')
            if self.phase not in ['warmup','cleanup'] and msg.custom_mode != 0:
                raise RuntimeError('MANUAL mode lost during test')
        if kind == 'PARAM_VALUE':
            name = msg.param_id.decode() if isinstance(msg.param_id,bytes) else msg.param_id
            self.params[name.rstrip('\x00')] = msg.param_value
        row = {'wall_elapsed_s':now-self.start,'latest_attitude_ap_boot_s':self.t,
               'phase':self.phase,'requested_rc2_pwm_us':self.rc2,'message':msg.to_dict()}
        self.stream.write(json.dumps(row)+'\n')
        if kind == 'SERVO_OUTPUT_RAW' and msg.port == 0:
            self.rows.append({'ap_boot_s':msg.time_usec/1e6,'phase':self.phase,
                              'requested_rc2_pwm_us':self.rc2,'servo2_pwm_us':msg.servo2_raw})

    def until(self, predicate, timeout=20):
        deadline = time.monotonic()+timeout
        while not predicate():
            if time.monotonic() > deadline:
                raise TimeoutError('Timed out waiting for expected simulator state')
            self.pump()

    def hold(self, seconds):
        end = self.t+seconds
        self.until(lambda:self.t is not None and self.t >= end, max(15, seconds*3))

    def execute(self):
        ids = [30,33,36,74,65,24,193]
        for mid in ids:
            self.conn.mav.command_long_send(self.conn.target_system,self.conn.target_component,
                                           511,0,mid,100000,0,0,0,0,0)
        self.event('request_streams',{'message_ids':ids,'requested_hz':10})
        self.until(lambda:self.t is not None and self.t >= self.scenario['minimum_boot_time_s']
                   and 'HEARTBEAT' in self.last and self.last['HEARTBEAT'].custom_mode != 16
                   and 'GPS_RAW_INT' in self.last and self.last['GPS_RAW_INT'].fix_type >= 3
                   and 'SERVO_OUTPUT_RAW' in self.last, self.scenario['ready_timeout_wall_s'])
        names = ['SERVO2_FUNCTION','SERVO2_MIN','SERVO2_MAX','SERVO2_TRIM','SERVO2_REVERSED',
                 'RC2_MIN','RC2_MAX','RC2_TRIM','RC2_REVERSED','RC_OVERRIDE_TIME']
        for name in names:
            self.conn.mav.param_request_read_send(self.conn.target_system,self.conn.target_component,name.encode(),-1)
        self.until(lambda:all(name in self.params for name in names))
        write_json(self.episode/'raw/observed_parameters.json',self.params)
        if self.params['SERVO2_FUNCTION'] != 19:
            raise RuntimeError('SERVO2_FUNCTION is not elevator (19)')
        if any(self.params[n] != v for n,v in [('RC2_MIN',1000),('RC2_MAX',2000),('RC2_TRIM',1500)]):
            raise RuntimeError('Unexpected RC2 calibration; review scenario inputs')
        self.conn.set_mode(0)
        self.event('set_mode',{'requested':'MANUAL'})
        self.until(lambda:self.last['HEARTBEAT'].custom_mode == 0)
        self.rc2 = 1500
        self.hold(2)
        for phase in self.scenario['phases']:
            self.phase = phase['name']
            self.rc2 = phase['rc2_pwm_us']
            self.rc_time = 0
            event = self.event('send_control_command',{'input':phase,'status':'scheduled'})
            self.phase_events.append(event)
            self.hold(phase['duration_sim_s'])
            self.event('phase_complete',{'status':'observed_time_elapsed'})
        self.phase = 'cleanup'
        self.rc2 = 1500
        self.hold(2)
        self.rc2 = None
        self.conn.mav.rc_channels_override_send(self.conn.target_system,self.conn.target_component,
                                               0,0,0,0,65535,65535,65535,65535)
        self.event('release_rc_override',{'status':'sent'})
        self.hold(2)

    def close(self):
        self.stream.close()
        self.events.close()
        csv_write(self.episode/'derived/servo_samples.csv',
                  ['ap_boot_s','phase','requested_rc2_pwm_us','servo2_pwm_us'],self.rows)
        write_json(self.episode/'derived/phase_events.json',self.phase_events)


def stop_owned(process, episode):
    # JSBSim calls setsid(): killing only the ArduPlane process group is insufficient.
    pids = owned_jsbsim(episode)
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
    for pid in set(pids+owned_jsbsim(episode)):
        if pid not in owned_jsbsim(episode):
            continue
        try:
            fd = os.pidfd_open(pid)
            try:
                if pid in owned_jsbsim(episode):
                    signal.pidfd_send_signal(fd,signal.SIGTERM)
            finally:
                os.close(fd)
        except ProcessLookupError:
            pass
    for _ in range(30):
        if not owned_jsbsim(episode):
            break
        time.sleep(0.1)
    return {'arduplane_exited':process.poll() is not None,'remaining_jsbsim_pids':owned_jsbsim(episode)}


def evaluate(episode, rec, scenario):
    checks, metrics = {}, {}
    phases = rec.phase_events
    medians = {}
    for event in phases:
        name = event['phase']
        end = event['ap_boot_s']+event['input']['duration_sim_s']
        values = [r['servo2_pwm_us'] for r in rec.rows if r['phase']==name and end-2 <= r['ap_boot_s'] <= end]
        checks['servo_samples_'+name] = len(values) >= scenario['acceptance']['minimum_steady_servo_samples_per_phase']
        medians[name] = statistics.median(values) if values else None
    checks['all_five_phases_completed'] = len(phases) == 5
    metrics['steady_servo2_pwm_us'] = medians
    valid = all(medians.get(k) is not None for k in ['low','high','neutral_before','neutral_after'])
    checks['pwm_response'] = valid and abs(medians['high']-medians['low']) >= scenario['acceptance']['minimum_pwm_span_us']
    checks['pwm_neutral_restored'] = valid and abs(medians['neutral_after']-medians['neutral_before']) <= scenario['acceptance']['neutral_return_tolerance_us']
    truth = episode/'truth/jsbsim_truth.csv'
    with truth.open(newline='') as stream:
        rows = list(csv.DictReader(stream,skipinitialspace=True))
    parsed = [{k.strip():float(v) for k,v in row.items()} for row in rows]
    checks['truth_exists_and_finite'] = bool(parsed) and all(math.isfinite(v) for row in parsed for v in row.values())
    times = [r['Time'] for r in parsed]
    checks['truth_time_monotonic'] = len(times)>1 and all(b>a for a,b in zip(times,times[1:]))
    diffs = [b-a for a,b in zip(times,times[1:]) if b>a]
    rate = 1/statistics.median(diffs) if diffs else 0
    metrics.update({'truth_rows':len(parsed),'truth_rate_hz':rate,'truth_max_gap_s':max(diffs,default=math.inf)})
    checks['truth_rate'] = rate >= scenario['acceptance']['minimum_truth_rate_hz']
    checks['truth_max_gap'] = bool(diffs) and max(diffs) <= scenario['acceptance']['maximum_truth_gap_s']
    # Derive clock offset from the four shared command edges, not file creation times.
    # The SITL servo model smooths command steps. Detect half-amplitude
    # crossings, not adjacent-sample jumps. This offset includes servo lag.
    command_min = min(r['elevator_command_norm'] for r in parsed)
    command_max = max(r['elevator_command_norm'] for r in parsed)
    thresholds = [command_min/2, command_max/2]
    tedges = []
    if command_min < -0.05 and command_max > 0.05:
        for a,b in zip(parsed,parsed[1:]):
            if any((a['elevator_command_norm']-level)*(b['elevator_command_norm']-level)<0 for level in thresholds):
                tedges.append(b['Time'])
    servo_test = [r for r in rec.rows if r['phase'] not in ['warmup','cleanup']]
    aedges = [b['ap_boot_s'] for a,b in zip(servo_test,servo_test[1:]) if abs(b['servo2_pwm_us']-a['servo2_pwm_us'])>75]
    aligned = len(tedges)==len(aedges)==4
    offset = statistics.median([a-t for a,t in zip(aedges,tedges)]) if aligned else None
    residual = max(abs(a-t-offset) for a,t in zip(aedges,tedges)) if aligned else None
    metrics['clock_alignment'] = {'ap_edges_s':aedges,'jsbsim_edges_s':tedges,'ap_minus_jsbsim_s':offset,'max_residual_s':residual}
    checks['clock_alignment_four_edges'] = aligned and residual <= scenario['acceptance']['maximum_clock_edge_residual_s']
    if aligned and checks['clock_alignment_four_edges']:
        start = phases[0]['ap_boot_s']
        end = phases[-1]['ap_boot_s']+phases[-1]['input']['duration_sim_s']
        scored = [r for r in parsed if start <= r['Time']+offset <= end]
        checks['truth_covers_last_phase'] = bool(times) and times[-1]+offset >= end-0.2
        span = max(r['elevator_actual_rad'] for r in scored)-min(r['elevator_actual_rad'] for r in scored)
        error = max(abs(r['elevator_actual_rad']-(0.3 if r['elevator_sum_norm']>=0 else 0.35)*r['elevator_sum_norm']) for r in scored)
        metrics.update({'truth_angle_span_rad':span,'ideal_fcs_mapping_max_error_rad':error})
        checks['actual_surface_response'] = span >= scenario['acceptance']['minimum_truth_angle_span_rad']
        checks['ideal_fcs_mapping'] = error <= scenario['acceptance']['surface_mapping_tolerance_rad']
        checks['surface_within_limits'] = all(-0.350001<=r['elevator_actual_rad']<=0.300001 for r in scored)
        # Disarmed PWM=0 is mapped to -1 by filtered_servo_range; do not
        # mislabel this disabled output as a positive throttle command.
        checks['no_positive_throttle'] = all(r['throttle_command_norm']<=1e-6 for r in scored)
        checks['no_positive_thrust'] = all(r['engine_thrust_lbf']<=0.001 for r in scored)
        metrics['maximum_engine_thrust_lbf'] = max(r['engine_thrust_lbf'] for r in scored)
        for row in parsed:
            row['ap_boot_s_aligned'] = row['Time']+offset
            row['true_airspeed_m_s'] = row['true_airspeed_ft_s']*0.3048
        csv_write(episode/'truth/truth_aligned.csv',list(parsed[0]),parsed)
    else:
        checks['actual_surface_response'] = False
    from pymavlink import mavutil
    log_metrics = []
    for path in sorted((episode/'logs').glob('*.BIN')):
        counts = collections.Counter()
        conn = mavutil.mavlink_connection(str(path),robust_parsing=True)
        try:
            while (msg := conn.recv_match()) is not None:
                counts[msg.get_type()]+=1
        finally:
            conn.close()
        log_metrics.append({'path':str(path.relative_to(episode)),'bytes':path.stat().st_size,'counts':dict(counts)})
    metrics['dataflash'] = log_metrics
    checks['dataflash_usable'] = any(all(x['counts'].get(k,0)>10 for k in ['ATT','SIM','RCOU']) for x in log_metrics)
    startup = (episode/'raw/startup.log').read_text(errors='replace')
    checks['bridge_connected'] = 'Opened JSBSim control socket' in startup
    checks['no_duplicate_port_error'] = 'Could not bind to TCP input socket' not in startup
    return checks, metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=pathlib.Path,default=pathlib.Path.home()/'uav-sim')
    parser.add_argument('--scenario',type=pathlib.Path,default=pathlib.Path(__file__).with_name('scenario_g0.json'))
    parser.add_argument('--out',type=pathlib.Path)
    parser.add_argument('--prepare-only',action='store_true')
    args = parser.parse_args()
    if sys.platform != 'linux':
        parser.error('Run inside the tutorial Ubuntu environment')
    scenario = json.loads(args.scenario.read_text())
    if scenario['scenario_id'] != 'G0_ground_elevator_steps_v1' or scenario['physical_fault'] is not None or scenario['workflow_fault'] is not None:
        parser.error('This runner supports only the unfaulted G0 pilot')
    if scenario['instance'] not in range(1,10):
        parser.error('Use an isolated instance from 1 to 9')
    if scenario['speedup'] != 1 or len(scenario['phases']) != 5:
        parser.error('This pilot requires speedup 1 and five phases')
    for phase in scenario['phases']:
        if not 1300<=phase['rc2_pwm_us']<=1700 or not 4<=phase['duration_sim_s']<=10:
            parser.error('G0 RC2 or phase duration outside configured limits')
    episode, command = prepare(args.root.resolve(),scenario,(args.out or args.root/'episodes').resolve())
    print('EPISODE='+str(episode),flush=True)
    if args.prepare_only:
        print('PREPARED ONLY: no simulator started',flush=True)
        return 0
    result = {'pass':False,'episode_id':episode.name,'split':'pilot_only','scenario_id':scenario['scenario_id'],
              'not_verified':['airborne flight','physical fault detection','multi-agent repair','real aircraft fidelity']}
    process = rec = conn = log = None
    begin = time.monotonic()
    try:
        port_free(scenario['instance'])
        env = dict(os.environ)
        env['PATH'] = str(args.root.resolve()/'jsbsim/build/src')+os.pathsep+env.get('PATH','')
        log = (episode/'raw/startup.log').open('w')
        process = subprocess.Popen(command,cwd=episode,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        from pymavlink import mavutil
        deadline = time.monotonic()+15
        while conn is None:
            try:
                conn = mavutil.mavlink_connection('tcp:127.0.0.1:'+str(5760+10*scenario['instance']),source_system=255,source_component=190)
            except OSError:
                if process.poll() is not None or time.monotonic()>deadline:
                    raise
                time.sleep(0.2)
        hb = conn.wait_heartbeat(timeout=40)
        if hb is None or hb.type != 1 or hb.autopilot != 3 or hb.base_mode & 128:
            raise RuntimeError('Expected disarmed ArduPilot fixed-wing heartbeat missing')
        conn.target_system,conn.target_component = hb.get_srcSystem(),hb.get_srcComponent()
        rec = Recorder(episode,conn,process,scenario)
        rec.execute()
        result['protocol_completed'] = True
    except (Exception, KeyboardInterrupt) as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
    finally:
        if conn is not None:
            try:
                conn.mav.rc_channels_override_send(conn.target_system,conn.target_component,0,0,0,0,65535,65535,65535,65535)
                result['rc_release_sent'] = True
            except Exception as exc:
                result['rc_release_error'] = str(exc)
            conn.close()
        if rec is not None:
            rec.close()
        if process is not None:
            result['cleanup'] = stop_owned(process,episode)
        if log is not None:
            log.close()
    if result.get('protocol_completed'):
        try:
            checks,metrics = evaluate(episode,rec,scenario)
            checks['owned_processes_exited'] = result['cleanup']['arduplane_exited'] and not result['cleanup']['remaining_jsbsim_pids']
            try:
                port_free(scenario['instance'])
                checks['episode_ports_released'] = True
            except OSError:
                checks['episode_ports_released'] = False
            result.update({'checks':checks,'metrics':metrics,'pass':all(checks.values())})
        except Exception as exc:
            result['evaluation_error'] = f'{type(exc).__name__}: {exc}'
    result['cost'] = {'wall_duration_s':time.monotonic()-begin,'llm_calls':0,'llm_tokens':0,
                      'rc_override_packets':rec.command_sends if rec else 0,
                      'mavlink_message_counts':dict(rec.messages) if rec else {}}
    write_json(episode/'evaluation/result.json',result)
    files = {str(p.relative_to(episode)):sha(p) for p in episode.rglob('*') if p.is_file()}
    write_json(episode/'artifact_sha256.json',files)
    print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)
    return 0 if result['pass'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
