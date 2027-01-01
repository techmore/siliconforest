# SPDX-License-Identifier: MIT
"""Positive and negative checks on files and existing host code. No device, network or boot."""
import contextlib
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 't6000-stage'), str(HERE.parent / 'j314s-adt-transfer'),
                str(HERE.parent / 'j314s-aic')]
import gates
import recovery_check as check
from test_b1 import adt_build
from test_stage import node, sample, u32, words

ADT = os.getenv('SF_ADT_COLLECTION')
RESTORE = ('13.5', '26.6.2', '27.2', '27.3')
WDT = words(0x922b0000, 0x4000, 0x922b8020, 4, 0x922b802c, 4)


def tree():
    """The sample of the stage diagnostic, plus what reset and proxy need. Synthetic values."""
    root = sample()
    root.set('model', b'MacBookPro18,3\0')
    root.children.append(node('chosen', **{'chip-id': u32(0x6000), 'board-id': u32(8)}))
    arm = root.find('/arm-io')
    arm.set('ranges', words(0, 0x200000000, 0x400000000, 0x700000000, 0x700000000, 0xf80000000))
    arm.find('wdt').set('reg', WDT)
    arm.find('wdt').set('wdt-version', u32(2))
    for i, cpu in enumerate(root.find('/cpus').children):
        cpu.set('state', b'waiting\0' if i else b'running\0')
    bus = node('i2c0', compatible=b'i2c,t6000\0i2c,s5l8940x\0')
    manager = node('hpmBusManager', compatible=b'usbc,manager\0')
    bus.children, arm.children = [manager], arm.children + [bus]
    for i in range(3):
        base = 0x700000000 + i * 0x400000000
        dart = node(f'dart-usb{i}')
        dart.children = [node(f'mapper-usb{i}', reg=u32(1))]
        arm.children += [dart, node(f'atc-phy{i}', reg=words(base + 0x3000000, 0x4000)),
                         node(f'usb-drd{i}', reg=words(*(v for n in range(4) for v in (base + n * 0x4000, 0x4000))))]
        manager.children.append(node(f'hpm{i}', compatible=b'usbc,cd3217\0'))
    return root


def statuses(items):
    return {item['id']: item['status'] for item in items}


def sha(name):
    return hashlib.sha256(name.encode()).hexdigest()


def observe(boot, **change):
    data = dict(boot=sha(boot), loader=sha('loader'), kernel='lab-kernel', compat=gates.COMPATIBLE)
    return gates.test_m1_recovery.observe(**{**data, **change})


def evidence():
    window = {'build_tag': check.PIN + '-j314s-test-only', 'image_sha256': sha('window')}

    def cycle(name, **more):
        return {'before': observe(name + '-a'), 'after': observe(name + '-b'), 'held_seconds': 65,
                'return_seconds': 40, 'native_calls': 1, 'unassisted': True, **more}

    def proxy(image):
        return {'proxy': {**image, 'chip_id': 0x6000, 'target_type': 'J314s', 'iodev': 'USB0'}}
    exact = {'build_tag': check.PIN, 'image_sha256': gates.bootstrap.TARGET_SHA}
    return {
        'schema_version': 1, 'target': 'j314s-t6000', 'window': window,
        'linux': {'kernel': 'lab-kernel', 'loader_path': '/boot/boot.bin', 'loader_sha256': sha('loader')},
        'controller': {'system': 'Darwin', 'machine': 'arm64', 'tool_sha256': sha('tool'),
                       'arguments': ['reboot', 'serial'], 'usb_location': 0x200000},
        'loader_backup': {'sha256': sha('loader'), 'on_target': True, 'on_controller': True, 'restore_rehearsed': True},
        'stages': {
            'halted-linux': [cycle(f'halt{i}', disarmed=observe(f'halt{i}-a', runtime='0', reboot='0', fd='0'))
                             for i in range(3)],
            'window-proxy': [cycle('window', **proxy(window))], 'ram-proxy': [cycle('ram', **proxy(exact))]},
    }


def change(data, path, value):
    for key in path[:-1]:
        data = data[key]
    data[path[-1]] = value


