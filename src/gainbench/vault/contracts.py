from dataclasses import dataclass


@dataclass(frozen=True)
class Upload:
    seen: int
    inserted: int
    repeated: int
    stale: int

    def describe(self):
        return dict(vars(self))


@dataclass(frozen=True)
class JournalEntry:
    sequence: int
    head: str
    part: int
    shipment: str
    live_slots: int
    digest: str

    def describe(self):
        return dict(vars(self))