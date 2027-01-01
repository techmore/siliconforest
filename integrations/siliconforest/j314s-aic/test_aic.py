"""Compile a freestanding-friendly C++11 harness from inventory facts."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DRIVER = Path("src/Kernel/Extensions/SFArmPlatformExpert/SFAppleAIC.cpp")


def inventory(*args):
    return json.loads(subprocess.check_output([
        sys.executable, "-B", ROOT / "tools/m1_host_inventory.py", "inventory", *args]))


def compile_test(body):
    with tempfile.TemporaryDirectory() as temp:
        exe = Path(temp) / "aic"
        subprocess.run([os.environ.get("CXX", "c++"), "-Wall", "-Wextra", "-Werror",
                        "-std=c++11", "-fno-exceptions", "-fno-rtti", "-I", HERE,
                        "-x", "c++", "-", "-o", exe],
                       input='#include "AICv2.h"\n#include <assert.h>\n'
                             'using namespace sf_aic;\nint main(){\n' + body + '\n}\n',
                       text=True, check=True)
        subprocess.run([exe], check=True)


def prepare_driver(work):
    src = (Path(os.environ["SF_AIC_BASE"]) / DRIVER).read_bytes()
    if hashlib.sha256(src).hexdigest() != "e27c91d527e90c486aa0fde56ffe84bfde33371275c40e56161e8163a42c4eb9":
        raise ValueError("unrecognized SFAppleAIC source")
    target = Path(work) / DRIVER
    target.parent.mkdir(parents=True)
    target.write_bytes(src)
    for patch in [HERE.parent / "m1-bringup-platform/platform.patch",
                  next((HERE.parent / "m1-smp/platform-patches").glob("0004-*")),
                  HERE / "require-aic-v1.patch"]:
        subprocess.run(["git", "apply", "--include=" + str(DRIVER), patch], cwd=work, check=True)
    return target


class AIC(unittest.TestCase):
    def check_inventory(self, facts, v2):
        self.assertEqual(facts["board"], "apple,j314s" if v2 else "apple,j293")
        aic = facts["aic"]
        ranges = ",".join("{%dULL,%dULL}" % (int(a, 16), int(b, 16)) for a, b in aic["reg"])
        uart = facts["services"]["uart"][0]["irq"]
        self.assertEqual(uart, 1097 if v2 else 605)
        compile_test(f"""
            Range r[] = {{{ranges}}};
            EventRegister sel = {{99, 99}};
            assert(selectEvent({aic['version']}, {aic['interrupt_cells']}, r, {len(aic['reg'])}, sel));
            assert(sel.range == {int(v2)} && sel.offset == {0 if v2 else 0x2004});
            assert(r[sel.range].base + sel.offset == {0x28e10c000 if v2 else 0x23b102004}ULL);
            assert(!selectEvent({aic['version']}, 0, r, {len(aic['reg'])}, sel));
            assert(!selectEvent(2, 4, r, 1, sel));
            r[sel.range].size--;
            assert(!selectEvent({aic['version']}, {aic['interrupt_cells']}, r, {len(aic['reg'])}, sel));
        """)

    def test_fixtures(self):
        for name, v2 in [("t8103-j293", False), ("t6000-j314s", True)]:
            self.check_inventory(inventory(ROOT / "fixtures/apple-platform" / (name + ".json")), v2)

    @unittest.skipUnless(os.getenv("SF_J314S_LIVE") == "1", "optional Linux DT inventory")
    def test_live(self):
        self.check_inventory(inventory(), True)

    def test_apple_event(self):
        compile_test("""
            EventRegister sel = {};
            Range apple[] = {{0x28e100000ULL, 0x50000}};
            assert(selectAppleEvent(2, 1, apple, 1, 0xc000, sel));
            assert(apple[sel.range].base + sel.offset == 0x28e10c000ULL);
            assert(!selectAppleEvent(1, 1, apple, 1, 0xc000, sel));
            assert(!selectAppleEvent(2, 4, apple, 1, 0xc000, sel));
            assert(!selectAppleEvent(2, 1, apple, 2, 0xc000, sel));
            assert(!selectAppleEvent(2, 1, apple, 1, 0x2004, sel));
            assert(!selectAppleEvent(2, 1, apple, 1, 0x10000c000ULL, sel));
            apple[0].size = 0xc000;
            assert(!selectAppleEvent(2, 1, apple, 1, 0xc000, sel));
        """)

    def test_v2_single_die_banks(self):
        compile_test("""
            struct Registers {
                uint32_t offset, bits;
                uint32_t read32(uint32_t off) {
                    if (off == 4) return 1500;
                    if (off == 12) return 2048;
                    assert(off == 0xc000);
                    return 0x10000 | 1097;
                }
                void write32(uint32_t off, uint32_t data) {
                    offset = off;
                    bits = data;
                }
            } regs = {};
            const Range apple = {0x28e100000ULL, 0x50000};
            AICv2 layout;
            assert(layout.probe(regs, 2, 1, &apple, 1, 0xc000));
            uint32_t vector = 0;
            assert(layout.next(regs, vector) == Kind::IRQ && vector == 1097);
            assert(layout.count() == 1500);
            for (unsigned i = 0; i < layout.count(); ++i) {
                int32_t number = -1;
                assert(layout.appleVector(&i, sizeof(i), number) && number == (int32_t)i);
                assert(layout.softwarePending(regs, number, true));
                assert(regs.offset == 0x4000 + (i / 32) * 4);
                assert(regs.bits == (1u << (i % 32)));
                assert(layout.softwarePending(regs, number, false));
                assert(regs.offset == 0x4100 + (i / 32) * 4);
                assert(regs.bits == (1u << (i % 32)));
                assert(layout.mask(regs, i, true));
                assert(regs.offset == 0x4200 + (i / 32) * 4);
                assert(regs.bits == (1u << (i % 32)));
                assert(layout.mask(regs, i, false));
                assert(regs.offset == 0x4300 + (i / 32) * 4);
                assert(regs.bits == (1u << (i % 32)));
            }
            assert(!layout.mask(regs, 1500, false));
        """)

    def test_events(self):
        compile_test("""
            EventRegister sel = {};
            Range rev[] = {{0x28e10c000ULL, 4}, {0x28e100000ULL, 0xc000}};
            assert(!selectEvent(2, 4, rev, 2, sel));
            assert(!selectEvent(2, 4, nullptr, 2, sel));
            assert(!selectEvent(3, 4, rev, 2, sel));
            // Synthetic INFO1. No register contents have been read.
            const unsigned info = 0x01000800;
            for (unsigned i = 0; i < 65536; ++i) {
                const Event e = decodeV2(info, 0x01010000 | i);
                assert(e.kind == (i < 2048 ? Kind::IRQ : Kind::Invalid));
                assert(e.number == i && e.die == 1);
            }
            const Event uart = decodeV2(2048, 0x10000 | 1097);
            assert(uart.kind == Kind::IRQ && uart.number == 1097 && uart.die == 0);
            assert(decodeV2(2048, 0x01010001).kind == Kind::Invalid);
            assert(decodeV2(info, 0x10010001).kind == Kind::Invalid);
            assert(decodeV2(0, 0x10000).kind == Kind::Invalid);
            assert(decodeV2(info, 0).kind == Kind::None);
            assert(decodeV2(info, 1).kind == Kind::Unsupported);
            assert(decodeV2(info, 0x40001).kind == Kind::Unsupported);
            assert(decodeV2(info, 0x90001).kind == Kind::Unsupported);
        """)

    @unittest.skipUnless(os.getenv("SF_AIC_BASE"), "optional renamed upstream source")
    def test_driver_guard(self):
        with tempfile.TemporaryDirectory() as work:
            target = prepare_driver(work)
            code = target.read_text()
            guard = 'memcmp(compat->getBytesNoCopy(), "aic,1", sizeof("aic,1"))'
            self.assertIn('compat == NULL || compat->getLength() != sizeof("aic,1")', code)
            self.assertIn("reg->getLength() < 2 * sizeof(uint64_t)", code)
            self.assertLess(code.index(guard), code.index("*outPhys ="))
            self.assertLess(code.index(guard), code.index("IOMemoryDescriptor::withPhysicalAddress"))


if __name__ == "__main__":
    unittest.main()
