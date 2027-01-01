# SPDX-License-Identifier: MIT
"""Validate the unmodified upstream IOKit disk-image controller and storage dependency."""
import plistlib

import check_collection as check

IDENT = 'org.siliconforest.driver.SFDiskImages2'
STORAGE = 'com.apple.iokit.IOStorageFamily'
CONTROLLER = 'AppleDiskImagesController'


def check_root(info):
    check.require(info.get('CFBundleIdentifier') == IDENT and
                  info.get('CFBundleExecutable') == 'SFDiskImages2' and
                  info.get('CFBundlePackageType') == 'KEXT' and
                  info.get('OSBundleRequired') == 'Root', 'Expected boot-time SFDiskImages2')
    personality = info.get('IOKitPersonalities', {}).get(CONTROLLER, {})
    check.require(personality.get('CFBundleIdentifier') == IDENT and
                  personality.get('IOClass') == CONTROLLER and
                  personality.get('IOProviderClass') == 'IOResources' and
                  personality.get('IOResourceMatch') == 'IOKit',
                  'Missing IOResources/IOKit disk-image controller match')
    libraries = info.get('OSBundleLibraries')
    check.require(isinstance(libraries, dict) and libraries.get(STORAGE) == '2.1' and
                  set(libraries) == {STORAGE, 'com.apple.kpi.iokit', 'com.apple.kpi.libkern',
                                     'com.apple.kpi.mach'}, 'Unexpected disk-image dependencies')


def include_storage(root, drivers, driver_uuid):
    check.require(IDENT not in drivers and STORAGE in drivers and 'com.apple.kec.pthread' in drivers and
                  len(drivers) == 9, 'Expected nine-member pthread driver set')
    bundle = root.resolve() / 'SFDiskImages2.kext'
    check_root(plistlib.loads(check.bounded_file(bundle / 'Contents/Info.plist', 1 << 20)))
    binary = check.bounded_file(bundle / 'Contents/MacOS/SFDiskImages2')
    drivers[IDENT] = dict(path=bundle, uuid=driver_uuid(binary), sha256=check.sha(binary))


def verify_storage(kc):
    segments = check.segments(kc, check.commands(kc)[2])
    info = check.one([s for s in segments if s.name == '__PRELINK_INFO'], 'prelink metadata')
    metadata = plistlib.loads(kc[info.offset:info.offset + info.length].rstrip(b'\0'))
    record = check.one([r for r in metadata['_PrelinkInfoDictionary']
                        if r.get('CFBundleIdentifier') == IDENT], 'prelinked SFDiskImages2')
    check_root(record)
    base = record['_PrelinkExecutableLoadAddr']
    offset = record['_PrelinkExecutableFileOffset'] + check.PAGE
    size = record['_PrelinkExecutableSize']
    check.require(base > 0 and size > 0 and base <= record['_PrelinkKmodInfo'] < base + size and
                  any(s.maps(base, size, offset) for s in segments if s.name == '__PRELINK_TEXT'),
                  'Invalid prelinked SFDiskImages2 address or kmod')
