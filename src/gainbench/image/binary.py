import struct
from hashlib import sha256
from zlib import crc32

from ..layout.service import manifest, require_exact_image, same_layout
from .contracts import Profile

MAGIC = b'DPG1'
HEADER = struct.Struct('>4sB32sB')
GAIN = struct.Struct('>h')
CHECKSUM = struct.Struct('>I')


def pack(layout, gains):
    gains = require_exact_image(layout, gains)
    serial = layout.serial.encode('ascii')
    digest = bytes.fromhex(manifest(layout)['layout_id'])
    body = bytearray(HEADER.pack(MAGIC, len(serial), digest, len(gains)))
    body.extend(serial)
    for head, gain in gains.items():
        code = head.encode('ascii')
        body.extend(bytes([len(code)]))
        body.extend(code)
        body.extend(GAIN.pack(gain))
    return bytes(body) + CHECKSUM.pack(crc32(body))


def decode(data, layout):
    if len(data) < HEADER.size + CHECKSUM.size:
        raise ValueError('short controller image')
    end = len(data) - CHECKSUM.size
    expected = CHECKSUM.unpack_from(data, end)[0]
    if crc32(data[:end]) != expected:
        raise ValueError('controller image checksum mismatch')
    magic, serial_size, layout_id, count = HEADER.unpack_from(data)
    if magic != MAGIC or count != len(layout.heads):
        raise ValueError('controller format or layout count mismatch')
    offset = HEADER.size + serial_size
    if serial_size == 0 or offset >= end:
        raise ValueError('invalid serial size')
    serial = data[HEADER.size:offset].decode('ascii')
    same_layout(layout, serial, layout_id.hex())
    gains = {}
    for head in layout.heads:
        if offset >= end:
            raise ValueError('missing controller slot')
        name_size = data[offset]
        start = offset + 1
        offset = start + name_size
        if name_size == 0 or offset + GAIN.size > end:
            raise ValueError('invalid slot length')
        name = data[start:offset].decode('ascii')
        if name != head.code:
            raise ValueError('controller slots out of order')
        gains[name] = head.gain(GAIN.unpack_from(data, offset)[0])
        offset += GAIN.size
    if offset != end:
        raise ValueError('extra bytes in controller image')
    return Profile(serial, layout_id.hex(), gains, expected, sha256(data).hexdigest())