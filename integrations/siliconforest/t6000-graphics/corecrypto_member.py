# SPDX-License-Identifier: MIT
"""Add the retained ARM64 kernel component to the offline graphics experiment."""
import plistlib

import check_collection as check


def include_provider(root, drivers, driver_uuid):
    identifier = 'com.apple.kec.corecrypto'
    check.require('com.apple.iokit.IOGraphicsFamily' in drivers and identifier not in drivers,
                  'Expected graphics lab without an existing corecrypto provider')
    bundle = root.resolve() / 'corecrypto.kext'
    info = plistlib.loads(check.bounded_file(bundle / 'Contents/Info.plist', 1 << 20))
    check.require(info.get('CFBundleIdentifier') == identifier and
                  info.get('CFBundleExecutable') == 'corecrypto' and
                  info.get('CFBundlePackageType') == 'KEXT' and
                  info.get('AppleKernelExternalComponent') is True and
                  info.get('OSBundleRequired') == 'Root',
                  'Expected the boot-time corecrypto kernel component')
    libraries = info.get('OSBundleLibraries')
    check.require(isinstance(libraries, dict) and libraries and
                  all(name.startswith('com.apple.kpi.') for name in libraries),
                  'Unexpected corecrypto dependencies')
    binary = check.bounded_file(bundle / 'Contents/MacOS/corecrypto')
    drivers[identifier] = dict(path=bundle, uuid=driver_uuid(binary), sha256=check.sha(binary))


def verify_provider(kc, drivers):
    """Check that XNU will see the component flag, not just a fileset entry."""
    identifier = 'com.apple.kec.corecrypto'
    segments = check.segments(kc, check.commands(kc)[2])
    info = check.one([s for s in segments if s.name == '__PRELINK_INFO'], 'prelink metadata')
    metadata = plistlib.loads(kc[info.offset:info.offset + info.length].rstrip(b'\0'))
    records = metadata.get('_PrelinkInfoDictionary', [])
    entry = check.one([r for r in records if r.get('CFBundleIdentifier') == identifier],
                      'prelinked corecrypto')
    check.require(entry.get('AppleKernelExternalComponent') is True and
                  entry.get('CFBundleExecutable') == 'corecrypto' and
                  entry.get('OSBundleRequired') == 'Root',
                  'Missing prelinked corecrypto boot metadata')
    base = entry.get('_PrelinkExecutableLoadAddr', 0)
    offset = entry.get('_PrelinkExecutableFileOffset', 0)
    size = entry.get('_PrelinkExecutableSize', 0)
    kmod = entry.get('_PrelinkKmodInfo', 0)
    # kc-builder records the inner file offset before prepending the outer header page.
    # LC_FILESET_ENTRY and __PRELINK_TEXT use the final file coordinates.
    check.require(identifier in drivers and base > 0 and size > 0 and base <= kmod < base + size and
                  any(s.maps(base, size, offset + check.PAGE) for s in segments if s.name == '__PRELINK_TEXT'),
                  'Invalid prelinked corecrypto address or kmod')