class Gates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = gates.run()

    def test_what_the_existing_controller_does(self):
        got = statuses(self.results)
        self.assertEqual(len(got), len(self.results))
        if not os.getenv('SF_M1N1'):
            self.assertEqual(got.pop('target.watchdog'), 'UNKNOWN')
        accepts = {'chainload.layout', 'guest.layout'}
        notes = {'controller.platform', 'target.watchdog'}
        fixed = {'controller.host', 'controller.usb-port', 'packet.entry-uart', 'packet.entry-cpu'}
        for ident, status in got.items():
            with self.subTest(ident):
                self.assertEqual(status, 'ACCEPTS_J314S' if ident in accepts else 'NOTE' if ident in notes else
                                 'FIXED_FOR_J293' if ident in fixed else 'REFUSES_J314S')

    def test_each_refusal_is_about_the_changed_fact(self):
        detail = {item['id']: item['detail'] for item in self.results}
        for ident, words_ in {
            'reset.linux-board': 'not J293/T8103', 'reset.linux-kernel': 'kernel does not match',
            'cycle.linux-board': 'Linux target', 'cycle.linux-loader': 'candidate changed',
            'preflight.target': 'target_type', 'preflight.model': 'product.model',
            'preflight.compatible': 'apple,j293', 'preflight.chip': '0x8103', 'preflight.uart0': '0x235200000',
            'preflight.cpu': 'MIDR part', 'chainload.proxy-base': 'live base', 'packet.target': 'target manifest',
            'packet.machine': 'T8103 DEBUG', 'packet.kernel': 'T8103 DEBUG',
        }.items():
            with self.subTest(ident):
                self.assertIn(words_, detail[ident])

    def test_frozen_controller_is_unchanged(self):
        cycle = gates.m1_kernel_cycle
        for name, want in cycle.SOURCE_SHA.items():
            self.assertEqual(hashlib.sha256((gates.ROOT / name).read_bytes()).hexdigest(), want, name)

    def test_a_refused_control_is_not_a_result(self):
        def refuse(**_):
            raise ValueError('everything is refused')
        with self.assertRaises(gates.ControlFailed):
            gates.gate('x', 'y', refuse, {})

    def test_a_removed_guard_becomes_visible(self):
        with mock.patch.object(gates.bootstrap, 'require', lambda *_: None):
            self.assertEqual(gates.gate('x', 'y', gates.identity, {'chip': 0x6000})['status'], 'ACCEPTS_J314S')

    def test_window_policy(self):
        policy = gates.window_policy()
        policy()
        for chip, target in ((0x6000, b'J314s'), (0x6000, b'J293'), (0x8103, b'J314s'), (0x6001, b'J314c')):
            with self.subTest(chip=hex(chip), target=target), self.assertRaises(ValueError):
                policy(chip, target)
        with mock.patch.object(gates.hashlib, 'sha256', return_value=hashlib.sha256(b'other')), \
                self.assertRaises(gates.ControlFailed):
            gates.window_policy()

    def test_layouts_still_reject_bad_memory(self):
        bad = gates.boot_args(gates.MOVED)
        bad['memory_map']['SEPFW'] = (bad['base'], 0x4000)
        with self.assertRaisesRegex(ValueError, 'overlaps SEPFW'):
            gates.bootstrap.plan_memory(**bad)
        # Firmware left at the J293 addresses is outside RAM that starts at 1 TiB.
        bad = gates.boot_args(gates.MOVED)
        bad['memory_map']['SEPFW'] = (0x800800000, 0x4000)
        with self.assertRaisesRegex(ValueError, 'outside bounded DRAM'):
            gates.bootstrap.plan_memory(**bad)


