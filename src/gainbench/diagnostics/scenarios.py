import random


def calibration_rows(layout, cycles=1, seed=0):
    randomizer = random.Random(seed)
    for cycle in range(cycles):
        for head_number, head in enumerate(layout.heads):
            center = (head.minimum + head.maximum) // 2
            for part in range(head.parts):
                slots = []
                for index in range(head.slots):
                    value = center + randomizer.randrange(-3, 4)
                    weight = randomizer.randrange(1, 9)
                    slots.append([index, value, weight, 1])
                yield {
                    'head': head.code,
                    'part': part,
                    'generation': layout.generation,
                    'shipment': f'run-{cycle}-{head_number}-{part}',
                    'slots': slots,
                }


def shuffle_rows(source, randomizer):
    rows = list(source)
    for row in source:
        altered = {**row, 'slots': list(reversed(row['slots']))}
        if randomizer.randrange(3) == 0:
            rows.append(altered)
    randomizer.shuffle(rows)
    return rows


def padding_sample(row, index):
    slots = [slot for slot in row['slots'] if slot[0] != index]
    slots.append([index, 'probe-overflow', None, 0])
    return {**row, 'slots': slots}


def partition(rows, width):
    if width <= 0:
        raise ValueError('transport width must be positive')
    for start in range(0, len(rows), width):
        yield rows[start:start + width]


def percentile(sequence, numerator, denominator):
    if not sequence or denominator <= 0 or not 0 < numerator <= denominator:
        raise ValueError('invalid percentile')
    ordered = sorted(sequence)
    rank = (len(ordered) * numerator + denominator - 1) // denominator
    return ordered[rank - 1]