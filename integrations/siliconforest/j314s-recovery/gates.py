# SPDX-License-Identifier: MIT
"""Run the existing J293 controller's own checks on J314s facts. Host process only.

Each gate calls the unchanged function twice: with that code's own J293 test fixture, which it
must accept, then with one fact changed to the J314s value. So a refusal is caused by that fact.
Nothing here opens a device, a socket or a live device tree, and nothing relaxes a check.
"""
import copy
import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tests import test_m1_firstboot, test_m1_kernel_cycle, test_m1_proxy_preflight, test_m1_recovery
from tools import m1_firstboot, m1_kernel_cycle, m1_proxy_preflight, m1_recovery

WINDOW = ROOT / 'integrations/m1-boot-window'
spec = importlib.util.spec_from_file_location('j314s_gate_bootstrap_tests', WINDOW / 'test_bootstrap.py')
bootstrap_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bootstrap_tests)
bootstrap = bootstrap_tests.b

REFUSED = (ValueError, m1_firstboot.ValidationError)
COMPATIBLE = ['apple,j314s', 'apple,t6000', 'apple,arm-platform']
CHIP, UART, DRAM = 0x6000, 0x39b200000, 1 << 40
MOVED = DRAM - 0x800000000
M1N1_WDT = '98275e7765736a018e4561181176a98f8c2ade5f89f8b40dc6eb9b52f7ab0db6'


class ControlFailed(Exception):
    """The J293 control was refused, so the gate says nothing about the J314s."""


def linux_text(**change):
    base = m1_recovery.LOADER_SHA
    return m1_recovery.check_observe(test_m1_recovery.observe(**change), base)


def linux_cycle(**change):
    return m1_kernel_cycle.check_linux({**test_m1_kernel_cycle.linux(), **change})


def snapshot(**change):
    value = test_m1_proxy_preflight.snapshot()
    for name, data in change.items():
        value[name] = {**value[name], **data}
    return m1_proxy_preflight.observe(value)


class Tree(dict):
    """Item access for nodes and attributes for root properties, as in m1n1's tree."""


def identity(target='J293', model='MacBookPro17,1', chip=0x8103, uart=0x235200000):
    tree = Tree({'chosen': NS(chip_id=chip), 'cpus': [NS(state='running'), NS(state='waiting')],
                 '/arm-io/uart0': NS(get_reg=lambda index: (uart, 0x4000))})
    tree.target_type, tree.model = target, model
    return bootstrap.validate_identity(tree, chip)


def proxy_base(base=0x800000000):
    """collect() checks the live base first, then the window image. The image here is empty."""
    backend = NS(p=NS(get_base=lambda: base), iface=None)
    try:
        bootstrap.collect(backend, None, b'', None)
    except ValueError as error:
        if str(error) != 'Raw image hash/size mismatch':
            raise


def boot_args(moved, size=16 << 30):
    data = bootstrap_tests.fixture()
    ba = data['ba']
    ba.update(revision=3, version=2, mem_size=size, mem_size_actual=size)
    ba['phys_base'] += moved
    ba['top_of_kernel_data'] += moved
    for key in ('base', 'heap', 'ba_addr', 'dtaddr'):
        data[key] += moved
    data['memory_map'] = {k: (a + moved, n) for k, (a, n) in data['memory_map'].items()}
    ba['devtree'] = data['dtaddr'] - ba['phys_base'] + ba['virt_base']
    return data


def chainload_layout(moved=0):
    return bootstrap.plan_memory(**boot_args(moved))


def guest_layout(moved=0):
    data, console = boot_args(moved), bootstrap.frozen()
    console.validate_bootargs(data['ba'], data['ba_addr'], data['ba_size'])
    maps = {k: {'addr': a, 'size': n} for k, (a, n) in data['memory_map'].items() if k != 'preoslog'}
    kernel = {'segments': [{'name': '__TEXT', 'vmaddr': 0xfffffe0007004000, 'vmsize': 64 << 20}],
              'entry': 0xfffffe0007005000}
    return console.validate_layout(data['ba'], {'memory_map': maps}, data['heap'], kernel)


