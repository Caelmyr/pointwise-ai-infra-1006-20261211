from hashlib import sha256
import json

from ..layout.service import token
from .contracts import Fragment, Slot


def slot_wire(row, size):
    if not isinstance(row, list) or len(row) != 4:
        raise ValueError('slot requires index, value, weight and mask')
    index, value, weight, mask = row
    if type(index) is not int or not 0 <= index < size:
        raise ValueError('slot address outside fragment')
    if type(mask) is not int or mask not in (0, 1):
        raise ValueError('mask must be 0 or 1')
    if not mask:
        return Slot(index, 0, 0, False)
    if type(value) is not int or abs(value) > 10**9:
        raise ValueError('live slot needs a signed sample within range')
    if type(weight) is not int or not 1 <= weight <= 10**6:
        raise ValueError('live slot needs a positive sample weight')
    return Slot(index, value, weight, True)


def decode(record, layout):
    if not isinstance(record, dict):
        raise ValueError('fragment must be an object')
    head = layout.head(record.get('head'))
    part = record.get('part')
    if type(part) is not int or not 0 <= part < head.parts:
        raise ValueError('part address outside head')
    generation = token(record.get('generation'), 'generation')
    shipment = token(record.get('shipment'), 'shipment')
    rows = record.get('slots')
    if not isinstance(rows, list) or not 1 <= len(rows) <= head.slots:
        raise ValueError('invalid fragment slot count')
    slots = tuple(sorted((slot_wire(row, head.slots) for row in rows), key=lambda s: s.index))
    if len({slot.index for slot in slots}) != len(slots):
        raise ValueError('duplicate slot in fragment')
    body = [head.code, generation, part, shipment, [slot.wire() for slot in slots]]
    digest = sha256(json.dumps(body, separators=(',', ':')).encode()).hexdigest()
    return Fragment(head.code, generation, part, shipment, slots, digest)


def decode_line(line, number, layout):
    try:
        return decode(json.loads(line), layout)
    except (ValueError, TypeError) as error:
        raise ValueError(f'line {number}: {error}') from error