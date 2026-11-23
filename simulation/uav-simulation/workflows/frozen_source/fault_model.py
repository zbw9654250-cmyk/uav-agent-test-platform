"""Versioned, per-copy Rascal elevator fault extension. No upstream edits."""
import math
import xml.etree.ElementTree as ET

VERSION = 'rascal_ground_faults_v1'
KINDS = ('normal', 'jam', 'bias', 'travel_gain_loss', 'saturation')
NOMINAL = 'dataset/elevator-nominal-rad'
ACTIVE = 'dataset/fault-active'
CANDIDATE = 'dataset/fault-candidate-rad'


def validate_fault(fault):
    if fault is None:
        return
    if fault.get('kind') not in KINDS[1:]:
        raise ValueError('Unsupported fault kind')
    keys = {'jam': {'angle_rad'}, 'bias': {'bias_rad'},
            'travel_gain_loss': {'gain'}, 'saturation': {'min_rad', 'max_rad'}}
    required = {'kind', 'on_s', 'off_s'} | keys[fault['kind']]
    if set(fault) != required:
        raise ValueError('Fault fields do not match schema')
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
           for k, v in fault.items() if k != 'kind'):
        raise ValueError('Fault numeric fields must be finite numbers')
    if not 0 <= fault['on_s'] < fault['off_s']:
        raise ValueError('Invalid fault time interval')
    kind = fault['kind']
    if kind == 'jam' and not -.35 <= fault['angle_rad'] <= .3:
        raise ValueError('Jam angle outside mechanical bounds')
    if kind == 'bias' and not .005 <= abs(fault['bias_rad']) <= .08:
        raise ValueError('Bias outside validated range')
    if kind == 'travel_gain_loss' and not .2 <= fault['gain'] <= .8:
        raise ValueError('Gain outside validated range')
    if kind == 'saturation' and not -.3 <= fault['min_rad'] < 0 < fault['max_rad'] <= .25:
        raise ValueError('Invalid saturation limits')


def expected_angle(nominal, fault, active):
    """Independent numerical oracle; the simulator executes XML components."""
    if fault is None or not active:
        return nominal
    kind = fault['kind']
    if kind == 'jam':
        result = fault['angle_rad']
    elif kind == 'bias':
        result = nominal + fault['bias_rad']
    elif kind == 'travel_gain_loss':
        result = nominal * fault['gain']
    else:
        result = min(fault['max_rad'], max(fault['min_rad'], nominal))
    return min(.3, max(-.35, result))


def patch_model(path, fault):
    validate_fault(fault)
    tree = ET.parse(path)
    root = tree.getroot()
    channel = root.find('./flight_control/channel')
    scales = [e for e in channel if e.findtext('output', '').strip() == 'fcs/elevator-pos-rad']
    if len(scales) != 1 or root.find('.//*[@name="dataset/fault-active"]') is not None:
        raise ValueError('Unexpected/already patched Rascal FCS')
    scale = scales[0]
    scale.find('output').text = NOMINAL
    active = ET.Element('switch', {'name': ACTIVE})
    ET.SubElement(active, 'default', {'value': '0'})
    if fault:
        ET.SubElement(active, 'test', {'logic': 'AND', 'value': '1'}).text = (
            f"\nsimulation/sim-time-sec ge {fault['on_s']:.12g}\n"
            f"simulation/sim-time-sec lt {fault['off_s']:.12g}\n")
    candidate = ET.Element('fcs_function', {'name': CANDIDATE})
    function = ET.SubElement(candidate, 'function')
    if fault and fault['kind'] == 'jam':
        ET.SubElement(function, 'value').text = str(fault['angle_rad'])
    elif fault and fault['kind'] in ('bias', 'travel_gain_loss'):
        op = ET.SubElement(function, 'sum' if fault['kind'] == 'bias' else 'product')
        ET.SubElement(op, 'property').text = NOMINAL
        ET.SubElement(op, 'value').text = str(fault.get('bias_rad', fault.get('gain')))
    else:
        ET.SubElement(function, 'property').text = NOMINAL
    limits = ET.SubElement(candidate, 'clipto')
    ET.SubElement(limits, 'min').text = str(fault['min_rad'] if fault and fault['kind'] == 'saturation' else -.35)
    ET.SubElement(limits, 'max').text = str(fault['max_rad'] if fault and fault['kind'] == 'saturation' else .3)
    final = ET.Element('switch', {'name': 'dataset/elevator-selected-rad'})
    ET.SubElement(final, 'default', {'value': NOMINAL})
    ET.SubElement(final, 'test', {'value': CANDIDATE}).text = ACTIVE + ' eq 1'
    ET.SubElement(final, 'output').text = 'fcs/elevator-pos-rad'
    index = list(channel).index(scale) + 1
    for i, component in enumerate((active, candidate, final)):
        channel.insert(index+i, component)
    for output in root.findall('output'):
        if output.get('type') == 'CSV':
            ET.SubElement(output, 'property', {'caption': 'elevator_nominal_rad'}).text = NOMINAL
            ET.SubElement(output, 'property', {'caption': 'fault_active'}).text = ACTIVE
    tree.write(path, encoding='utf-8', xml_declaration=True)
