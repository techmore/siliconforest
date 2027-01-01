# SPDX-License-Identifier: MIT
# Copyright (c) 2026 SiliconForest contributors
"""Accelerator selection of the QEMU runner. Host-only: no QEMU, KVM or guest is started."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / 'integrations/siliconforest/qemu-dev/qd_run.py'
spec = importlib.util.spec_from_file_location('qemu_accel_run', SCRIPT)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class Accelerator(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.out = Path(directory.name)

    def start(self, *options, problem=None):
        """Run main() up to a QEMU that exits at once; return (exit status, QEMU command, result)."""
        commands = []

        def popen(command, stdout, **_):
            commands.append(command)
            stdout.write(b'qemu: fixture refused the machine\n')
            stdout.flush()
            return mock.Mock(returncode=1, poll=lambda: 1)
        argv = ['qd_run.py', '--image', 'disk.img', '--out', str(self.out), *options]
        with mock.patch.object(runner.sys, 'argv', argv), \
                mock.patch.object(runner, 'kvm_problem', return_value=problem) as check, \
                mock.patch.object(runner.subprocess, 'run'), \
                mock.patch.object(runner.subprocess, 'Popen', popen), \
                mock.patch.object(runner.shutil, 'copyfile', lambda _, to: Path(to).write_bytes(b'')), \
                mock.patch.object(runner, 'Qmp', side_effect=FileNotFoundError('no QMP socket')), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            status = runner.main()
        self.checked = check.called
        return status, commands, json.loads((self.out / 'result.json').read_text())

    def option(self, command, name):
        self.assertEqual(command.count(name), 1)
        return command[command.index(name) + 1]

    def test_default_is_unchanged_tcg_and_never_asks_for_kvm(self):
        _, (command,), result = self.start()
        self.assertFalse(self.checked)
        self.assertEqual(self.option(command, '-accel'), 'tcg,thread=multi,tb-size=1024')
        self.assertEqual(self.option(command, '-cpu'), 'neoverse-n2')
        self.assertEqual((result['accel'], result['cpu']), ('tcg', 'neoverse-n2'))

    def test_tcg_keeps_an_explicit_cpu(self):
        _, (command,), _ = self.start('--cpu', 'cortex-a76')
        self.assertEqual(self.option(command, '-cpu'), 'cortex-a76')

    def test_reject_accel_override_before_touching_outputs(self):
        for arg in ('-accel', '--accel=tcg', '-enable-kvm'):
            with self.subTest(arg=arg), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    self.start('--accel', 'kvm', '--qemu-arg=' + arg)
                self.assertEqual(exc.exception.code, 2)
                self.assertFalse(list(self.out.iterdir()))

    def test_kvm_uses_the_host_cpu_and_gic_v3(self):
        _, (command,), result = self.start('--accel', 'kvm')
        self.assertTrue(self.checked)
        self.assertEqual(self.option(command, '-accel'), 'kvm')
        self.assertEqual(self.option(command, '-cpu'), 'host')
        self.assertEqual(self.option(command, '-machine'), 'virt,gic-version=3')
        self.assertEqual((result['accel'], result['cpu']), ('kvm', 'host'))

    def test_unavailable_kvm_is_reported_and_starts_nothing(self):
        status, commands, result = self.start('--accel', 'kvm', problem='fixture reason')
        self.assertEqual((status, commands, result['status']), (2, [], 'ERROR'))
        self.assertIn('fixture reason', result['error'])
        self.assertFalse((self.out / 'system-overlay.qcow2').exists())

    def test_early_qemu_exit_reports_its_message(self):
        status, _, result = self.start('--accel', 'kvm')
        self.assertEqual((status, result['status']), (2, 'ERROR'))
        self.assertIn('fixture refused the machine', result['error'])

    def test_callers_without_an_accel_option_stay_on_tcg(self):
        a = SimpleNamespace(qemu='qemu', image=Path('disk.img'), pointer='tablet', window=False,
                            cpu='neoverse-n2', smp=2, memory=2048, qemu_arg=[])      # as cocoa_run.py
        with mock.patch.object(runner.subprocess, 'run'), \
                mock.patch.object(runner.shutil, 'copyfile', lambda _, to: Path(to).write_bytes(b'')):
            command = runner.qemu_command(a, self.out)
        self.assertTrue(self.option(command, '-accel').startswith('tcg,'))


class KvmProblem(unittest.TestCase):
    def problem(self, system='Linux', machine='aarch64', cpu='host', opened=None, listed=b'tcg\nkvm\n', code=0, run=None):
        reply = mock.Mock(returncode=code, stdout=b'Accelerators supported in QEMU binary:\n' + listed)
        with mock.patch.object(runner.platform, 'system', return_value=system), \
                mock.patch.object(runner.platform, 'machine', return_value=machine), \
                mock.patch.object(runner.os, 'open', side_effect=opened, return_value=99), \
                mock.patch.object(runner.os, 'close'), \
                mock.patch.object(runner.subprocess, 'run', side_effect=run, return_value=reply):
            return runner.kvm_problem(SimpleNamespace(qemu='qemu-fixture', cpu=cpu))

    def test_usable_host(self):
        self.assertIsNone(self.problem())

    def test_each_obstacle_is_named(self):
        for arguments, expected in [
                (dict(machine='x86_64'), 'Linux x86_64'),
                (dict(system='Darwin', machine='arm64'), 'Darwin arm64'),
                (dict(cpu='neoverse-n2'), 'not --cpu neoverse-n2'),
                (dict(opened=FileNotFoundError()), 'does not exist'),
                (dict(opened=PermissionError()), 'no read/write access'),
                (dict(opened=OSError(19, 'No such device')), 'No such device'),
                (dict(listed=b'tcg\n'), 'does not list KVM'),
                (dict(code=1), 'does not list KVM'),
                (dict(run=FileNotFoundError('missing')), 'cannot ask qemu-fixture')]:
            with self.subTest(expected=expected):
                self.assertIn(expected, self.problem(**arguments))


if __name__ == '__main__':
    unittest.main()
