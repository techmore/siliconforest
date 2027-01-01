# SPDX-License-Identifier: MIT
"""Keep the loader's own watchdog across Aura's hand-off, in a private copy of pdsf_boot.c.

  python3 watchdog.py PRIVATE_COPY

Apply after the j314s-hold and j314s-cpuargs overlays, which anchor on wdt_arm. Each anchor must be unique, and the
T8103 check must stay ahead of the new call.
"""
from pathlib import Path
import sys

GATE = '    if (chip_id != T8103)\n        fail("this stage boots T8103 only (chip 0x%x)\\n", chip_id);\n'
INCLUDE = '#include "xnuboot.h"\n'
OWN = '''static void wdt_arm(u64 base, u32 seconds)
{
    write32(base + WDT_CTL, 0);
    write32(base + WDT_COUNT, 0);
    write32(base + WDT_ALARM, seconds * WDT_HZ);
    write32(base + WDT_CTL, WDT_RESET_EN);
}

'''
CALL = '        wdt_arm(wdt_base, cfg.wdt);\n'
# Aura's function also reads the registers back, and takes the watchdog from wdt_disarm_boot.
NEW_CALL = '''        if (wdt_arm_seconds(cfg.wdt))
            fail("the watchdog was not armed\\n");
'''


def overlay(text):
    for anchor in (INCLUDE, OWN, GATE, CALL):
        if text.count(anchor) != 1:
            raise ValueError(f'expected one {anchor!r}')
    if not text.index(OWN) < text.index(GATE) < text.index(CALL):
        raise ValueError('the T8103 check must stay, ahead of the watchdog')
    return text.replace(INCLUDE, '#include "wdt.h"\n' + INCLUDE).replace(OWN, '').replace(CALL, NEW_CALL)


PARSED = '        fail("config: %s\\n", err);\n'
POLICY = r'''    if (kboot_hibernate_resume_boot() ||
        (aura_trial_enabled() ? cfg.wdt != WDT_TRIAL_SECONDS :
                                (!wdt_boot_watchdog_armed() || cfg.wdt < 30 || cfg.wdt > 170)))
        fail("watchdog incompatible with J314s startup mode\n");
'''
LIMIT = '''            if (parse_u32(val, vlen, 170, &cfg->wdt) || (cfg->wdt && cfg->wdt < 30)) {
                *err = "wdt is 0 or 30..170 seconds";'''
STRICT = '''            if (cfg->wdt || parse_u32(val, vlen, 178, &cfg->wdt) || cfg->wdt < 30 ||
                (cfg->wdt > 170 && cfg->wdt != 178)) {
                *err = "expected one wdt of 30..170 seconds or 178 for a trial";'''


def startup(loader, parser):
    """Only the private startup link requires a signed timeout matching Aura's mode."""
    loader = overlay(loader)
    if loader.count(PARSED) != 1 or not loader.index(GATE) < loader.index(PARSED) < loader.index(NEW_CALL):
        raise ValueError('unexpected config parse site')
    if parser.count(LIMIT) != 1:
        raise ValueError('unexpected watchdog parser')
    headers = '#include "boot_options.h"\n#include "kboot.h"\n'
    return (loader.replace(INCLUDE, headers + INCLUDE).replace(PARSED, PARSED + POLICY),
            parser.replace(LIMIT, STRICT))


if __name__ == '__main__':
    import argparse
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--startup', action='store_true')
    cli.add_argument('loader', type=Path)
    cli.add_argument('parser', type=Path, nargs='?')
    args = cli.parse_args()
    if args.startup != bool(args.parser):
        cli.error('--startup requires both pdsf_boot.c and pdsf.c')
    try:
        if args.startup:
            loader, parser = startup(args.loader.read_text(), args.parser.read_text())
            args.loader.write_text(loader)
            args.parser.write_text(parser)
        else:
            args.loader.write_text(overlay(args.loader.read_text()))
    except ValueError as error:
        sys.exit(str(error))
