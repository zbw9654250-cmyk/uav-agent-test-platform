"""Execute real JSBSim FCS and compare to a separately computed oracle."""
import argparse
import hashlib
import json
import math
import pathlib
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET

from fault_model import ACTIVE, NOMINAL, VERSION, expected_angle, patch_model


def verify(source, out):
    import jsbsim
    out.mkdir(parents=True, exist_ok=True)
    tests = {}
    cases = [None, {'kind': 'jam', 'angle_rad': .012}, {'kind': 'bias', 'bias_rad': .04},
             {'kind': 'travel_gain_loss', 'gain': .4},
             {'kind': 'saturation', 'min_rad': -.025, 'max_rad': .03}]
    baseline = None
    for i, spec in enumerate([None]+cases):
        fault = {**spec, 'on_s': .6, 'off_s': 1.6} if spec else None
        name = 'original' if i == 0 else spec['kind'] if spec else 'normal'
        with tempfile.TemporaryDirectory(prefix='model_check_', dir=out) as tmp:
            model_root = pathlib.Path(tmp).resolve()
            target = model_root/'aircraft/Rascal'
            shutil.copytree(source, target)
            xml = target/'Rascal.xml'
            tree = ET.parse(xml)
            for node in list(tree.getroot()):
                if node.tag in ('input', 'output'):
                    tree.getroot().remove(node)
            tree.write(xml, encoding='utf-8', xml_declaration=True)
            if i:
                patch_model(xml, fault)
            fdm = jsbsim.FGFDMExec(str(model_root))
            fdm.set_debug_level(0)
            fdm.set_dt(.01)
            if not fdm.load_model('Rascal'):
                raise RuntimeError('JSBSim rejected model')
            fdm['ic/h-sl-ft'], fdm['ic/u-fps'] = 3000, 80
            if not fdm.run_ic():
                raise RuntimeError('JSBSim initialization failed')
            rows = []
            for step in range(240):
                before = fdm.get_sim_time()
                command = -.4 if step < 100 else .4 if step < 190 else 0
                fdm['fcs/elevator-cmd-norm'] = command
                if not fdm.run():
                    raise RuntimeError('JSBSim stopped')
                nominal = command*(.35 if command < 0 else .3)
                active = bool(fault and fault['on_s'] <= fdm.get_sim_time() < fault['off_s'])
                rows.append({'t_before': before, 't_after': fdm.get_sim_time(),
                             'nominal': nominal, 'actual': fdm['fcs/elevator-pos-rad'],
                             'q': fdm['velocities/q-rad_sec'],
                             'pitch': fdm['attitude/theta-rad'],
                             'active': fdm[ACTIVE] if i else 0,
                             'recorded_nominal': fdm[NOMINAL] if i else nominal,
                             'expected': expected_angle(nominal, fault, active),
                             'expected_active': int(active)})
            del fdm
        if i == 0:
            baseline = rows
        error = max(abs(r['actual']-r['expected']) for r in rows)
        checks = {'finite': all(math.isfinite(v) for r in rows for v in r.values()),
                  'angle_oracle': error < 1e-10,
                  'nominal_mapping': max(abs(r['nominal']-r['recorded_nominal']) for r in rows)<1e-10,
                  'schedule': all(r['active'] == r['expected_active'] for r in rows),
                  'bounds': all(-.35 <= r['actual'] <= .3 for r in rows)}
        if name == 'normal':
            checks['unfaulted_dynamics_unchanged'] = max(abs(a[k]-b[k]) for a,b in zip(rows,baseline)
                                                        for k in ('actual','q','pitch')) < 1e-10
        if fault:
            checks['physical_effect'] = max(abs(a['q']-b['q']) for a,b in zip(rows,baseline)) > 1e-5
            checks['off_recovers_mapping'] = all(abs(r['actual']-r['nominal'])<1e-10 for r in rows if r['t_before']>1.7)
            checks['during_changes_angle'] = max(abs(r['actual']-r['nominal']) for r in rows if r['active']) > .005
        tests[name] = {'pass': all(checks.values()), 'checks': checks, 'max_error_rad': error}
        (out/(name+'.json')).write_text(json.dumps(rows, indent=2)+'\n', encoding='utf-8')
    report = {'pass': all(t['pass'] for t in tests.values()), 'model_version': VERSION,
              'jsbsim_version': jsbsim.__version__, 'python': sys.version, 'platform': sys.platform,
              'source_xml_sha256': hashlib.sha256((source/'Rascal.xml').read_bytes()).hexdigest(),
              'fault_module_sha256': hashlib.sha256(pathlib.Path(__file__).with_name('fault_model.py').read_bytes()).hexdigest(),
              'scope': 'FCS correctness and force-path effect; not SITL or real-aircraft fidelity',
              'tests': tests}
    (out/'report.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(report, indent=2))
    return report['pass']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=pathlib.Path, required=True)
    parser.add_argument('--out', type=pathlib.Path, required=True)
    args = parser.parse_args()
    raise SystemExit(0 if verify(args.model, args.out) else 1)
