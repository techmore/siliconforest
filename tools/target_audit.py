"""Index tracked legacy board and controller references without copying line contents."""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "board": r"j293|macbookpro17,1|m1-mbp13|13-inch.{0,10}m1",
    "soc": r"t8103|0x8103",
    "register": r"23d2b0000|235200000|23b100000",
    "controller": r"/users/chrisk|/home/chrisk|chrisk(earney)?@|10[.]1[.]1[.][0-9]+|m5 (mac|controller)",
}


def audit():
    hits = {}
    matchers = {k: re.compile(v, re.I) for k, v in PATTERNS.items()}
    proc = subprocess.Popen(['git', 'grep', '-nIzEi', '|'.join(PATTERNS.values()), '--', '.'],
                            cwd=ROOT, stdout=subprocess.PIPE)
    for line in proc.stdout:
        path, number, content = line.decode(errors='replace').split('\0', 2)
        for name, pattern in matchers.items():
            if pattern.search(content):
                hits.setdefault(path, {}).setdefault(name, []).append(int(number))
    if proc.wait() not in (0, 1):
        raise RuntimeError('git grep failed')
    return {'files': len(hits), 'categories': {k: sum(k in v for v in hits.values()) for k in PATTERNS},
            'lines': hits}


if __name__ == '__main__':
    print(json.dumps(audit(), indent=2))
