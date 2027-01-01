"""Bind the post-SMP interrupt methods to host-only register fixtures."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_aic import HERE, DRIVER, prepare_driver


@unittest.skipUnless(os.getenv("SF_AIC_BASE"), "set SF_AIC_BASE to the pinned renamed tree")
class Driver(unittest.TestCase):
    def test_emulated_interrupts(self):
        with tempfile.TemporaryDirectory() as work:
            target = prepare_driver(work)
            subprocess.run(["git", "apply", "--include=" + str(DRIVER),
                            HERE / "driver-methods.patch"], cwd=work, check=True)
            code = target.read_text()
            methods = code[code.index("IOReturn\nSFAppleAIC::handleInterrupt"):
                           code.index("bool\nSFAppleAIC_init(void)")]
            (Path(work) / "methods.inc").write_text(methods)
            exe = Path(work) / "driver"
            subprocess.run([os.getenv("CXX", "c++"), "-std=c++11", "-Wall", "-Wextra",
                            "-Werror", "-fno-exceptions", "-fno-rtti", "-I", work,
                            HERE / "emulated.cpp", "-o", exe], check=True)
            subprocess.run([exe], check=True, timeout=5)


if __name__ == "__main__":
    unittest.main()
