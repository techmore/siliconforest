"""Check the linked stage 2 disassembly: one call to the lab entry, and no way on from it."""
import re
import sys

functions, lines = {}, None
for line in open(sys.argv[1]):
    if m := re.match(r'([0-9a-f]+) <(.+)>:$', line):
        lines = functions.setdefault(int(m[1], 16), (m[2], []))[1]
    elif lines is not None and (m := re.match(r'\s*([0-9a-f]+):\s+(\S+)\s*(.*)', line)):
        lines.append((int(m[1], 16), m[2], m[3].strip()))
starts = sorted(functions)
BRANCH = re.compile(r'(b|bl|b\.\w+|cbn?z|tbn?z)$')


def require(ok, detail):
    if not ok:
        sys.exit('j314s calls: ' + str(detail))


def one(name):
    found = [a for a in starts if functions[a][0] == name]
    require(len(found) == 1, f'{name}: {len(found)} definitions')
    return found[0]


def targets(addr):
    """Every function that this one's direct branches reach, other than itself, in order."""
    out, body = [], functions[addr][1]
    for _, op, args in body:
        if BRANCH.match(op):
            m = re.search(r'0x([0-9a-f]+)', args.split(',')[-1])
            require(m, f'unread branch {op} {args}')
            to = int(m[1], 16)
            if not body[0][0] <= to <= body[-1][0]:
                out.append(max(a for a in starts if a <= to))
    return out


run, entry, stage, sf = map(one, ('payload_run', 'j314s_diagnostic_entry', 'j314_stage',
                                  'aura_pdsf_start'))
verify = one('secboot_check_payloads')
order = [a for a in targets(run) if a in (verify, entry, sf)]
require(order == [verify, entry, sf], [functions[a][0] for a in order])
callers = {a for a in starts if entry in targets(a)}
require(callers == {run}, 'the lab entry has another caller')
require({a for a in starts if stage in targets(a)} == {entry}, 'the diagnostic has another caller')

# The entry itself may only read the tree, scan the records, log and go to the diagnostic.
names = {functions[a][0] for a in targets(entry)}
require(names <= {'adt_getprop', 'memcmp', 'pdsf_scan',
                  'debug_printf', 'j314_stage'}, names)
require({'pdsf_scan', 'j314_stage'} <= names, names)

# Everything the diagnostic can reach. The list is closed, and has no indirect branch or system
# instruction. Only its own loop follows the last call.
seen, todo = set(), [stage]
while todo:
    a = todo.pop()
    if a not in seen:
        seen.add(a)
        todo += targets(a)
reach = {re.sub(r'^OUTLINED_FUNCTION_\d+$', 'OUTLINED_FUNCTION', functions[a][0]) for a in seen}
require(reach <= {'j314_stage', 'j314_check', 'property', 'child', 'address', 'matches', 'is32',
                  'append', 'OUTLINED_FUNCTION', 'prop_at', 'node_end', 'pdsf_adt_size', 'tree_address', 'streq', 'rd32',
                  'rd64', 'memcpy', 'memcmp', 'memchr', 'strlen', 'strcmp'}, reach)
for a in seen:
    name, body = functions[a]
    for _, op, args in body:
        require(op not in ('br', 'blr', 'eret', 'msr', 'mrs', 'hvc', 'smc', 'svc', 'sys', 'dc', 'ic',
                           'tlbi', 'at', 'brk', 'udf'), f'{name}: {op} {args}')
body = functions[stage][1]
require(not any(op == 'ret' for _, op, _ in body), 'the diagnostic returns')
loops = [i for i, (_, op, _) in enumerate(body) if op == 'wfe']
require(len(loops) == 1 and body[loops[0] + 1][1] == 'b' and
        re.match(rf'0x{body[loops[0]][0]:x}\b', body[loops[0] + 1][2]), 'no terminal loop')
print('payload_run:', ' -> '.join(functions[a][0] for a in order))
print('j314s_diagnostic_entry:', ' '.join(sorted(names)))
print('j314_stage reaches:', ' '.join(sorted(reach)))