class AppleTree(unittest.TestCase):
    def results(self, root):
        return statuses(check.check_tree(adt_build(root)))

    def test_complete_tree(self):
        got = self.results(tree())
        self.assertEqual(got.pop('tree.usb2'), 'NOT_POLLED')
        self.assertEqual(set(got.values()), {'MATCH'})
        self.assertEqual(len(got), 9)

    def test_other_machines_are_rejected(self):
        for path, name, value in (
            ('/', 'target-type', b'J293\0'), ('/', 'target-type', b'J316s\0'), ('/', 'target-type', b'J314c\0'),
            ('/', 'target-type', b'J314s\0J293\0'), ('/', 'model', b'MacBookPro18,1\0'),
            ('/arm-io', 'compatible', b'arm-io,t6001\0'), ('/arm-io', 'compatible', b'arm-io,t8103\0')):
            with self.subTest(name=name, value=value), self.assertRaises(check.ValidationError):
                root = tree()
                root.find(path).set(name, value)
                self.results(root)

    def test_one_wrong_fact(self):
        arm = '/arm-io/'
        for path, name, value, ident, status in (
            ('/chosen', 'chip-id', u32(0x6001), 'tree.chip-id', 'MISMATCH'),
            ('/chosen', 'chip-id', u32(0), 'tree.chip-id', 'UNKNOWN'),
            ('/chosen', 'board-id', u32(10), 'tree.board-id', 'MISMATCH'),
            ('/cpus/cpu1', 'state', b'running\0', 'tree.one-running-cpu', 'MISMATCH'),
            ('/cpus/cpu0', 'state', b'waiting\0', 'tree.one-running-cpu', 'MISMATCH'),
            (arm + 'uart0', 'reg', words(0x35200000, 0x4000), 'tree.uart0', 'MISMATCH'),
            (arm + 'wdt', 'reg', words(0x3d2b0000, 0x4000) + WDT[16:], 'tree.watchdog', 'MISMATCH'),
            (arm + 'wdt', 'reg', WDT[:32], 'tree.watchdog', 'MISMATCH'),
            (arm + 'wdt', 'wdt-version', u32(0), 'tree.watchdog-version', 'UNKNOWN'),
            (arm + 'wdt', 'wdt-version', u32(1), 'tree.watchdog-version', 'MISMATCH'),
            (arm + 'usb-drd0', 'reg', words(0x700000000, 0x4000), 'tree.usb0', 'MISMATCH'),
            (arm + 'usb-drd0', 'reg', words(*[0x2000000000, 0x4000] * 4), 'tree.usb0', 'MISMATCH'),
            (arm + 'atc-phy1', 'reg', b'', 'tree.usb1', 'MISMATCH'),
            (arm + 'dart-usb1/mapper-usb1', 'reg', b'', 'tree.usb1', 'MISMATCH'),
            (arm + 'i2c0', 'compatible', b'i2c,t6000\0', 'tree.usb0', 'MISMATCH'),
            (arm + 'i2c0/hpmBusManager', 'compatible', b'x\0', 'tree.usb1', 'MISMATCH'),
            (arm + 'i2c0/hpmBusManager/hpm0', 'compatible', b'x\0', 'tree.usb0', 'MISMATCH'),
            (arm + 'i2c0/hpmBusManager/hpm0', 'name', b'hpm5\0', 'tree.usb0', 'MISMATCH'),
        ):
            with self.subTest(path=path, name=name, value=value):
                root = tree()
                root.find(path).set(name, value)
                got = self.results(root)
                self.assertEqual(got[ident], status)
                self.assertIn(ident, check.report({'tree': check.check_tree(adt_build(root))})['open'])

    def test_malformed(self):
        data = adt_build(tree())
        for bad in (b'', data[:7], data[:-1], data[:len(data) // 2], data + b'x', b'\xff' * 64,
                    bytes(check.TREE_MAX + 1)):
            with self.subTest(size=len(bad)), self.assertRaises(check.ValidationError):
                check.check_tree(bad)
        check.check_tree(data + bytes(16))
        root = tree()
        root.children.append(root.find('/arm-io'))
        with self.assertRaisesRegex(check.ValidationError, 'duplicate node'):
            self.results(root)

    @unittest.skipUnless(ADT, 'set SF_ADT_COLLECTION to the Aurora checkout')
    def test_public_trees(self):
        import aurora
        from test_aurora_adt import HASHES

        def packed(version, name):
            data = (Path(ADT) / 'extracted' / version / f'{name}.txt').read_bytes()
            if name == 't6000-j314s':
                self.assertEqual(hashlib.sha256(data).hexdigest(), HASHES[version])
            return adt_build(aurora.parse(data.decode()))
        for version in RESTORE:
            with self.subTest(version=version):
                got = statuses(check.check_tree(packed(version, 't6000-j314s')))
                unknown = {k for k, v in got.items() if v == 'UNKNOWN'}
                self.assertEqual(unknown, {'tree.chip-id', 'tree.board-id', 'tree.one-running-cpu', 'tree.watchdog-version'})
                self.assertEqual({v for k, v in got.items() if k not in unknown}, {'MATCH', 'NOT_POLLED'})
        for name in ('t6000-j316s', 't6001-j314c', 't8103-j293', 't8103-j313', 't6020-j414s'):
            with self.subTest(name=name), self.assertRaisesRegex(check.ValidationError, 'not a J314s'):
                check.check_tree(packed('13.5', name))


class AttendedReturn(unittest.TestCase):
    def test_manual_destinations_only(self):
        record = dict(schema_version=1, target='j314s-t6000', mode='attended',
                      destination='macos', return_seconds=45, boot_default_unchanged=True,
                      capture_sha256=hashlib.sha256(b'fixture').hexdigest())
        for dest in ('existing-boot-picker', 'macos'):
            result = check.report({'evidence': check.check_evidence(dict(record, destination=dest))})
            self.assertEqual(result['evidence'][0]['detail'], dest)
            self.assertEqual(result['status'], 'BLOCKED')
            self.assertFalse(result['execution_permitted'])
        for change in (dict(target='j293'), dict(destination='unknown'), dict(return_seconds=0),
                       dict(boot_default_unchanged=False), dict(capture_sha256=''), dict(schema_version=True)):
            with self.assertRaises(check.ValidationError):
                check.check_evidence(record | change)


class Evidence(unittest.TestCase):
    def rejected(self, path, value, message, base=None):
        record = base or evidence()
        change(record, path, value)
        with self.subTest(path=path, value=value), self.assertRaisesRegex(check.ValidationError, message):
            check.check_evidence(record)

    def test_complete_record(self):
        self.assertEqual(set(statuses(check.check_evidence(evidence())).values()), {'RECORDED'})

    def test_missing_parts_are_listed(self):
        for path, value, ident in (
            (('loader_backup',), None, 'evidence.loader-backup'),
            (('loader_backup', 'restore_rehearsed'), False, 'evidence.loader-backup'),
            (('loader_backup', 'on_controller'), False, 'evidence.loader-backup'),
            (('stages', 'ram-proxy'), [], 'evidence.ram-proxy')):
            with self.subTest(path=path):
                record = evidence()
                change(record, path, value)
                got = statuses(check.check_evidence(record))
                self.assertEqual([k for k, v in got.items() if v == 'MISSING'], [ident])
        nothing = {**evidence(), 'controller': None, 'loader_backup': None, 'window': None, 'stages': {}}
        self.assertEqual(set(statuses(check.check_evidence(nothing)).values()), {'MISSING'})

    def test_reset_cycles(self):
        halted, window, ram = (('stages', s, 0) for s in check.STAGES)
        j293 = ('apple,j293', 'apple,t8103', 'apple,arm-platform')
        for path, value, message in (
            (halted + ('before',), observe('halt0-a', compat=j293), 'not a J314s'),
            (halted + ('after',), observe('halt0-b', compat=('apple,j316s', 'apple,t6000')), 'not a J314s'),
            (halted + ('after',), observe('halt0-b', compat=j293 + tuple(gates.COMPATIBLE)), 'not a J314s'),
            (halted + ('after',), observe('halt0-a'), 'new boot'),
            (('stages', 'halted-linux', 1, 'after'), observe('halt0-b'), 'new boot'),
            (halted + ('after',), observe('halt0-b', kernel='other'), 'another kernel'),
            (halted + ('after',), observe('halt0-b', loader=sha('x')), 'another kernel or loader'),
            (halted + ('after',), observe('halt0-b', root='ro'), 'writable root'),
            (halted + ('after',), observe('halt0-b', runtime='0'), 'restore the watchdogs'),
            (halted + ('after',), 'KERNEL=lab-kernel', 'not a J314s'),
            (halted + ('after',), None, 'not an observation'),
            (halted + ('disarmed',), observe('halt0-a'), 'disarm'),
            (halted + ('disarmed',), observe('halt0-a', runtime='0', reboot='0', fd='1'), 'disarm'),
            (halted + ('disarmed',), observe('x', runtime='0', reboot='0', fd='0'), 'disarm'),
            (halted + ('held_seconds',), 59, 'not down'), (halted + ('held_seconds',), float('nan'), 'duration'),
            (halted + ('return_seconds',), 181, 'too late'),
            (halted + ('native_calls',), 2, 'one reset'), (halted + ('native_calls',), 0, 'one reset'),
            (halted + ('native_calls',), True, 'one reset'), (halted + ('unassisted',), False, 'physical help'),
            (halted + ('serial_number',), 'x', 'exactly'),
            (window + ('proxy', 'chip_id'), 0x8103, 'proxy is not a J314s'),
            (window + ('proxy', 'target_type'), 'J293', 'proxy is not a J314s'),
            (window + ('proxy', 'iodev'), 'USB2', 'USB0 or USB1'),
            (window + ('proxy', 'image_sha256'), sha('x'), 'another image'),
            (ram + ('proxy', 'build_tag'), check.PIN + '-dirty', 'another image'),
            (ram + ('proxy', 'image_sha256'), sha('window'), 'another image'),
        ):
            self.rejected(path, value, message)

    def test_order_and_setup(self):
        for path, value, message in (
            (('target',), 'm1-mbp13-j293', 'J314s record'), (('schema_version',), True, 'version 1'),
            (('linux', 'loader_sha256'), '0' * 64, 'SHA-256'), (('linux', 'loader_path'), 'boot.bin', 'absolute'),
            (('controller', 'arguments'), ['dfu'], 'reboot serial'),
            (('controller', 'arguments'), ['reboot', 'debugusb'], 'reboot serial'),
            (('controller', 'system'), 'Linux', 'Apple Silicon Mac'),
            (('controller', 'usb_location'), 0, 'usb_location'),
            (('controller',), None, 'no controller'),
            (('loader_backup', 'sha256'), sha('x'), 'not the installed loader'),
            (('window', 'build_tag'), check.J293_TAG, 'J314s build'),
            (('window', 'image_sha256'), check.J293_WINDOW, 'J314s build'),
            (('window', 'build_tag'), 'other', 'J314s build'), (('window',), None, 'no window'),
            (('stages', 'halted-linux'), evidence()['stages']['halted-linux'][:2], 'previous stage'),
            (('stages', 'window-proxy'), [], 'previous stage'), (('stages', 'xnu'), [], 'Unknown stage'),
        ):
            self.rejected(path, value, message)


class Command(unittest.TestCase):
    def run_main(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = check.main([str(a) for a in argv])
        result = json.loads(out.getvalue())
        self.assertIs(result['execution_permitted'], False)
        return code, result

    def test_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            adt, record, bad = (Path(tmp) / n for n in ('adt', 'record.json', 'bad.json'))
            adt.write_bytes(adt_build(tree()))
            record.write_text(json.dumps(evidence()))
            bad.write_text('{"target": 1, "target": 2}')
            self.assertEqual(self.run_main('tree', adt)[0], 0)
            code, result = self.run_main('evidence', record)
            self.assertEqual((code, result['status']), (0, 'CONSISTENT_FOR_REVIEW'))
            self.assertIs(result['hardware_boot_observed'], False)
            # Complete files do not hide that the controller itself refuses the machine.
            code, result = self.run_main('assess', '--tree', adt, '--evidence', record)
            self.assertEqual((code, result['status']), (77, 'BLOCKED'))
            self.assertIn('chainload.chip', result['open'])
            self.assertNotIn('tree', result['open'])
            for argv in (('evidence', bad), ('tree', record), ('tree', Path(tmp) / 'absent'), ('tree', tmp)):
                self.assertEqual(self.run_main(*argv)[0], 1)
        code, result = self.run_main('assess')
        self.assertEqual(code, 77)
        self.assertLessEqual({'tree', 'evidence'}, set(result['open']))
        self.assertEqual(self.run_main('gates')[0], 77)

    def test_private_files_stay_out_of_the_repository(self):
        code, result = self.run_main('tree', HERE / 'README.md')
        self.assertEqual(code, 1)
        self.assertIn('outside the repository', result['error'])


if __name__ == '__main__':
    unittest.main()
