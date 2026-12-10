from random import Random
from time import perf_counter
import tracemalloc

from .contracts import ReplayCase, Timing
from .scenarios import calibration_rows, padding_sample, partition, percentile, shuffle_rows
from ..frames.service import parse_records
from ..reduction.service import compare, inspect


def _decode_chunks(layout, rows, width):
    for chunk in partition(rows, width):
        yield from parse_records(chunk, layout).rows


def bench(layout, cycles, repeats):
    if not 1 <= cycles <= 10000 or not 1 <= repeats <= 40:
        raise ValueError('invalid timing dimensions')
    rows = list(calibration_rows(layout, cycles))
    durations = []
    tracemalloc.start()
    try:
        for _ in range(repeats):
            start = perf_counter()
            report = inspect(layout, _decode_chunks(layout, rows, 128))
            durations.append(perf_counter() - start)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return Timing(
        len(rows), repeats, len(rows) * repeats / sum(durations),
        percentile(durations, 95, 100) * 1000, peak, report.shipments, len(report.patch()),
    ).describe()


def replay(layout, trials, seed):
    if not 1 <= trials <= 400:
        raise ValueError('invalid replay trial count')
    randomizer = Random(seed)
    records = list(calibration_rows(layout))
    cases = []
    for index in range(trials):
        source = records.copy()
        chosen = randomizer.randrange(len(source))
        source[chosen] = padding_sample(source[chosen], 0)
        expected = inspect(layout, _decode_chunks(layout, source, 1))
        shuffled = shuffle_rows(source, randomizer)
        actual = inspect(layout, _decode_chunks(layout, shuffled, randomizer.randrange(1, 9)))
        diff = compare(expected, actual)
        cases.append(ReplayCase(index, len(source), len(shuffled), tuple(diff['different_heads'])))
    misses = [case.describe() for case in cases if case.different_heads]
    return {'trials': trials, 'seed': seed, 'divergent': len(misses), 'examples': misses[:5]}


def delivery_matrix(layout, head_name):
    head = layout.head(head_name)
    rows = list(calibration_rows(layout))
    control = inspect(layout, _decode_chunks(layout, rows, 64))
    expected = control.patch().get(head.code)
    if expected is None:
        raise ValueError('diagnostic generator did not initialize requested head')
    matrix = []
    for dropped in range(head.parts):
        incomplete = [row for row in rows if (row['head'], row['part']) != (head.code, dropped)]
        result = inspect(layout, _decode_chunks(layout, incomplete, 64))
        matching = next(report for report in result.heads if report.head == head.code)
        matrix.append({
            'dropped': dropped,
            'readiness': matching.status,
            'missing': list(matching.missing),
            'other_ready': sorted(name for name in result.patch() if name != head.code),
        })
    return {'head': head.code, 'reference_gain': expected, 'drop_cases': matrix}


def bench_series(layout, smallest, points, repeats):
    if not 1 <= points <= 6 or not 1 <= smallest <= 10_000 // (2 ** (points - 1)):
        raise ValueError('invalid timing series')
    return {
        'smaller_cycles': smallest,
        'timings': [bench(layout, smallest * 2 ** index, repeats) for index in range(points)],
    }


def gain_repeatability(layout, seed, replicates):
    if type(replicates) is not int or not 2 <= replicates <= 40:
        raise ValueError('repeatability requires two to forty sweeps')
    sample_gains = {head.code: [] for head in layout.heads}
    for offset in range(replicates):
        records = list(calibration_rows(layout, seed=seed + offset))
        report = inspect(layout, _decode_chunks(layout, records, 16))
        for code, gain in report.patch().items():
            sample_gains[code].append(gain)
    return {
        code: {'minimum': min(gains), 'maximum': max(gains), 'sweeps': len(gains)}
        for code, gains in sample_gains.items() if gains
    }
