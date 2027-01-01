# SPDX-License-Identifier: MIT
"""Turn Aurora's redacted device tree text back into a tree that can be packed.

Names, structure, property order and value lengths are Aurora's. Redacted values are zeroes, and
an unlabelled property keeps its placeholder name. Integers printed in decimal do not show their
length: 8 bytes are used if one of the property's needs them, 4 otherwise. The unfilled syscfg references
of a restore image become properties with the length's top bit set, as in the image itself.
"""
import re
import struct

from test_b1 import Node

ZEROES = re.compile(r'zeroes\((0x[0-9a-f]+)\)')
TEMPLATE = re.compile(r'<< (syscfg/\S+) >>')
NODE = re.compile(r'( *)(\S+) \{')
PROP = re.compile(r'( *)(\S+) = ?(.*)')


def value(name, text):
    """(length's top bit, bytes)"""
    if match := ZEROES.fullmatch(text):
        return 0, bytes(int(match[1], 16))
    if match := TEMPLATE.fullmatch(text):
        return 1, match[1].encode() + b'\0'
    if re.fullmatch(r'(?:[0-9a-f]{2}){8,}', text):
        return 0, bytes.fromhex(text)
    if hexes := re.findall(r'0x([0-9A-Fa-f]+)', text):
        if {len(h) for h in hexes} - {8, 16}:
            raise ValueError(f'unknown cell width: {name}')
        return 0, b''.join(int(h, 16).to_bytes(len(h) // 2, 'little') for h in hexes)
    if re.fullmatch(r'\d+(, \d+)*', text.strip('[]')) and name != 'compatible':
        numbers = [int(n) for n in text.strip('[]').split(', ')]
        return 0, struct.pack(f'<{len(numbers)}{"I" if max(numbers) < 1 << 32 else "Q"}', *numbers)
    if text.startswith('['):
        return 0, b''.join(s.encode() + b'\0' for s in text[1:-1].split(', '))
    return 0, text.encode() + b'\0'


def parse(text):
    root, stack, pending = None, [], None

    def finish():
        nonlocal pending
        if pending:
            name, parts = pending
            flag, data = value(name, ' '.join(parts))
            stack[-1].props.append([name, flag << 31 | len(data), data])
            pending = None

    for line in text.splitlines():
        # A list of address ranges is printed over several lines, each indented past the property.
        if pending and pending[1][0].startswith('[') and not pending[1][-1].endswith(']'):
            pending[1].append(line.strip())
            continue
        finish()
        if not line.strip():
            continue
        if line.strip() == '}':
            node = stack.pop()
            if not stack:
                root = node
        elif match := NODE.fullmatch(line):
            node = Node()
            node.set('name', match[2].encode() + b'\0')
            if stack:
                stack[-1].children.append(node)
            stack.append(node)
        elif match := PROP.fullmatch(line):
            pending = match[2], [match[3]]
        else:
            raise ValueError(f'unexpected line: {line!r}')
    if stack or root is None or root.name != 'device-tree':
        raise ValueError('not a complete tree')
    return root


def walk(node, path=''):
    yield path, node
    for child in node.children:
        yield from walk(child, f'{path}/{child.name}')
