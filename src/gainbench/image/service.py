import io
import os
from pathlib import Path
import tempfile

from .binary import decode, pack
from ..layout.service import overlay
from ..reduction.service import require_full

MAX_IMAGE_BYTES = 2048


def _read(source, layout):
    data = source.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError('oversized controller image')
    return data, decode(data, layout)


def load(path, layout):
    with Path(path).open('rb') as source:
        return _read(source, layout)


def verify(data, layout):
    return _read(io.BytesIO(data), layout)[1]


def build(layout, gains):
    data = pack(layout, gains)
    return data, verify(data, layout)


def from_inspection(layout, report):
    return build(layout, require_full(layout, report))


def with_patch(layout, existing, patch):
    return build(layout, overlay(layout, existing.gains, patch))


def export(path, data, layout):
    profile = verify(data, layout)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile('wb', dir=path.parent, delete=False) as output:
            tmp = Path(output.name)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
    return profile


def verify_controller_copy(expected, captured, layout):
    left = verify(expected, layout)
    right = verify(captured, layout)
    changes = {
        code: {'expected': gain, 'captured': right.gains[code]}
        for code, gain in left.gains.items()
        if right.gains[code] != gain
    }
    return {
        'same_bytes': left.digest == right.digest,
        'expected_digest': left.digest,
        'captured_digest': right.digest,
        'changed_heads': changes,
    }


def describe_write_impact(layout, data, current_gains, warning_delta):
    if type(warning_delta) is not int or warning_delta < 1:
        raise ValueError('warning delta must be positive')
    before, _ = build(layout, current_gains)
    audit = verify_controller_copy(before, data, layout)
    for result in audit['changed_heads'].values():
        result['delta'] = result['captured'] - result['expected']
        result['large_change'] = abs(result['delta']) >= warning_delta
    return audit


def transport_header(data, layout):
    profile = verify(data, layout)
    return {
        'payload_bytes': len(data),
        'encoding': 'DPG1',
        'gain_count': len(profile.gains),
        'controller': profile.serial,
        'layout_id': profile.layout_id,
        'content_digest': profile.digest,
    }
