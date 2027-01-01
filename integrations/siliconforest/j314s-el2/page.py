# SPDX-License-Identifier: MIT
"""The resident EL2 page as the pinned Aura link carries it, and its Apple registers."""
import hashlib
from pathlib import Path
import re
from struct import iter_unpack, pack_into
import subprocess
import sys

HERE = Path(__file__).resolve().parent
NATIVE = HERE.parent / 'm1-native-boot'
sys.path[:0] = [str(HERE.parent / 't6000-loader'), str(HERE.parent / 't6000-emulation'), str(NATIVE)]
from run import require

# Encoding -> name. m1-native-boot/stub/el2_drop.S. QEMU implements none of these.
NAMES = {(3, 5, 15, 1, 3): 'VM_TMR_FIQ_ENA', (3, 6, 15, 14, 6): 'ACTLR_EL12', (3, 6, 15, 14, 4): 'APVMKEYLO',
         (3, 6, 15, 14, 5): 'APVMKEYHI', (3, 6, 15, 14, 7): 'APSTS_EL12', (3, 5, 15, 5, 0): 'CYC_OVRD',
         (3, 4, 15, 4, 7): 'AMX_CTL_EL2', (3, 6, 15, 1, 0): 'SPRR_CONFIG', (3, 6, 15, 1, 2): 'GXF_CONFIG'}


def constants():
    """EL2_* as pdsf_boot.c writes them, and the next_stage call it prepares."""
    text = (NATIVE / 'b1/src/pdsf_boot.c').read_text()
    found = {n: int(v, 0) for n, v in re.findall(r'^#define (EL2_\w+)\s+(\w+)$', text, re.M)}
    require({'EL2_PAGE', 'EL2_BOOT_ENTRY', 'EL2_HOLD_ENTRY', 'EL2_PARAMS', 'EL2_FLAG_SPRR',
             'EL2_FLAG_AMX'} <= set(found), 'EL2 page constants moved')
    for line in ('next_stage.entry = (generic_func *)(el2 + EL2_BOOT_ENTRY);', 'next_stage.args[0] = entry;',
                 'next_stage.args[1] = lay.bootargs;',
                 'next_stage.args[2] = next_stage.args[3] = next_stage.args[4] = 0;',
                 'params[0] = 0x31424e4450ull;', 'params[1] = uart_base;', 'params[3] = 0;'):
        require(text.count(line) == 1, 'Loader no longer contains: ' + line)
    require(text.count('if (chip_id != T8103)') == 1, 'The release chip check changed')
    return found


def resident(loader):
    """Page bytes from the relocatable Aura link, equal to the released page."""
    from native_stub import STUB_SHA256
    symbols = {f[2]: f[0] for f in (r.split() for r in subprocess.check_output(
        ['llvm-nm', loader], text=True).splitlines()) if len(f) == 3}
    require('_pdsf_el2_start' in symbols and 'pdsf_boot_records' in symbols, 'Not the Aura loader link')
    subprocess.run(['llvm-objcopy', '-O', 'binary', '-j', '.rodata.pdsf_el2', loader, 'page.raw'], check=True)
    start, end = (int(symbols[f'_pdsf_el2_{n}'], 16) for n in ('start', 'end'))
    raw = Path('page.raw').read_bytes()[start:end]
    require(len(raw) == 0x4000 and hashlib.sha256(raw).hexdigest() == STUB_SHA256, 'EL2 page differs from the release')
    return raw


def with_params(raw, c, uart, flags):
    """The four words pdsf_boot.c writes at EL2_PARAMS."""
    page = bytearray(raw)
    pack_into('<4Q', page, c['EL2_PARAMS'], 0x31424e4450, uart, flags, 0)
    return bytes(page)


def decode(word):
    """(read, name, Rt) of an MRS or MSR (register) in the implementation-defined space."""
    if word >> 22 != 0x354 or not word >> 20 & 1:
        return None
    op0, op1, crn, crm, op2 = 2 | word >> 19 & 1, word >> 16 & 7, word >> 12 & 15, word >> 8 & 15, word >> 5 & 7
    if op0 != 3 or crn not in (11, 15):
        return None
    key = op0, op1, crn, crm, op2
    return bool(word >> 21 & 1), NAMES.get(key, 'S%d_%d_C%d_C%d_%d' % key), word & 31


def sites(raw):
    """Offset -> decoded access, for the page's code before its strings."""
    return {i * 4: d for i, (w,) in enumerate(iter_unpack('<I', raw[:0x400])) if (d := decode(w))}
