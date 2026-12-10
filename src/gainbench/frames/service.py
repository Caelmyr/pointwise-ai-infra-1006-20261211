from pathlib import Path

from .contracts import FrameBatch
from .wire import decode, decode_line

MAX_BATCH = 4096
MAX_LINE = 65536


def parse_lines(lines, layout):
    fragments = []
    skipped = 0
    for number, text in enumerate(lines, 1):
        if len(text) > MAX_LINE:
            raise ValueError(f'line {number} exceeds transport limit')
        if not text.strip():
            skipped += 1
            continue
        if len(fragments) >= MAX_BATCH:
            raise ValueError('too many fragments in upload')
        fragments.append(decode_line(text, number, layout))
    if not fragments:
        raise ValueError('no fragments in upload')
    return FrameBatch(tuple(fragments), skipped)


def open_batch(path, layout):
    with Path(path).open(encoding='utf-8') as source:
        return parse_lines(iter(lambda: source.readline(MAX_LINE + 1), ''), layout)


def parse_records(records, layout):
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_BATCH:
        raise ValueError('invalid fragment list length')
    return FrameBatch(tuple(decode(record, layout) for record in records), 0)


def summarize(batch, generation):
    stale = sum(row.generation != generation for row in batch.rows)
    return {
        'received': len(batch.rows),
        'heads': batch.heads(),
        'stale': stale,
        'padding_only': sum(row.live_count == 0 for row in batch.rows),
        'blank_lines': batch.ignored_lines,
    }


def classify(batch, generation):
    for row in batch.rows:
        if row.generation == generation:
            yield row


def transport_coverage(layout, rows):
    by_head = {
        head.code: {part: set() for part in range(head.parts)}
        for head in layout.heads
    }
    historical = 0
    for fragment in rows:
        if fragment.generation != layout.generation:
            historical += 1
            continue
        slots = by_head[fragment.head][fragment.part]
        slots.update(slot.index for slot in fragment.slots if slot.live)
    heads = {}
    for head in layout.heads:
        observed = by_head[head.code]
        heads[head.code] = {
            'active_addresses': sum(len(slots) for slots in observed.values()),
            'capacity': head.capacity,
            'holes': {
                part: [index for index in range(head.slots) if index not in observed[part]]
                for part in range(head.parts)
                if len(observed[part]) < head.slots
            },
        }
    return {'heads': heads, 'historical_fragments': historical}


def record_preview(batch, generation, limit=5):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('preview limit must be 1 through 100')
    entries = []
    for row in batch.rows[:limit]:
        entries.append({
            'shipment': row.shipment,
            'head': row.head,
            'fragment': row.part,
            'matches_generation': row.generation == generation,
            'live_addresses': [slot.index for slot in row.slots if slot.live],
        })
    return {'preview': entries, 'omitted': max(0, len(batch.rows) - limit)}
