from dataclasses import dataclass


@dataclass(frozen=True)
class Slot:
    index: int
    value: int
    weight: int
    live: bool

    def wire(self):
        return [self.index, self.value, self.weight, int(self.live)]


@dataclass(frozen=True)
class Fragment:
    head: str
    generation: str
    part: int
    shipment: str
    slots: tuple[Slot, ...]
    digest: str

    def wire(self):
        return {
            'head': self.head,
            'generation': self.generation,
            'part': self.part,
            'shipment': self.shipment,
            'slots': [slot.wire() for slot in self.slots],
        }

    @property
    def live_count(self):
        return sum(slot.live for slot in self.slots)


@dataclass(frozen=True)
class FrameBatch:
    rows: tuple[Fragment, ...]
    ignored_lines: int

    def heads(self):
        return sorted({row.head for row in self.rows})