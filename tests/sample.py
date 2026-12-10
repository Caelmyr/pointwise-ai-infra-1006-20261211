from pathlib import Path
from gainbench.layout.service import from_file
from gainbench.frames.service import open_batch, parse_records

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures'


def layout():
    return from_file(FIXTURES / 'survey.json')


def samples():
    return open_batch(FIXTURES / 'calibration.jsonl', layout())


def fragment(head='east', part=0, shipment='sensor', value=10, weight=2, mask=1, generation='field-7'):
    return {
        'head': head, 'generation': generation, 'part': part, 'shipment': shipment,
        'slots': [[0, value, weight, mask]],
    }


def decode(*rows):
    return parse_records(list(rows), layout())
