"""Read an existing mounted Aurora ESP without modifying trial or boot files."""
import argparse
import hashlib
import json
from pathlib import Path
import stat


def regular(path, maximum):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= maximum:
        raise ValueError('invalid file type or length')
    with path.open('rb') as f:
        data = f.read(maximum + 1)
    if len(data) != info.st_size:
        raise ValueError('file changed during inspection')
    return data


def inspect(root):
    if not stat.S_ISDIR((root / 'm1n1').lstat().st_mode):
        raise ValueError('missing m1n1 directory')
    boot = root / 'm1n1/boot.bin'
    result = {'execution_permitted': False, 'configured_image_present': True,
              'status': 'REVIEW_REQUIRED', 'marker': 'absent'}
    regular(boot, 256 << 20)
    try:
        data = regular(root / 'aura-try', 4096)
    except FileNotFoundError:
        return result
    result.update(status='OCCUPIED', marker='other')
    # Only inspect known filenames. Never follow a path supplied by a marker.
    for state in ('armed', 'spent'):
        if data == f'{state}\nm1n1/boot.bin.next\n'.encode():
            result['marker'] = state + '-aurora-update'
            metadata = json.loads(regular(root / 'm1n1/boot.bin.next.json', 65536))
            digest = hashlib.sha256(regular(root / 'm1n1/boot.bin.next', 256 << 20)).hexdigest()
            result['matches_update_record'] = (isinstance(metadata, dict) and
                metadata.get('path') == 'm1n1/boot.bin.next' and metadata.get('sha256') == digest)
        elif data == f'{state}\nm1n1/sf-j314s.bin\n'.encode():
            result['marker'] = state + '-siliconforest'
    if regular(root / 'aura-try', 4096) != data:
        raise ValueError('marker changed during inspection')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('esp', type=Path)
    try:
        result = inspect(parser.parse_args().esp)
    except (ValueError, OSError):
        result = {'status': 'UNREADABLE', 'execution_permitted': False}
    print(json.dumps(result, indent=2))
    raise SystemExit(77 if result['status'] != 'REVIEW_REQUIRED' else 0)
