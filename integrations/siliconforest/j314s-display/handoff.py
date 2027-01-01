"""Read a J314s Linux DT snapshot and optionally compare a captured Boot_Video."""
import argparse
import json
from pathlib import Path
import struct

VIDEO = struct.Struct("<6Q")  # ARM64 Boot_Video, not an entire boot_args
REG = struct.Struct(">QQ")    # two cells each for address and length
FLOOR = 1 << 40
LIMIT = 1 << 42


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def one(parent, pattern):
    nodes = list(parent.glob(pattern))
    require(len(nodes) == 1, f"expected one {pattern} node")
    return nodes[0]


def read(node, key):
    return (node / key).read_bytes()


def cell(node, key):
    return struct.unpack(">I", read(node, key))[0]


def span(base, size):
    require(FLOOR <= base < LIMIT and 0 < size <= LIMIT - base, "invalid T6000 range")
    return base, base + size


def strings(node, key):
    value = read(node, key)
    require(value.endswith(b"\0"), f"unterminated {key}")
    return value[:-1].split(b"\0")


def inspect(tree, video=None):
    require(strings(tree, "compatible")[:2] == [b"apple,j314s", b"apple,t6000"],
            "expected J314s and T6000")
    chosen = tree / "chosen"
    reserved = tree / "reserved-memory"
    for parent in (tree, chosen, reserved):
        require(cell(parent, "#address-cells") == cell(parent, "#size-cells") == 2,
                "expected 64-bit addresses and lengths")
    fb = one(chosen, "framebuffer@*")
    carveout = one(reserved, "framebuffer@*")
    require(b"apple,simple-framebuffer" in strings(fb, "compatible"), "wrong framebuffer")
    require(not (fb / "status").exists() or strings(fb, "status") in ([b"ok"], [b"okay"]),
            "disabled framebuffer")
    require(read(fb, "format") == b"x2r10g10b10\0", "expected 30-bit RGB in 32-bit words")
    width, height, stride = (cell(fb, key) for key in ("width", "height", "stride"))
    require((width, height) == (3024, 1964), "expected full J314s boot panel")
    require(width * 4 <= stride <= 0xffffffff // height and stride % 4 == 0,
            "unsupported 32-bit row layout")
    base, size = REG.unpack(read(fb, "reg"))
    start, end = span(base, size)
    require(base % 4 == 0 and size == stride * height, "inconsistent scanout span")
    require(fb.name == f"framebuffer@{base:x}", "chosen unit address mismatch")
    lower, upper = span(*REG.unpack(read(carveout, "reg")))
    require(carveout.name == f"framebuffer@{lower:x}" and read(carveout, "no-map") == b"",
            "expected no-map framebuffer reservation")
    require(lower <= start and end <= upper, "scanout crosses reservation")
    memory = one(tree, "memory@*")
    banks = read(memory, "reg")
    require(banks and len(banks) % REG.size == 0, "invalid memory banks")
    for addr, length in REG.iter_unpack(banks):
        lo, hi = span(addr, length)
        require(hi <= lower or upper <= lo, "reservation overlaps Linux memory")
    scale = display = None
    if video is not None:
        address, display, pitch, w, h, flags = VIDEO.unpack(video)
        require((address, pitch, w, h) == (base, stride, width, height),
                "Boot_Video does not match the chosen scanout")
        require(flags in (30, 0x1001e), "unsupported depth, scale or rotation")
        scale = ((flags >> 16) & 0xff) + 1
        require(display in (1, 2), "expected graphics or text console")
    return dict(board="J314s", width=width, height=height, row_bytes=stride,
                scanout_bytes=size, reserved_bytes=upper - lower, depth=30,
                storage_bits=32, scale=scale, display=display,
                boot_video_compared=video is not None, scanout_observed=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path, help="Linux DT directory")
    parser.add_argument("--video", type=Path, help="48-byte little-endian Boot_Video fixture")
    args = parser.parse_args()
    try:
        raw = args.video.read_bytes() if args.video else None
        print(json.dumps(inspect(args.tree, raw), indent=2))
    except (OSError, ValueError, struct.error) as error:
        parser.error(str(error))
