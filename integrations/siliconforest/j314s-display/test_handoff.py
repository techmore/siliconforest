import struct
import tempfile
import unittest
from pathlib import Path

from handoff import inspect

BASE = 0x10700000000  # synthetic, not a boot address
SIZE = 12096 * 1964


def reg(base, size):
    return struct.pack(">QQ", base, size)


def video(base=BASE, display=1, stride=12096, width=3024, height=1964, depth=0x1001e):
    return struct.pack("<6Q", base, display, stride, width, height, depth)


class Handoff(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = self.root = Path(temp.name)
        for node in (root, root / "chosen", root / "reserved-memory"):
            node.mkdir(exist_ok=True)
            for key in ("#address-cells", "#size-cells"):
                (node / key).write_bytes(struct.pack(">I", 2))
        (root / "compatible").write_bytes(b"apple,j314s\0apple,t6000\0apple,arm-platform\0")
        self.fb = root / "chosen" / f"framebuffer@{BASE:x}"
        self.res = root / "reserved-memory" / self.fb.name
        self.mem = root / "memory@10000000000"
        for node in (self.fb, self.res, self.mem):
            node.mkdir()
        (self.fb / "compatible").write_bytes(b"apple,simple-framebuffer\0simple-framebuffer\0")
        (self.fb / "format").write_bytes(b"x2r10g10b10\0")
        for key, value in dict(width=3024, height=1964, stride=12096).items():
            (self.fb / key).write_bytes(struct.pack(">I", value))
        (self.fb / "reg").write_bytes(reg(BASE, SIZE))
        (self.res / "reg").write_bytes(reg(BASE, 0x57ac000))
        (self.res / "no-map").touch()
        (self.mem / "reg").write_bytes(reg(1 << 40, 1 << 32))

    def test_metadata_only(self):
        report = inspect(self.root)
        self.assertFalse(report["boot_video_compared"])
        self.assertFalse(report["scanout_observed"])
        self.assertIsNone(report["scale"])
        self.assertEqual(report["scanout_bytes"], 0x16a7f00)

    def test_matching_video(self):
        self.assertEqual(inspect(self.root, video())["scale"], 2)
        self.assertEqual(inspect(self.root, video(display=2, depth=30))["scale"], 1)

    def test_wrong_handoff(self):
        for raw in (video(base=BASE & 0xffffffff), video(height=1890),
                    video(height=1890, base=BASE + 74 * 12096), video(width=3023),
                    video(display=0), video(stride=12095), video(depth=32),
                    video(depth=0x1011e), video(depth=0x2001e), video()[:-1], video() + b"x"):
            with self.subTest(raw=raw), self.assertRaises((ValueError, struct.error)):
                inspect(self.root, raw)

    def test_bad_tree(self):
        for path, value in [
            (self.root / "compatible", b"apple,j314s\0apple,t8103\0"),
            (self.fb / "format", b"x8r8g8b8\0"),
            (self.fb / "stride", struct.pack(">I", 12092)),
            (self.fb / "reg", reg(BASE, SIZE - 1)),
            (self.fb / "reg", reg(1 << 42, SIZE)),
            (self.fb / "reg", reg(BASE, SIZE)[:-1]),
            (self.res / "reg", reg(BASE, SIZE - 1)),
            (self.res / "reg", reg(BASE, 2**64 - 1)),
            (self.mem / "reg", reg(1 << 40, 1 << 32) + reg(BASE + SIZE, 4096)),
            (self.root / "chosen" / "#address-cells", struct.pack(">I", 1)),
        ]:
            before = path.read_bytes()
            path.write_bytes(value)
            with self.subTest(path=path, value=value), self.assertRaises((ValueError, struct.error)):
                inspect(self.root)
            path.write_bytes(before)

    def test_missing_reservation_flag(self):
        (self.res / "no-map").unlink()
        with self.assertRaises(OSError):
            inspect(self.root)

    def test_ambiguous_and_disabled(self):
        other = self.root / "chosen" / "framebuffer@bad"
        other.mkdir()
        with self.assertRaises(ValueError):
            inspect(self.root)
        other.rmdir()
        (self.fb / "status").write_bytes(b"disabled\0")
        with self.assertRaises(ValueError):
            inspect(self.root)


if __name__ == "__main__":
    unittest.main()
