from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    serial: str
    layout_id: str
    gains: dict[str, int]
    checksum: int
    digest: str

    def describe(self):
        return {
            'serial': self.serial,
            'layout_id': self.layout_id,
            'gains': self.gains.copy(),
            'checksum': f'{self.checksum:08x}',
            'digest': self.digest,
        }