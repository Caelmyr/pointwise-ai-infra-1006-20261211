from collections.abc import Iterable

from .contracts import Inspection
from .mean import HeadFold, nearest_even


def inspect(layout, fragments: Iterable):
    folds = {head.code: HeadFold(head) for head in layout.heads}
    received = 0
    for fragment in fragments:
        if fragment.generation != layout.generation:
            continue
        layout.head(fragment.head)
        if folds[fragment.head].take(fragment):
            received += 1
    heads = tuple(folds[head.code].report() for head in layout.heads)
    return Inspection(layout.generation, heads, received)


def require_full(layout, report):
    if report.generation != layout.generation:
        raise ValueError('inspection has the wrong generation')
    blockers = []
    for head in report.heads:
        if head.status == 'ready':
            continue
        if head.status == 'conflict':
            addresses = ', '.join(item['address'] for item in head.conflicts)
            blockers.append(f'{head.head} (conflicting evidence at {addresses})')
        else:
            detail = head.status
            if head.missing:
                detail += f', missing parts {list(head.missing)}'
            blockers.append(f'{head.head} ({detail})')
    if blockers:
        raise ValueError('inspection incomplete: ' + '; '.join(blockers))
    gains = report.patch()
    if set(gains) != {head.code for head in layout.heads}:
        raise ValueError('inspection does not cover the layout')
    return gains


def blocker_summary(layout, report):
    """Queryable, machine-readable readiness blockers for every head."""
    min_live = {head.code: head.min_live for head in layout.heads}
    blockers = []
    for head in report.heads:
        if head.status == 'ready':
            continue
        entry = {
            'head': head.head,
            'status': head.status,
            'missing': list(head.missing),
            'addresses': head.addresses,
            'conflicts': [dict(item) for item in head.conflicts],
            'reason': head.status,
        }
        if head.status == 'missing-fragments':
            entry['reason'] = (
                'part(s) without any current-generation valid slot: '
                + ', '.join(str(part) for part in head.missing)
            )
        elif head.status == 'insufficient-samples':
            entry['reason'] = (
                f'only {head.totals.live} unique valid slots; '
                f'minimum {min_live.get(head.head, "?")}'
            )
        elif head.status == 'conflict':
            entry['reason'] = 'conflicting valid evidence at one or more physical addresses'
        blockers.append(entry)
    return blockers


def compare(left, right):
    if left.generation != right.generation:
        raise ValueError('cannot compare calibration generations')
    first = {head.head: head.describe() for head in left.heads}
    second = {head.head: head.describe() for head in right.heads}
    divergent = sorted(head for head in first.keys() | second.keys() if first.get(head) != second.get(head))
    return {'same': not divergent, 'different_heads': divergent}


def unbounded(report, head):
    for item in report.heads:
        if item.head == head and item.status == 'ready':
            return nearest_even(item.totals.numerator, item.totals.denominator)
    raise ValueError('no unbounded gain for unready head')


def frame_quality(report):
    counts = {}
    for item in report.heads:
        counts[item.status] = counts.get(item.status, 0) + 1
    return {
        'states': counts,
        'observed_weight': sum(head.totals.denominator for head in report.heads),
        'live_samples': sum(head.totals.live for head in report.heads),
        'clipped_heads': [head.head for head in report.heads if head.clipped],
    }


def compare_gains(report, baseline):
    comparisons = []
    for head in report.heads:
        active = baseline.get(head.head)
        if type(active) is not int:
            raise ValueError(f'missing baseline gain for {head.head}')
        delta = head.gain - active if head.gain is not None else None
        comparisons.append({'head': head.head, 'active': active, 'observed': head.gain, 'delta': delta})
    return comparisons
