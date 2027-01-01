# SPDX-License-Identifier: MIT
"""The signature check's fixtures, plus a file big enough for bulk reads, signed
with the same disposable key. The key stays in this process."""
from pathlib import Path
import random
import runpy
import sys

script = sys.argv.pop(1)
lab = runpy.run_path(script)
pack, sign = lab['pack'], lab['sign']
# Not a kernel. The chip check comes before anything looks inside the record.
body = random.Random(314).randbytes((1 << 20) + 300_001)
payload = (pack.record(pack.CONFIG, pack.config_text('rd=md0 cpus=10 sfcpuheld=1')) +
           pack.record(pack.KERNEL, body) + pack.record(pack.END))
Path('transport.bin').write_bytes(
    sign.make_record(lab['seed'], payload, 7, sign.FORM_PAYLOADS)[0] + payload)
