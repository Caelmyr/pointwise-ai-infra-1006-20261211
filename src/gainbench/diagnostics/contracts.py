from dataclasses import dataclass


@dataclass(frozen=True)
class ReplayCase:
    index: int
    before: int
    after: int
    different_heads: tuple[str, ...]

    def describe(self):
        return {**vars(self), 'different_heads': list(self.different_heads)}


@dataclass(frozen=True)
class Timing:
    records: int
    repeats: int
    throughput_per_s: float
    p95_ms: float
    peak_bytes: int
    shipments: int
    ready_heads: int

    def describe(self):
        return dict(vars(self))