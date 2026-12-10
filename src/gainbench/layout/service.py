import json
from pathlib import Path

from .parse import fingerprint, identifier, parse_layout


def from_file(path):
    with Path(path).open(encoding='utf-8') as source:
        return parse_layout(json.load(source))


def require_exact_image(layout, image):
    if not isinstance(image, dict):
        raise ValueError('image must be an object')
    missing = [head.code for head in layout.heads if head.code not in image]
    unknown = sorted(set(image) - {head.code for head in layout.heads})
    if missing or unknown:
        raise ValueError(f'image scope mismatch: missing {missing}, unknown {unknown}')
    return {head.code: head.gain(image[head.code]) for head in layout.heads}


def overlay(layout, base, patch):
    image = require_exact_image(layout, base)
    if not isinstance(patch, dict) or not patch:
        raise ValueError('at least one gain is required')
    for code, gain in patch.items():
        image[code] = layout.head(code).gain(gain)
    return image


def manifest(layout):
    return {**layout.describe(), 'layout_id': fingerprint(layout)}


def same_layout(layout, serial, digest):
    if serial != layout.serial or digest != fingerprint(layout):
        raise ValueError('record belongs to a different device layout')


def token(value, field):
    return identifier(value, field)


def compare_layouts(previous, current):
    old = {head.code: head for head in previous.heads}
    new = {head.code: head for head in current.heads}
    changes = {}
    for code in sorted(old.keys() & new.keys()):
        earlier = old[code].describe()
        later = new[code].describe()
        fields = {
            key: [earlier[key], later[key]]
            for key in earlier
            if earlier[key] != later[key]
        }
        if fields:
            changes[code] = fields
    return {
        'same_device': previous.serial == current.serial,
        'generation_changed': previous.generation != current.generation,
        'retired': sorted(old.keys() - new.keys()),
        'added': sorted(new.keys() - old.keys()),
        'reconfigured': changes,
        'image_compatible': fingerprint(previous) == fingerprint(current),
    }


def slot_address(layout, code, address):
    head = layout.head(code)
    if type(address) is not int or not 0 <= address < head.capacity:
        raise ValueError('slot address outside head')
    part, index = divmod(address, head.slots)
    return {'head': code, 'part': part, 'index': index}


def controller_bounds(layout):
    return {
        'serial': layout.serial,
        'maximum_slots': sum(head.capacity for head in layout.heads),
        'minimum_live': sum(head.min_live for head in layout.heads),
        'heads': len(layout.heads),
        'fragments': sum(head.parts for head in layout.heads),
    }
