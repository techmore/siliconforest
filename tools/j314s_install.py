#!/usr/bin/env python3
"""Build, verify and deploy J314s trial files. Live operations default to a read-only plan."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zlib
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
SF = ROOT / 'integrations/siliconforest'
sys.path[:0] = [str(SF / d) for d in ('m1-native-boot/b1', 't6000-collection', 'j314s-trial')]
import pdsf_pack as pack
import check_collection as collection
import esp_state

SIGNER = 'ed1ce1a87148c0b7018c7ef6ad22b1206fb2cfcb1e2059fa3017b683a0492294'
LOADER = 'm1n1/sf-j314s.bin'
PAYLOAD = 'sf/kernel.bin'
BOOT_CONFIG = pack.config_text('rd=md0 cpus=1', bootargs_revision=3, display=2, wdt=178)
CONFIG = b'chosen.aurora,sf-lab=1\n'
SECTOR = 4096
CAPACITY = 320 << 20


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def signer():
    path = Path(os.environ.get('SF_AURA', ROOT.parents[1] / 'aurora-installer/aura')) / 'tools/secboot_sign.py'
    source = path.read_bytes()
    require(sha(source) == SIGNER, 'unreviewed Aura signer')
    module = ModuleType('secboot_sign')
    exec(compile(source, str(path), 'exec'), module.__dict__)
    return module


def build(pub, work):
    key = work / 'stage.pub'
    key.write_bytes(pub)
    expression = ('{ keyPath }: import ./image.nix { key = builtins.path '
                  '{ path = /. + keyPath; name = "stage.pub"; }; }')
    path = subprocess.check_output(['nix-build', '--no-out-link', '--option', 'substitute', 'false',
                                    '--cores', '6', '-E', expression,
                                    '--argstr', 'keyPath', str(key.resolve())],
                                   cwd=SF / 'j314s-startup', text=True)
    return (Path(path.strip()) / 'aura.bin').read_bytes()


def assemble(sign, seed, raw, kc, ram):
    require(raw.endswith(b'STACKBOT') and sign.payload_region(raw) == b'', 'unexpected stage footprint')
    def envelope(data):
        return sign.make_record(seed, data, 7, sign.FORM_PAYLOADS)[0] + data
    image = raw + envelope(CONFIG)
    sign.forbid_measure_lines(image)
    trailer = sign.make_record(seed, image, 7, sign.FORM_IMAGE)[0]
    loader = image + trailer + struct.pack('<Q', len(image)) + sign.FOOTER
    payload = envelope(pack.records(BOOT_CONFIG, kc, ram, level=1))
    require(len(payload) <= 256 << 20 and len(loader) < 60 << 20, 'image exceeds reader limits')
    return {LOADER: loader, PAYLOAD: payload}


def verify(sign, pub, files, *, outer_pub=None):
    loader = files[LOADER]
    n = sign.RECORD_SIZE
    require(len(pub) == 32 and loader.endswith(sign.FOOTER), 'bad key or stage footer')
    image, trailer = loader[:-n-16], loader[-n-16:-16]
    require(struct.unpack('<Q', loader[-16:-8])[0] == len(image), 'bad stage length')
    def check(record, data, form, key=pub):
        require(len(record) == n and record[:8] == sign.TAG and record[8:12] == struct.pack('<I', n)
                and not any(record[116:]) and sign.check_record(key, record, data, form)[:2] == ('verified', 7),
                'signature or security version mismatch')
    if outer_pub is not None:
        require(len(outer_pub) == 32 and sign.key_id(outer_pub) != sign.TEST_KEY_ID,
                'invalid or published test image key')
    check(trailer, image, sign.FORM_IMAGE, pub if outer_pub is None else outer_pub)
    region = sign.payload_region(image)
    require(pub in image[:-len(region)] and region[n:] == CONFIG, 'stage key or config mismatch')
    check(region[:n], CONFIG, sign.FORM_PAYLOADS)
    payload = files[PAYLOAD]
    check(payload[:n], payload[n:], sign.FORM_PAYLOADS)
    return verify_records(payload[n:])


def verify_records(data):
    records, end = pack.parse(data)
    require(end == len(data) and data.endswith(pack.record(pack.END)), 'invalid record terminator')
    require([r[0] for r in records] == [pack.CONFIG, pack.KERNEL, pack.RAMDISK], 'invalid payload order')
    digests = {}
    for kind, flags, stored, raw, crc_ok, start in records:
        body = data[start:start+stored]
        require(crc_ok and stored > 0, 'failed record checksum')
        if kind == pack.CONFIG:
            require(not flags and stored == raw and body == BOOT_CONFIG, 'unexpected startup configuration')
            continue
        require(flags == pack.F_GZIP and 0 < raw <= CAPACITY, 'unsupported payload size or encoding')
        decoder = zlib.decompressobj(31)
        decoded = decoder.decompress(body, raw+1)
        require(len(decoded) == raw and decoder.eof and not decoder.unused_data, 'compressed record mismatch')
        digests['collection' if kind == pack.KERNEL else 'root'] = sha(decoded)
    return digests


def disk(work, files):
    fat = work / 'trial.fat'
    with fat.open('xb') as f:
        f.truncate(CAPACITY)
    subprocess.run(['mkfs.fat', '-F', '32', '-S', str(SECTOR), '-s', '1', str(fat)], check=True)
    for name in files:
        subprocess.run(['mmd', '-i', str(fat), '::' + name.split('/')[0]], check=True)
        subprocess.run(['mcopy', '-i', str(fat), str(work / name), '::' + name], check=True)
    return fat


def readback(fat):
    require(fat.is_file() and not fat.is_symlink() and fat.stat().st_size == CAPACITY, 'bad FAT image')
    subprocess.run(['fsck.fat', '-n', str(fat)], stdout=subprocess.DEVNULL, check=True)
    entries = subprocess.check_output(['mdir', '-b', '-s', '-a', '-i', str(fat), '::/'], text=True)
    require(sorted(entries.splitlines()) == sorted(['::/m1n1/', '::/sf/', '::/'+LOADER, '::/'+PAYLOAD]),
            'unexpected installer contents')
    return {name: subprocess.check_output(['mcopy', '-i', str(fat), '::' + name, '-'])
            for name in (LOADER, PAYLOAD)}


def verified_files(work, sign, *, image_key_sha256=None):
    manifest = json.loads((work / 'manifest.json').read_bytes())
    pub = (work / 'stage.pub').read_bytes()
    files = readback(work / 'trial.fat')
    for name, data in files.items():
        require(data == (work / name).read_bytes() and sha(data) == manifest['files'][name],
                'FAT readback mismatch: ' + name)
    outer = (work / 'image.pub').read_bytes() if 'image_key_sha256' in manifest else None
    if image_key_sha256 is not None:
        require(outer is not None and sha(outer) == image_key_sha256, 'wrong image signing key')
    expected = verify(sign, pub, files, outer_pub=outer)
    require(manifest == metadata(files, outer_pub=outer, **expected), 'installer manifest mismatch')
    return files


def verify_dir(work, sign):
    verified_files(work, sign)
    return {'status': 'VERIFIED_LAB_IMAGE', 'execution_permitted': False, 'marker_armed': False}


def metadata(files, collection, root, *, outer_pub=None):
    signing = dict(signing='disposable lab key')
    if outer_pub is not None:
        signing = dict(signing='external image signature, disposable payload key',
                       image_key_sha256=sha(outer_pub))
    return dict(board='J314sAP', chip='T6000', security_version=7, watchdog_seconds=178,
                collection=collection, root=root, files={k: sha(v) for k,v in files.items()},
                **signing, install_eligible=False, marker_armed=False)


def staging_parent(out):
    require(not out.exists() and not out.is_symlink(), 'choose a new staging directory')
    parent = out.parent.resolve(strict=True)
    require(parent.stat().st_dev == ROOT.stat().st_dev, 'use the local workspace filesystem for staging')
    require(not parent.is_relative_to(ROOT) and not parent.is_relative_to(Path('/boot')),
            'stage outside the repository and /boot')
    return parent


def signing_image(files, sign):
    # Only the outer FORM_IMAGE record and footer are replaced.
    return files[LOADER][:-(sign.RECORD_SIZE + 16)]


def import_image(source, signed, public, out):
    parent = staging_parent(out)
    sign = signer()
    files = verified_files(source, sign)
    pub = (source / 'stage.pub').read_bytes()
    outer = public.read_bytes()
    require(signed.stat().st_size == len(files[LOADER]), 'signed image size changed')
    replacement = {**files, LOADER: signed.read_bytes()}
    require(signing_image(replacement, sign) == signing_image(files, sign),
            'external signer changed loader contents')
    hashes = verify(sign, pub, replacement, outer_pub=outer)
    with tempfile.TemporaryDirectory(dir=parent, prefix='.sf-import-') as tmp:
        work = Path(tmp)
        (work / 'stage.pub').write_bytes(pub)
        (work / 'image.pub').write_bytes(outer)
        for name, data in replacement.items():
            (work / name).parent.mkdir()
            (work / name).write_bytes(data)
        disk(work, replacement)
        manifest = metadata(replacement, outer_pub=outer, **hashes)
        (work / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        result = verify_dir(work, sign)
        work.rename(out)
    return result


def stage(pair, root, out):
    parent = staging_parent(out)
    kc = collection.bounded_file(pair / 'collection/kernel')
    info = collection.inspect_pair(collection.bounded_file(pair / 'kernel-tree/System/Library/Kernels/kernel.development.t6000'), kc)
    report = json.loads((pair / 'boot.json').read_bytes())
    require(info['members'] == 11 and info['version'].endswith('/DEVELOPMENT_ARM64_T6000')
            and report['kernel'] == info['kernel_sha256'] and report['collection'] == sha(kc), 'wrong pair')
    require(root.is_file() and root.stat().st_size <= CAPACITY, 'expected local RAM disk image')
    ram = root.read_bytes()
    require(ram[1080:1082] == b'\x53\xef', 'expected ext4 RAM root')
    sign = signer()
    seed = os.urandom(32)
    pub = sign.pubkey(seed)
    with tempfile.TemporaryDirectory(dir=parent, prefix='.sf-stage-') as tmp:
        work = Path(tmp)
        raw = build(pub, work)
        files = assemble(sign, seed, raw, kc, ram)
        verify(sign, pub, files)
        for name, data in files.items():
            (work / name).parent.mkdir()
            (work / name).write_bytes(data)
        disk(work, files)
        manifest = metadata(files, sha(kc), sha(ram))
        (work / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        result = verify_dir(work, sign)
        work.rename(out)
    return result


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    sub = commands.add_parser('stage')
    for arg in ('pair', 'root', 'out'):
        sub.add_argument(arg, type=Path)
    export = commands.add_parser('export-image')
    export.add_argument('source', type=Path)
    export.add_argument('out', type=Path)
    incoming = commands.add_parser('import-image')
    for arg in ('source', 'signed', 'public', 'out'):
        incoming.add_argument(arg, type=Path)
    commands.add_parser('verify').add_argument('out', type=Path)
    commands.add_parser('preflight').add_argument('esp', type=Path)
    commands.add_parser('rehearse', help='exercise the installer on an isolated layout').add_argument('out', type=Path)
    rotate = commands.add_parser('rotate', help='replace only the inactive outer signature')
    rotate.add_argument('source', type=Path)
    rotate.add_argument('out', type=Path)
    rotate.add_argument('--image-key-sha256', required=True)
    rotate.add_argument('--reverse', action='store_true')
    rotate.add_argument('--apply', metavar='REVIEWED_PLAN_SHA256')
    for action in ('install', 'arm', 'retire', 'defer', 'restore'):
        sub = commands.add_parser(action)
        sub.add_argument('out', type=Path)
        sub.add_argument('--apply', metavar='REVIEWED_PLAN_SHA256', help='require this exact reviewed plan')
    args = parser.parse_args()
    if args.action == 'stage':
        result = stage(args.pair, args.root, args.out)
    elif args.action == 'export-image':
        staging_parent(args.out)
        sign = signer()
        image = signing_image(verified_files(args.source, sign), sign)
        with args.out.open('xb') as stream:
            stream.write(image)
        result = dict(status='EXPORTED_FOR_SIGNING', sha256=sha(image), security_version=7)
    elif args.action == 'import-image':
        result = import_image(args.source, args.signed, args.public, args.out)
    elif args.action == 'verify':
        result = verify_dir(args.out, signer())
    elif args.action == 'preflight':
        result = esp_state.inspect(args.esp)
    else:
        if __package__:
            from . import j314s_deploy as deploy
        else:
            import j314s_deploy as deploy
        sign = signer()
        files = verified_files(args.out, sign, image_key_sha256=getattr(args, 'image_key_sha256', None))
        if args.action == 'rotate':
            result = deploy.rotate_live(verified_files(args.source, sign), files, args.apply, restore=args.reverse)
        elif args.action == 'rehearse':
            result = deploy.rehearse(files)
        else:
            result = deploy.live(files, args.action, args.apply)
    print(json.dumps(result, indent=2))
    return 77 if args.action == 'preflight' or result['status'] == 'BLOCKED' else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, struct.error, zlib.error, subprocess.CalledProcessError) as exc:
        sys.exit(f'Installer stopped: {exc}')