def kernel_image(version=m1_firstboot.VERSION_TOKEN):
    image = test_m1_firstboot.kernel_fixture()
    return m1_firstboot.inspect_kernel(
        image.replace(m1_firstboot.VERSION_TOKEN.encode(), version.encode()))


def packet_target(target='m1-mbp13-j293', machine='T8103'):
    """Stops at the first check after the target and machine selection."""
    manifest = {'schema_version': 1, 'target': target, 'machine_config': machine, 'kernel_config': 'DEBUG',
                'source_pins': {'puredarwin': m1_firstboot.PUREDARWIN_PIN, 'm1n1': m1_firstboot.M1N1_PIN},
                'artifacts': {}}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'manifest.json'
        path.write_text(json.dumps(manifest))
        try:
            m1_firstboot.inspect_manifest(path)
        except REFUSED as error:
            if str(error) != 'Missing required artifact or build receipt':
                raise


def added_file(patch, name):
    """Contents of a file the reviewed patch creates."""
    body = patch.split(f'+++ b/{name}\n', 1)[1].split('\ndiff --git ', 1)[0]
    return ''.join(line[1:] + '\n' for line in body.splitlines() if line.startswith('+'))


def window_policy():
    """Compile the reviewed window's own policy. None without a C compiler."""
    compiler = os.getenv('CC') or shutil.which('cc') or shutil.which('clang')
    if not compiler:
        return None
    record = json.loads((WINDOW / 'manifest.json').read_text())
    raw = (WINDOW / 'candidate.patch').read_bytes()
    if hashlib.sha256(raw).hexdigest() != record['patch_sha256']:
        raise ControlFailed('the boot window patch changed: review this check')
    with tempfile.TemporaryDirectory() as tmp:
        for name in ('src/m1_boot_window.c', 'src/m1_boot_window.h'):
            data = added_file(raw.decode(), name).encode()
            if hashlib.sha256(data).hexdigest() != record['files'][name]['candidate_sha256']:
                raise ControlFailed('could not recover ' + name)
            (Path(tmp) / Path(name).name).write_bytes(data)
        library = Path(tmp) / 'window.so'
        subprocess.run([compiler, '-std=c11', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC',
                        str(Path(tmp) / 'm1_boot_window.c'), '-o', str(library)], check=True)
        allowed = ctypes.CDLL(str(library)).m1_boot_window_allowed
    allowed.argtypes = [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_bool]
    allowed.restype = ctypes.c_bool

    def run(chip=0x8103, target=b'J293'):
        if not allowed(chip, target, len(target) + 1, False):
            raise ValueError('m1_boot_window_allowed returned false')
    return run


CYCLE, RECOVERY = 'tools/m1_kernel_cycle.py', 'tools/m1_recovery.py'
PREFLIGHT, PACKET = 'tools/m1_proxy_preflight.py', 'tools/m1_firstboot.py'
BOOT, CONSOLE = 'integrations/m1-boot-window/bootstrap.py', 'integrations/siliconforest/m1-firstboot/host_console.py'

# id, file, function, the J314s change
GATES = (
    ('reset.linux-board', RECOVERY, linux_text, {'compat': COMPATIBLE}),
    ('reset.linux-kernel', RECOVERY, linux_text, {'kernel': 'any-other-kernel'}),
    ('cycle.linux-board', CYCLE, linux_cycle, {'compatible': COMPATIBLE}),
    ('cycle.linux-loader', CYCLE, linux_cycle, {'loader_sha256': '0' * 64}),
    ('preflight.target', PREFLIGHT, snapshot, {'product': {'target_type': 'J314s'}}),
    ('preflight.model', PREFLIGHT, snapshot, {'product': {'model': 'MacBookPro18,3'}}),
    ('preflight.compatible', PREFLIGHT, snapshot, {'product': {'compatible': COMPATIBLE}}),
    ('preflight.chip', PREFLIGHT, snapshot, {'chip': {'adt_chip_id': CHIP, 'proxy_chip_id': CHIP}}),
    ('preflight.uart0', PREFLIGHT, snapshot, {'uart0': {'translated_addr': UART}}),
    ('preflight.cpu', PREFLIGHT, snapshot, {'guest': {'vpidr': 0x612f0240}}),
    ('chainload.target', BOOT, identity, {'target': 'J314s'}),
    ('chainload.model', BOOT, identity, {'model': 'MacBookPro18,3'}),
    ('chainload.chip', BOOT, identity, {'chip': CHIP}),
    ('chainload.uart0', BOOT, identity, {'uart': UART}),
    ('chainload.proxy-base', BOOT, proxy_base, {'base': DRAM + 0x4000000}),
    ('chainload.layout', BOOT, chainload_layout, {'moved': MOVED}),
    ('guest.layout', CONSOLE, guest_layout, {'moved': MOVED}),
    ('packet.target', PACKET, packet_target, {'target': 'j314s-t6000'}),
    ('packet.machine', PACKET, packet_target, {'machine': 'T6000'}),
    ('packet.kernel', PACKET, kernel_image, {'version': 'DEBUG_ARM64_T6000'}),
)
WINDOW_GATE = ('window.board', 'integrations/m1-boot-window/candidate.patch', {'chip': CHIP, 'target': b'J314s'})

