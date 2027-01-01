# SPDX-License-Identifier: MIT
"""Host check of Aura Stage 1 trial handoff against the J314s startup overlay.

Reads the live Aura sources and the startup integration, applies the reader
and trial overlays to a private copy, and models marker spend and consume.
Nothing is mounted, written to a disk, or contacted. A pass is not a boot.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DEFAULT_AURA = ROOT.parents[1] / 'aurora-installer/aura'
READER = HERE.parent / 't6000-stage'
WATCHDOG = HERE.parent / 'j314s-el2/watchdog.py'
LOADER = 'm1n1/sf-j314s.bin'
ARMED = b'armed\n'
SPENT = b'spent\n'
MARKER = SPENT + LOADER.encode() + b'\n'
STAGE1_UUID = '12345678-1234-1234-abcd-0123456789ab'


def aura_root():
    path = Path(os.getenv('SF_AURA') or DEFAULT_AURA).resolve()
    if not path.is_dir():
        raise unittest.SkipTest('Aura checkout is missing')
    return path


def read(path):
    return Path(path).read_text()


class AuraContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.aura = aura_root()

    def test_stage_one_spends_then_hands_off_trial_and_esp(self):
        trial = read(self.aura / 'rust/src/trial.rs')
        chain_rs = read(self.aura / 'rust/src/chainload.rs')
        chain_c = read(self.aura / 'src/chainload.c')
        payload = read(self.aura / 'src/payload.c')
        options = read(self.aura / 'src/boot_options.c')
        secboot = read(self.aura / 'src/secboot.c')
        config = read(self.aura / 'src/stage1_config.c')
        main = read(self.aura / 'src/main.c')
        wdt = read(self.aura / 'src/wdt.h')
        self.assertIn('pub(crate) const ARMED: &[u8] = b"armed\\n";', trial)
        self.assertIn('pub(crate) const SPENT: &[u8] = b"spent\\n";', trial)
        self.assertIn('This is the only write aura makes to a disk.', trial)
        self.assertIn('if !trial::spend(&mut trial::Nvme(1), offset + block, &contents)', chain_rs)
        self.assertIn('println!("aura-try: marker is spent");', chain_rs)
        self.assertIn('bool may_trial = !aura_trial_enabled();', chain_c)
        self.assertIn('boot_options_append(cur_boot_args.rv3.cmdline, capacity, "aura-trial")',
                      chain_c)
        self.assertIn('snprintf(trial_var, sizeof(trial_var), "chosen.aurora,trial=%s", trial_path);',
                      chain_c)
        self.assertIn('static char trial_path[128];', chain_c)
        self.assertIn('chosen.aurora,efi-system-partition=%s', payload)
        self.assertIn('trial_running = boot_option_present(line, capacity, "aura-trial");', options)
        self.assertIn('"chosen.",           "nvme.adopt=",', secboot)
        self.assertIn("(uuid[i] >= 'a' && uuid[i] <= 'f')", config)
        self.assertNotIn("(uuid[i] >= 'A' && uuid[i] <= 'F')", config)
        self.assertIn('#define WDT_TRIAL_SECONDS 178', wdt)
        self.assertIn('trial_armed = !wdt_arm_trial();', main)
        self.assertLess(len(LOADER), 128)

    def test_stage_one_uuid_is_lowercase_hex(self):
        self.assertEqual(len(STAGE1_UUID), 36)
        self.assertTrue(all(ch in '0123456789abcdef-' for ch in STAGE1_UUID))
        self.assertEqual(STAGE1_UUID[8], '-')
        self.assertNotEqual(STAGE1_UUID, '00000000-0000-0000-0000-000000000000')


class Overlay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.aura = aura_root()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.tree = Path(cls.tmp.name)
        (cls.tree / 'src').mkdir()
        (cls.tree / 'rust/src').mkdir(parents=True)
        shutil.copy(cls.aura / 'rust/src/chainload.rs', cls.tree / 'rust/src/chainload.rs')
        shutil.copy(cls.aura / 'src/chainload.c', cls.tree / 'src/chainload.c')
        shutil.copy(cls.aura / 'src/main.c', cls.tree / 'src/main.c')
        shutil.copy(ROOT / 'integrations/siliconforest/m1-native-boot/install/src/pdsf_file.c',
                    cls.tree / 'src/pdsf_file.c')
        for path in cls.tree.rglob('*'):
            if path.is_file():
                path.chmod(0o644)
        chain = cls.tree / 'rust/src/chainload.rs'
        chain.write_text(chain.read_text() + read(READER / 'aura-file.rs'))
        subprocess.run([sys.executable, '-B', str(READER / 'adapt_reader.py')],
                       cwd=cls.tree, check=True)
        chain.write_text(chain.read_text() + read(HERE / 'trial.rs'))
        subprocess.run([sys.executable, '-B', str(HERE / 'trial.py')], cwd=cls.tree, check=True)
        cls.chain = chain.read_text()
        cls.reader = read(cls.tree / 'src/pdsf_file.c')
        cls.main = read(cls.tree / 'src/main.c')

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_stage_two_reader_never_takes_or_spends_the_marker(self):
        self.assertIn('ret = rust_load_image(spec, &image, &size, &proxy_request, NULL, 0);',
                      self.reader)
        self.assertIn('PDSF_KERNEL_FILE', self.reader)
        load = self.chain[self.chain.index('fn load_image('):
                          self.chain.index('pub unsafe extern "C" fn rust_load_image(')]
        self.assertIn('let sf_trial = path == "sf/kernel.bin" && unsafe { aura_trial_enabled() };',
                      load)
        self.assertIn('if sf_trial != sf_spent {', load)
        self.assertIn('if !sf_spent_marker(contents) {', load)
        self.assertIn('if let Some(buf) = trial {', load)
        self.assertNotIn('trial::spend', load)
        self.assertLess(load.index('if sf_trial != sf_spent {'),
                        load.index('if let Some(buf) = trial {'))
        self.assertIn('trial::spend', read(self.aura / 'rust/src/chainload.rs'))

    def test_failed_final_trial_rearm_stops_before_handoff(self):
        start = self.main.index('    bool trial_armed = false;')
        handoff = self.main[start:self.main.index('    printf("Vectoring to next stage...', start)]
        self.assertIn('panic("WDT: refusing handoff without trial watchdog\\n");', handoff)
        self.assertNotIn('printf("WDT: could not arm the trial watchdog\\n");', handoff)

    def test_dispatch_matches_stage_one_names(self):
        dispatch = read(HERE / 'dispatch.h')
        self.assertIn('chosen.aurora,efi-system-partition=', dispatch)
        self.assertIn('chosen.aurora,trial=', dispatch)
        self.assertIn('"m1n1/sf-j314s.bin"', dispatch)
        self.assertIn('aura_trial_enabled()', dispatch)
        self.assertIn('wdt_arm_trial()', dispatch)
        self.assertIn('wdt_boot_watchdog_armed()', dispatch)
        self.assertNotIn('chosen.asahi,efi-system-partition=', dispatch)
        policy = read(WATCHDOG)
        self.assertIn('cfg.wdt != WDT_TRIAL_SECONDS', policy)
        self.assertIn('cfg.wdt < 30 || cfg.wdt > 170', policy)


class Marker(unittest.TestCase):
    def spend(self, contents):
        if not contents.startswith(ARMED):
            return None
        rest = contents[len(ARMED):]
        end = rest.find(b'\n')
        if end < 0:
            return None
        path = rest[:end].decode()
        return path, SPENT + contents[len(ARMED):]

    def stage_two_accepts(self, marker, trial):
        if not trial:
            return marker is None
        return marker == MARKER

    def test_stage_one_spend_is_the_only_write_stage_two_reads(self):
        taken = self.spend(ARMED + LOADER.encode() + b'\n')
        self.assertEqual(taken, (LOADER, MARKER))
        self.assertIsNone(self.spend(MARKER))
        self.assertTrue(self.stage_two_accepts(MARKER, True))
        self.assertFalse(self.stage_two_accepts(ARMED + LOADER.encode() + b'\n', True))
        self.assertFalse(self.stage_two_accepts(None, True))
        self.assertFalse(self.stage_two_accepts(SPENT + b'm1n1/boot.bin.next\n', True))
        self.assertFalse(self.stage_two_accepts(MARKER, False))
        self.assertTrue(self.stage_two_accepts(None, False))
        self.assertEqual(len(MARKER), 24)
        self.assertLessEqual(len(MARKER), 64)

    def test_reader_and_dispatch_sources_agree_on_the_spent_bytes(self):
        self.assertIn(r'contents == b"spent\nm1n1/sf-j314s.bin\n"', read(HERE / 'trial.rs'))
        self.assertIn('if sf_trial != sf_spent', read(HERE / 'trial.py'))


class HostBinaries(unittest.TestCase):
    def test_dispatch_and_marker_unit_tests(self):
        cc = os.getenv('CC') or shutil.which('gcc') or shutil.which('cc')
        rustc = shutil.which('rustc')
        if not cc or not rustc:
            self.skipTest('host gcc or rustc is missing')
        with tempfile.TemporaryDirectory() as tmp:
            dispatch = Path(tmp) / 'dispatch'
            marker = Path(tmp) / 'marker'
            subprocess.run([cc, '-std=c11', '-Wall', '-Wextra', '-Werror', '-I', str(HERE),
                            str(HERE / 'test_dispatch.c'), '-o', str(dispatch)], check=True)
            subprocess.run([str(dispatch)], check=True)
            subprocess.run([rustc, '--test', str(HERE / 'trial.rs'), '-o', str(marker)], check=True)
            subprocess.run([str(marker)], check=True)


if __name__ == '__main__':
    unittest.main()
