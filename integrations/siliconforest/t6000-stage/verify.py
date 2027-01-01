"""Check the linked diagnostic rather than searching unlinked source strings."""
from pathlib import Path
import re
import struct
import sys

build = Path(sys.argv[1])
raw = (build / "j314s.diag").read_bytes()
dis = (build / "disassembly.txt").read_text()
symbols = {}
permitted = {"_base", "_text_start", "_vectors_start", "_start", "node_end", "j314_check",
             "property", "child", "address", "j314_stage", "memcpy", "memcmp", "memchr",
             "strlen", "strcmp", "append", "prop_at", "pdsf_adt_size", "matches", "is32"}
if "_relr_start" in (build / "symbols.txt").read_text():
    permitted.update({"_init_content_end", "_text_content_start", "_text_content_end"})
for line in (build / "symbols.txt").read_text().splitlines():
    offset, kind, name = line.split()
    if kind.lower() == "t" and name not in permitted:
        sys.exit("unexpected linked function " + name)
    symbols[name] = int(offset, 16)
if "_relr_start" in symbols and symbols["_relr_start"] != symbols["_relr_end"]:
    sys.exit("unexpected packed relocations")
if symbols["_start"] != 0x800 or symbols["_end"] != len(raw):
    sys.exit("wrong entry or image size")
if struct.unpack_from("<8sIIQQ", raw, 0x808) != (b"AURALOAD", 1, 0, 0, 0):
    sys.exit("wrong load header")
if symbols["_rela_start"] != symbols["_rela_end"] or symbols["_got_start"] != symbols["_got_end"]:
    sys.exit("stage cannot relocate")
if not raw.startswith(b"J314S_DIAGNOSTIC PENDING\0", symbols["j314_log"]):
    sys.exit("missing diagnostic buffer")
if b"SF_STOPPED" not in raw or b"LAYOUT_MATCH" not in raw:
    sys.exit("missing terminal marker")
if re.search(r"\s(?:br|blr|msr|mrs|eret|hvc|smc|svc|sys)\s", dis):
    sys.exit("unexpected indirect transfer or system operation")
if not re.search(r"\bbl\s+0x[0-9a-f]+ <j314_stage>", dis):
    sys.exit("missing diagnostic call")
if len(re.findall(r"\b([0-9a-f]+):\s+wfe\s*\n\s*[0-9a-f]+:\s+b\s+0x\1\b", dis)) != 2:
    sys.exit("missing terminal loops")
print(f"J314s diagnostic only, {len(raw)} bytes, RAM log offset {symbols['j314_log']:#x}")
