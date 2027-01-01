# SPDX-License-Identifier: MIT
"""Verify the existing ARM64 pthread external component in the offline lab."""
import plistlib

import check_collection as check

IDENT = 'com.apple.kec.pthread'


def check_root(info):
    check.require(info.get('CFBundleIdentifier') == IDENT and
                  info.get('CFBundleExecutable') == 'pthread' and
                  info.get('CFBundlePackageType') == 'KEXT' and
                  info.get('AppleKernelExternalComponent') is True and
                  info.get('OSBundleRequired') == 'Root', 'Expected boot-time pthread')
    libraries = info.get('OSBundleLibraries')
    check.require(isinstance(libraries, dict) and set(libraries) ==
                  {'com.apple.kpi.' + k for k in ('bsd', 'iokit', 'libkern', 'mach', 'private', 'unsupported')},
                  'Unexpected pthread dependencies')


def include_pthread(root, drivers, driver_uuid):
    check.require(IDENT not in drivers and 'com.apple.filesystems.ext4' in drivers and
                  len(drivers) == 8, 'Expected eight-member ext4 driver set')
    bundle = root.resolve() / 'pthread.kext'
    check_root(plistlib.loads(check.bounded_file(bundle / 'Contents/Info.plist', 1 << 20)))
    binary = check.bounded_file(bundle / 'Contents/MacOS/pthread')
    drivers[IDENT] = dict(path=bundle, uuid=driver_uuid(binary), sha256=check.sha(binary))


def verify_pthread(kc):
    segments = check.segments(kc, check.commands(kc)[2])
    info = check.one([s for s in segments if s.name == '__PRELINK_INFO'], 'prelink metadata')
    metadata = plistlib.loads(kc[info.offset:info.offset + info.length].rstrip(b'\0'))
    record = check.one([r for r in metadata['_PrelinkInfoDictionary']
                        if r.get('CFBundleIdentifier') == IDENT], 'prelinked pthread')
    check_root(record)
    base = record['_PrelinkExecutableLoadAddr']
    offset = record['_PrelinkExecutableFileOffset'] + check.PAGE
    size = record['_PrelinkExecutableSize']
    check.require(base > 0 and size > 0 and base <= record['_PrelinkKmodInfo'] < base + size and
                  any(s.maps(base, size, offset) for s in segments if s.name == '__PRELINK_TEXT'),
                  'Invalid prelinked pthread address or kmod')
