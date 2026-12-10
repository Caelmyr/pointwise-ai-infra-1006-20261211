import re
from hashlib import sha256
import json

from .contracts import Head, Layout

CODE = re.compile(r'[a-z][a-z0-9-]{0,31}')


def identifier(value, field):
    if not isinstance(value, str) or not CODE.fullmatch(value):
        raise ValueError(f'invalid {field}')
    return value


def integer(record, key, lower, upper):
    value = record.get(key)
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError(f'{key} must be an integer in [{lower}, {upper}]')
    return value


def parse_head(record):
    if not isinstance(record, dict):
        raise ValueError('head must be an object')
    code = identifier(record.get('head'), 'head')
    parts = integer(record, 'fragments', 1, 64)
    slots = integer(record, 'slots_per_fragment', 1, 128)
    limits = record.get('gain_range')
    if not isinstance(limits, list) or len(limits) != 2:
        raise ValueError('gain_range requires two limits')
    low, high = limits
    if type(low) is not int or type(high) is not int or not -32768 <= low <= high <= 32767:
        raise ValueError('invalid signed gain range')
    default = integer(record, 'factory_gain', low, high)
    minimum = integer(record, 'min_live', 1, parts * slots)
    return Head(code, default, parts, slots, low, high, minimum)


def parse_layout(record):
    if not isinstance(record, dict):
        raise ValueError('layout must be an object')
    serial = identifier(record.get('serial'), 'serial')
    generation = identifier(record.get('generation'), 'generation')
    rows = record.get('heads')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 16:
        raise ValueError('layout requires 1 to 16 heads')
    heads = tuple(sorted(map(parse_head, rows), key=lambda h: h.code))
    if len({head.code for head in heads}) != len(heads):
        raise ValueError('duplicate head')
    return Layout(serial, generation, heads)


def fingerprint(layout):
    encoded = json.dumps(layout.describe(), sort_keys=True, separators=(',', ':')).encode()
    return sha256(encoded).hexdigest()