# Values that cannot be run as a gate: id, status while the text is there, file, text, meaning.
ANCHORS = (
    ('controller.host', 'FIXED_FOR_J293', CYCLE, "HOST = '10.1.1.127'", 'Fixed SSH target of the J293 bench.'),
    ('controller.platform', 'NOTE', CYCLE, "platform.system() == 'Darwin' and platform.machine() == 'arm64'",
     'The reset and USB steps run only on an Apple Silicon Mac with macOS.'),
    ('controller.usb-port', 'FIXED_FOR_J293', CYCLE, '(0x1209, 0x316d, 0x100000)',
     'The USB location is the one port of the bench controller that was qualified.'),
    ('packet.entry-uart', 'FIXED_FOR_J293', 'integrations/siliconforest/m1-firstboot/m1_first_entry.inc',
     'movz x1, #0x3520, lsl #16', 'The parked diagnostic writes to the T8103 UART at 0x235200000.'),
    ('packet.entry-cpu', 'FIXED_FOR_J293', 'integrations/siliconforest/m1-firstboot/m1_first_entry.inc',
     'cmp x10, #0x23', 'The parked diagnostic stops with 0xe3 on M1 Pro cores before any output.'),
)


def text(value):
    return value.replace('\n', ' ')[:160]


def gate(ident, path, function, change):
    try:
        function()
    except REFUSED as error:
        raise ControlFailed(f'{ident}: the J293 control was refused: {error}') from error
    try:
        function(**copy.deepcopy(change))
    except REFUSED as error:
        return {'id': ident, 'file': path, 'status': 'REFUSES_J314S', 'detail': text(str(error))}
    return {'id': ident, 'file': path, 'status': 'ACCEPTS_J314S', 'detail': ''}


def watchdog(source):
    """The pinned m1n1 can arm a hang timer on T8140 only. The J293 had none either."""
    item = {'id': 'target.watchdog', 'file': 'm1n1 src/wdt.c (sources.lock)'}
    if not source:
        return {**item, 'status': 'UNKNOWN', 'detail': 'set SF_M1N1 to the pinned source'}
    data = (Path(source) / 'src/wdt.c').read_bytes()
    if hashlib.sha256(data).hexdigest() != M1N1_WDT:
        return {**item, 'status': 'UNKNOWN', 'detail': 'not the reviewed wdt.c'}
    arm = data.decode().split('int wdt_arm_seconds(', 1)[1]
    if 'if (chip_id != T8140 ||' not in arm:
        raise ControlFailed('wdt_arm_seconds changed: review this check')
    return {**item, 'status': 'NOTE', 'detail': 'No hang timer on T6000: the external reset is the only recovery.'}


def run():
    results = [gate(*item) for item in GATES]
    ident, path, change = WINDOW_GATE
    policy = window_policy()
    results.append(gate(ident, path, policy, change) if policy else
                   {'id': ident, 'file': path, 'status': 'UNKNOWN', 'detail': 'no C compiler'})
    for ident, status, path, wanted, meaning in ANCHORS:
        found = wanted in (ROOT / path).read_text()
        results.append({'id': ident, 'file': path, 'status': status if found else 'UNKNOWN',
                        'detail': meaning if found else 'the source changed: review this check'})
    results.append(watchdog(os.getenv('SF_M1N1')))
    return results
