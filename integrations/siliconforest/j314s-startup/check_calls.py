# SPDX-License-Identifier: MIT
"""Check linked callers, not just symbols retained by the linker."""
import re
import sys
from pathlib import Path

symbols = {}
for line in Path(sys.argv[1]).read_text().splitlines():
    if header := re.fullmatch(r'[0-9a-f]+ <(\w+)>:', line):
        calls = symbols.setdefault(header[1], [])
    elif call := re.search(r'\sbl?\s+0x[0-9a-f]+ <(\w+)>$', line):
        calls.append(call[1])

for name, expected in {
    'payload_run': ['secboot_check_payloads', 'aura_trial_enabled', 'kboot_hibernate_resume_boot',
                    'wdt_arm_trial', 'wdt_boot_watchdog_armed', 'pdsf_boot_file'],
    'pdsf_boot_file': ['j314s_read', 'nvme_init', 'nvme_shutdown', 'secboot_check_payloads',
                        'aura_pdsf_verified_end', 'pdsf_boot_records'],
    'pdsf_boot_records': ['j314s_read', 'kboot_hibernate_resume_boot', 'aura_trial_enabled',
                          'wdt_boot_watchdog_armed', 'j314s_read', 'wdt_arm_seconds'],
}.items():
    actual = [x for x in symbols[name] if x in expected]
    if actual != expected:
        sys.exit(f'{name} unexpected call sites {actual}')
    print(name, *actual)
