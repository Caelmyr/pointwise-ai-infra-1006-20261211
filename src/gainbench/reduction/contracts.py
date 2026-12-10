from dataclasses import dataclass


@dataclass(frozen=True)
class Totals:
    numerator: int = 0
    denominator: int = 0
    live: int = 0

    def merge(self, other):
        return Totals(
            self.numerator + other.numerator,
            self.denominator + other.denominator,
            self.live + other.live,
        )

    def describe(self):
        return {'numerator': self.numerator, 'denominator': self.denominator, 'live': self.live}


@dataclass(frozen=True)
class HeadReport:
    head: str
    status: str
    gain: int | None
    missing: tuple[int, ...]
    totals: Totals
    clipped: bool
    addresses: int = 0
    conflicts: tuple[dict, ...] = ()

    def describe(self):
        return {
            'head': self.head,
            'status': self.status,
            'gain': self.gain,
            'missing': list(self.missing),
            'totals': self.totals.describe(),
            'clipped': self.clipped,
            'addresses': self.addresses,
            'conflicts': [dict(conflict) for conflict in self.conflicts],
        }


@dataclass(frozen=True)
class Inspection:
    generation: str
    heads: tuple[HeadReport, ...]
    shipments: int

    def patch(self):
        return {head.head: head.gain for head in self.heads if head.status == 'ready'}

    def conflict_heads(self):
        return tuple(head.head for head in self.heads if head.status == 'conflict')

    def describe(self):
        return {
            'generation': self.generation,
            'shipments': self.shipments,
            'heads': [head.describe() for head in self.heads],
            'ready_gains': self.patch(),
            'conflict_heads': list(self.conflict_heads()),
        }
