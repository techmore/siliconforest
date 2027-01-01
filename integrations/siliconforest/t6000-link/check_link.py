#!/usr/bin/env python3
"""Offline XNU link check. No linking, packaging, hardware or boot operations."""
import argparse
import json
from pathlib import Path
import re
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 't6000-collection'))
import check_collection as kc
from normal_image import bounded_file, commands, require, sha

MODES = ('development', 'debug')
BANNER = re.compile(rb'Darwin Kernel Version [^\0\n]{1,512}\x00')
MEMBERS = {b'start.o', b'caches_asm.o', b'arm_init.o', b'version.o'}


def inspect_args(arguments, archives):
    """Inspect saved linker metadata as data. Never execute a recorded command."""
    # XNU writes plain flags, with linker arguments packed into -Wl,... .
    words = []
    for word in arguments.decode('ascii').split():
        words.extend(word[4:].split(',') if word.startswith('-Wl,') else [word])
    require(not any(s.startswith(('@', '-arch=', '-e=', '-image_base=')) or
                    s in ('-Xlinker', '-dylib', '-bundle', '-no_pie', '-dynamic', '-r')
                    for s in words), 'Unexpected link override')
    for key, value in [('-arch', 'arm64'), ('-e', '__start'), ('-image_base', hex(kc.KERNEL_LINK))]:
        require(words.count(key) == 1 and words[words.index(key) + 1:][:1] == [value],
                'Missing or ambiguous ' + key + ' ' + value)
    for flag in ('-static', '-pie', '-nostdlib', '-fapple-kext', '-lcc_kext'):
        require(words.count(flag) == 1, 'Missing or duplicate ' + flag)
    require(archives.decode('ascii').split().count('-lfirehose_kernel') == 1,
            'Missing or duplicate firehose kernel archive')


def objects(data):
    """Read XNU libtool's BSD archive in memory without extracting member paths."""
    require(data.startswith(b'!<arch>\n'), 'Expected BSD static archive')
    pos, found, count = 8, {}, 0
    while pos < len(data):
        h = data[pos:pos + 60]
        require(len(h) == 60 and h[-2:] == b'`\n' and h.startswith(b'#1/'), 'Invalid BSD member')
        namelen, size = int(h[3:16]), int(h[48:58])
        pos += 60
        require(0 < namelen <= 4096 and namelen < size <= len(data) - pos, 'Bad archive bounds')
        name = data[pos:pos + namelen].rstrip(b'\0')
        start = pos + namelen
        end = pos + size
        pos = end + (size & 1)
        if name in (b'__.SYMDEF', b'__.SYMDEF SORTED'):
            continue
        require(end - start >= 32 and struct.unpack_from('<4I', data, start) ==
                (0xfeedfacf, 0x100000c, 0, 1), 'Archive member is not an ARM64 object')
        count += 1
        if name in MEMBERS:
            require(name not in found, 'Duplicate kernel input ' + repr(name))
            found[name] = data[start:end]
    require(pos == len(data) and found.keys() == MEMBERS, 'Incomplete kernel archive')
    return found, count


def trampoline(obj):
    kind, _, cmds = commands(obj)
    require(kind == 1, 'Expected Mach-O MH_OBJECT startup')
    _, sym, size = kc.one([c for c in cmds if c[0] == 2], 'symbol table')
    off, count, strings, length = struct.unpack_from('<4I', obj, sym + 8)
    require(size == 24 and off + count * 16 <= len(obj) and strings + length <= len(obj),
            'Truncated symbol table')
    symbols = {}
    for i in range(count):
        index, flags, section, _, addr = struct.unpack_from('<IBBHQ', obj, off + i * 16)
        require(index < length, 'Bad string table index')
        end = obj.find(b'\0', strings + index, strings + length)
        require(end >= 0, 'Unterminated startup symbol')
        name = obj[strings + index:end]
        if name in (b'__start', b'_start_first_cpu'):
            require(flags == 0x0f and section == 1 and name not in symbols, 'Bad startup symbol')
            symbols[name] = addr
    require(len(symbols) == 2, 'Missing startup symbols')
    _, seg, size = kc.one([c for c in cmds if c[0] == kc.SEGMENT], 'object segment')
    section = seg + 72
    require(size >= 152 and obj[section:section + 16].rstrip(b'\0') == b'__text', 'Missing startup text')
    base, span, offset = struct.unpack_from('<QQI', obj, section + 32)
    start, target = symbols[b'__start'], symbols[b'_start_first_cpu']
    require(base <= start < target <= base + span - 4 and offset + span <= len(obj),
            'Startup outside text')
    word, = struct.unpack_from('<I', obj, offset + start - base)
    require(word >> 26 == 5 and ((word & 0x3ffffff) << 2) == target - start,
            'Expected direct __start branch to _start_first_cpu')
    return start - base, word


def link_inputs(path, raw, banner):
    stem = path.name
    bundle = path.with_name(stem + '.link')
    require(bundle.is_dir() and not bundle.is_symlink(), 'Missing matching .link directory')
    args, libs = (bounded_file(bundle / (stem + ext), 65536)
                  for ext in ('.linkarguments', '.linkarchives'))
    inspect_args(args, libs)
    archive = bounded_file(bundle / (stem + '.a'))
    members, count = objects(archive)
    require(set(BANNER.findall(members[b'version.o'])) == {banner.encode('ascii') + b'\0'},
            'version.o does not match linked kernel')
    start, word = trampoline(members[b'start.o'])
    kind, flags, cmds = commands(raw)
    require(kind == 2 and flags & 0x200005 == 0x200001 and
            all(c[0] not in (0xc, 0xe, 0x80000028) for c in cmds),
            'Expected static PIE kernel with no undefined symbols or LC_MAIN')
    code = kc.one([s for s in kc.segments(raw, cmds) if s.name == '__TEXT_EXEC'], 'executable text')
    pc = kc.entry(raw, cmds)
    require(code.vm <= pc <= code.vm + code.length - 4 and pc % 4096 == start % 4096,
            'Entry outside text or misaligned relative to startup object')
    require(struct.unpack_from('<I', raw, code.offset + pc - code.vm)[0] == word and
            pc + ((word & 0x3ffffff) << 2) <= code.vm + code.length - 4,
            'Linked entry disagrees with start.o')
    return dict(archive_members=count, archive_sha256=sha(archive), arguments_sha256=sha(args),
                libraries_sha256=sha(libs), start_sha256=sha(members[b'start.o']))


def inspect(path, mode):
    require(mode in MODES, 'Expected development or debug')
    raw = bounded_file(path)
    require(kc.PARK not in raw, 'Diagnostic park present')
    identity = kc.kernel(raw)
    require(identity['version'].endswith('/' + mode.upper() + '_ARM64_T6000'),
            'Wrong T6000 kernel configuration')
    require(path.name == 'kernel.' + mode + '.t6000', 'Unexpected installed kernel name')
    report = link_inputs(path, raw, identity['version'])
    return dict(status='OFFLINE_LINK_MATCH', platform='T6000', configuration=mode,
                entry=hex(identity['entry']), uuid=identity['uuid'], kernel_sha256=sha(raw),
                install_eligible=False, hardware_boot_observed=False, **report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel', type=Path)
    parser.add_argument('--mode', choices=MODES, default='development')
    args = parser.parse_args()
    try:
        print(json.dumps(inspect(args.kernel, args.mode), indent=2))
    except (OSError, ValueError, struct.error) as exc:
        print(json.dumps(dict(status='BLOCKED', error=str(exc), install_eligible=False)))
        sys.exit(77)
