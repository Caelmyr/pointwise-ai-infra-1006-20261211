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
    partial = [head.head for head in report.heads if head.status != 'ready']
    if partial:
        raise ValueError('inspection incomplete: ' + ', '.join(partial))
    gains = report.patch()
    if set(gains) != {head.code for head in layout.heads}:
        raise ValueError('inspection does not cover the layout')
    return gains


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
