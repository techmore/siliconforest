# SPDX-License-Identifier: MIT
"""Offline verification of the ext4 driver and its IOBSD personality."""
import plistlib

import check_collection as check

IDENT = 'com.apple.filesystems.ext4'
CLASS = 'org_siliconforest_filesystems_ext4'


def check_root(info):
    check.require(info.get('CFBundleIdentifier') == IDENT and
                  info.get('CFBundleExecutable') == 'ext4' and
                  info.get('CFBundlePackageType') == 'KEXT' and
                  info.get('OSBundleRequired') == 'Root', 'Expected boot-time ext4')
    personality = info.get('IOKitPersonalities', {}).get(IDENT, {})
    check.require(personality.get('CFBundleIdentifier') == IDENT and
                  personality.get('IOClass') == CLASS and
                  personality.get('IOMatchCategory') == CLASS and
                  personality.get('IOProviderClass') == 'IOResources' and
                  personality.get('IOResourceMatch') == 'IOBSD', 'Missing ext4 IOBSD match')
    libraries = info.get('OSBundleLibraries')
    check.require(isinstance(libraries, dict) and set(libraries) ==
                  {'com.apple.kpi.' + k for k in ('bsd', 'iokit', 'libkern', 'mach', 'unsupported')},
                  'Unexpected ext4 dependencies')


def include_ext4(root, drivers, driver_uuid):
    check.require(IDENT not in drivers and 'com.apple.kec.corecrypto' in drivers and
                  len(drivers) == 7, 'Expected seven-member graphics and corecrypto driver set')
    bundle = root.resolve() / 'ext4.kext'
    check_root(plistlib.loads(check.bounded_file(bundle / 'Contents/Info.plist', 1 << 20)))
    binary = check.bounded_file(bundle / 'Contents/MacOS/ext4')
    drivers[IDENT] = dict(path=bundle, uuid=driver_uuid(binary), sha256=check.sha(binary))


def verify_ext4(kc):
    segments = check.segments(kc, check.commands(kc)[2])
    info = check.one([s for s in segments if s.name == '__PRELINK_INFO'], 'prelink metadata')
    metadata = plistlib.loads(kc[info.offset:info.offset + info.length].rstrip(b'\0'))
    record = check.one([r for r in metadata['_PrelinkInfoDictionary']
                        if r.get('CFBundleIdentifier') == IDENT], 'prelinked ext4')
    check_root(record)
    base = record['_PrelinkExecutableLoadAddr']
    offset = record['_PrelinkExecutableFileOffset'] + check.PAGE
    size = record['_PrelinkExecutableSize']
    check.require(base > 0 and size > 0 and base <= record['_PrelinkKmodInfo'] < base + size and
                  any(s.maps(base, size, offset) for s in segments if s.name == '__PRELINK_TEXT'),
                  'Invalid prelinked ext4 address or kmod')
